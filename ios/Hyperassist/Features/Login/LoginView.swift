import SwiftUI

struct LoginView: View {
    @Environment(Session.self) private var session
    @State private var apiKey = ""

    var body: some View {
        @Bindable var session = session
        NavigationStack {
            Form {
                Section {
                    VStack(alignment: .leading, spacing: 8) {
                        Image(systemName: "bolt.shield.fill")
                            .font(.largeTitle)
                            .foregroundStyle(.yellow)
                        Text("Hyperassist")
                            .font(.title.bold())
                        Text("Asistente de IA de Instalaciones Eléctricas Tajo")
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 8)
                }

                Section {
                    TextField("http://localhost:8000", text: $session.serverURL)
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                } header: {
                    Text("Servidor")
                } footer: {
                    Text("En el simulador sirve localhost. En un iPhone real usa la IP de tu Mac en la red local, p. ej. http://192.168.1.20:8000")
                }

                Section("API key") {
                    SecureField("demo-tecnico", text: $apiKey)
                        .textContentType(.password)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .onSubmit { login() }
                }

                Section {
                    Button { login() } label: {
                        HStack {
                            Spacer()
                            if session.state == .loggingIn {
                                ProgressView()
                            } else {
                                Text("Entrar").bold()
                            }
                            Spacer()
                        }
                    }
                    .disabled(apiKey.isEmpty || session.state == .loggingIn)
                } footer: {
                    Text("Claves de demostración: demo-tecnico, demo-jefe-obra, demo-administracion, demo-direccion. La clave se guarda en el Keychain.")
                }
            }
            .navigationTitle("Iniciar sesión")
            .errorAlert($session.errorMessage)
        }
    }

    private func login() {
        Task { await session.login(apiKey: apiKey) }
    }
}
