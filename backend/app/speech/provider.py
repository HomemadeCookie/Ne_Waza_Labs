from typing import Protocol


class StreamingRecognizer(Protocol):
    async def start(self) -> None:
        """Open one recognizer for an active voice session."""

    async def accept_audio(self, pcm_s16le: bytes) -> None:
        """Accept little-endian signed 16-bit mono PCM at 16 kHz."""

    async def finalize(self) -> str:
        """Return the transcript for audio accepted since start."""

    async def close(self) -> None:
        """Release the recognizer."""
