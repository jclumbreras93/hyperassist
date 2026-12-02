import SwiftUI

struct LoginView: View {
    @Environment(Session.self) private var session
    @State private var selectedUser: DemoUser? = DemoUser.all.first
    @State private var customKey = ""
    @State private var useCustomKey = false
    @State private var showRolesInfo = false

    private var apiKey: String { useCustomKey ? customKey : (selectedUser?.apiKey ?? "") }

    var body: some View {
        @Bindable var session = session
        NavigationStack {
            Form {
                LoginHeader()
                ServerSection(serverURL: $session.serverURL, accessCode: $session.accessCode)
                userSection
                loginSection
            }
            .navigationTitle("Iniciar sesión")
            .sheet(isPresented: $showRolesInfo) {
                RolesInfoSheet(selected: $selectedUser) { useCustomKey = false }
            }
            .errorAlert($session.errorMessage)
        }
    }

    private var userSection: some View {
        Section {
            if useCustomKey {
                SecureField("API key", text: $customKey)
                    .textContentType(.password)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .onSubmit { login() }
            } else {
                DemoUserPicker(selection: $selectedUser)
                if let user = selectedUser {
                    RoleSummary(user: user)
                }
            }
            Toggle("Usar otra API key", isOn: $useCustomKey)
        } header: {
            HStack {
                Text("Usuario de demostración")
                Spacer()
                Button { showRolesInfo = true } label: {
                    Image(systemName: "info.circle")
                }
                .accessibilityLabel("Qué puede hacer cada rol")
            }
        }
    }

    private var loginSection: some View {
        Section {
            Button { login() } label: {
                HStack {
                    Spacer()
                    if session.state == .loggingIn {
                        ProgressView()
                    } else {
                        Text(enterTitle).bold()
                    }
                    Spacer()
                }
            }
            .disabled(apiKey.isEmpty || session.state == .loggingIn)
        } footer: {
            Text("La clave se guarda en el Keychain del dispositivo.")
        }
    }

    private var enterTitle: String {
        if !useCustomKey, let user = selectedUser {
            return "Entrar como \(user.name)"
        }
        return "Entrar"
    }

    private func login() {
        let key = apiKey
        Task { await session.login(apiKey: key) }
    }
}

private struct LoginHeader: View {
    var body: some View {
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
    }
}

private struct ServerSection: View {
    @Binding var serverURL: String
    @Binding var accessCode: String

    var body: some View {
        Section {
            TextField("http://localhost:8000", text: $serverURL)
                .keyboardType(.URL)
                .textContentType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            SecureField("Código de acceso (solo servidor remoto)", text: $accessCode)
                .textContentType(.password)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
        } header: {
            Text("Servidor")
        } footer: {
            Text("Para la demo en internet, pon el código privado (se guarda en el Keychain). Con la API local de tu Mac, déjalo vacío.")
        }
    }
}

private struct DemoUserPicker: View {
    @Binding var selection: DemoUser?

    var body: some View {
        Picker("Usuario", selection: $selection) {
            ForEach(DemoUser.all) { user in
                Label(user.pickerTitle, systemImage: user.systemImage)
                    .tag(Optional(user))
            }
        }
        .pickerStyle(.menu)
    }
}

/// Resumen bajo el desplegable: lo principal que puede y no puede hacer el rol.
private struct RoleSummary: View {
    let user: DemoUser

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(user.canDo.prefix(2)), id: \.self) { item in
                Label(item, systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.green)
            }
            if let first = user.cannotDo.first {
                Label(first, systemImage: "xmark.circle.fill")
                    .foregroundStyle(.secondary)
            }
        }
        .font(.caption)
        .accessibilityElement(children: .combine)
    }
}

/// Ficha completa de los roles: qué ve, qué no y qué probar en la demo.
private struct RolesInfoSheet: View {
    @Binding var selected: DemoUser?
    let onChoose: @MainActor () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List(DemoUser.all) { user in
                Section {
                    ForEach(user.canDo, id: \.self) { item in
                        Label(item, systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.green)
                    }
                    ForEach(user.cannotDo, id: \.self) { item in
                        Label(item, systemImage: "xmark.circle.fill")
                            .foregroundStyle(.red)
                    }
                    Label(user.tryThis, systemImage: "lightbulb")
                        .foregroundStyle(.orange)
                    Button("Elegir a \(user.name)") {
                        selected = user
                        onChoose()
                        dismiss()
                    }
                    .bold()
                } header: {
                    Label(user.pickerTitle, systemImage: user.systemImage)
                } footer: {
                    Text("API key: \(user.apiKey)").monospaced()
                }
                .font(.callout)
            }
            .navigationTitle("Roles de la demo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Cerrar") { dismiss() } }
        }
        .presentationDetents([.large])
    }
}
