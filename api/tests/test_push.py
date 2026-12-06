"""Notifications: the /api/push routes and the worker tick (publication alert, reminders)."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.deps import clock
from app.models.entities import PushSubscription
from app.services import notifications
from app.services.edition_close import close_due_edition
from app.services.notifications import push_tick
from app.services.webpush import Vapid
from config.settings import get_settings
from tests.helpers import make_accounts, make_sources, make_topic, put_une

UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
FCM = "https://fcm.googleapis.com/fcm/send/"
DAY = date(2026, 11, 27)
CLOSING = datetime(2026, 11, 27, 16, 0, tzinfo=UTC)  # 17:00 Paris, winter
NOON = datetime(2026, 11, 27, 11, 5, tzinfo=UTC)  # 12:05 Paris


@pytest.fixture(autouse=True)
def _restore_settings():
    yield
    get_settings.cache_clear()


@pytest.fixture
def push_on(monkeypatch):
    monkeypatch.setenv("VAPID_PRIVATE_KEY", Vapid.generate())
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:contact@example.org")
    get_settings.cache_clear()


def body(endpoint=FCM + "a", publication=True, reminder_hour=None, **over):
    return {"endpoint": endpoint, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}, "publication": publication, "reminder_hour": reminder_hour, **over}


def add_sub(session, n, created_at, publication=True, reminder_hour=None, account_id=None):
    row = PushSubscription(
        endpoint=f"{FCM}{n}", p256dh=UA_PUBLIC, auth=AUTH, publication=publication, reminder_hour=reminder_hour,
        account_id=account_id, created_at=created_at, updated_at=created_at,
    )
    session.add(row)
    session.commit()
    return row


class Recorder:
    """Fake push service: records each delivery and the clear payload; answers `status` (per endpoint suffix)."""

    def __init__(self, monkeypatch, status=201, by_endpoint=None):
        self.calls: list[tuple[str, dict]] = []
        self.status, self.by_endpoint = status, by_endpoint or {}
        original = notifications.push_request

        def recording(key, sub, payload, ttl, topic=None):
            self.calls.append((sub.endpoint, payload))
            return original(key, sub, payload, ttl, topic)

        monkeypatch.setattr(notifications, "push_request", recording)

    def __call__(self, url, headers, content):
        assert headers["Authorization"].startswith("vapid t=") and headers["Content-Encoding"] == "aes128gcm"
        return self.by_endpoint.get(url.rsplit("/", 1)[-1], self.status)

    @property
    def endpoints(self):
        return sorted(e.rsplit("/", 1)[-1] for e, _ in self.calls)


# --- routes ---------------------------------------------------------------------------------------------------------


def test_config_without_key_is_disabled(client):
    r = client.get("/api/push/config")
    assert r.status_code == 200 and r.json() == {"enabled": False, "public_key": None, "reminder_hours": [9, 12, 16]}
    assert client.put("/api/push/subscription", json=body()).status_code == 503


def test_config_gives_the_public_key(client, push_on):
    data = client.get("/api/push/config").json()
    assert data["enabled"] is True
    assert data["public_key"] == Vapid(get_settings().vapid_private_key.get_secret_value(), "x").public_key


def test_anonymous_subscription_then_update_then_delete(client, session, push_on):
    r = client.put("/api/push/subscription", json=body(reminder_hour=12))
    assert r.status_code == 200 and r.json() == {"publication": True, "reminder_hour": 12}
    r = client.put("/api/push/subscription", json=body(publication=False, reminder_hour=None))
    assert r.json() == {"publication": False, "reminder_hour": None}
    rows = session.scalars(select(PushSubscription)).all()
    assert len(rows) == 1 and rows[0].account_id is None and rows[0].publication is False
    assert client.request("DELETE", "/api/push/subscription", json={"endpoint": FCM + "a"}).status_code == 204
    assert client.request("DELETE", "/api/push/subscription", json={"endpoint": FCM + "a"}).status_code == 204  # idempotent
    session.expire_all()
    assert session.scalars(select(PushSubscription)).all() == []


def test_subscription_with_a_session_is_tied_to_the_account(logged, session, push_on):
    assert logged.put("/api/push/subscription", json=body()).status_code == 200
    assert session.scalar(select(PushSubscription.account_id)) == logged.account_id


@pytest.mark.parametrize(
    "payload",
    [
        body(endpoint="https://evil.example.org/x"),
        body(endpoint="http://fcm.googleapis.com/fcm/send/x"),
        body(keys={"p256dh": "AAAA", "auth": AUTH}),
        body(reminder_hour=10),
        {"endpoint": FCM + "x"},
    ],
)
def test_invalid_subscriptions_are_refused(client, session, push_on, payload):
    assert client.put("/api/push/subscription", json=payload).status_code == 422
    assert session.scalars(select(PushSubscription)).all() == []


def test_subscription_writes_are_rate_limited(client, push_on, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PUSH_PER_IP", "2")
    get_settings.cache_clear()
    assert [client.put("/api/push/subscription", json=body()).status_code for _ in range(3)] == [200, 200, 429]


# --- tick: publication ----------------------------------------------------------------------------------------------


@pytest.fixture
def published(session):
    media = make_sources(session, "A", "B")
    topic = make_topic(session, "Pénurie de médecins", media, now=CLOSING)
    (a,) = make_accounts(session, 1)
    put_une(session, a, DAY, [topic.id])
    session.commit()
    close_due_edition(session, CLOSING)


def test_publication_alert_once_per_edition(session, push_on, published, monkeypatch):
    add_sub(session, "before", CLOSING - timedelta(days=1))
    add_sub(session, "after", CLOSING + timedelta(minutes=10))  # subscribed after the publication: has seen it
    add_sub(session, "off", CLOSING - timedelta(days=1), publication=False)
    rec = Recorder(monkeypatch)
    report = push_tick(session, CLOSING + timedelta(minutes=1), send=rec)
    assert (report.publication, report.sent) == (DAY, 1)
    assert rec.endpoints == ["before"]
    assert rec.calls[0][1] == {"title": "La une citoyenne est parue", "body": "N° 1 : Pénurie de médecins", "url": "/", "tag": "une"}
    rec.calls.clear()
    push_tick(session, CLOSING + timedelta(minutes=2), send=rec)  # next tick: nothing again
    assert rec.calls == []


def test_no_stale_publication_alert_after_a_long_outage(session, push_on, published, monkeypatch):
    add_sub(session, "before", CLOSING - timedelta(days=1))
    rec = Recorder(monkeypatch)
    push_tick(session, CLOSING + timedelta(hours=7), send=rec)
    assert rec.calls == []


def test_expired_subscriptions_are_dropped_failures_counted(session, push_on, published, monkeypatch):
    add_sub(session, "gone", CLOSING - timedelta(days=1))
    add_sub(session, "down", CLOSING - timedelta(days=1))
    rec = Recorder(monkeypatch, by_endpoint={"gone": 410, "down": 503})
    report = push_tick(session, CLOSING + timedelta(minutes=1), send=rec)
    assert (report.sent, report.failed, report.dropped) == (0, 1, 1)
    rows = {r.endpoint.rsplit("/", 1)[-1]: r for r in session.scalars(select(PushSubscription))}
    assert set(rows) == {"down"} and rows["down"].failures == 1


def test_nothing_without_vapid_key(session, published, monkeypatch):
    add_sub(session, "before", CLOSING - timedelta(days=1))
    rec = Recorder(monkeypatch)
    assert push_tick(session, CLOSING + timedelta(minutes=1), send=rec).sent == 0 and rec.calls == []


# --- tick: reminders ------------------------------------------------------------------------------------------------


@pytest.fixture
def composing(session):
    """Three accounts: an empty une, 3 topics, a complete une (10)."""
    media = make_sources(session, "A", "B")
    topics = [make_topic(session, f"Sujet {i}", media, now=NOON) for i in range(10)]
    empty, partial, full = make_accounts(session, 3)
    put_une(session, partial, DAY, [t.id for t in topics[:3]])
    put_une(session, full, DAY, [t.id for t in topics])
    session.commit()
    return empty, partial, full


def test_reminders_at_their_hour_once_a_day_skipping_complete_unes(session, push_on, composing, monkeypatch):
    empty, partial, full = composing
    add_sub(session, "anon", NOON - timedelta(days=1), reminder_hour=12)
    add_sub(session, "empty", NOON - timedelta(days=1), reminder_hour=12, account_id=empty)
    add_sub(session, "partial", NOON - timedelta(days=1), reminder_hour=12, account_id=partial)
    add_sub(session, "full", NOON - timedelta(days=1), reminder_hour=12, account_id=full)
    add_sub(session, "nine", NOON - timedelta(days=1), reminder_hour=9)
    add_sub(session, "none", NOON - timedelta(days=1))
    rec = Recorder(monkeypatch)
    report = push_tick(session, NOON, send=rec)
    assert (report.reminder_hour, report.sent, report.skipped) == (12, 3, 1)
    bodies = {e.rsplit("/", 1)[-1]: p["body"] for e, p in rec.calls}
    assert bodies == {
        "anon": "Choisissez vos dix sujets : publication à 17 h, il reste 4 h.",
        "empty": "Votre une est vide. Publication à 17 h, il reste 4 h.",
        "partial": "Votre une : 3/10. Publication à 17 h, il reste 4 h.",
    }
    assert all(p["url"] == "/composer" for _, p in rec.calls)
    rec.calls.clear()
    push_tick(session, NOON + timedelta(minutes=10), send=rec)  # same hour, already reminded today
    assert rec.calls == []


def test_reminder_window_is_the_first_half_hour(session, push_on, composing, monkeypatch):
    add_sub(session, "anon", NOON - timedelta(days=1), reminder_hour=12)
    rec = Recorder(monkeypatch)
    push_tick(session, NOON + timedelta(minutes=30), send=rec)  # 12:35: too late, wait for tomorrow
    assert rec.calls == []


def test_reminder_again_the_next_day(session, push_on, composing, monkeypatch):
    add_sub(session, "anon", NOON - timedelta(days=2), reminder_hour=12)
    rec = Recorder(monkeypatch)
    push_tick(session, NOON - timedelta(days=1), send=rec)
    push_tick(session, NOON, send=rec)
    assert rec.endpoints == ["anon", "anon"]
