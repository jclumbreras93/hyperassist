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
            request.usesLanguageCorrection = false  // no "corregir" referencias como CAB-H07Z1-15
            let observations = try await request.perform(on: image)
            let fragments = observations.compactMap { observation -> TextFragment? in
                guard let text = observation.topCandidates(1).first?.string else { return nil }
                return TextFragment(text: text, box: observation.boundingBox.cgRect)
            }
            pages.append(TableLayout.rows(from: fragments))
        }
        return pages.joined(separator: "\n\n--- página ---\n\n")
    }
}

/// Fragmento de texto reconocido con su posición normalizada (0...1, origen abajo a la izquierda).
struct TextFragment: Sendable, Equatable {
    let text: String
    let box: CGRect
}

/// Reconstruye las filas de una tabla a partir de la posición de cada fragmento.
///
/// Vision devuelve el texto en bloques sueltos; en una factura eso mezcla columnas y filas.
/// Aquí se agrupan los fragmentos cuya altura central coincide (misma línea), se ordenan de
/// izquierda a derecha y se separan con tabuladores, para que cada línea de factura llegue entera.
enum TableLayout {
    static func rows(from fragments: [TextFragment]) -> String {
        let sorted = fragments.sorted { $0.box.midY > $1.box.midY }  // de arriba abajo
        var rows: [[TextFragment]] = []
        for fragment in sorted {
            if let last = rows.last, let reference = last.first,
               abs(reference.box.midY - fragment.box.midY) < max(reference.box.height, fragment.box.height) * 0.5 {
                rows[rows.count - 1].append(fragment)
            } else {
                rows.append([fragment])
            }
        }
        return rows
            .map { $0.sorted { $0.box.minX < $1.box.minX }.map(\.text).joined(separator: "\t") }
            .joined(separator: "\n")
    }
}
