from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.conversation.schemas import SessionResponse
from app.errors import AppError

router = APIRouter()


class CreateSession(BaseModel):
    customer_id: str | None = None


def _payload(request: Request, session) -> SessionResponse:
    return SessionResponse(
        session_id=session.session_id,
        customer_id=session.customer_id,
        idle_timeout_seconds=request.app.state.settings.session_timeout_seconds,
    )


@router.post("/sessions", response_model=SessionResponse)
def create_session(body: CreateSession, request: Request) -> SessionResponse:
    customer_id = body.customer_id or request.app.state.settings.default_customer_id
    if not request.app.state.knowledge.has_customer(customer_id):
        raise AppError("customer_not_found", "Unknown customer.", 404)
    session = request.app.state.sessions.create(customer_id)
    return _payload(request, session)


@router.post("/sessions/{session_id}/reset", response_model=SessionResponse)
def reset_session(session_id: str, request: Request) -> SessionResponse:
    session = request.app.state.sessions.reset(session_id)
    return _payload(request, session)
