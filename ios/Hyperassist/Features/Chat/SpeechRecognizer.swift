import AVFoundation
import Foundation
import Observation
import Speech

/// Dictado por voz en español (útil en obra, con guantes o las manos ocupadas).
/// Usa reconocimiento en el dispositivo cuando está disponible: el audio no sale del iPhone.
@MainActor
@Observable
final class SpeechRecognizer {
    private(set) var transcript = ""
    private(set) var isRecording = false
    var errorMessage: String?

    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "es-ES"))
    private var pipeline: AudioPipeline?

    func toggle() async {
        if isRecording {
            stop()
        } else {
            await start()
        }
    }

    func start() async {
        guard await Self.requestPermissions() else {
            errorMessage = "Activa el micrófono y el reconocimiento de voz en Ajustes > Hyperassist."
            return
        }
        guard let recognizer, recognizer.isAvailable else {
            errorMessage = "El reconocimiento de voz no está disponible ahora mismo."
            return
        }
        transcript = ""
        do {
            let pipeline = AudioPipeline()
            try pipeline.start(recognizer: recognizer) { [weak self] text, finished in
                Task { @MainActor in
                    guard let self else { return }
                    if let text { self.transcript = text }
                    if finished { self.stop() }
                }
            }
            self.pipeline = pipeline
            isRecording = true
        } catch {
            errorMessage = "No se pudo iniciar la grabación: \(error.localizedDescription)"
        }
    }

    func stop() {
        pipeline?.stop()
        pipeline = nil
        isRecording = false
    }

    private static func requestPermissions() async -> Bool {
        let speech = await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0 == .authorized) }
        }
        guard speech else { return false }
        return await AVAudioApplication.requestRecordPermission()
    }
}

/// Objetos de audio no Sendable encapsulados y usados solo desde el hilo que los crea y los callbacks del sistema.
private final class AudioPipeline: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let request = SFSpeechAudioBufferRecognitionRequest()
    private var task: SFSpeechRecognitionTask?

    func start(recognizer: SFSpeechRecognizer,
               onResult: @escaping @Sendable (String?, Bool) -> Void) throws {
        let audioSession = AVAudioSession.sharedInstance()
        try audioSession.setCategory(.record, mode: .measurement, options: .duckOthers)
        try audioSession.setActive(true, options: .notifyOthersOnDeactivation)

        request.shouldReportPartialResults = true
        if recognizer.supportsOnDeviceRecognition {
            request.requiresOnDeviceRecognition = true  // privacidad: el audio no sale del dispositivo
        }

        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        let request = self.request
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            request.append(buffer)
        }
        engine.prepare()
        try engine.start()

        task = recognizer.recognitionTask(with: request) { result, error in
            onResult(result?.bestTranscription.formattedString, result?.isFinal == true || error != nil)
        }
    }

    func stop() {
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        request.endAudio()
        task?.cancel()
        task = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }
}
