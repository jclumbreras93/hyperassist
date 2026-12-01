import SwiftUI

struct ChatView: View {
    @Environment(Session.self) private var session
    @State private var model = ChatViewModel()
    @State private var speech = SpeechRecognizer()
    @State private var selectedCitation: Citation?
    @FocusState private var inputFocused: Bool

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 16) {
                        if model.messages.isEmpty {
                            SuggestionsView(suggestions: model.suggestions) { model.useSuggestion($0) }
                        }
                        ForEach(model.messages) { message in
                            MessageRow(message: message) { showCitation($0) }
                                .id(message.id)
                        }
                        if model.isLoading {
                            ProgressView("Consultando la documentación…")
                                .frame(maxWidth: .infinity)
                                .id("loading")
                        }
                    }
                    .padding()
                }
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: model.messages.count) {
                    if let last = model.messages.last?.id {
                        withAnimation { proxy.scrollTo(last, anchor: .bottom) }
                    }
                }
            }
            .safeAreaInset(edge: .bottom) {
                inputBar
            }
            .navigationTitle("Consultas")
            .toolbar {
                if !model.messages.isEmpty {
                    Button("Limpiar", systemImage: "trash") { model.clear() }
                }
            }
            .sheet(item: $selectedCitation) { citation in
                CitationSheet(citation: citation)
            }
            .onChange(of: speech.transcript) { _, text in
                if !text.isEmpty { model.draft = text }
            }
            .errorAlert($speech.errorMessage)
        }
    }

    private var inputBar: some View {
        HStack(alignment: .bottom, spacing: 10) {
            Button { toggleDictation() } label: {
                Image(systemName: speech.isRecording ? "stop.circle.fill" : "mic.circle.fill")
                    .font(.title)
                    .foregroundStyle(speech.isRecording ? Color.red : Color.accentColor)
                    .symbolEffect(.pulse, isActive: speech.isRecording)
            }
            .accessibilityLabel(speech.isRecording ? "Detener dictado" : "Dictar pregunta")

            TextField("Pregunta sobre normativa o procedimientos…", text: $model.draft, axis: .vertical)
                .lineLimit(1...4)
                .textFieldStyle(.roundedBorder)
                .focused($inputFocused)
                .onSubmit { send() }

            Button { send() } label: {
                Image(systemName: "arrow.up.circle.fill").font(.title)
            }
            .disabled(!model.canSend)
            .accessibilityLabel("Enviar")
        }
        .padding()
        .background(.bar)
    }

    private func send() {
        if speech.isRecording { speech.stop() }
        inputFocused = false
        Task { await model.send(using: session.client) }
    }

    private func toggleDictation() {
        Task { await speech.toggle() }
    }

    private func showCitation(_ citation: Citation) {
        selectedCitation = citation
    }
}

// MARK: - Subvistas

private struct SuggestionsView: View {
    let suggestions: [String]
    let onSelect: @MainActor (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Pregunta lo que necesites en obra. Las respuestas citan la normativa o el procedimiento interno.")
                .foregroundStyle(.secondary)
            ForEach(suggestions, id: \.self) { text in
                Button(text) { onSelect(text) }
                    .buttonStyle(.bordered)
                    .font(.callout)
            }
        }
    }
}

private struct MessageRow: View {
    let message: ChatMessage
    let onCitationTap: @MainActor (Citation) -> Void

    var body: some View {
        switch message.kind {
        case .question(let text):
            Text(text)
                .padding(12)
                .background(Color.accentColor.opacity(0.15), in: RoundedRectangle(cornerRadius: 14))
                .frame(maxWidth: .infinity, alignment: .trailing)
        case .answer(let response):
            AnswerCard(response: response, onCitationTap: onCitationTap)
        case .failure(let text):
            Label(text, systemImage: "exclamationmark.triangle")
                .foregroundStyle(.red)
        }
    }
}

struct AnswerCard: View {
    let response: AskResponse
    let onCitationTap: @MainActor (Citation) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(LocalizedStringKey(response.answer))  // interpreta las negritas markdown
                .textSelection(.enabled)

            if !response.citations.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(response.citations) { citation in
                        Button { onCitationTap(citation) } label: {
                            Label("[\(citation.id)] \(citation.title)", systemImage: "doc.text")
                                .font(.caption)
                                .multilineTextAlignment(.leading)
                        }
                        .buttonStyle(.borderless)
                    }
                }
            }

            MetaRow(response: response)

            if let notice = response.avisoIa {
                AIDisclosure(text: notice)
            }
        }
        .padding(12)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14))
    }
}

private struct MetaRow: View {
    let response: AskResponse

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                MetaChip(text: "Confianza \(response.confidence)", systemImage: "gauge.with.dots.needle.33percent")
                MetaChip(text: Formatters.seconds(fromMs: response.meta.latencyMs), systemImage: "timer")
                MetaChip(text: Formatters.usd(response.meta.costUsd), systemImage: "dollarsign.circle")
                if response.meta.cacheHit == true {
                    MetaChip(text: "Caché", systemImage: "bolt.fill", tint: .green)
                }
                if let detected = response.privacidad?.datosPersonalesDetectados, !detected.isEmpty {
                    MetaChip(text: "Datos protegidos: \(detected.joined(separator: ", "))",
                             systemImage: "lock.shield", tint: .blue)
                }
            }
        }
    }
}

private struct CitationSheet: View {
    let citation: Citation
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section("Documento") {
                    LabeledContent("Título", value: citation.title)
                    LabeledContent("Sección", value: citation.section)
                    if let updated = citation.updated, !updated.isEmpty {
                        LabeledContent("Revisado", value: updated)
                    }
                }
                Section("Fragmento citado") {
                    Text(citation.snippet).font(.callout)
                }
                if !citation.source.isEmpty {
                    Section("Fuente") { Text(citation.source).font(.footnote) }
                }
            }
            .navigationTitle("Fuente \(citation.id)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Cerrar") { dismiss() } }
        }
        .presentationDetents([.medium, .large])
    }
}
