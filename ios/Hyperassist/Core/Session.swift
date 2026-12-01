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
    static let defaultServer = "http://localhost:8000"

    private(set) var state: State = .loggedOut
    private(set) var client: APIClient?
    var serverURL: String
    var errorMessage: String?

    var profile: UserProfile? {
        switch state {
        case .loggedIn(let profile): profile
        case .loggedOut, .loggingIn: nil
        }
    }

    init() {
        serverURL = UserDefaults.standard.string(forKey: Self.serverKey) ?? Self.defaultServer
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
        let candidate = APIClient(baseURL: url, apiKey: trimmedKey)
        do {
            let profile = try await candidate.me()
            if persist {
                try Keychain.save(trimmedKey, account: Self.keychainAccount)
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
