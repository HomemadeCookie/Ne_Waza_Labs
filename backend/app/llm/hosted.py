import logging

import httpx

from app.errors import ProviderError, ProviderQuota, ProviderTimeout

logger = logging.getLogger("ne_waza")


class HostedLlm:
    """OpenAI-compatible chat adapter.

    Point LLM_BASE_URL at a local Ollama server (`http://127.0.0.1:11434/v1`)
    or at a free-tier host such as Groq. The API key stays on the server.
    """

    name = "hosted"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.label = f"Live model ({model})"
        self._client = client

    async def generate(self, messages: list[dict[str, str]]) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        owns_client = self._client is None
        try:
            try:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": self.model,
                        "messages": messages,
                        "temperature": 0.4,
                        "max_tokens": 80,
                    },
                    timeout=self.timeout,
                )
            except httpx.TimeoutException as exc:
                raise ProviderTimeout() from exc
            except httpx.HTTPError as exc:
                logger.warning("hosted llm connection failed: %s", type(exc).__name__)
                raise ProviderError("The model provider is unreachable. Retry, or type your question.") from exc
            if response.status_code == 429:
                logger.warning("hosted llm quota status=429")
                raise ProviderQuota()
            if response.status_code >= 400:
                logger.warning("hosted llm status=%s", response.status_code)
                raise ProviderError()
            try:
                payload = response.json()
                text = payload["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                logger.warning("hosted llm returned an unexpected payload")
                raise ProviderError() from exc
            if not isinstance(text, str) or not text.strip():
                raise ProviderError("The model returned an empty reply. Retry, or type your question.")
            return text.strip()
        finally:
            if owns_client:
                await client.aclose()
