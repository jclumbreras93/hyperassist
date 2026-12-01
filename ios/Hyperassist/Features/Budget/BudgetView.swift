import Observation
import SwiftUI

@MainActor
@Observable
final class BudgetViewModel {
    var workDescription = ""
    private(set) var result: BudgetResponse?
    private(set) var isLoading = false
    var errorMessage: String?

    let examples = [
        "Reforma integral de un piso de 90 m² con 2 baños y aire acondicionado en el salón.",
        "Vivienda unifamiliar de obra nueva de 170 m², 3 baños, calefacción eléctrica y secadora.",
        "Piso de 70 m² sin climatización; el cliente pide un 8 % de descuento.",
    ]

    var canGenerate: Bool { !isLoading && workDescription.trimmingCharacters(in: .whitespaces).count >= 10 }

    func generate(using client: APIClient?) async {
        guard let client else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            result = try await client.budget(workDescription)
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

struct BudgetView: View {
    @Environment(Session.self) private var session
    @State private var model = BudgetViewModel()

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Describe la obra…", text: $model.workDescription, axis: .vertical)
                        .lineLimit(3...8)
                    Menu("Ejemplos") {
                        ForEach(model.examples, id: \.self) { example in
                            Button(example) { model.workDescription = example }
                        }
                    }
                } header: {
                    Text("Obra")
                } footer: {
                    Text("Si incluyes datos del cliente (nombre, DNI, teléfono…), se seudonimizan antes de enviarlos al modelo.")
                }

                Section {
                    Button { generate() } label: {
                        HStack {
                            Spacer()
                            if model.isLoading {
                                ProgressView()
                                Text("El agente está calculando…")
                            } else {
                                Label("Generar borrador", systemImage: "wand.and.stars").bold()
                            }
                            Spacer()
                        }
                    }
                    .disabled(!model.canGenerate)
                }

                if let result = model.result {
                    BudgetResultSections(result: result)
                }
            }
            .navigationTitle("Presupuesto")
            .errorAlert($model.errorMessage)
        }
    }

    private func generate() {
        Task { await model.generate(using: session.client) }
    }
}

/// Secciones del resultado. Los importes vienen del cálculo determinista del backend, no del modelo.
struct BudgetResultSections: View {
    let result: BudgetResponse

    var body: some View {
        Section {
            HStack {
                StatusBadge(status: result.estado)
                Spacer()
                if let id = result.presupuestoId {
                    Text("Nº \(id)").font(.caption).foregroundStyle(.secondary)
                }
            }
            Text(result.resumen)
            if let notice = result.avisoIa {
                AIDisclosure(text: notice)
            }
        } header: {
            Text("Resultado")
        }

        if let budget = result.presupuesto {
            Section("Importes") {
                LabeledContent("Subtotal", value: Formatters.euros(budget.subtotal))
                if budget.descuento > 0 {
                    LabeledContent("Descuento \(budget.descuentoPct.formatted()) %",
                                   value: "−" + Formatters.euros(budget.descuento))
                }
                LabeledContent("Base imponible", value: Formatters.euros(budget.baseImponible))
                LabeledContent("IVA \(budget.ivaPct) %", value: Formatters.euros(budget.iva))
                LabeledContent("Total") {
                    Text(Formatters.euros(budget.total)).bold()
                }
                if budget.requiereAprobacion {
                    Label("Requiere aprobación de dirección", systemImage: "person.badge.shield.checkmark")
                        .foregroundStyle(.orange)
                }
            }

            Section("Partidas") {
                ForEach(budget.lineas) { line in
                    BudgetLineRow(line: line)
                }
            }
        }

        if let circuits = result.circuitos {
            Section("Circuitos (ITC-BT-25)") {
                LabeledContent("Electrificación", value: circuits.grado.capitalized)
                LabeledContent("IGA / potencia", value: "\(circuits.igaA) A · \(circuits.potenciaMinimaW) W")
                LabeledContent("Diferenciales mínimos", value: "\(circuits.diferencialesMinimos)")
                ForEach(circuits.circuitos) { circuit in
                    LabeledContent("\(circuit.codigo) · \(circuit.uso)") {
                        Text("\(circuit.seccionMm2.formatted()) mm² · \(circuit.piaA) A")
                            .monospacedDigit()
                    }
                    .font(.callout)
                }
            }
        }

        if let review = result.revision {
            Section {
                ForEach(review.comprobaciones) { check in
                    Label(check.detalle, systemImage: check.ok ? "checkmark.circle.fill" : "xmark.octagon.fill")
                        .foregroundStyle(check.ok ? Color.green : (check.gravedad == "error" ? Color.red : Color.orange))
                        .font(.callout)
                }
            } header: {
                Text(review.ok ? "Revisión técnica: correcta" : "Revisión técnica: con errores")
            }
        }

        MessageList(title: "Supuestos", items: result.supuestos, systemImage: "lightbulb")
        MessageList(title: "Excluido", items: result.exclusiones ?? [], systemImage: "minus.circle")
        MessageList(title: "Advertencias", items: result.advertencias, systemImage: "exclamationmark.triangle",
                    tint: .orange)

        Section("Ejecución") {
            LabeledContent("Modelo", value: result.meta.model)
            LabeledContent("Versión del prompt", value: result.meta.promptVersion)
            LabeledContent("Tiempo", value: Formatters.seconds(fromMs: result.meta.latencyMs))
            LabeledContent("Coste IA", value: Formatters.usd(result.meta.costUsd))
        }
        .font(.callout)
    }
}

private struct BudgetLineRow: View {
    let line: BudgetLine

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(line.descripcion).font(.callout)
                Spacer()
                Text(Formatters.euros(line.importe)).bold().monospacedDigit()
            }
            Text("\(line.codigo) · \(line.cantidad.formatted()) \(line.unidad) × \(Formatters.euros(line.precioUnitario))")
                .font(.caption)
                .foregroundStyle(.secondary)
            if let note = line.nota, !note.isEmpty {
                Text(note).font(.caption2).foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }
}
