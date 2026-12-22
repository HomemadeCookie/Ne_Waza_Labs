from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.analytics.service import AnalyticsService
from app.analytics.store import AnalyticsStore
from app.config import Settings
from app.conversation.service import ConversationService
from app.conversation.sessions import SessionStore
from app.db import Database
from app.errors import AppError
from app.knowledge.store import KnowledgeStore
from app.llm.fixture import FixtureLlm
from app.llm.hosted import HostedLlm
from app.paths import BACKEND_ROOT, resolve_path
from app.speech.vosk import VoskSttFactory


def create_app(
    settings: Settings | None = None,
    *,
    llm=None,
    stt_factory=None,
    analytics_classifier=None,
) -> FastAPI:
    settings = settings or Settings()
    database = Database(resolve_path(settings.database_path))
    knowledge = KnowledgeStore(database)
    knowledge.seed_if_empty(resolve_path(settings.seed_profile_path))
    analytics_store = AnalyticsStore(database)
    sessions = SessionStore(settings.session_timeout_seconds, settings.history_exchanges)
    active_llm = llm or build_llm(settings)
    active_stt = stt_factory or build_stt(settings)
    analytics = AnalyticsService(analytics_store, analytics_classifier or _default_classifier())
    conversation = ConversationService(
        sessions=sessions,
        knowledge=knowledge,
        llm=active_llm,
        analytics=analytics,
        llm_timeout_seconds=settings.llm_timeout_seconds,
    )

    app = FastAPI(title="Ne Waza Labs")
    app.state.settings = settings
    app.state.db = database
    app.state.knowledge = knowledge
    app.state.analytics_store = analytics_store
    app.state.analytics = analytics
    app.state.sessions = sessions
    app.state.llm = active_llm
    app.state.stt_factory = active_stt
    app.state.conversation = conversation

    from app.api.analytics import router as analytics_router
    from app.api.knowledge import router as knowledge_router
    from app.api.sessions import router as sessions_router
    from app.api.turns import router as turns_router

    app.include_router(sessions_router)
    app.include_router(turns_router)
    app.include_router(knowledge_router)
    app.include_router(analytics_router)

    @app.get("/health")
    def health(request: Request) -> dict:
        current = request.app.state
        return {
            "status": "ok",
            "llm_provider": current.llm.name,
            "llm_label": current.llm.label,
            "llm_model": current.settings.llm_model,
            "stt_provider": current.settings.stt_provider,
            "stt_ready": bool(getattr(current.stt_factory, "ready", False)),
            "stt_detail": getattr(current.stt_factory, "detail", ""),
            "pause_threshold_ms": current.settings.pause_threshold_ms,
            "session_timeout_seconds": current.settings.session_timeout_seconds,
            "audio_format": "pcm_s16le_16khz_mono",
        }

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    app.mount("/demo-data", StaticFiles(directory=BACKEND_ROOT / "demo"), name="demo-data")
    app.mount("/", StaticFiles(directory=BACKEND_ROOT / "app" / "demo_web", html=True), name="demo")
    return app


def build_llm(settings: Settings):
    if settings.llm_provider == "fixture":
        return FixtureLlm()
    if settings.llm_provider == "hosted":
        return HostedLlm(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            timeout=settings.llm_timeout_seconds,
        )
    raise RuntimeError(f"Unknown LLM_PROVIDER '{settings.llm_provider}'. Use fixture or hosted.")


def build_stt(settings: Settings) -> VoskSttFactory:
    if settings.stt_provider != "vosk":
        raise RuntimeError(f"Unknown STT_PROVIDER '{settings.stt_provider}'. Use vosk.")
    return VoskSttFactory(resolve_path(settings.stt_model_path))


def _default_classifier():
    from app.analytics.service import classify_turn

    return classify_turn
