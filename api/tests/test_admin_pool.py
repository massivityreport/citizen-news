"""Back office: pool monitoring (replayed daily pools, turnover, ages, oldest topics)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.deps import clock
from app.models import Article, Topic
from app.services.admin_pool import HISTORY_DAYS, pool_report
from tests.helpers import make_sources
from tests.test_admin_articles import count_queries
from tests.test_admin_auth import PASSWORD

URL = "/api/admin/pool"
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)  # closings at 16:00 UTC (17:00 Paris, winter)


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


@pytest.fixture
def admin(client):
    assert client.post("/api/admin/login", json={"password": PASSWORD}).status_code == 200
    client.app.dependency_overrides[clock] = lambda: NOW
    return client


@pytest.fixture
def media(session):
    return make_sources(session, "A", "B", "C", "D")


_n = iter(range(10_000))


def topic(session, title, *articles):
    """A topic with articles (source, date); each article is fetched when it is dated."""
    t = Topic(title=title)
    session.add(t)
    session.flush()
    for source, when in articles:
        n = next(_n)
        session.add(Article(source_id=source.id, url=f"https://x.example/{n}", title=f"{title} {n}", published_at=when, fetched_at=when, topic_id=t.id))
    session.flush()
    return t


@pytest.fixture
def scene(session, media):
    a, b, c, d = media
    old = topic(session, "ancien relancé", (a, at(22, 10)), (b, at(22, 11)), (c, at(26, 20)), (d, at(27, 8)))
    fresh = topic(session, "frais", (a, at(27, 9)), (b, at(27, 10)))
    gone = topic(session, "parti", (a, at(25, 14)), (b, at(25, 15)), (c, at(26, 18)))  # one medium since the 26th at noon
    return old, fresh, gone


def days(report):
    return {d.edition_date: d for d in report.days}


def test_401_without_admin_session(client, logged):
    assert client.get(URL).status_code == 401
    assert logged.get(URL).status_code == 401


def test_history_turnover_and_ages(session, scene):
    old, fresh, gone = scene
    r = pool_report(session, NOW)
    by = days(r)
    assert len(r.days) == HISTORY_DAYS and r.days[-1].edition_date == "2026-11-26" and r.days[0].edition_date == "2026-11-13"
    assert (by["2026-11-22"].pool, by["2026-11-22"].entered, by["2026-11-22"].left) == (1, 1, 0)
    assert by["2026-11-22"].ages.lt_1d == 1
    assert (by["2026-11-23"].pool, by["2026-11-23"].left) == (0, 1)
    assert (by["2026-11-25"].pool, by["2026-11-25"].entered) == (1, 1)
    # the pool of the 26th starts on the 25th at noon Paris: "parti" (two media at 14:00 and 15:00 UTC) is still in
    # it; "ancien relancé" is not back yet (its 20:00 article was not fetched)
    assert (by["2026-11-26"].pool, by["2026-11-26"].stayed, by["2026-11-26"].left) == (1, 1, 0)


def test_current_pool_ages_and_oldest(session, scene):
    old, fresh, gone = scene
    r = pool_report(session, NOW)
    assert r.current_size == 2 and (r.start_hour, r.min_sources) == (12, 2)
    assert [row.bucket for row in r.by_age] == ["lt_1d", "d4_plus"]
    revived = next(row for row in r.by_age if row.bucket == "d4_plus")
    assert (revived.topics, revived.avg_articles, revived.avg_sources, revived.avg_window_articles, revived.avg_window_sources) == (1, 4, 4, 2, 2)
    assert [t.id for t in r.oldest] == [old.id, fresh.id]
    first = r.oldest[0]
    assert (first.title, first.age_hours, first.article_count, first.window_articles, first.window_sources, first.days_in_pool) == (
        "ancien relancé", 122.0, 4, 2, 2, 1,
    )
    # articles of the oldest topics: only those of the window, oldest topic first, then by date
    assert [(x.topic_id, x.media, x.date) for x in r.oldest_articles] == [
        (old.id, "C", at(26, 20)), (old.id, "D", at(27, 8)), (fresh.id, "A", at(27, 9)), (fresh.id, "B", at(27, 10)),
    ]


def test_articles_fetched_later_are_not_replayed(session, media):
    a, b, *_ = media
    t = topic(session, "en retard", (a, at(26, 13)))
    session.add(Article(source_id=b.id, url="https://x.example/late", title="tard", published_at=at(26, 14), fetched_at=at(26, 17), topic_id=t.id))
    session.flush()
    r = pool_report(session, NOW)
    assert days(r)["2026-11-26"].pool == 0  # at 16:00 only one medium was known
    assert r.current_size == 1


def test_route_and_constant_number_of_queries(admin, session, media):
    from app.db import get_engine

    a, b, c, d = media
    topic(session, "t", (a, at(27, 9)), (b, at(27, 10)))
    session.commit()
    body = admin.get(URL).json()
    assert set(body) == {"now", "start_hour", "min_sources", "current_size", "days", "by_age", "oldest", "oldest_articles"}
    assert set(body["days"][0]["ages"]) == {"lt_1d", "d1_2", "d2_4", "d4_plus"}
    small = len(count_queries(get_engine(), lambda: admin.get(URL)))
    for i in range(30):
        topic(session, f"s{i}", (a, at(13 + i % 14, 9)), (b, at(13 + i % 14, 10)), (c, at(27, 1 + i % 10)))
    session.commit()
    assert len(count_queries(get_engine(), lambda: admin.get(URL))) == small
