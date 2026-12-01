import Foundation

/// Usuarios de demostración (los mismos que data/users.yaml del backend).
/// Las claves son públicas a propósito: solo sirven contra un servidor local de demo.
struct DemoUser: Identifiable, Hashable, Sendable {
    var id: String { apiKey }
    let apiKey: String
    let name: String
    let role: Role
    let systemImage: String
    let canDo: [String]
    let cannotDo: [String]
    let tryThis: String

    var pickerTitle: String { "\(name) · \(role.displayName)" }

    static let all: [DemoUser] = [
        DemoUser(
            apiKey: "demo-tecnico",
            name: "Lucía",
            role: .tecnico,
            systemImage: "wrench.and.screwdriver",
            canDo: [
                "Consultar normativa (REBT) y procedimientos de seguridad",
                "Dictar preguntas por voz",
            ],
            cannotDo: [
                "Ver tarifas ni condiciones de cobro",
                "Hacer presupuestos, subir documentos o resolver tareas",
            ],
            tryThis: "Pregunta «¿Cuánto cobramos la hora de oficial?»: no tiene acceso a la tarifa."
        ),
        DemoUser(
            apiKey: "demo-jefe-obra",
            name: "Andrés",
            role: .jefeObra,
            systemImage: "hammer.fill",
            canDo: [
                "Consultas, incluida la tarifa de precios",
                "Generar borradores de presupuesto con el agente",
                "Escanear albaranes y resolver sus incidencias",
            ],
            cannotDo: [
                "Ver las condiciones de cobro y pago",
                "Resolver facturas bloqueadas (es tarea de administración)",
            ],
            tryThis: "Pide un presupuesto: «Reforma integral de un piso de 90 m² con 2 baños y aire acondicionado»."
        ),
        DemoUser(
            apiKey: "demo-administracion",
            name: "Marta",
            role: .administracion,
            systemImage: "doc.text.magnifyingglass",
            canDo: [
                "Consultas sobre tarifas y condiciones de cobro",
                "Subir facturas y albaranes de proveedor",
                "Aprobar o rechazar facturas bloqueadas",
            ],
            cannotDo: [
                "Ver los procedimientos internos de seguridad (PRL)",
            ],
            tryThis: "Sube la factura 03 de ejemplo: queda bloqueada por precio y aparece en Tareas."
        ),
        DemoUser(
            apiKey: "demo-direccion",
            name: "Javier",
            role: .direccion,
            systemImage: "person.crop.circle.badge.checkmark",
            canDo: [
                "Todo lo anterior",
                "Ver todas las tareas de todos los roles",
                "Métricas, auditoría y reindexación (desde la API)",
            ],
            cannotDo: [],
            tryThis: "Resuelve cualquier tarea pendiente y consulta /admin/auditoria en la API."
        ),
    ]
}
