import CoreGraphics
import Foundation
import Vision

/// OCR en el propio iPhone con Vision (iOS 18+).
///
/// Ventajas frente a enviar la foto al servidor: coste 0, funciona sin conexión y la imagen
/// no sale del dispositivo. Al servidor solo llega el texto, que el usuario revisa antes de enviar.
enum TextRecognizer {
    static func recognize(_ images: [CGImage]) async throws -> String {
        var pages: [String] = []
        for image in images {
            var request = RecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = [Locale.Language(identifier: "es-ES")]
            request.usesLanguageCorrection = true
            let observations = try await request.perform(on: image)
            let lines = observations.compactMap { $0.topCandidates(1).first?.string }
            pages.append(lines.joined(separator: "\n"))
        }
        return pages.joined(separator: "\n\n--- página ---\n\n")
    }
}
