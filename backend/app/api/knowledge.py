from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import operator_customer
from app.errors import AppError
from app.knowledge.store import profile_payload

router = APIRouter(prefix="/knowledge")


class FactIn(BaseModel):
    id: str | None = None
    keywords: list[str] = Field(default_factory=list)
    text: str


class DraftIn(BaseModel):
    facts: list[FactIn]


@router.get("/draft")
def read_draft(request: Request) -> dict:
    customer_id = operator_customer(request)
    return profile_payload(request.app.state.knowledge.get_draft(customer_id), "draft")


@router.put("/draft")
def write_draft(body: DraftIn, request: Request) -> dict:
    customer_id = operator_customer(request)
    profile = request.app.state.knowledge.replace_draft(
        customer_id,
        [fact.model_dump() for fact in body.facts],
    )
    return profile_payload(profile, "draft")


@router.post("/upload")
async def upload_text(request: Request) -> dict:
    customer_id = operator_customer(request)
    raw = await request.body()
    if len(raw) > 100_000:
        raise AppError("upload_too_large", "Keep uploads under 100 KB of plain text.", 413)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError("invalid_upload", "Upload UTF-8 plain text.", 400) from exc
    profile = request.app.state.knowledge.append_paragraphs(customer_id, text)
    return profile_payload(profile, "draft")


@router.post("/publish")
def publish(request: Request) -> dict:
    customer_id = operator_customer(request)
    profile = request.app.state.knowledge.publish(customer_id)
    return profile_payload(profile, "published")
