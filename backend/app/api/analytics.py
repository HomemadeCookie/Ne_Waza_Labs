from fastapi import APIRouter, Query, Request

from app.api.deps import organizer_customers
from app.errors import AppError

router = APIRouter()


@router.get("/analytics/feed")
def feed(
    request: Request,
    customer_id: str,
    cursor: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    allowed = organizer_customers(request)
    if customer_id not in allowed:
        raise AppError("forbidden", "That token cannot read this customer.", 403)
    updates, next_cursor = request.app.state.analytics_store.feed(customer_id, cursor, limit)
    return {"customer_id": customer_id, "cursor": next_cursor, "updates": updates}
