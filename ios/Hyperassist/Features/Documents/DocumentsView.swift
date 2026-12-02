import Observation
import QuickLook
import SwiftUI
import UniformTypeIdentifiers

@MainActor
@Observable
final class DocumentsViewModel {
    /// Texto reconocido en el iPhone, pendiente de que el usuario lo revise y lo envíe.
    var recognizedText: String?
    /// PDF con las fotos del escaneo: se envía junto al texto para poder abrir el documento después.
    private var scannedPDF: Data?
    /// Fichero descargado que se está mostrando en el visor del sistema (Quick Look).
    var previewURL: URL?
    private(set) var results: [DocumentResult] = []
    private(set) var recent: [DocumentSummary] = []
    var info: String?
    private(set) var isWorking = false
    private(set) var status: String?
    var errorMessage: String?

    func loadRecent(using client: APIClient?) async {
        guard let client else { return }
        do {
            recent = Array(try await client.documents().prefix(30))
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func recognize(_ images: [CGImage]) async {
        isWorking = true
        status = "Leyendo el documento en el iPhone…"
        defer { isWorking = false; status = nil }
        scannedPDF = nil
        do {
            let text = try await TextRecognizer.recognize(images)
            if text.trimmingCharacters(in: .whitespacesAndNewlines).count < 20 {
                errorMessage = "No se ha podido leer texto suficiente. Repite el escaneo con más luz."
            } else {
                scannedPDF = ScanPDF.make(from: images)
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
        let original = scannedPDF.map {
            UploadFile(filename: "escaneo_\(stamp).pdf", mimeType: "application/pdf", data: $0)
        }
        await upload(file, original: original, using: client)
        recognizedText = nil
        scannedPDF = nil
    }

    func openOriginal(_ id: Int, using client: APIClient?) async {
        guard let client else { return }
        isWorking = true
        status = "Abriendo el documento…"
        defer { isWorking = false; status = nil }
        do {
            let original = try await client.originalDocument(id: id)
            let url = FileManager.default.temporaryDirectory
                .appending(path: "documento-\(id).\(original.fileExtension)")
            try original.data.write(to: url, options: [.atomic, .completeFileProtection])
            previewURL = url
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func delete(_ id: Int, using client: APIClient?) async {
        guard let client else { return }
        isWorking = true
        status = "Borrando el documento…"
        defer { isWorking = false; status = nil }
        do {
            _ = try await client.deleteDocument(id: id)
            results.removeAll { $0.documentoId == id }
            recent.removeAll { $0.id == id }
        } catch {
            errorMessage = error.localizedDescription
        }
        await loadRecent(using: client)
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

    private func upload(_ file: UploadFile, original: UploadFile? = nil, using client: APIClient?) async {
        guard let client else { return }
        isWorking = true
        status = "Extrayendo datos y conciliando con el pedido…"
        defer { isWorking = false; status = nil }
        do {
            let result = try await client.upload(file, original: original)
            results.insert(result, at: 0)
        } catch APIError.duplicate(let message, let documentId) {
            // No es un fallo: el sistema ha evitado registrar (y pagar) dos veces el mismo documento.
            let existing = recent.first { $0.id == documentId }
            info = [message, existing.map { "\($0.title): \($0.estado.replacingOccurrences(of: "_", with: " "))" }]
                .compactMap { $0 }
                .joined(separator: "\n")
        } catch {
            errorMessage = error.localizedDescription
        }
        await loadRecent(using: client)
    }
}

struct DocumentsView: View {
    @Environment(Session.self) private var session
    @State private var model = DocumentsViewModel()
    @State private var showScanner = false
    @State private var showImporter = false
    @State private var pendingDelete: PendingDelete?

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
                    Text("El texto del escaneo se lee en el propio iPhone (OCR de Apple) y lo revisas antes de enviarlo. Las fotos se guardan como PDF junto al documento para poder abrirlo después.")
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
                    DocumentResultSection(
                        result: result,
                        onOpen: { open(result.documentoId) },
                        onDelete: { pendingDelete = PendingDelete(id: result.documentoId, title: result.title) }
                    )
                }

                if !model.recent.isEmpty {
                    Section {
                        ForEach(model.recent) { document in
                            recentRow(document)
                        }
                    } header: {
                        Text("Recientes en el sistema")
                    } footer: {
                        Text("Toca un documento para abrir el original. Desliza a la izquierda para borrarlo.")
                    }
                }
            }
            .task { await model.loadRecent(using: session.client) }
            .refreshable { await model.loadRecent(using: session.client) }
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
            .quickLookPreview($model.previewURL)
            .confirmationDialog(
                "¿Borrar \(pendingDelete?.title ?? "el documento")?",
                isPresented: deleteBinding,
                titleVisibility: .visible,
                presenting: pendingDelete
            ) { item in
                Button("Borrar", role: .destructive) { delete(item.id) }
            } message: { _ in
                Text("Se borran también su original y sus tareas de revisión. No se puede deshacer.")
            }
            .errorAlert($model.errorMessage)
            .alert("Documento ya registrado", isPresented: infoBinding) {
                Button("Aceptar", role: .cancel) {}
            } message: {
                Text(model.info ?? "")
            }
        }
    }

    private var infoBinding: Binding<Bool> {
        Binding(get: { model.info != nil }, set: { if !$0 { model.info = nil } })
    }

    private var deleteBinding: Binding<Bool> {
        Binding(get: { pendingDelete != nil }, set: { if !$0 { pendingDelete = nil } })
    }

    /// Administración y dirección borran cualquiera; el resto, solo lo que han subido ellos (lo decide el servidor).
    private func canDelete(_ document: DocumentSummary) -> Bool {
        guard let profile = session.profile else { return false }
        return profile.role == .administracion || profile.role == .direccion || document.usuario == profile.name
    }

    private func recentRow(_ document: DocumentSummary) -> some View {
        // Sin `.disabled`: en una lista desactivaría también el deslizar para borrar.
        Button {
            if document.tieneOriginal == true, !model.isWorking { open(document.id) }
        } label: {
            DocumentSummaryRow(document: document)
        }
        .foregroundStyle(.primary)
        .swipeActions(edge: .trailing) {
            if canDelete(document) {
                Button {
                    pendingDelete = PendingDelete(id: document.id, title: document.title)
                } label: {
                    Label("Borrar", systemImage: "trash")
                }
                .tint(.red)
            }
        }
    }

    private func open(_ id: Int) {
        Task { await model.openOriginal(id, using: session.client) }
    }

    private func delete(_ id: Int) {
        Task { await model.delete(id, using: session.client) }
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

/// Documento a la espera de que el usuario confirme el borrado.
private struct PendingDelete: Identifiable {
    let id: Int
    let title: String
}

private struct DocumentResultSection: View {
    let result: DocumentResult
    let onOpen: @MainActor () -> Void
    let onDelete: @MainActor () -> Void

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
            ForEach(result.avisos ?? []) { incident in
                Label(incident.detalle, systemImage: "info.circle")
                    .foregroundStyle(.secondary).font(.callout)
            }
            if let task = result.tareaId {
                Label("Tarea de revisión nº \(task) creada", systemImage: "checklist")
                    .font(.callout)
            }
            Button(action: onOpen) {
                Label("Ver documento original", systemImage: "doc.text.magnifyingglass")
            }
            Button(role: .destructive, action: onDelete) {
                Label("Borrar este documento", systemImage: "trash")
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

private struct DocumentSummaryRow: View {
    let document: DocumentSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(document.title).font(.callout.weight(.semibold))
                if document.tieneOriginal == true {
                    Image(systemName: "doc.text.magnifyingglass")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel("Original disponible")
                }
                Spacer()
                StatusBadge(status: document.estado)
            }
            HStack {
                Text("Nº \(document.id) · \(document.pedido ?? "sin pedido")")
                Spacer()
                if let total = document.total {
                    Text(Formatters.euros(total)).monospacedDigit()
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }
}
