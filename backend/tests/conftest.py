import array
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.factory import create_app

BACKEND = Path(__file__).resolve().parents[1]


class ScriptedRecognizer:
    def __init__(self, transcript: str) -> None:
        self.transcript = transcript
        self.audio = bytearray()
        self.finalized = False
        self.closed = False

    async def start(self) -> None:
        return None

    async def accept_audio(self, pcm: bytes) -> None:
        self.audio.extend(pcm)

    async def finalize(self) -> str:
        self.finalized = True
        if _rms(self.audio) < 250:
            return ""
        return self.transcript

    async def close(self) -> None:
        self.closed = True


class ScriptedFactory:
    ready = True
    detail = "scripted test recognizer"

    def __init__(self, transcript: str = "When was Harbor & Hearth founded?") -> None:
        self.transcript = transcript
        self.created: list[ScriptedRecognizer] = []

    def __call__(self) -> ScriptedRecognizer:
        recognizer = ScriptedRecognizer(self.transcript)
        self.created.append(recognizer)
        return recognizer


def settings_for(tmp_path: Path, **overrides) -> Settings:
    values = {
        "database_path": str(tmp_path / "test.db"),
        "seed_profile_path": str(BACKEND / "demo" / "customer_profile.json"),
        "stt_provider": "vosk",
        "stt_model_path": str(tmp_path / "missing-model"),
        "llm_provider": "fixture",
        "llm_model": "fixture",
        "llm_timeout_seconds": 5,
        "pause_threshold_ms": 600,
        "session_timeout_seconds": 120,
        "speech_rms_threshold": 250,
        "operator_tokens": "dev-operator:harbor-and-hearth,other-operator:other-co",
        "organizer_tokens": "dev-organizer:harbor-and-hearth,other-organizer:other-co",
        "default_customer_id": "harbor-and-hearth",
    }
    values.update(overrides)
    return Settings(**values)


def make_app(tmp_path: Path, **kwargs):
    settings = kwargs.pop("settings", None) or settings_for(tmp_path, **kwargs.pop("setting_overrides", {}))
    stt_factory = kwargs.pop("stt_factory", None) or ScriptedFactory()
    return create_app(settings, stt_factory=stt_factory, **kwargs)


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def tone(duration_s: float, amplitude: int = 8000, frequency: float = 220, sample_rate: int = 16000) -> bytes:
    count = int(duration_s * sample_rate)
    samples = array.array("h")
    for index in range(count):
        value = int(amplitude * math.sin(2 * math.pi * frequency * index / sample_rate))
        samples.append(value)
    return samples.tobytes()


def silence(duration_s: float, sample_rate: int = 16000) -> bytes:
    count = int(duration_s * sample_rate)
    return array.array("h", [0] * count).tobytes()


def _rms(pcm: bytes) -> float:
    if len(pcm) < 2:
        return 0
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if not samples:
        return 0
    total = sum(sample * sample for sample in samples)
    return math.sqrt(total / len(samples))


def start_voice(websocket, session_id: str, mode: str) -> dict:
    websocket.send_json(
        {
            "type": "start",
            "session_id": session_id,
            "mode": mode,
            "format": "pcm_s16le_16khz_mono",
        }
    )
    ready = websocket.receive_json()
    assert ready["event"] == "ready"
    return ready


def read_until_terminal(websocket) -> list[dict]:
    messages = []
    for _ in range(6):
        message = websocket.receive_json()
        messages.append(message)
        if message["event"] in {"result", "error"}:
            return messages
    raise AssertionError(messages)
