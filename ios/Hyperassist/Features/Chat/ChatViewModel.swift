import Foundation
import Observation

struct ChatMessage: Identifiable, Hashable {
    enum Kind: Hashable {
        case question(String)
        case answer(AskResponse)
        case failure(String)
    }

    let id = UUID()
    let kind: Kind
}

@MainActor
@Observable
final class ChatViewModel {
    private(set) var messages: [ChatMessage] = []
    private(set) var isLoading = false
    var draft = ""

    var canSend: Bool {
        !isLoading && draft.trimmingCharacters(in: .whitespacesAndNewlines).count >= 3
    }

    let suggestions = [
        "¿Qué sección lleva el circuito C3 de cocina y horno?",
        "¿Cuáles son las cinco reglas de oro?",
        "¿Qué IP se exige en el volumen 1 del baño?",
        "¿Ya es obligatorio el diferencial tipo A?",
    ]

    func send(using client: APIClient?) async {
        let question = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let client, question.count >= 3 else { return }
        draft = ""
        messages.append(ChatMessage(kind: .question(question)))
        isLoading = true
        defer { isLoading = false }
        do {
            let response = try await client.ask(question)
            messages.append(ChatMessage(kind: .answer(response)))
        } catch {
            messages.append(ChatMessage(kind: .failure(error.localizedDescription)))
        }
    }

    func useSuggestion(_ text: String) {
        draft = text
    }

    func clear() {
        messages.removeAll()
    }
}
