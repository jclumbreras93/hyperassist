import CoreGraphics
import Testing
@testable import Hyperassist

@Suite("Reconstrucción de filas del OCR")
struct TableLayoutTests {
    private func fragment(_ text: String, x: CGFloat, y: CGFloat) -> TextFragment {
        TextFragment(text: text, box: CGRect(x: x, y: y, width: 0.1, height: 0.02))
    }

    @Test func agrupaColumnasDeLaMismaLineaEnOrden() {
        // Vision puede devolver los bloques desordenados: columna a columna y no fila a fila.
        let fragments = [
            fragment("38,50", x: 0.70, y: 0.600),
            fragment("CAB-H07Z1-15", x: 0.05, y: 0.601),
            fragment("PIA-1P+N-16", x: 0.05, y: 0.560),
            fragment("3", x: 0.60, y: 0.599),
            fragment("9,75", x: 0.70, y: 0.561),
            fragment("6", x: 0.60, y: 0.559),
            fragment("FACTURA N.º: F-2026-1184", x: 0.05, y: 0.900),
        ]
        let text = TableLayout.rows(from: fragments)
        #expect(text == "FACTURA N.º: F-2026-1184\nCAB-H07Z1-15\t3\t38,50\nPIA-1P+N-16\t6\t9,75")
    }
}
