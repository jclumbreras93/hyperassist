import Foundation
import Testing
@testable import Hyperassist

/// Intercepta las peticiones de URLSession para probar el cliente sin servidor.
final class StubURLProtocol: URLProtocol {
    nonisolated(unsafe) static var handler: (@Sendable (URLRequest) -> (Int, Data))?
    nonisolated(unsafe) static var lastRequest: URLRequest?
    nonisolated(unsafe) static var lastBody: Data?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        Self.lastRequest = request
        Self.lastBody = request.httpBody ?? request.httpBodyStream.map(Self.read)
        let (status, data) = Self.handler?(request) ?? (500, Data())
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func read(_ stream: InputStream) -> Data {
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }
            data.append(buffer, count: count)
        }
        return data
    }
}

@Suite("Cliente de la API", .serialized)
struct APIClientTests {
    private func makeClient(accessCode: String = "") -> APIClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [StubURLProtocol.self]
        return APIClient(baseURL: URL(string: "http://localhost:8000")!, apiKey: "demo-tecnico",
                         accessCode: accessCode, session: URLSession(configuration: config))
    }

    @Test func enviaCodigoDeAccesoSoloSiExiste() async throws {
        StubURLProtocol.handler = { _ in (200, Data(#"{"name":"Lucía","role":"tecnico"}"#.utf8)) }
        _ = try await makeClient(accessCode: "codigo").me()
        #expect(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "X-Access-Code") == "codigo")
        _ = try await makeClient().me()
        #expect(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "X-Access-Code") == nil)
    }

    @Test func distingueCodigoDeAccesoDeApiKey() async {
        StubURLProtocol.handler = { _ in (401, Data(#"{"detail":"Código de acceso no válido."}"#.utf8)) }
        await #expect(throws: APIError.accessCode) { try await makeClient().me() }
        StubURLProtocol.handler = { _ in (401, Data(#"{"detail":"API key no válida"}"#.utf8)) }
        await #expect(throws: APIError.unauthorized) { try await makeClient().me() }
    }

    @Test func enviaApiKeyYRuta() async throws {
        StubURLProtocol.handler = { _ in (200, Data(#"{"name":"Lucía","role":"tecnico"}"#.utf8)) }
        let profile = try await makeClient().me()
        #expect(profile == UserProfile(name: "Lucía", role: .tecnico))
        #expect(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "X-API-Key") == "demo-tecnico")
        #expect(StubURLProtocol.lastRequest?.url?.absoluteString == "http://localhost:8000/me")
    }

    @Test func consultaConQueryString() async throws {
        StubURLProtocol.handler = { _ in (200, Data("[]".utf8)) }
        _ = try await makeClient().tasks()
        #expect(StubURLProtocol.lastRequest?.url?.absoluteString == "http://localhost:8000/tareas?estado=abierta")
    }

    @Test func traduceErrores() async {
        StubURLProtocol.handler = { _ in (403, Data(#"{"detail":"Requiere rol: direccion"}"#.utf8)) }
        await #expect(throws: APIError.forbidden) { try await makeClient().me() }

        StubURLProtocol.handler = { _ in (502, Data()) }
        await #expect(throws: APIError.providerUnavailable) { try await makeClient().ask("¿Qué IP?") }

        StubURLProtocol.handler = { _ in (422, Data(#"{"detail":[{"msg":"String should have at least 3 characters"}]}"#.utf8)) }
        await #expect(throws: APIError.validation("String should have at least 3 characters")) {
            try await makeClient().ask("¿?")
        }
    }

    @Test func multipart() {
        let body = APIClient.multipartBody(
            file: UploadFile(filename: "albaran.txt", mimeType: "text/plain", data: Data("hola".utf8)),
            field: "fichero", boundary: "B"
        )
        let text = String(decoding: body, as: UTF8.self)
        #expect(text.contains(#"name="fichero"; filename="albaran.txt""#))
        #expect(text.contains("Content-Type: text/plain\r\n\r\nhola\r\n--B--"))
    }
}
