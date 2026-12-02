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

/// Junta las páginas escaneadas en un PDF ligero para guardarlo junto al documento y poder abrirlo después.
/// Cada página se reduce a 1600 px por el lado mayor y se comprime en JPEG: unos cientos de KB por página.
enum ScanPDF {
    static func make(from pages: [CGImage], maxSide: CGFloat = 1600, quality: CGFloat = 0.6) -> Data? {
        guard !pages.isEmpty else { return nil }
        let pageWidth: CGFloat = 595  // A4 en puntos; la imagen conserva su resolución dentro del PDF
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let data = UIGraphicsPDFRenderer(bounds: .zero).pdfData { context in
            for page in pages {
                let width = CGFloat(page.width), height = CGFloat(page.height)
                let scale = min(1, maxSide / max(width, height))
                let pixels = CGSize(width: (width * scale).rounded(), height: (height * scale).rounded())
                let resized = UIGraphicsImageRenderer(size: pixels, format: format).image { _ in
                    UIImage(cgImage: page).draw(in: CGRect(origin: .zero, size: pixels))
                }
                guard let jpeg = resized.jpegData(compressionQuality: quality),
                      let compressed = UIImage(data: jpeg) else { continue }
                let bounds = CGRect(x: 0, y: 0, width: pageWidth, height: pageWidth * pixels.height / pixels.width)
                context.beginPage(withBounds: bounds, pageInfo: [:])
                compressed.draw(in: bounds)
            }
        }
        return data.isEmpty ? nil : data
    }
}
