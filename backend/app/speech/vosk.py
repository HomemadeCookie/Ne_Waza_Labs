import json
from pathlib import Path

from app.errors import AppError

_AUDIO_ERROR = "PCM frames must be an even number of bytes (signed 16-bit samples)."


class VoskStreamingRecognizer:
    def __init__(self, model) -> None:
        self._model = model
        self._recognizer = None
        self._parts: list[str] = []

    async def start(self) -> None:
        if self._model is None:
            raise AppError(
                "stt_unavailable",
                "The speech model is not loaded. Follow the README to install the Vosk English model.",
                503,
            )
        from vosk import KaldiRecognizer

        self._recognizer = KaldiRecognizer(self._model, 16000)
        self._recognizer.SetWords(True)
        self._parts = []

    async def accept_audio(self, pcm_s16le: bytes) -> None:
        if self._recognizer is None:
            raise AppError("stt_unavailable", "The recognizer is not started.", 503)
        if len(pcm_s16le) % 2 != 0:
            raise AppError("audio_format", _AUDIO_ERROR, 400)
        if self._recognizer.AcceptWaveform(pcm_s16le):
            text = json.loads(self._recognizer.Result()).get("text", "").strip()
            if text:
                self._parts.append(text)

    async def finalize(self) -> str:
        if self._recognizer is None:
            return ""
        text = json.loads(self._recognizer.FinalResult()).get("text", "").strip()
        if text:
            self._parts.append(text)
        return " ".join(self._parts).strip()

    async def close(self) -> None:
        self._recognizer = None
        self._parts = []


class VoskSttFactory:
    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path
        self.model = None
        self.detail = ""
        if not model_path.exists():
            self.detail = f"Vosk model not found at {model_path}"
            return
        try:
            from vosk import Model

            self.model = Model(str(model_path))
            self.detail = f"Vosk model loaded from {model_path.name}"
        except Exception as exc:
            self.detail = f"Vosk model failed to load: {type(exc).__name__}"

    @property
    def ready(self) -> bool:
        return self.model is not None

    def __call__(self) -> VoskStreamingRecognizer:
        return VoskStreamingRecognizer(self.model)
