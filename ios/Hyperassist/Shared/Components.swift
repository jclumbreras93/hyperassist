import SwiftUI

/// Pastilla compacta para metadatos (coste, latencia, caché...).
struct MetaChip: View {
    let text: String
    let systemImage: String
    var tint: Color = .secondary

    var body: some View {
        Label(text, systemImage: systemImage)
            .font(.caption2)
            .foregroundStyle(tint)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(tint.opacity(0.12), in: Capsule())
    }
}

/// Aviso de contenido generado por IA (Reglamento de IA, art. 50).
struct AIDisclosure: View {
    let text: String

    var body: some View {
        Label(text, systemImage: "sparkles")
            .font(.caption)
            .foregroundStyle(.secondary)
            .accessibilityLabel("Aviso: \(text)")
    }
}

/// Lista de mensajes con icono (advertencias, supuestos, discrepancias...).
struct MessageList: View {
    let title: String
    let items: [String]
    let systemImage: String
    var tint: Color = .primary

    var body: some View {
        if !items.isEmpty {
            Section(title) {
                ForEach(items, id: \.self) { item in
                    Label(item, systemImage: systemImage)
                        .foregroundStyle(tint)
                        .font(.callout)
                }
            }
        }
    }
}

/// Estado de un documento o presupuesto con color semántico.
struct StatusBadge: View {
    let status: String

    private var tint: Color {
        switch status {
        case "completo", "registrado", "pendiente_pago", "aprobada", "resuelta": .green
        case "bloqueada", "con_errores", "rechazado": .red
        case "revision_manual", "con_incidencias", "incompleto", "abierta": .orange
        default: .gray
        }
    }

    var body: some View {
        Text(status.replacingOccurrences(of: "_", with: " ").capitalized)
            .font(.caption.weight(.semibold))
            .foregroundStyle(tint)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(tint.opacity(0.15), in: Capsule())
            .accessibilityLabel("Estado: \(status.replacingOccurrences(of: "_", with: " "))")
    }
}

extension View {
    /// Alerta de error enlazada a un mensaje opcional.
    func errorAlert(_ message: Binding<String?>) -> some View {
        alert("Error", isPresented: Binding(
            get: { message.wrappedValue != nil },
            set: { if !$0 { message.wrappedValue = nil } }
        )) {
            Button("Aceptar", role: .cancel) {}
        } message: {
            Text(message.wrappedValue ?? "")
        }
    }
}
