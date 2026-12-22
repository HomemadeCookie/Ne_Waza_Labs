import json
import logging
import time
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from starlette.websockets import WebSocket, WebSocketDisconnect

from app.conversation.schemas import FinalizedTurn, TextTurnRequest, TurnReply
from app.errors import AppError
from app.speech.end_of_turn import EndOfTurn

logger = logging.getLogger("ne_waza")
router = APIRouter()

_AUDIO_FORMAT = "pcm_s16le_16khz_mono"


@router.post("/turns/text", response_model=TurnReply)
async def text_turn(body: TextTurnRequest, request: Request, response: Response) -> TurnReply:
    turn = FinalizedTurn(
        session_id=body.session_id,
        turn_id=uuid4().hex,
        text=body.text,
        source=body.source,
    )
    result = await request.app.state.conversation.process_turn(turn)
    response.headers["X-Ne-Waza-Session-Id"] = body.session_id
    response.headers["X-Ne-Waza-Turn-Id"] = turn.turn_id
    response.headers["X-Ne-Waza-Generation-Ms"] = f"{result.generation_ms:.1f}"
    response.headers["X-Ne-Waza-Estimate-Ms"] = f"{result.estimate_ms:.1f}"
    response.headers["X-Ne-Waza-Turn-Ms"] = f"{result.total_ms:.1f}"
    return result.reply


@router.websocket("/turns/voice")
async def voice_turn(websocket: WebSocket) -> None:
    await websocket.accept()
    recognizer = None
    session_id = ""
    try:
        opener = await websocket.receive()
        if opener.get("text") is None:
            await _send_error(websocket, "protocol", "The first voice message must be a JSON start frame.")
            return
        try:
            start = json.loads(opener["text"])
        except json.JSONDecodeError:
            await _send_error(websocket, "protocol", "The start frame was not valid JSON.")
            return
        if start.get("type") != "start":
            await _send_error(websocket, "protocol", "Send a start frame before audio.")
            return
        session_id = str(start.get("session_id") or "")
        mode = start.get("mode")
        audio_format = start.get("format")
        if mode not in {"push_to_talk", "automatic"}:
            await _send_error(websocket, "protocol", "Mode must be push_to_talk or automatic.", session_id)
            return
        if audio_format != _AUDIO_FORMAT:
            await _send_error(
                websocket,
                "audio_format",
                "Send mono PCM signed 16-bit little-endian at 16 kHz.",
                session_id,
            )
            return
        try:
            websocket.app.state.sessions.require(session_id)
        except AppError as exc:
            await _send_error(websocket, exc.code, exc.message, session_id)
            return

        settings = websocket.app.state.settings
        recognizer = websocket.app.state.stt_factory()
        try:
            await recognizer.start()
        except AppError as exc:
            await _send_error(websocket, exc.code, exc.message, session_id)
            return

        end_of_turn = EndOfTurn(
            pause_ms=settings.pause_threshold_ms,
            sample_rate=settings.sample_rate,
            rms_threshold=settings.speech_rms_threshold,
        )
        await websocket.send_json(
            {
                "event": "ready",
                "session_id": session_id,
                "mode": mode,
                "format": _AUDIO_FORMAT,
            }
        )
        committed = False
        while True:
            incoming = await websocket.receive()
            if incoming["type"] == "websocket.disconnect":
                return
            if committed:
                continue
            chunk = incoming.get("bytes")
            if chunk is not None:
                if len(chunk) % 2 != 0:
                    await _send_error(
                        websocket,
                        "audio_format",
                        "PCM frames must be an even number of bytes.",
                        session_id,
                    )
                    return
                await recognizer.accept_audio(chunk)
                should_commit = end_of_turn.feed(chunk)
                if mode == "automatic" and should_commit:
                    committed = True
                    await _finish(websocket, recognizer, end_of_turn, session_id)
                continue
            text = incoming.get("text")
            if text is None:
                continue
            try:
                control = json.loads(text)
            except json.JSONDecodeError:
                await _send_error(websocket, "protocol", "Control frames must be JSON.", session_id)
                return
            control_type = control.get("type")
            if control_type == "cancel":
                return
            if control_type == "commit":
                committed = True
                await _finish(websocket, recognizer, end_of_turn, session_id)
                continue
    except WebSocketDisconnect:
        logger.info("voice_disconnect session=%s", session_id)
    except AppError as exc:
        await _send_error(websocket, exc.code, exc.message, session_id)
    finally:
        if recognizer is not None:
            await recognizer.close()


async def _finish(websocket: WebSocket, recognizer, end_of_turn: EndOfTurn, session_id: str) -> None:
    if end_of_turn.committed:
        return
    end_of_turn.mark_committed()
    if not end_of_turn.speech_seen:
        await _send_error(
            websocket,
            "no_speech",
            "No speech detected. Hold to talk, or type your question.",
            session_id,
        )
        return
    speech_started = time.perf_counter()
    transcript = (await recognizer.finalize()).strip()
    speech_ms = (time.perf_counter() - speech_started) * 1000
    if not transcript:
        await _send_error(
            websocket,
            "no_speech",
            "No words detected. Try again, or type your question.",
            session_id,
        )
        return
    turn_id = uuid4().hex
    await websocket.send_json(
        {
            "event": "transcript",
            "session_id": session_id,
            "turn_id": turn_id,
            "text": transcript,
        }
    )
    turn = FinalizedTurn(session_id=session_id, turn_id=turn_id, text=transcript, source="voice")
    try:
        result = await websocket.app.state.conversation.process_turn(turn)
    except AppError as exc:
        await _send_error(websocket, exc.code, exc.message, session_id, turn_id)
        return
    await websocket.send_json(
        {
            "event": "result",
            "session_id": session_id,
            "turn_id": turn_id,
            "backend_ms": {
                "speech": round(speech_ms, 1),
                "generation": round(result.generation_ms, 1),
                "estimate": round(result.estimate_ms, 1),
            },
            "payload": result.reply.model_dump(),
        }
    )


async def _send_error(
    websocket: WebSocket,
    code: str,
    message: str,
    session_id: str = "",
    turn_id: str | None = None,
) -> None:
    logger.info("voice_error session=%s code=%s", session_id, code)
    try:
        await websocket.send_json(
            {
                "event": "error",
                "session_id": session_id,
                "turn_id": turn_id,
                "code": code,
                "message": message,
            }
        )
    except RuntimeError:
        return
