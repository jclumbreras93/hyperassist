import Foundation

/// Errores de la API traducidos a mensajes que entiende el usuario.
enum APIError: LocalizedError, Equatable, Sendable {
    case invalidURL
    case unauthorized
    case accessCode
    case forbidden
    case duplicate(String, documentId: Int?)
    case validation(String)
    case providerUnavailable
    case server(status: Int, message: String)
    case transport(String)
    case decoding(String)

    var errorDescription: String? {
        switch self {
        case .invalidURL: "La dirección del servidor no es válida."
        case .unauthorized: "API key no válida. Revísala en Ajustes."
        case .accessCode: "Código de acceso no válido. Revísalo en la pantalla de inicio."
        case .forbidden: "Tu rol no tiene acceso a esta función."
        case .duplicate(let msg, let id): id.map { "\(msg) (documento nº \($0))" } ?? msg
        case .validation(let msg): msg
        case .providerUnavailable: "El proveedor de IA no está disponible. Inténtalo de nuevo en unos segundos."
        case .server(let status, let message): "Error del servidor (\(status)): \(message)"
        case .transport(let msg): "No se puede conectar con el servidor: \(msg)"
        case .decoding(let msg): "Respuesta inesperada del servidor: \(msg)"
        }
    }
}

/// Fichero a subir con multipart/form-data.
struct UploadFile: Sendable {
    let filename: String
    let mimeType: String
    let data: Data
}

/// Cliente HTTP de Hyperassist. Actor: seguro para usar desde cualquier tarea concurrente.
actor APIClient {
    private let baseURL: URL
    private let apiKey: String
    private let accessCode: String
    private let session: URLSession
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder

    /// Cabecera del código de acceso privado del servidor (`app/guard.py`).
    static let accessCodeHeader = "X-Access-Code"

    init(baseURL: URL, apiKey: String, accessCode: String = "", session: URLSession = .shared) {
        self.baseURL = baseURL
        self.apiKey = apiKey
        self.accessCode = accessCode
        self.session = session
        decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
    }

    // MARK: Endpoints

    func me() async throws -> UserProfile {
        try await send(path: "me", method: "GET")
    }

    func ask(_ question: String) async throws -> AskResponse {
        try await send(path: "ask", method: "POST", body: AskRequest(question: question))
    }

    func budget(_ description: String) async throws -> BudgetResponse {
        try await send(path: "agent/presupuesto", method: "POST", body: BudgetRequest(descripcion: description))
    }

    func upload(_ file: UploadFile) async throws -> DocumentResult {
        let boundary = "hyperassist-\(UUID().uuidString)"
        var request = makeRequest(path: "documentos", method: "POST")
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.httpBody = Self.multipartBody(file: file, field: "fichero", boundary: boundary)
        return try await perform(request)
    }

    func documents() async throws -> [DocumentSummary] {
        try await send(path: "documentos", method: "GET")
    }

    func tasks(open: Bool = true) async throws -> [ReviewTask] {
        try await send(path: open ? "tareas?estado=abierta" : "tareas?estado=resuelta", method: "GET")
    }

    func resolveTask(id: Int, approve: Bool, comment: String) async throws -> ResolveTaskResponse {
        try await send(path: "tareas/\(id)/resolver", method: "POST",
                       body: ResolveTaskRequest(aprobar: approve, comentario: comment))
    }

    // MARK: Infraestructura

    private func send<T: Decodable>(path: String, method: String) async throws -> T {
        try await perform(makeRequest(path: path, method: method))
    }

    private func send<T: Decodable, B: Encodable>(path: String, method: String, body: B) async throws -> T {
        var request = makeRequest(path: path, method: method)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try encoder.encode(body)
        return try await perform(request)
    }

    private func makeRequest(path: String, method: String) -> URLRequest {
        // `appending(path:)` codificaría el "?" de la query: se compone la URL a mano.
        let url = URL(string: path, relativeTo: baseURL.appendingSlashIfNeeded()) ?? baseURL
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 120  // el agente y la extracción pueden tardar
        request.setValue(apiKey, forHTTPHeaderField: "X-API-Key")
        if !accessCode.isEmpty {
            request.setValue(accessCode, forHTTPHeaderField: Self.accessCodeHeader)
        }
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        return request
    }

    private func perform<T: Decodable>(_ request: URLRequest) async throws -> T {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw APIError.transport(error.localizedDescription)
        }
        guard let http = response as? HTTPURLResponse else { throw APIError.transport("respuesta no HTTP") }
        guard (200..<300).contains(http.statusCode) else {
            throw Self.mapError(status: http.statusCode, data: data)
        }
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.decoding(String(describing: error))
        }
    }

    static func mapError(status: Int, data: Data) -> APIError {
        let message = detailMessage(from: data)
        switch status {
        case 401: return message?.hasPrefix("Código de acceso") == true ? .accessCode : .unauthorized
        case 403: return .forbidden
        case 409: return .duplicate(message ?? "Conflicto: el elemento ya existe o ya está resuelto.",
                                    documentId: detailDocumentId(from: data))
        case 422: return .validation(message ?? "Datos no válidos.")
        case 502: return .providerUnavailable
        default: return .server(status: status, message: message ?? "sin detalle")
        }
    }

    /// FastAPI devuelve {"detail": "..."} o {"detail": {"detail": "...", ...}} o {"detail": [{"msg": ...}]}.
    static func detailMessage(from data: Data) -> String? {
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        switch json["detail"] {
        case let text as String: return text
        case let dict as [String: Any]: return dict["detail"] as? String
        case let list as [[String: Any]]: return list.compactMap { $0["msg"] as? String }.joined(separator: ". ")
        default: return nil
        }
    }

    /// En los duplicados el backend devuelve {"detail": {"detail": "...", "documento_id": 3}}.
    static func detailDocumentId(from data: Data) -> Int? {
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let detail = json["detail"] as? [String: Any] else { return nil }
        return detail["documento_id"] as? Int
    }

    static func multipartBody(file: UploadFile, field: String, boundary: String) -> Data {
        var body = Data()
        let safeName = file.filename.replacingOccurrences(of: "\"", with: "")
        body.append(Data("--\(boundary)\r\n".utf8))
        body.append(Data("Content-Disposition: form-data; name=\"\(field)\"; filename=\"\(safeName)\"\r\n".utf8))
        body.append(Data("Content-Type: \(file.mimeType)\r\n\r\n".utf8))
        body.append(file.data)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return body
    }
}

extension URL {
    func appendingSlashIfNeeded() -> URL {
        absoluteString.hasSuffix("/") ? self : URL(string: absoluteString + "/") ?? self
    }
}
