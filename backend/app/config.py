from pydantic_settings import BaseSettings, SettingsConfigDict

from app.paths import BACKEND_ROOT


def parse_token_map(raw: str) -> dict[str, frozenset[str]]:
    """Parse `token:customer|customer,token2:customer` into a token map."""
    mapping: dict[str, frozenset[str]] = {}
    for part in raw.split(","):
        part = part.strip()
        if ":" not in part:
            continue
        token, customers = part.split(":", 1)
        token = token.strip()
        ids = frozenset(item.strip() for item in customers.split("|") if item.strip())
        if token and ids:
            mapping[token] = ids
    return mapping


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    stt_provider: str = "vosk"
    stt_model_path: str = "models/vosk-model-small-en-us-0.15"
    llm_provider: str = "fixture"
    llm_model: str = "fixture"
    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_api_key: str = ""
    llm_timeout_seconds: float = 20.0
    pause_threshold_ms: int = 600
    session_timeout_seconds: int = 120
    speech_rms_threshold: int = 250
    sample_rate: int = 16000
    database_path: str = "data/ne_waza.db"
    seed_profile_path: str = "demo/customer_profile.json"
    default_customer_id: str = "harbor-and-hearth"
    operator_tokens: str = "dev-operator:harbor-and-hearth"
    organizer_tokens: str = "dev-organizer:harbor-and-hearth"
    history_exchanges: int = 4

    def operator_map(self) -> dict[str, frozenset[str]]:
        return parse_token_map(self.operator_tokens)

    def organizer_map(self) -> dict[str, frozenset[str]]:
        return parse_token_map(self.organizer_tokens)
