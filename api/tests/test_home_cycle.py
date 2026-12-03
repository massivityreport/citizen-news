"""Home page cycle: start of the "day", number of citizens composing (with its threshold), all articles of a topic."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import update

from app.deps import clock
from app.models.entities import Account
from app.services.edition_calendar import day_start
from config.settings import get_settings
from tests.helpers import NOW, make_accounts, make_article, make_sources, make_topic, put_une

DAY = date(2026, 11, 27)
CLOSING = datetime(2026, 11, 27, 16, 0, tzinfo=UTC)  # 17:00 Paris, winter
MORNING = CLOSING - timedelta(hours=6)


@pytest.fixture(autouse=True)
def _restore_settings():
    yield
    get_settings.cache_clear()


def threshold(monkeypatch, n: int) -> None:
    monkeypatch.setenv("COMPOSERS_DISPLAY_THRESHOLD", str(n))
    get_settings.cache_clear()


def test_day_start_is_day_start_hour_local_time_same_day():
    assert day_start(CLOSING) == datetime(2026, 11, 27, 3, 0, tzinfo=UTC)  # winter: UTC+1
    assert day_start(datetime(2026, 7, 1, 15, 0, tzinfo=UTC)) == datetime(2026, 7, 1, 2, 0, tzinfo=UTC)  # summer: UTC+2


def test_day_start_after_closing_is_tomorrow(client):
    client.app.dependency_overrides[clock] = lambda: CLOSING + timedelta(hours=3)  # evening
    body = client.get("/api/edition/current").json()
    assert (body["next_close_at"], body["day_starts_at"]) == ("2026-11-28T16:00:00Z", "2026-11-28T03:00:00Z")


def test_day_start_hour_must_precede_the_closing(monkeypatch):
    monkeypatch.setenv("DAY_START_HOUR", "17")
    get_settings.cache_clear()
    with pytest.raises(ValueError):
        get_settings()


@pytest.fixture
def composing(session):
    """Three citizens and one AI user with a une for DAY, one citizen with nothing."""
    media = make_sources(session, "A", "B")
    topic = make_topic(session, "Alpha", media, now=MORNING)
    a, b, c, ai, _idle = make_accounts(session, 5)
    session.execute(update(Account).where(Account.id == ai).values(is_ai=True))
    for account in (a, b, c, ai):
        put_une(session, account, DAY, [topic.id])
    session.commit()


def test_composers_counts_citizens_from_the_threshold(client, composing, monkeypatch):
    client.app.dependency_overrides[clock] = lambda: MORNING
    threshold(monkeypatch, 3)
    assert client.get("/api/edition/current").json()["composers"] == 3  # the AI user is not a citizen
    threshold(monkeypatch, 4)
    assert client.get("/api/edition/current").json()["composers"] is None


def test_composers_default_threshold_is_50(client, composing):
    client.app.dependency_overrides[clock] = lambda: MORNING
    assert get_settings().composers_display_threshold == 50
    assert client.get("/api/edition/current").json()["composers"] is None


def test_composers_is_null_while_the_edition_awaits_publication(client, composing, monkeypatch):
    threshold(monkeypatch, 0)
    client.app.dependency_overrides[clock] = lambda: CLOSING + timedelta(minutes=1)  # closed, not published yet
    assert client.get("/api/edition/current").json()["composers"] is None


def test_topic_articles_lists_every_article_newest_first(client, session):
    a, b = make_sources(session, "A", "B")
    topic = make_topic(session, "Alpha", [], now=NOW)
    for n, (source, hours) in enumerate([(a, 3), (b, 2), (a, 0.5)]):  # two articles from A
        make_article(session, source, f"t{n}", f"Article {n}", hours_ago=hours, now=NOW, topic_id=topic.id)
    make_article(session, b, "other", "Autre sujet", hours_ago=0.2, now=NOW)  # no topic
    session.commit()
    r = client.get(f"/api/topics/{topic.id}/articles")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=60"
    body = r.json()
    assert body["topic_id"] == topic.id
    assert [(x["name"], x["title"]) for x in body["articles"]] == [("A", "Article 2"), ("B", "Article 1"), ("A", "Article 0")]
    assert set(body["articles"][0]) == {"name", "url", "title", "published_at"}


def test_topic_articles_unknown_topic_is_404(client):
    assert client.get("/api/topics/999999/articles").status_code == 404
    assert client.get("/api/topics/0/articles").status_code == 422
