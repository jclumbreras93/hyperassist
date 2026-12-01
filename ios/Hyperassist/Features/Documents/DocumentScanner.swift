import SwiftUI
import VisionKit

/// Escáner de documentos del sistema (recorte automático de bordes y corrección de perspectiva).
struct DocumentScanner: UIViewControllerRepresentable {
    let onFinish: @MainActor ([CGImage]) -> Void
    let onCancel: @MainActor () -> Void

    static var isSupported: Bool { VNDocumentCameraViewController.isSupported }

    func makeCoordinator() -> Coordinator { Coordinator(onFinish: onFinish, onCancel: onCancel) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let controller = VNDocumentCameraViewController()
        controller.delegate = context.coordinator
        return controller
    }

    func updateUIViewController(_ controller: VNDocumentCameraViewController, context: Context) {}

    @MainActor
    final class Coordinator: NSObject {
        let onFinish: @MainActor ([CGImage]) -> Void
        let onCancel: @MainActor () -> Void

        init(onFinish: @escaping @MainActor ([CGImage]) -> Void, onCancel: @escaping @MainActor () -> Void) {
            self.onFinish = onFinish
            self.onCancel = onCancel
        }
    }
}

extension DocumentScanner.Coordinator: @preconcurrency VNDocumentCameraViewControllerDelegate {
    func documentCameraViewController(_ controller: VNDocumentCameraViewController,
                                      didFinishWith scan: VNDocumentCameraScan) {
        let images = (0..<scan.pageCount).compactMap { scan.imageOfPage(at: $0).cgImage }
        onFinish(images)
    }

    func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
        onCancel()
    }

    func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
        onCancel()
    }
}
