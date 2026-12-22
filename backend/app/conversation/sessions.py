import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.errors import AppError


@dataclass
class Exchange:
    user_text: str
    assistant_text: str


@dataclass
class Session:
    session_id: str
    customer_id: str
    created_at: datetime
    last_active_at: datetime
    generation: int = 0
    invalidated: bool = False
    history: list[Exchange] = field(default_factory=list)


class SessionStore:
    """In-memory conversation sessions. Idle expiry is two minutes by default."""

    def __init__(self, timeout_seconds: int, history_exchanges: int, max_sessions: int = 200) -> None:
        self.timeout_seconds = timeout_seconds
        self.history_exchanges = history_exchanges
        self.max_sessions = max_sessions
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}

    def create(self, customer_id: str) -> Session:
        with self._lock:
            return self._create_locked(customer_id)

    def reset(self, session_id: str) -> Session:
        with self._lock:
            current = self._sessions.get(session_id)
            if current is None:
                raise AppError("session_not_found", "Unknown session. Start a new conversation.", 404)
            if current.invalidated:
                raise AppError("session_invalid", "This conversation was already reset.", 409)
            current.invalidated = True
            current.generation += 1
            return self._create_locked(current.customer_id)

    def require(self, session_id: str) -> Session:
        with self._lock:
            session = self._get_locked(session_id)
            self._reject_if_unusable(session)
            session.last_active_at = _now()
            return session

    def recent_history(self, session_id: str) -> list[Exchange]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return []
            return list(session.history[-self.history_exchanges :])

    def append_if_current(
        self,
        session_id: str,
        generation: int,
        user_text: str,
        assistant_text: str,
    ) -> bool:
        """Store an exchange only if this session generation is still current."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None or session.invalidated or session.generation != generation:
                return False
            if self._is_expired(session):
                return False
            session.history.append(Exchange(user_text, assistant_text))
            if len(session.history) > self.history_exchanges:
                session.history = session.history[-self.history_exchanges :]
            session.last_active_at = _now()
            return True

    def history(self, session_id: str) -> list[Exchange]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return []
            return list(session.history)

    def mark_idle(self, session_id: str, seconds: float) -> None:
        with self._lock:
            session = self._sessions[session_id]
            session.last_active_at = _now() - timedelta(seconds=seconds)

    def _create_locked(self, customer_id: str) -> Session:
        now = _now()
        session = Session(
            session_id=uuid4().hex,
            customer_id=customer_id,
            created_at=now,
            last_active_at=now,
        )
        self._sessions[session.session_id] = session
        self._trim_locked()
        return session

    def _get_locked(self, session_id: str) -> Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise AppError("session_not_found", "Unknown session. Start a new conversation.", 404)
        return session

    def _reject_if_unusable(self, session: Session) -> None:
        if session.invalidated:
            raise AppError("session_invalid", "This conversation was reset. Start a new one.", 409)
        if self._is_expired(session):
            raise AppError(
                "session_expired",
                "This conversation expired after it sat idle. Start a new one.",
                409,
            )

    def _is_expired(self, session: Session) -> bool:
        return _now() - session.last_active_at > timedelta(seconds=self.timeout_seconds)

    def _trim_locked(self) -> None:
        if len(self._sessions) <= self.max_sessions:
            return
        invalidated = [sid for sid, session in self._sessions.items() if session.invalidated]
        for sid in invalidated:
            if len(self._sessions) <= self.max_sessions:
                return
            del self._sessions[sid]


def _now() -> datetime:
    return datetime.now(timezone.utc)
