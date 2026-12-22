from typing import Protocol


class LlmProvider(Protocol):
    name: str
    label: str

    async def generate(self, messages: list[dict[str, str]]) -> str:
        """Return reply text for messages the conversation service already assembled."""
