import SwiftUI

@main
struct HyperassistApp: App {
    @State private var session = Session()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .task { await session.restore() }
        }
    }
}

/// Muestra el login o las pestañas según la sesión y el rol.
struct RootView: View {
    @Environment(Session.self) private var session

    var body: some View {
        switch session.state {
        case .loggedOut, .loggingIn:
            LoginView()
        case .loggedIn(let profile):
            MainTabView(role: profile.role)
        }
    }
}

struct MainTabView: View {
    let role: Role

    var body: some View {
        TabView {
            Tab("Consultas", systemImage: "bubble.left.and.text.bubble.right") {
                ChatView()
            }
            if role.canBudget {
                Tab("Presupuesto", systemImage: "eurosign.square") {
                    BudgetView()
                }
            }
            if role.canUploadDocuments {
                Tab("Documentos", systemImage: "doc.viewfinder") {
                    DocumentsView()
                }
            }
            if role.canSeeTasks {
                Tab("Tareas", systemImage: "checklist") {
                    TasksView()
                }
            }
            Tab("Ajustes", systemImage: "gearshape") {
                SettingsView()
            }
        }
    }
}
