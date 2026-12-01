import Foundation
import Testing
@testable import Hyperassist

/// Decodifica respuestas REALES de la API (generadas con el backend) con los modelos de la app.
@Suite("Decodificación de respuestas de la API")
struct ModelDecodingTests {
    private func fixture(_ name: String) throws -> Data {
        let url = try #require(Bundle(for: BundleToken.self).url(forResource: name, withExtension: "json"))
        return try Data(contentsOf: url)
    }

    private var decoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }

    @Test func perfil() throws {
        let profile = try decoder.decode(UserProfile.self, from: fixture("me"))
        #expect(profile.role == .jefeObra)
        #expect(profile.role.canBudget)
    }

    @Test func consulta() throws {
        let response = try decoder.decode(AskResponse.self, from: fixture("ask"))
        #expect(!response.answer.isEmpty)
        #expect(!response.citations.isEmpty)
        #expect(response.privacidad?.datosPersonalesDetectados.contains("nombre") == true)
        #expect(response.avisoIa != nil)
    }

    @Test func presupuesto() throws {
        let response = try decoder.decode(BudgetResponse.self, from: fixture("budget"))
        #expect(response.isComplete)
        let budget = try #require(response.presupuesto)
        let sum = budget.lineas.reduce(0) { $0 + $1.importe }
        #expect(abs(sum - budget.subtotal) < 0.01)
        #expect(response.circuitos?.grado == "elevada")
        #expect(response.revision?.ok == true)
    }

    @Test func documentoBloqueado() throws {
        let result = try decoder.decode(DocumentResult.self, from: fixture("document"))
        #expect(result.estado == "bloqueada")
        #expect(result.discrepancias.contains { $0.tipo == "precio_distinto" })
        #expect(result.tareaId != nil)
    }

    @Test func tareas() throws {
        let tasks = try decoder.decode([ReviewTask].self, from: fixture("tasks"))
        #expect(!tasks.isEmpty)
        let resolved = try decoder.decode(ResolveTaskResponse.self, from: fixture("resolve"))
        #expect(resolved.estadoDocumento == "rechazado")
    }

    @Test func mensajeDeError409() throws {
        let error = APIClient.mapError(status: 409, data: try fixture("error_409"))
        #expect(error == .duplicate("Este fichero ya se había procesado.", documentId: 3))
    }

    @Test func listadoDeDocumentos() throws {
        let documents = try decoder.decode([DocumentSummary].self, from: fixture("documents"))
        #expect(documents.count == 2)
        #expect(documents.contains { $0.estado == "pendiente_pago" && $0.title.hasPrefix("Factura") })
    }

    @Test func formatoEuros() {
        #expect(Formatters.euros(1234.5).contains("1234,50") || Formatters.euros(1234.5).contains("1.234,50"))
    }
}

private final class BundleToken {}
