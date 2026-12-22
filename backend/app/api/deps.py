import hmac

from fastapi import Request

from app.config import Settings
from app.errors import AppError


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise AppError("unauthorized", "Send a bearer token for this route.", 401)
    return value.strip()


def _allowed(token: str, mapping: dict[str, frozenset[str]]) -> frozenset[str] | None:
    for known, customers in mapping.items():
        if len(known) != len(token):
            continue
        try:
            matched = hmac.compare_digest(known, token)
        except TypeError:
            continue
        if matched:
            return customers
    return None


def operator_customer(request: Request) -> str:
    settings: Settings = request.app.state.settings
    allowed = _allowed(bearer_token(request), settings.operator_map())
    if allowed is None:
        raise AppError("unauthorized", "That operator token is not recognized.", 401)
    requested = request.headers.get("x-customer-id")
    if requested:
        if requested not in allowed:
            raise AppError("forbidden", "That token cannot edit this customer.", 403)
        return requested
    if len(allowed) != 1:
        raise AppError("forbidden", "Send X-Customer-Id for this token.", 403)
    return next(iter(allowed))


def organizer_customers(request: Request) -> frozenset[str]:
    settings: Settings = request.app.state.settings
    allowed = _allowed(bearer_token(request), settings.organizer_map())
    if allowed is None:
        raise AppError("unauthorized", "That organizer token is not recognized.", 401)
    return allowed
