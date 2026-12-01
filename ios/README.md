# Hyperassist — app iOS (SwiftUI)

App para el personal de obra y oficina de la empresa ficticia. Consume la API de Hyperassist y respeta los mismos roles.

| Pestaña | Roles | Qué hace |
|---|---|---|
| **Consultas** | todos | Preguntas sobre normativa y procedimientos con **dictado por voz** (reconocimiento en el dispositivo cuando es posible), citas consultables, coste, latencia, caché y datos personales protegidos. |
| **Presupuesto** | jefe de obra, administración, dirección | Describe la obra y el agente devuelve el borrador: importes, partidas, circuitos ITC-BT-25, revisión técnica, supuestos y advertencias. |
| **Documentos** | jefe de obra, administración, dirección | **Escanea un albarán** con la cámara: el texto se lee en el iPhone con Vision (OCR de Apple, coste 0, la imagen no sale del dispositivo), lo revisas y se envía para extraer y conciliar con el pedido. También admite importar PDFs. |
| **Tareas** | jefe de obra, administración, dirección | Bandeja de incidencias (facturas bloqueadas, albaranes con incidencias) para aprobar o rechazar con comentario. |
| **Ajustes** | todos | Perfil, servidor, información pública de uso de IA (`/transparencia`) y cierre de sesión. |

## Requisitos

- Xcode 26 o posterior (Swift 6, modo de concurrencia estricto).
- iOS 18 o posterior.
- [XcodeGen](https://github.com/yonaskolb/XcodeGen): `brew install xcodegen`.

## Arrancar

```bash
cd ios
xcodegen                       # genera Hyperassist.xcodeproj a partir de project.yml
open Hyperassist.xcodeproj
```

1. Arranca la API (`make dev` en la raíz del repositorio).
2. En Xcode elige un simulador de iPhone y pulsa ▶︎.
3. Servidor `http://localhost:8000` y API key `demo-jefe-obra` (verás todas las pestañas) o `demo-tecnico`.

En un **iPhone real**: selecciona tu equipo en *Signing & Capabilities*, arranca la API escuchando en la red (`uvicorn app.main:app --host 0.0.0.0`) y usa la IP del Mac en la pantalla de inicio (p. ej. `http://192.168.1.20:8000`). El escáner de documentos y el dictado solo funcionan en dispositivo real.

## Tests

`⌘U` en Xcode. Usan **Swift Testing**:

- `ModelDecodingTests`: decodifican respuestas **reales** de la API guardadas en `HyperassistTests/Fixtures/`.
- `APIClientTests`: cabeceras, rutas, multipart y traducción de errores con un `URLProtocol` simulado.

Además, el CI del backend ejecuta `tests/test_ios_contract.py`, que comprueba que los modelos de `Core/Models.swift` siguen siendo compatibles con la API. Un cambio en el backend que rompa la app hace fallar el CI aunque nadie compile la app.

## Arquitectura

```
Hyperassist/
├── App/        # punto de entrada, pestañas según rol
├── Core/       # Models (Codable), APIClient (actor, async/await), Keychain, Session (@Observable)
├── Features/   # Login, Chat (+ dictado), Budget, Documents (+ escáner y OCR), Tasks, Settings
└── Shared/     # componentes reutilizables (chips, estados, alertas)
```

- `Core/` no depende de UIKit ni de SwiftUI: es la parte que se reutilizaría tal cual al llevar la app a Android con [Skip](https://skip.dev).
- La API key se guarda en el **Keychain**, no en `UserDefaults`.
- Estado con `@Observable` + `@State`; vistas pequeñas y lógica en los view models.
