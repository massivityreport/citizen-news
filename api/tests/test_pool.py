"""GET /api/topics/pool: eligibility, tabs, seed, cap, constant query count, no approval counters."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import event

from app.db import get_engine
from app.deps import clock
from app.models.entities import Article, Edition, Selection, Topic
from app.services.pool import eligible_pool, pool_start, random_key
from config.settings import get_settings
from tests.helpers import make_article, make_sources, make_topic

NOW = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)  # 11:00 Paris, winter: closes 16:00 UTC
DAY = date(2026, 11, 27)
START = datetime(2026, 11, 26, 11, 0, tzinfo=UTC)  # pool of the 27th: from the 26th at 12:00 Paris
SEED = "graine-0001"


@pytest.fixture
def pooled(client):
    client.app.dependency_overrides[clock] = lambda: NOW
    return client


@pytest.fixture
def media(session):
    return make_sources(session, "A", "B", "C", "D", "E")


def pool(client, **params):
    params.setdefault("seed", SEED)
    return client.get("/api/topics/pool", params=params)


def ids(response):
    return [i["id"] for i in response.json()["items"]]


def test_envelope_and_headers(pooled, session, media):
    make_topic(session, "T", media[:2], hours_ago=2, now=NOW)
    session.commit()
    r = pool(pooled)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert (body["edition_date"], body["closes_at"], body["open"], body["total"]) == ("2026-11-27", "2026-11-27T16:00:00Z", True, 1)
    assert set(body["items"][0]) == {"id", "title", "summary", "sources", "article_count", "source_count", "first_seen_at", "updated_at", "image_url", "theme"}
    assert body["items"][0]["theme"] is None and body["themes"] == []


def test_pool_is_public_and_empty_pool_is_fine(pooled):
    r = pool(pooled)
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0


def test_eligibility_from_noon_the_day_before_and_two_distinct_media(pooled, session, media):
    a, b, c, d, _ = media
    fresh = make_topic(session, "frais", [a, b], hours_ago=23, now=NOW)  # the 26th at 11:00 UTC = 12:00 Paris: in
    old = make_topic(session, "vieux", [a, b], hours_ago=23 + 1 / 60, now=NOW)  # 11:59 Paris: before the start
    mono = make_topic(session, "un seul média", [a], hours_ago=1, now=NOW)
    make_article(session, a, "bis", "Encore un", hours_ago=2, now=NOW, topic_id=mono.id)  # 2 articles, 1 medium
    # the media count only since the start: one outlet still following an older story is not enough...
    followed = make_topic(session, "suivi par un seul", [a, b], hours_ago=30, now=NOW)
    make_article(session, c, "frais", "Récent", hours_ago=1, now=NOW, topic_id=followed.id)
    make_article(session, c, "frais2", "Encore", hours_ago=2, now=NOW, topic_id=followed.id)
    # ...two media since the start bring it back, whatever its age
    revived = make_topic(session, "relancé", [a, b], hours_ago=30, now=NOW)
    make_article(session, c, "r1", "Rebond", hours_ago=1, now=NOW, topic_id=revived.id)
    make_article(session, d, "r2", "Rebond aussi", hours_ago=20, now=NOW, topic_id=revived.id)
    session.commit()
    assert set(ids(pool(pooled))) == {fresh.id, revived.id}
    # the card still counts all the topic's articles and media
    card = next(i for i in pool(pooled).json()["items"] if i["id"] == revived.id)
    assert (card["article_count"], card["source_count"]) == (4, 4)


def test_article_without_published_at_uses_fetched_at(pooled, session, media):
    t = Topic(title="sans date")
    session.add(t)
    session.flush()
    for s in media[:2]:
        session.add(Article(source_id=s.id, url=f"https://x/{s.id}", title="x", published_at=None, fetched_at=NOW - timedelta(hours=2), topic_id=t.id))
    session.commit()
    assert ids(pool(pooled)) == [t.id]


def test_recent_tab_orders_by_updated_at_then_id_desc(pooled, session, media):
    old = make_topic(session, "old", media[:2], hours_ago=10, now=NOW)
    t1 = make_topic(session, "t1", media[:2], hours_ago=3, now=NOW)
    t2 = make_topic(session, "t2", media[:2], hours_ago=3, now=NOW)
    new = make_topic(session, "new", media[:2], hours_ago=1, now=NOW)
    t1.updated_at = t2.updated_at = NOW - timedelta(hours=3)
    session.commit()
    assert ids(pool(pooled, tab="recent")) == [new.id, t2.id, t1.id, old.id]


def test_theme_tab_keeps_classified_topics_in_recent_order(pooled, session, media):
    old_pol = make_topic(session, "pol ancien", media[:2], hours_ago=5, now=NOW, theme="politique")
    sport = make_topic(session, "sport", media[:3], hours_ago=3, now=NOW, theme="sport")
    new_pol = make_topic(session, "pol récent", media[:2], hours_ago=1, now=NOW, theme="politique")
    unclassified = make_topic(session, "sans thème", media[:2], hours_ago=0.5, now=NOW)
    removed = make_topic(session, "thème retiré", media[:2], hours_ago=0.5, now=NOW, theme="ancien_theme")
    session.commit()
    r = pool(pooled, tab="theme")
    assert ids(r) == [new_pol.id, sport.id, old_pol.id] and r.json()["total"] == 3
    assert unclassified.id not in ids(r) and removed.id not in ids(r)
    r = pool(pooled, tab="theme", theme="politique")
    assert ids(r) == [new_pol.id, old_pol.id] and r.json()["total"] == 2
    assert {i["id"]: i["theme"] for i in r.json()["items"]} == {new_pol.id: "politique", old_pol.id: "politique"}
    assert ids(pool(pooled, tab="theme", theme="culture")) == []


def test_theme_counts_cover_the_whole_pool_in_config_order_whatever_the_tab(pooled, session, media):
    make_topic(session, "s1", media[:2], hours_ago=1, now=NOW, theme="sport")
    make_topic(session, "s2", media[:2], hours_ago=1, now=NOW, theme="sport")
    make_topic(session, "p", media[:2], hours_ago=1, now=NOW, theme="politique")
    make_topic(session, "x", media[:2], hours_ago=1, now=NOW)  # unclassified: not counted
    make_topic(session, "hors bassin", media[:2], hours_ago=30, now=NOW, theme="culture")  # out of the pool
    make_topic(session, "retiré", media[:2], hours_ago=1, now=NOW, theme="ancien_theme")  # not in themes.yaml
    session.commit()
    expected = [{"key": "politique", "label": "Politique", "count": 1}, {"key": "sport", "label": "Sport", "count": 2}]
    for params in ({}, {"tab": "recent"}, {"tab": "theme"}, {"tab": "theme", "theme": "sport"}):
        assert pool(pooled, **params).json()["themes"] == expected
    # a theme key that left themes.yaml reads as unclassified on the cards too
    cards = {i["title"]: i["theme"] for i in pool(pooled, tab="recent").json()["items"]}
    assert cards["retiré"] is None and cards["s1"] == "sport" and cards["x"] is None


def test_random_tab_is_stable_per_seed_and_differs_between_seeds(pooled, session, media):
    topics = [make_topic(session, f"t{i}", media[:2], hours_ago=1 + i / 10, now=NOW) for i in range(12)]
    session.commit()
    first = ids(pool(pooled, seed="graine-AAAA"))
    assert first == ids(pool(pooled, seed="graine-AAAA"))
    assert first == sorted((t.id for t in topics), key=lambda i: random_key("graine-AAAA", i))
    assert first != ids(pool(pooled, seed="graine-BBBB"))
    assert sorted(first) == sorted(t.id for t in topics)
    # random is the default tab
    assert ids(pooled.get("/api/topics/pool", params={"seed": "graine-AAAA"})) == first


def test_random_order_ignores_freshness_and_coverage(pooled, session, media):
    # No weighting: the order only depends on seed and id, whatever the topic looks like.
    a = make_topic(session, "a", media[:2], hours_ago=20, now=NOW)
    b = make_topic(session, "b", media, hours_ago=1, now=NOW)
    session.commit()
    expected = sorted([a.id, b.id], key=lambda i: random_key(SEED, i))
    assert ids(pool(pooled)) == expected


@pytest.mark.parametrize("params", [
    {"tab": "random"},  # seed missing
    {"tab": "random", "seed": "court"},
    {"tab": "random", "seed": "x" * 65},
    {"tab": "random", "seed": "avec espace!"},
    {"tab": "recent", "seed": "bad seed!!"},
    {"tab": "inconnu", "seed": SEED},
    {"tab": "radar"},  # replaced by "theme"
    {"tab": "theme", "theme": "inconnu"},
    {"tab": "recent", "theme": "sport"},  # theme only with the theme tab
    {"tab": "theme", "theme": "x" * 31},
])
def test_invalid_parameters_are_422(pooled, params):
    r = pooled.get("/api/topics/pool", params=params)
    assert r.status_code == 422 and "detail" in r.json()


def test_seed_is_optional_for_recent_and_theme(pooled):
    assert pooled.get("/api/topics/pool", params={"tab": "recent"}).status_code == 200
    assert pooled.get("/api/topics/pool", params={"tab": "theme"}).status_code == 200
    assert pooled.get("/api/topics/pool", params={"tab": "theme", "theme": "sport"}).status_code == 200


def test_cap_300_but_total_counts_everything(pooled, session, media):
    for i in range(305):
        t = Topic(title=f"t{i}", summary="", first_seen_at=NOW, updated_at=NOW - timedelta(hours=2))
        session.add(t)
        session.flush()
        session.add_all([Article(source_id=s.id, url=f"https://x/{i}/{s.id}", title="x", published_at=NOW - timedelta(hours=2), topic_id=t.id) for s in media[:2]])
    session.commit()
    body = pool(pooled).json()
    assert body["total"] == 305 and len(body["items"]) == 300


def test_closed_pool_still_served_with_open_false(client, session, media):
    client.app.dependency_overrides[clock] = lambda: datetime(2026, 11, 27, 16, 5, tzinfo=UTC)
    make_topic(session, "T", media[:2], hours_ago=1, now=NOW)
    session.add(Edition(edition_date=datetime(2026, 11, 26).date(), participants=0))  # a site in operation
    session.commit()
    body = pool(client).json()
    assert (body["edition_date"], body["open"], len(body["items"])) == ("2026-11-27", False, 1)
    session.add(Edition(edition_date=datetime(2026, 11, 27).date(), participants=0))
    session.commit()
    body = pool(client).json()
    assert (body["edition_date"], body["closes_at"], body["open"]) == ("2026-11-28", "2026-11-28T16:00:00Z", True)


def test_no_approval_or_score_anywhere_in_the_response(pooled, session, media, logged):
    # Even with accounts having these topics in their une, nothing about it leaks.
    t = make_topic(session, "T", media[:2], hours_ago=1, now=NOW, theme="societe")
    session.commit()
    session.add(Selection(account_id=logged.account_id, edition_date=datetime(2026, 11, 27).date(), topic_id=t.id))
    session.commit()
    top = {"edition_date", "closes_at", "open", "total", "items", "themes"}
    card = {"id", "title", "summary", "sources", "article_count", "source_count", "first_seen_at", "updated_at", "image_url", "theme"}
    source = {"name", "url", "title", "published_at"}
    for tab in ("random", "recent", "theme"):
        body = pool(pooled, tab=tab).json()
        assert set(body) == top and body["items"]
        assert all(set(t) == {"key", "label", "count"} for t in body["themes"])
        for item in body["items"]:
            assert set(item) == card
            assert all(set(src) == source for src in item["sources"])
        text = pool(pooled, tab=tab).text.lower()
        assert not any(word in text for word in ("approval", "approbation", "score", "proportion"))


def query_count(client, **params):
    n = []
    engine = get_engine()
    listener = lambda *a, **k: n.append(1)
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert pool(client, **params).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    return len(n)


def test_query_count_is_constant_whatever_the_number_of_topics(pooled, session, media):
    make_topic(session, "T0", media[:2], hours_ago=1, now=NOW, theme="sport")
    session.commit()
    few = {tab: query_count(pooled, tab=tab) for tab in ("random", "recent", "theme")}
    themes = ("politique", "sport", None, "culture")
    for i in range(1, 40):
        make_topic(session, f"T{i}", media[: 2 + i % 3], hours_ago=1 + i / 10, now=NOW, theme=themes[i % 4])
    session.commit()
    many = {tab: query_count(pooled, tab=tab) for tab in ("random", "recent", "theme")}
    assert few == many
    assert max(many.values()) <= 6


def test_eligible_pool_single_aggregated_query_and_topic_filter(session, media):
    a = make_topic(session, "a", media[:2], hours_ago=1, now=NOW)
    b = make_topic(session, "b", media[:2], hours_ago=1, now=NOW)
    session.commit()
    a_id, b_id = a.id, b.id
    n = []
    listener = lambda *args, **kw: n.append(1)
    event.listen(get_engine(), "before_cursor_execute", listener)
    try:
        assert {e.topic_id for e in eligible_pool(session, NOW, edition_date=DAY)} == {a_id, b_id}
        assert {e.topic_id for e in eligible_pool(session, NOW, topic_ids=[b_id, 999], edition_date=DAY)} == {b_id}
    finally:
        event.remove(get_engine(), "before_cursor_execute", listener)
    assert len(n) == 2


def test_future_dated_articles_do_not_keep_a_topic_in_the_pool(pooled, session, media):
    stale = make_topic(session, "vieux", media[:2], hours_ago=30, now=NOW)
    make_article(session, media[2], "futur", "Date folle", hours_ago=-72, now=NOW, topic_id=stale.id)  # 3 days ahead
    make_article(session, media[3], "futur2", "Date folle aussi", hours_ago=-72, now=NOW, topic_id=stale.id)
    ok = make_topic(session, "ok", media[:2], hours_ago=30, now=NOW)
    make_article(session, media[2], "bientot", "Horloge en avance", hours_ago=-0.5, now=NOW, topic_id=ok.id)  # within 1 h: counted
    make_article(session, media[3], "bientot2", "Horloge en avance", hours_ago=-0.9, now=NOW, topic_id=ok.id)
    session.commit()
    assert ids(pool(pooled)) == [ok.id]


# --- fixed start: nothing leaves during the day, the pool restarts with the next edition --------------------


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def covered(session, media, title, *dates):
    """A topic with one article per (medium, date)."""
    t = make_topic(session, title, [], now=NOW)
    for k, (source, when) in enumerate(zip(media, dates)):
        make_article(session, source, f"{title}-{k}", title, hours_ago=0, now=when, topic_id=t.id)
    session.commit()
    return t


def in_pool(session, edition, when):
    return {e.topic_id for e in eligible_pool(session, when, edition_date=edition)}


def test_a_topic_never_leaves_the_pool_while_the_une_is_composed(session, media):
    t = covered(session, media, "midi et demi", at(26, 11, 30), at(26, 11, 45))  # 12:30 and 12:45 Paris
    # from the opening of the edition of the 27th (the 26th at 17:00 Paris) to its closing, hour by hour
    for hours in range(0, 24):
        assert t.id in in_pool(session, DAY, at(26, 16) + timedelta(hours=hours)), hours
    # a sliding 24 h window would have dropped it on the 27th at 12:45 Paris


def test_the_pool_restarts_with_the_next_edition(session, media):
    morning = covered(session, media, "matin", at(27, 8), at(27, 9))  # 9:00 and 10:00 Paris
    afternoon = covered(session, media, "après-midi", at(27, 12), at(27, 13))
    after_closing = at(27, 16, 30)
    assert {morning.id, afternoon.id} <= in_pool(session, DAY, at(27, 15))
    # the edition of the 28th starts on the 27th at noon Paris: the morning topic is not in it
    assert in_pool(session, date(2026, 11, 28), after_closing) == {afternoon.id}


def test_nothing_dated_after_the_closing_counts_for_that_edition(session, media):
    a, b, *_ = media
    t = covered(session, [a, b], "tardif", at(27, 15), at(27, 16, 30))  # the second medium after the 16:00 UTC closing
    late_worker = at(28, 9)
    assert t.id not in in_pool(session, DAY, late_worker)
    assert t.id in in_pool(session, date(2026, 11, 28), late_worker)


@pytest.mark.parametrize(
    ("edition", "expected"),
    [
        (date(2027, 3, 28), datetime(2027, 3, 27, 11, 0, tzinfo=UTC)),  # starts on the 27th, winter time (UTC+1)
        (date(2027, 3, 29), datetime(2027, 3, 28, 10, 0, tzinfo=UTC)),  # starts on the 28th, summer time (UTC+2)
        (date(2026, 10, 25), datetime(2026, 10, 24, 10, 0, tzinfo=UTC)),  # starts on the 24th, summer time
        (date(2026, 10, 26), datetime(2026, 10, 25, 11, 0, tzinfo=UTC)),  # starts on the 25th, winter time
    ],
)
def test_pool_start_is_noon_paris_time_across_daylight_saving(edition, expected):
    assert pool_start(edition) == expected


def test_pool_start_hour_is_configurable_and_validated(monkeypatch):
    monkeypatch.setenv("POOL_START_HOUR", "8")
    get_settings.cache_clear()
    try:
        assert pool_start(DAY) == datetime(2026, 11, 26, 7, 0, tzinfo=UTC)
        monkeypatch.setenv("POOL_START_HOUR", "24")
        get_settings.cache_clear()
        with pytest.raises(ValueError):
            get_settings()
    finally:
        monkeypatch.delenv("POOL_START_HOUR")
        get_settings.cache_clear()
