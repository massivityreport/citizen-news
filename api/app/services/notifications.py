"""Notifications (Web Push): subscriptions, and the worker tick that sends them.

Two kinds, both opt-in per browser:
- publication: "la une du jour est parue", once per edition, within a minute of the closing;
- reminder: at the chosen local hour (9, 12 or 16 h) while the une is open, at most once a day; skipped when the
  browser's account already has a complete une. Anonymous browsers get it as a plain invitation.

The tick is idempotent (`last_publication_on`, `last_reminder_on`): a restarted worker never sends twice. A late
worker does not send stale messages: a publication older than PUBLICATION_WINDOW, or a reminder past its half hour,
is dropped.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import MAX_UNE_TOPICS, Edition, EditionTopic, PushSubscription, Selection
from app.services.edition_calendar import edition_state
from app.services.webpush import Subscription, Vapid, check_subscription, push_request
from config.settings import get_settings

log = logging.getLogger("app.notifications")

REMINDER_HOURS = (9, 12, 16)
REMINDER_WINDOW_MINUTES = 30  # a reminder is sent during the first half hour of its hour, never later
PUBLICATION_WINDOW = timedelta(hours=6)
MAX_FAILURES = 20  # consecutive failed deliveries before the subscription is dropped
SEND_TIMEOUT_SECONDS = 10

# (url, headers, body) -> HTTP status code. Injected in tests.
Sender = Callable[[str, dict[str, str], bytes], int]


def http_sender(client: httpx.Client) -> Sender:
    def send(url: str, headers: dict[str, str], body: bytes) -> int:
        return client.post(url, headers=headers, content=body).status_code

    return send


def vapid() -> Vapid | None:
    settings = get_settings()
    if not settings.push_enabled:
        return None
    return Vapid(settings.vapid_private_key.get_secret_value(), settings.push_subject)


# --- Subscriptions (API side) ---------------------------------------------------------------------------------------


def subscribe(
    session: Session, endpoint: str, p256dh: str, auth: str, publication: bool, reminder_hour: int | None, account_id: int | None, now: datetime
) -> PushSubscription:
    """Create or update the subscription of this browser (keyed by its endpoint). Raises InvalidSubscription."""
    sub = check_subscription(endpoint, p256dh, auth)
    row = session.scalar(select(PushSubscription).where(PushSubscription.endpoint == sub.endpoint))
    if row is None:
        row = PushSubscription(endpoint=sub.endpoint, created_at=now)
        session.add(row)
    row.p256dh, row.auth = sub.p256dh, sub.auth
    row.publication, row.reminder_hour, row.account_id = publication, reminder_hour, account_id
    row.updated_at, row.failures = now, 0
    session.commit()
    return row


def unsubscribe(session: Session, endpoint: str) -> bool:
    deleted = session.execute(delete(PushSubscription).where(PushSubscription.endpoint == endpoint)).rowcount
    session.commit()
    return bool(deleted)


# --- Worker tick ----------------------------------------------------------------------------------------------------


@dataclass
class TickReport:
    publication: date | None = None  # edition announced in this tick
    reminder_hour: int | None = None
    sent: int = 0
    skipped: int = 0  # complete une: no reminder
    failed: int = 0
    dropped: int = 0  # subscriptions removed (expired at the push service, or too many failures)
    errors: list[str] = field(default_factory=list)


def _deliver(session: Session, key: Vapid, rows: list[PushSubscription], payload: dict, ttl: int, topic: str, send: Sender, report: TickReport) -> None:
    for row in rows:
        try:
            status = send(*push_request(key, Subscription(row.endpoint, row.p256dh, row.auth), payload, ttl, topic))
        except httpx.HTTPError as e:
            status = 0
            report.errors.append(type(e).__name__)
        if 200 <= status < 300:
            row.failures = 0
            report.sent += 1
        elif status in (404, 410):  # unsubscribed in the browser, or expired: gone for good
            session.delete(row)
            report.dropped += 1
        else:
            row.failures += 1
            report.failed += 1
            if row.failures >= MAX_FAILURES:
                session.delete(row)
                report.dropped += 1
    session.commit()


def _publication(session: Session, key: Vapid, now: datetime, send: Sender, report: TickReport) -> None:
    edition = session.scalar(select(Edition).order_by(Edition.edition_date.desc()).limit(1))
    if edition is None or now - edition.published_at > PUBLICATION_WINDOW:
        return
    rows = list(
        session.scalars(
            select(PushSubscription).where(
                PushSubscription.publication.is_(True),
                PushSubscription.created_at <= edition.published_at,  # subscribed after it: they have seen it
                or_(PushSubscription.last_publication_on.is_(None), PushSubscription.last_publication_on < edition.edition_date),
            )
        )
    )
    if not rows:
        return
    for row in rows:  # marked first: a crash in the middle never sends twice
        row.last_publication_on = edition.edition_date
    session.commit()
    lead = session.scalar(select(EditionTopic.title).where(EditionTopic.edition_id == edition.id, EditionTopic.rank == 1))
    payload = {
        "title": "La une citoyenne est parue",
        "body": f"N° 1 : {lead}" if lead else "Découvrez les sujets choisis aujourd’hui.",
        "url": "/",
        "tag": "une",
    }
    report.publication = edition.edition_date
    _deliver(session, key, rows, payload, ttl=int(PUBLICATION_WINDOW.total_seconds()), topic="une", send=send, report=report)


def _reminders(session: Session, key: Vapid, now: datetime, send: Sender, report: TickReport) -> None:
    settings = get_settings()
    local = now.astimezone(ZoneInfo(settings.edition_timezone))
    if local.hour not in REMINDER_HOURS or local.minute >= REMINDER_WINDOW_MINUTES:
        return
    state = edition_state(session, now)
    if not state.open or now >= state.closes_at:
        return
    today = local.date()
    rows = list(
        session.scalars(
            select(PushSubscription).where(
                PushSubscription.reminder_hour == local.hour,
                or_(PushSubscription.last_reminder_on.is_(None), PushSubscription.last_reminder_on < today),
            )
        )
    )
    if not rows:
        return
    for row in rows:
        row.last_reminder_on = today
    session.commit()
    accounts = {r.account_id for r in rows if r.account_id is not None}
    counts: dict[int, int] = dict(
        session.execute(
            select(Selection.account_id, func.count())
            .where(Selection.edition_date == state.edition_date, Selection.account_id.in_(accounts))
            .group_by(Selection.account_id)
        ).all()
    ) if accounts else {}
    hours = int((state.closes_at - now).total_seconds() // 3600)
    left = f"il reste {hours} h" if hours >= 1 else "il reste moins d’une heure"
    close = f"{state.closes_at.astimezone(local.tzinfo).hour} h"
    report.reminder_hour = local.hour
    by_payload: dict[str, tuple[dict, list[PushSubscription]]] = {}
    for row in rows:
        n = counts.get(row.account_id, 0) if row.account_id is not None else None
        if n is not None and n >= MAX_UNE_TOPICS:
            report.skipped += 1
            continue
        if n is None:
            body = f"Choisissez vos dix sujets : publication à {close}, {left}."
        elif n == 0:
            body = f"Votre une est vide. Publication à {close}, {left}."
        else:
            body = f"Votre une : {n}/{MAX_UNE_TOPICS}. Publication à {close}, {left}."
        payload = {"title": "La une de ce soir se compose", "body": body, "url": "/composer", "tag": "rappel"}
        by_payload.setdefault(body, (payload, []))[1].append(row)
    ttl = max(60, int((state.closes_at - now).total_seconds()))  # useless after the closing
    for payload, group in by_payload.values():
        _deliver(session, key, group, payload, ttl=ttl, topic="rappel", send=send, report=report)


def push_tick(session: Session, now: datetime, send: Sender | None = None) -> TickReport:
    """Send what is due now. Does nothing without VAPID_PRIVATE_KEY."""
    report = TickReport()
    key = vapid()
    if key is None:
        return report
    if send is None:
        with httpx.Client(timeout=SEND_TIMEOUT_SECONDS, follow_redirects=False) as client:
            return push_tick(session, now, http_sender(client))
    _publication(session, key, now, send, report)
    _reminders(session, key, now, send, report)
    return report

