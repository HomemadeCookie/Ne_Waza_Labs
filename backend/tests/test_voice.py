import time
import wave
from pathlib import Path

import pytest

from app.speech.end_of_turn import EndOfTurn
from app.speech.vosk import VoskSttFactory
from tests.conftest import BACKEND, make_app, read_until_terminal, silence, start_voice, tone

AUDIO = BACKEND / "tests" / "fixtures" / "when_was_the_company_founded.wav"
MODEL = BACKEND / "models" / "vosk-model-small-en-us-0.15"


def test_end_of_turn_waits_for_silence_and_latches():
    detector = EndOfTurn(pause_ms=600, rms_threshold=250)
    assert detector.feed(tone(0.2)) is False
    assert detector.speech_seen is True
    assert detector.feed(silence(0.4)) is False
    assert detector.feed(silence(0.3)) is True
    detector.mark_committed()
    assert detector.feed(silence(1)) is False

    quiet = EndOfTurn(pause_ms=200, rms_threshold=250)
    assert quiet.feed(silence(1)) is False
    assert quiet.speech_seen is False


def test_push_to_talk_does_not_commit_on_pause(client, app):
    session_id = client.post("/sessions", json={}).json()["session_id"]
    with client.websocket_connect("/turns/voice") as websocket:
        start_voice(websocket, session_id, "push_to_talk")
        speech = tone(0.2)
        quiet = silence(0.8)
        websocket.send_bytes(speech)
        websocket.send_bytes(quiet)
        recognizer = app.state.stt_factory.created[-1]
        expected = len(speech) + len(quiet)
        deadline = time.time() + 2
        while time.time() < deadline and len(recognizer.audio) < expected:
            time.sleep(0.01)
        assert len(recognizer.audio) == expected
        assert app.state.sessions.history(session_id) == []
        websocket.send_json({"type": "commit"})
        messages = read_until_terminal(websocket)
    assert messages[0]["event"] == "transcript"
    assert messages[-1]["event"] == "result"
    assert set(messages[-1]["payload"]) == {"reply", "timing"}
    assert "2014" in messages[-1]["payload"]["reply"]
    assert len(app.state.sessions.history(session_id)) == 1


def test_automatic_pause_submits_once(client, app):
    session_id = client.post("/sessions", json={}).json()["session_id"]
    with client.websocket_connect("/turns/voice") as websocket:
        start_voice(websocket, session_id, "automatic")
        websocket.send_bytes(tone(0.2))
        websocket.send_bytes(silence(0.8))
        messages = read_until_terminal(websocket)
        websocket.send_json({"type": "commit"})
    assert [message["event"] for message in messages] == ["transcript", "result"]
    assert messages[-1]["payload"]["reply"]
    assert "speech" in messages[-1]["backend_ms"]
    assert len(app.state.sessions.history(session_id)) == 1


def test_silence_and_disconnect_do_not_submit(client, app):
    session_id = client.post("/sessions", json={}).json()["session_id"]
    with client.websocket_connect("/turns/voice") as websocket:
        start_voice(websocket, session_id, "push_to_talk")
        websocket.send_bytes(silence(0.4))
        websocket.send_json({"type": "commit"})
        message = websocket.receive_json()
    assert message["event"] == "error"
    assert message["code"] == "no_speech"
    assert app.state.sessions.history(session_id) == []
    assert app.state.stt_factory.created[-1].finalized is False

    with client.websocket_connect("/turns/voice") as websocket:
        start_voice(websocket, session_id, "automatic")
        websocket.send_bytes(tone(0.2))
        websocket.close()
    assert app.state.sessions.history(session_id) == []


def test_bad_audio_format_and_reset_before_commit(client, app):
    session_id = client.post("/sessions", json={}).json()["session_id"]
    with client.websocket_connect("/turns/voice") as websocket:
        websocket.send_json({"type": "start", "session_id": session_id, "mode": "push_to_talk", "format": "mp3"})
        message = websocket.receive_json()
    assert message["code"] == "audio_format"

    with client.websocket_connect("/turns/voice") as websocket:
        start_voice(websocket, session_id, "push_to_talk")
        reset = client.post(f"/sessions/{session_id}/reset")
        new_id = reset.json()["session_id"]
        websocket.send_bytes(tone(0.2))
        websocket.send_json({"type": "commit"})
        messages = read_until_terminal(websocket)
    assert messages[-1]["event"] == "error"
    assert messages[-1]["code"] == "session_invalid"
    assert messages[-1]["session_id"] == session_id
    assert app.state.sessions.history(session_id) == []
    assert app.state.sessions.history(new_id) == []


def test_voice_then_text_keeps_one_session(client):
    session_id = client.post("/sessions", json={}).json()["session_id"]
    with client.websocket_connect("/turns/voice") as websocket:
        start_voice(websocket, session_id, "push_to_talk")
        websocket.send_bytes(tone(0.2))
        websocket.send_json({"type": "commit"})
        messages = read_until_terminal(websocket)
    voice_reply = messages[-1]["payload"]["reply"]
    typed = client.post(
        "/turns/text",
        json={"session_id": session_id, "text": "Can you repeat that?", "source": "typed"},
    )
    assert typed.status_code == 200
    assert typed.json()["reply"] == voice_reply
    assert set(typed.json()) == set(messages[-1]["payload"])


def test_expired_voice_session(client, app):
    session_id = client.post("/sessions", json={}).json()["session_id"]
    app.state.sessions.mark_idle(session_id, 121)
    with client.websocket_connect("/turns/voice") as websocket:
        websocket.send_json(
            {
                "type": "start",
                "session_id": session_id,
                "mode": "automatic",
                "format": "pcm_s16le_16khz_mono",
            }
        )
        message = websocket.receive_json()
    assert message["event"] == "error"
    assert message["code"] == "session_expired"


@pytest.fixture(scope="module")
def vosk_factory():
    if not MODEL.exists():
        pytest.skip("Vosk model is not installed")
    if not AUDIO.exists():
        pytest.skip("Recorded utterance fixture is missing")
    return VoskSttFactory(MODEL)


def test_recorded_utterance_through_vosk_push_to_talk(tmp_path, vosk_factory):
    app = make_app(tmp_path, stt_factory=vosk_factory)
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        session_id = client.post("/sessions", json={}).json()["session_id"]
        with client.websocket_connect("/turns/voice") as websocket:
            start_voice(websocket, session_id, "push_to_talk")
            for chunk in _pcm_chunks(AUDIO):
                websocket.send_bytes(chunk)
            websocket.send_json({"type": "commit"})
            messages = read_until_terminal(websocket)
    transcript = next(message["text"] for message in messages if message["event"] == "transcript")
    result = messages[-1]
    assert transcript
    assert result["event"] == "result"
    assert set(result["payload"]) == {"reply", "timing"}
    assert result["payload"]["timing"][0]["start_ms"] == 0
    assert len(app.state.sessions.history(session_id)) == 1
    lowered = transcript.lower()
    if any(word in lowered for word in ("founded", "company", "when", "harbor")):
        assert "2014" in result["payload"]["reply"] or "host@" in result["payload"]["reply"]


def test_recorded_utterance_automatic_submits_once(tmp_path, vosk_factory):
    app = make_app(tmp_path, stt_factory=vosk_factory)
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        session_id = client.post("/sessions", json={}).json()["session_id"]
        with client.websocket_connect("/turns/voice") as websocket:
            start_voice(websocket, session_id, "automatic")
            for chunk in _pcm_chunks(AUDIO):
                websocket.send_bytes(chunk)
            websocket.send_bytes(silence(0.8))
            messages = read_until_terminal(websocket)
            websocket.send_json({"type": "commit"})
    assert messages[-1]["event"] == "result"
    assert len(app.state.sessions.history(session_id)) == 1


def _pcm_chunks(path: Path, chunk_size: int = 3200):
    with wave.open(str(path), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getframerate() == 16000
        assert handle.getsampwidth() == 2
        pcm = handle.readframes(handle.getnframes())
    return [pcm[index : index + chunk_size] for index in range(0, len(pcm), chunk_size)]
