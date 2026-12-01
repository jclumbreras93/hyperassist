import Observation
import SwiftUI

@MainActor
@Observable
final class TasksViewModel {
    private(set) var tasks: [ReviewTask] = []
    private(set) var isLoading = false
    var errorMessage: String?
    var confirmation: String?

    func load(using client: APIClient?) async {
        guard let client else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            tasks = try await client.tasks()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func resolve(_ task: ReviewTask, approve: Bool, comment: String, using client: APIClient?) async {
        guard let client else { return }
        do {
            let result = try await client.resolveTask(id: task.id, approve: approve, comment: comment)
            tasks.removeAll { $0.id == task.id }
            confirmation = "Documento \(result.documentoId): \(result.estadoDocumento.replacingOccurrences(of: "_", with: " "))"
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

struct TasksView: View {
    @Environment(Session.self) private var session
    @State private var model = TasksViewModel()
    @State private var resolving: ReviewTask?

    var body: some View {
        NavigationStack {
            List(model.tasks) { task in
                Button { resolving = task } label: {
                    TaskRow(task: task)
                }
                .buttonStyle(.plain)
            }
            .overlay {
                if model.tasks.isEmpty && !model.isLoading {
                    ContentUnavailableView("Sin tareas pendientes", systemImage: "checkmark.seal",
                                           description: Text("Las facturas bloqueadas y los albaranes con incidencias aparecerán aquí."))
                }
            }
            .navigationTitle("Tareas")
            .refreshable { await model.load(using: session.client) }
            .task { await model.load(using: session.client) }
            .sheet(item: $resolving) { task in
                ResolveTaskSheet(task: task) { approve, comment in
                    Task { await model.resolve(task, approve: approve, comment: comment, using: session.client) }
                }
            }
            .errorAlert($model.errorMessage)
            .alert("Tarea resuelta", isPresented: Binding(get: { model.confirmation != nil },
                                                           set: { if !$0 { model.confirmation = nil } })) {
                Button("Aceptar", role: .cancel) {}
            } message: {
                Text(model.confirmation ?? "")
            }
        }
    }
}

private struct TaskRow: View {
    let task: ReviewTask

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                StatusBadge(status: task.tipo)
                Spacer()
                Text("Doc. \(task.documentoId)").font(.caption).foregroundStyle(.secondary)
            }
            Text(task.descripcion).font(.callout).lineLimit(4)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}

private struct ResolveTaskSheet: View {
    let task: ReviewTask
    let onResolve: @MainActor (Bool, String) -> Void
    @State private var comment = ""
    @Environment(\.dismiss) private var dismiss

    private var canResolve: Bool { comment.trimmingCharacters(in: .whitespaces).count >= 3 }

    var body: some View {
        NavigationStack {
            Form {
                Section("Incidencia") { Text(task.descripcion) }
                Section {
                    TextField("Motivo de la decisión", text: $comment, axis: .vertical)
                        .lineLimit(2...5)
                } header: {
                    Text("Comentario")
                } footer: {
                    Text("Queda registrado con tu usuario y la fecha.")
                }
                Section {
                    Button("Aprobar") { resolve(approve: true) }
                        .disabled(!canResolve)
                    Button("Rechazar", role: .destructive) { resolve(approve: false) }
                        .disabled(!canResolve)
                }
            }
            .navigationTitle("Resolver tarea \(task.id)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Cancelar") { dismiss() } }
        }
    }

    private func resolve(approve: Bool) {
        onResolve(approve, comment)
        dismiss()
    }
}
