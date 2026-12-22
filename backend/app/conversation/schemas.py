from typing import Literal

from pydantic import BaseModel, Field


class WordTiming(BaseModel):
    word: str
    start_ms: int
    end_ms: int


class TurnReply(BaseModel):
    reply: str
    timing: list[WordTiming]


class FinalizedTurn(BaseModel):
    session_id: str
    turn_id: str
    text: str
    source: Literal["typed", "sample", "voice"]


class TextTurnRequest(BaseModel):
    session_id: str
    text: str = Field(min_length=1, max_length=4000)
    source: Literal["typed", "sample"] = "typed"


class SessionResponse(BaseModel):
    session_id: str
    customer_id: str
    idle_timeout_seconds: int
