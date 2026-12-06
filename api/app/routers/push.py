"""Notifications (Web Push): public key, and the subscription of this browser. Anonymous allowed; with a session the
subscription is tied to the account (the reminder is then skipped once the une is complete)."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import client_ip, clock, optional_account
from app.models.entities import Account
from app.schemas import PushConfigOut, PushEndpoint, PushPreferencesOut, PushSubscriptionIn
from app.services import notifications
from app.services.ratelimit import RateLimiter, enforce, get_rate_limiter
from app.services.webpush import InvalidSubscription
from config.settings import get_settings

router = APIRouter(prefix="/push")
DISABLED = "Les notifications ne sont pas activées sur ce serveur."


def _write_limit(request: Request, limiter: RateLimiter = Depends(get_rate_limiter)) -> None:
    settings = get_settings()
    enforce(limiter, f"push:ip:{client_ip(request)}", settings.rate_limit_push_per_ip, settings.rate_limit_window_seconds)


def _enabled() -> None:
    if not get_settings().push_enabled:
        raise HTTPException(status_code=503, detail=DISABLED)


@router.get("/config", response_model=PushConfigOut)
def config(response: Response) -> PushConfigOut:
    response.headers["Cache-Control"] = "public, max-age=300"
    key = notifications.vapid()
    return PushConfigOut(
        enabled=key is not None, public_key=key.public_key if key else None, reminder_hours=list(notifications.REMINDER_HOURS)
    )


@router.put("/subscription", response_model=PushPreferencesOut, dependencies=[Depends(_enabled), Depends(_write_limit)])
def put_subscription(
    body: PushSubscriptionIn,
    account: Account | None = Depends(optional_account),
    db: Session = Depends(get_session),
    now: datetime = Depends(clock),
) -> PushPreferencesOut:
    try:
        row = notifications.subscribe(
            db, body.endpoint, body.keys.p256dh, body.keys.auth, body.publication, body.reminder_hour, account.id if account else None, now
        )
    except InvalidSubscription as e:
        raise HTTPException(status_code=422, detail=f"Abonnement invalide ({e}).")
    return PushPreferencesOut(publication=row.publication, reminder_hour=row.reminder_hour)


@router.delete("/subscription", status_code=204, dependencies=[Depends(_write_limit)])
def delete_subscription(body: PushEndpoint, db: Session = Depends(get_session)) -> Response:
    """Idempotent: 204 even when the endpoint is unknown (it may have expired already)."""
    notifications.unsubscribe(db, body.endpoint)
    return Response(status_code=204)
