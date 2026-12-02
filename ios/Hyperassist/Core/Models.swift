import Foundation

// Modelos de la API de Hyperassist. Se decodifican con `.convertFromSnakeCase`
// (doc_id → docId, latency_ms → latencyMs...). Son tipos de valor, Sendable y sin
// dependencias de UIKit/SwiftUI: reutilizables tal cual si la app se lleva a Android con Skip.

// MARK: - Sesión

enum Role: String, Codable, Sendable, CaseIterable {
    case tecnico
    case jefeObra = "jefe_obra"
    case administracion
    case direccion

    var displayName: String {
        switch self {
        case .tecnico: "Técnico"
        case .jefeObra: "Jefe de obra"
        case .administracion: "Administración"
        case .direccion: "Dirección"
        }
    }

    /// Mismas reglas que el backend: los técnicos no ven precios ni documentos de compra.
    var canBudget: Bool { self != .tecnico }
    var canUploadDocuments: Bool { self != .tecnico }
    var canSeeTasks: Bool { self != .tecnico }
}

struct UserProfile: Codable, Sendable, Equatable {
    let name: String
    let role: Role
}

// MARK: - Consultas (/ask)

struct AskRequest: Encodable, Sendable {
    let question: String
}

struct Citation: Codable, Sendable, Identifiable, Hashable {
    let id: String
    let docId: String
    let title: String
    let section: String
    let source: String
    let updated: String?
    let snippet: String
}

struct AskMeta: Codable, Sendable, Hashable {
    let requestId: String
    let model: String
    let promptVersion: String
    let latencyMs: Int
    let promptTokens: Int
    let completionTokens: Int
    let costUsd: Double
    let chunksRetrieved: Int
    let route: String?
    let cacheHit: Bool?
}

struct Privacy: Codable, Sendable, Hashable {
    let politica: String
    let datosPersonalesDetectados: [String]
}

struct AskResponse: Codable, Sendable, Hashable {
    let answer: String
    let confidence: String
    let citations: [Citation]
    let meta: AskMeta
    let avisoIa: String?
    let privacidad: Privacy?
}

// MARK: - Presupuestos (/agent/presupuesto)

struct BudgetRequest: Encodable, Sendable {
    let descripcion: String
}

struct Circuit: Codable, Sendable, Hashable, Identifiable {
    var id: String { "\(codigo)-\(uso)-\(puntos ?? -1)" }
    let codigo: String
    let uso: String
    let seccionMm2: Double
    let piaA: Int
    let puntos: Int?
}

struct CircuitResult: Codable, Sendable, Hashable {
    let grado: String
    let motivosElevada: [String]
    let potenciaMinimaW: Int
    let igaA: Int
    let circuitos: [Circuit]
    let numCircuitos: Int
    let diferencialesMinimos: Int
}

struct BudgetLine: Codable, Sendable, Hashable, Identifiable {
    var id: String { "\(codigo)-\(nota ?? "")-\(cantidad)" }
    let codigo: String
    let descripcion: String
    let unidad: String
    let cantidad: Double
    let precioUnitario: Double
    let importe: Double
    let nota: String?
}

struct Budget: Codable, Sendable, Hashable {
    let lineas: [BudgetLine]
    let subtotal: Double
    let descuentoPct: Double
    let descuento: Double
    let baseImponible: Double
    let ivaPct: Int
    let iva: Double
    let total: Double
    let requiereAprobacion: Bool
}

struct ReviewCheck: Codable, Sendable, Hashable, Identifiable {
    var id: String { regla }
    let regla: String
    let ok: Bool
    let gravedad: String
    let detalle: String
}

struct Review: Codable, Sendable, Hashable {
    let ok: Bool
    let comprobaciones: [ReviewCheck]
}

struct AgentMeta: Codable, Sendable, Hashable {
    let model: String
    let promptVersion: String
    let pasos: Int
    let latencyMs: Int
    let costUsd: Double
}

struct BudgetResponse: Codable, Sendable, Hashable {
    let estado: String
    let resumen: String
    let supuestos: [String]
    let exclusiones: [String]?
    let advertencias: [String]
    let circuitos: CircuitResult?
    let presupuesto: Budget?
    let revision: Review?
    let presupuestoId: Int?
    let meta: AgentMeta
    let avisoIa: String?

    var isComplete: Bool { estado == "completo" }
}

// MARK: - Documentos (/documentos)

struct Incident: Codable, Sendable, Hashable, Identifiable {
    var id: String { "\(tipo)-\(referencia ?? "")-\(detalle.hashValue)" }
    let tipo: String
    let detalle: String
    let referencia: String?
}

struct DocumentMeta: Codable, Sendable, Hashable {
    let metodoLectura: String?
    let latencyMs: Int?
    let costUsd: Double?
}

struct DocumentResult: Codable, Sendable, Hashable {
    let documentoId: Int
    let tipo: String
    let estado: String
    let proveedor: String?
    let numero: String?
    let pedido: String?
    let total: Double?
    let vencimiento: String?
    let erroresValidacion: [Incident]
    let discrepancias: [Incident]
    let avisos: [Incident]?
    let tareaId: Int?
    let meta: DocumentMeta

    var title: String {
        "\(tipo == "factura" ? "Factura" : tipo == "albaran" ? "Albarán" : "Documento") \(numero ?? "sin número")"
    }
}

/// Fila del listado GET /documentos (sin los datos extraídos completos).
struct DocumentSummary: Codable, Sendable, Hashable, Identifiable {
    let id: Int
    let creado: String
    let usuario: String
    let fichero: String
    let tipo: String
    let proveedorCif: String?
    let numero: String?
    let pedido: String?
    let total: Double?
    let estado: String
    let vencimiento: String?
    /// Si el servidor guarda el fichero original (PDF o fotos del escaneo) para abrirlo de nuevo.
    let tieneOriginal: Bool?

    var title: String {
        "\(tipo == "factura" ? "Factura" : tipo == "albaran" ? "Albarán" : "Documento") \(numero ?? "sin número")"
    }
}

/// Respuesta de DELETE /documentos/{id}.
struct DeleteDocumentResponse: Codable, Sendable, Hashable {
    let borrado: Int
    let tareasBorradas: Int
}

/// Fichero original descargado de GET /documentos/{id}/original.
struct OriginalDocument: Sendable {
    let data: Data
    let mimeType: String

    var fileExtension: String {
        switch mimeType {
        case "application/pdf": "pdf"
        case "image/jpeg": "jpg"
        case "image/png": "png"
        default: "txt"
        }
    }
}

// MARK: - Tareas (/tareas)

struct ReviewTask: Codable, Sendable, Hashable, Identifiable {
    let id: Int
    let creado: String
    let documentoId: Int
    let tipo: String
    let descripcion: String
    let asignadoRol: String
    let estado: String
}

struct ResolveTaskRequest: Encodable, Sendable {
    let aprobar: Bool
    let comentario: String
}

struct ResolveTaskResponse: Codable, Sendable {
    let tareaId: Int
    let documentoId: Int
    let estadoDocumento: String
    let vencimiento: String?
}

// MARK: - Presentación

enum Formatters {
    static func euros(_ value: Double) -> String {
        value.formatted(.currency(code: "EUR").locale(Locale(identifier: "es_ES")))
    }

    static func usd(_ value: Double) -> String {
        value < 0.01 ? String(format: "%.4f $", value) : String(format: "%.2f $", value)
    }

    static func seconds(fromMs ms: Int) -> String {
        (Double(ms) / 1000).formatted(.number.precision(.fractionLength(1))) + " s"
    }
}
