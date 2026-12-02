import Foundation
import Observation

/// Estado de la sesión: servidor, API key (Keychain) y perfil del usuario.
@MainActor
@Observable
final class Session {
    enum State: Equatable {
        case loggedOut
        case loggingIn
        case loggedIn(UserProfile)
    }

    private static let serverKey = "hyperassist.serverURL"
    private static let keychainAccount = "apiKey"
    private static let accessCodeAccount = "accessCode"
    /// En el simulador, la API local del Mac. En un iPhone real, la demo privada en Render.
    #if targetEnvironment(simulator)
    static let defaultServer = "http://localhost:8000"
    #else
    static let defaultServer = "https://hyperassist.onrender.com"
    #endif

    private(set) var state: State = .loggedOut
    private(set) var client: APIClient?
    var serverURL: String
    /// Código privado del servidor remoto. Vacío en local. Se guarda en el Keychain, nunca en UserDefaults.
    var accessCode: String
    var errorMessage: String?

    var profile: UserProfile? {
        switch state {
        case .loggedIn(let profile): profile
        case .loggedOut, .loggingIn: nil
        }
    }

    init() {
        serverURL = UserDefaults.standard.string(forKey: Self.serverKey) ?? Self.defaultServer
        accessCode = Keychain.read(account: Self.accessCodeAccount) ?? ""
    }

    /// Restaura la sesión guardada al abrir la app.
    func restore() async {
        guard let key = Keychain.read(account: Self.keychainAccount) else { return }
        await login(apiKey: key, persist: false)
    }

    func login(apiKey: String, persist: Bool = true) async {
        let trimmedKey = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: serverURL.trimmingCharacters(in: .whitespaces)),
              url.scheme?.hasPrefix("http") == true else {
            errorMessage = APIError.invalidURL.errorDescription
            return
        }
        guard !trimmedKey.isEmpty else {
            errorMessage = "Introduce tu API key."
            return
        }
        state = .loggingIn
        errorMessage = nil
        let trimmedCode = accessCode.trimmingCharacters(in: .whitespacesAndNewlines)
        let candidate = APIClient(baseURL: url, apiKey: trimmedKey, accessCode: trimmedCode)
        do {
            let profile = try await candidate.me()
            if persist {
                try Keychain.save(trimmedKey, account: Self.keychainAccount)
                if trimmedCode.isEmpty {
                    Keychain.delete(account: Self.accessCodeAccount)
                } else {
                    try Keychain.save(trimmedCode, account: Self.accessCodeAccount)
                }
                UserDefaults.standard.set(url.absoluteString, forKey: Self.serverKey)
            }
            client = candidate
            state = .loggedIn(profile)
        } catch {
            client = nil
            state = .loggedOut
            errorMessage = error.localizedDescription
        }
    }

    func logout() {
        Keychain.delete(account: Self.keychainAccount)
        client = nil
        state = .loggedOut
    }
}
