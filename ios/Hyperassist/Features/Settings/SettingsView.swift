import SwiftUI

struct SettingsView: View {
    @Environment(Session.self) private var session
    @Environment(\.openURL) private var openURL

    var body: some View {
        NavigationStack {
            Form {
                if let profile = session.profile {
                    Section("Usuario") {
                        LabeledContent("Nombre", value: profile.name)
                        LabeledContent("Rol", value: profile.role.displayName)
                    }
                }
                Section("Servidor") {
                    Text(session.serverURL).font(.callout).textSelection(.enabled)
                }
                Section {
                    Button("Información sobre el uso de IA", systemImage: "info.circle") {
                        openTransparency()
                    }
                } footer: {
                    Text("Este asistente usa inteligencia artificial. Los datos personales se seudonimizan antes de enviarse al modelo y las respuestas indican sus fuentes.")
                }
                Section {
                    Button("Cerrar sesión", role: .destructive) { session.logout() }
                }
            }
            .navigationTitle("Ajustes")
        }
    }

    private func openTransparency() {
        guard let base = URL(string: session.serverURL) else { return }
        openURL(base.appendingSlashIfNeeded().appending(path: "transparencia"))
    }
}
