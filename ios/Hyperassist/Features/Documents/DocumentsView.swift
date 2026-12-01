import Observation
import SwiftUI
import UniformTypeIdentifiers

@MainActor
@Observable
final class DocumentsViewModel {
    /// Texto reconocido en el iPhone, pendiente de que el usuario lo revise y lo envíe.
    var recognizedText: String?
    private(set) var results: [DocumentResult] = []
    private(set) var isWorking = false
    private(set) var status: String?
    var errorMessage: String?

    func recognize(_ images: [CGImage]) async {
        isWorking = true
        status = "Leyendo el documento en el iPhone…"
        defer { isWorking = false; status = nil }
        do {
            let text = try await TextRecognizer.recognize(images)
            if text.trimmingCharacters(in: .whitespacesAndNewlines).count < 20 {
                errorMessage = "No se ha podido leer texto suficiente. Repite el escaneo con más luz."
            } else {
                recognizedText = text
            }
        } catch {
            errorMessage = "Error al reconocer el texto: \(error.localizedDescription)"
        }
    }

    func sendRecognizedText(using client: APIClient?) async {
        guard let text = recognizedText else { return }
        let stamp = Int(Date.now.timeIntervalSince1970)
        let file = UploadFile(filename: "escaneo_\(stamp).txt", mimeType: "text/plain", data: Data(text.utf8))
        await upload(file, using: client)
        recognizedText = nil
    }

    func importFile(at url: URL, using client: APIClient?) async {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        do {
            let data = try Data(contentsOf: url)
            let mime = url.pathExtension.lowercased() == "pdf" ? "application/pdf" : "text/plain"
            await upload(UploadFile(filename: url.lastPathComponent, mimeType: mime, data: data), using: client)
        } catch {
            errorMessage = "No se puede leer el fichero: \(error.localizedDescription)"
        }
    }

    private func upload(_ file: UploadFile, using client: APIClient?) async {
        guard let client else { return }
        isWorking = true
        status = "Extrayendo datos y conciliando con el pedido…"
        defer { isWorking = false; status = nil }
        do {
            let result = try await client.upload(file)
            results.insert(result, at: 0)
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

struct DocumentsView: View {
    @Environment(Session.self) private var session
    @State private var model = DocumentsViewModel()
    @State private var showScanner = false
    @State private var showImporter = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Button { showScanner = true } label: {
                        Label("Escanear albarán o factura", systemImage: "doc.viewfinder")
                    }
                    .disabled(!DocumentScanner.isSupported || model.isWorking)

                    Button { showImporter = true } label: {
                        Label("Importar PDF", systemImage: "doc.badge.plus")
                    }
                    .disabled(model.isWorking)
                } footer: {
                    Text("El escaneo se lee en el propio iPhone (OCR de Apple): la imagen no sale del dispositivo y solo se envía el texto, que puedes revisar antes.")
                }

                if let status = model.status {
                    Section {
                        HStack(spacing: 12) {
                            ProgressView()
                            Text(status).foregroundStyle(.secondary)
                        }
                    }
                }

                ForEach(model.results, id: \.documentoId) { result in
                    DocumentResultSection(result: result)
                }
            }
            .navigationTitle("Documentos")
            .fullScreenCover(isPresented: $showScanner) {
                DocumentScanner(onFinish: handleScan, onCancel: { showScanner = false })
                    .ignoresSafeArea()
            }
            .fileImporter(isPresented: $showImporter, allowedContentTypes: [.pdf, .plainText]) { result in
                handleImport(result)
            }
            .sheet(isPresented: reviewBinding) {
                OCRReviewSheet(text: $model.recognizedText) { send() }
            }
            .errorAlert($model.errorMessage)
        }
    }

    private var reviewBinding: Binding<Bool> {
        Binding(get: { model.recognizedText != nil && !model.isWorking },
                set: { if !$0 { model.recognizedText = nil } })
    }

    private func handleScan(_ images: [CGImage]) {
        showScanner = false
        Task { await model.recognize(images) }
    }

    private func handleImport(_ result: Result<URL, Error>) {
        switch result {
        case .success(let url):
            Task { await model.importFile(at: url, using: session.client) }
        case .failure(let error):
            model.errorMessage = error.localizedDescription
        }
    }

    private func send() {
        Task { await model.sendRecognizedText(using: session.client) }
    }
}

/// Revisión humana del texto reconocido antes de enviarlo (minimización y control de calidad).
private struct OCRReviewSheet: View {
    @Binding var text: String?
    let onSend: @MainActor () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            TextEditor(text: Binding(get: { text ?? "" }, set: { text = $0 }))
                .font(.system(.footnote, design: .monospaced))
                .padding(.horizontal)
                .navigationTitle("Revisa el texto leído")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Descartar") { text = nil; dismiss() }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Enviar") { onSend() }.bold()
                    }
                }
        }
    }
}

private struct DocumentResultSection: View {
    let result: DocumentResult

    var body: some View {
        Section {
            HStack {
                StatusBadge(status: result.estado)
                Spacer()
                Text(result.tipo.capitalized).font(.caption).foregroundStyle(.secondary)
            }
            if let provider = result.proveedor { LabeledContent("Proveedor", value: provider) }
            if let number = result.numero { LabeledContent("Número", value: number) }
            if let order = result.pedido { LabeledContent("Pedido", value: order) }
            if let total = result.total { LabeledContent("Total", value: Formatters.euros(total)) }
            if let due = result.vencimiento { LabeledContent("Vencimiento", value: due) }

            ForEach(result.erroresValidacion) { incident in
                Label(incident.detalle, systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(.orange).font(.callout)
            }
            ForEach(result.discrepancias) { incident in
                Label(incident.detalle, systemImage: "xmark.octagon.fill")
                    .foregroundStyle(.red).font(.callout)
            }
            if let task = result.tareaId {
                Label("Tarea de revisión nº \(task) creada", systemImage: "checklist")
                    .font(.callout)
            }
        } header: {
            Text("Documento nº \(result.documentoId)")
        } footer: {
            if let method = result.meta.metodoLectura, let cost = result.meta.costUsd {
                Text("Lectura: \(method) · coste IA \(Formatters.usd(cost))")
            }
        }
    }
}
