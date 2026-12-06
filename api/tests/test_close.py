"""close_due_edition(): what is published, when, once, atomically."""

import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.deps import clock
from app.models.entities import Edition, EditionTopic, Topic
from app.services import edition_close
from app.services.edition_close import close_due_edition
from tests.helpers import make_accounts, make_article, make_sources, make_topic, put_une

DAY = date(2026, 11, 27)
CLOSING = datetime(2026, 11, 27, 16, 0, tzinfo=UTC)  # 17:00 Paris, winter


@pytest.fixture
def media(session):
    return make_sources(session, "A", "B", "C")


def topic(session, media, title="T", n=2, hours_ago=1.0, now=CLOSING):
    return make_topic(session, title, media[:n], hours_ago=hours_ago, now=now)


def previous_edition(session, day=date(2026, 11, 26)):
    session.add(Edition(edition_date=day, participants=0))
    session.commit()


def editions(session):
    session.expire_all()
    return list(session.scalars(select(Edition).order_by(Edition.edition_date)))


def two_unes(session, media, day=DAY, now=CLOSING):
    a, b = topic(session, media, "A", now=now), topic(session, media, "B", now=now)
    x, y, z = make_accounts(session, 3)
    put_une(session, x, day, [a.id, b.id])
    put_une(session, y, day, [a.id])
    session.commit()
    return a, b


def test_publishes_the_ranking_frozen(session, media):
    a, b = two_unes(session, media)
    edition = close_due_edition(session, CLOSING)
    assert (edition.edition_date, edition.participants, edition.published_at) == (DAY, 2, CLOSING)
    rows = session.scalars(select(EditionTopic).where(EditionTopic.edition_id == edition.id).order_by(EditionTopic.rank)).all()
    assert [(r.rank, r.topic_id, r.approvals, r.proportion) for r in rows] == [(1, a.id, 2, 1.0), (2, b.id, 1, 0.5)]
    assert rows[0].title == "A" and rows[0].source_count == 2 and len(rows[0].sources) == 2


def test_nothing_before_the_closing_instant(session, media):
    two_unes(session, media)
    assert close_due_edition(session, CLOSING - timedelta(seconds=1)) is None
    assert editions(session) == []
    assert close_due_edition(session, CLOSING) is not None


def test_summer_time_closes_at_15_utc(session, media):
    day = date(2026, 7, 15)
    closing = datetime(2026, 7, 15, 15, 0, tzinfo=UTC)  # 17:00 Paris (UTC+2)
    two_unes(session, media, day=day, now=closing)
    assert close_due_edition(session, datetime(2026, 7, 15, 14, 59, tzinfo=UTC)) is None
    assert close_due_edition(session, closing).edition_date == day


def test_winter_time_does_not_close_at_15_utc(session, media):
    two_unes(session, media)
    assert close_due_edition(session, datetime(2026, 11, 27, 15, 0, tzinfo=UTC)) is None


def test_idempotent(session, media):
    two_unes(session, media)
    assert close_due_edition(session, CLOSING) is not None
    assert close_due_edition(session, CLOSING + timedelta(minutes=1)) is None
    assert len(editions(session)) == 1
    assert session.scalar(select(func.count()).select_from(EditionTopic)) == 2


def test_empty_edition_is_published(session, media):
    previous_edition(session)
    topic(session, media)
    session.commit()
    edition = close_due_edition(session, CLOSING)
    assert (edition.edition_date, edition.participants) == (DAY, 0)
    assert session.scalar(select(func.count()).select_from(EditionTopic)) == 0


def test_no_ghost_edition_at_first_launch(session, media):
    topic(session, media)
    session.commit()
    assert close_due_edition(session, CLOSING) is None and editions(session) == []


def test_unpublished_topics_out_of_the_pool_do_not_count(session, media):
    previous_edition(session)
    inside, single = topic(session, media, "in"), topic(session, media, "one", n=1)
    [acct] = make_accounts(session, 1)
    put_une(session, acct, DAY, [single.id, inside.id])
    session.commit()
    edition = close_due_edition(session, CLOSING)
    assert [r.topic_id for r in session.scalars(select(EditionTopic).where(EditionTopic.edition_id == edition.id))] == [inside.id]


def test_catch_up_after_midnight_publishes_the_due_day(session, media):
    two_unes(session, media)
    late = datetime(2026, 11, 28, 0, 30, tzinfo=UTC)  # 01:30 Paris on the 28th, worker was down
    edition = close_due_edition(session, late)
    assert edition.edition_date == DAY and edition.published_at == late


def test_catch_up_publishes_each_day_with_unes_and_no_ghost_for_the_empty_ones(session, media):
    previous_edition(session, date(2026, 11, 20))
    now = datetime(2026, 11, 24, 10, 0, tzinfo=UTC)  # 21, 22, 23 are due (24 not yet)
    t = topic(session, media, now=now)
    for day in (date(2026, 11, 21), date(2026, 11, 23)):
        [acct] = make_accounts(session, 1)
        put_une(session, acct, day, [t.id])
    session.commit()
    assert close_due_edition(session, now).edition_date == date(2026, 11, 21)  # a day with unes is never skipped
    edition = close_due_edition(session, now)
    assert edition.edition_date == date(2026, 11, 23) and edition.participants == 1  # the 22nd (no une): no ghost
    assert [e.edition_date for e in editions(session)] == [date(2026, 11, 20), date(2026, 11, 21), date(2026, 11, 23)]
    assert close_due_edition(session, now) is None


def test_frozen_after_the_topic_changes_or_disappears(session, media):
    a, _ = two_unes(session, media)
    close_due_edition(session, CLOSING)
    a.title = "Autre titre"
    a.summary = "Autre résumé"
    make_article(session, media[2], "late", "Nouvel article", hours_ago=0.1, now=CLOSING, topic_id=a.id)
    session.commit()
    row = session.scalar(select(EditionTopic).where(EditionTopic.rank == 1))
    assert (row.title, row.summary, row.source_count, row.article_count) == ("A", "Résumé de A", 2, 2)
    session.execute(delete(Topic).where(Topic.id == a.id))
    session.commit()
    session.expire_all()
    row = session.scalar(select(EditionTopic).where(EditionTopic.rank == 1))
    assert row.topic_id is None and row.title == "A"


def test_two_simultaneous_closings_make_one_edition(session, media):
    two_unes(session, media)
    barrier = threading.Barrier(2)
    results = []

    def worker():
        with Session(get_engine()) as s:
            barrier.wait()
            results.append(close_due_edition(s, CLOSING))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert sorted(r is None for r in results) == [False, True]
    assert len(editions(session)) == 1
    assert session.scalar(select(func.count()).select_from(EditionTopic)) == 2


def test_unique_constraint_is_the_safety_net(session, media, monkeypatch):
    """Even if the lock and the pending check let a second closing through, the database refuses a duplicate."""
    two_unes(session, media)
    close_due_edition(session, CLOSING)
    monkeypatch.setattr(edition_close, "target_edition", lambda s, n: DAY)
    assert close_due_edition(session, CLOSING) is None
    assert len(editions(session)) == 1


def test_failure_midway_publishes_nothing(session, media, monkeypatch):
    two_unes(session, media)

    def boom(*a):
        raise RuntimeError("panne")

    monkeypatch.setattr(edition_close, "_insert_topics", boom)
    with pytest.raises(RuntimeError):
        close_due_edition(session, CLOSING)
    assert editions(session) == []
    assert session.scalar(select(func.count()).select_from(EditionTopic)) == 0
    monkeypatch.undo()
    assert close_due_edition(session, CLOSING) is not None  # the next tick publishes
    assert len(editions(session)) == 1


def test_writes_refused_after_closing_even_before_the_worker_publishes_then_the_next_day_starts_empty(session, media, logged):
    a, _ = two_unes(session, media)
    logged.app.dependency_overrides[clock] = lambda: CLOSING
    r = logged.put(f"/api/me/une/topics/{a.id}")
    assert r.status_code == 409 and "clôture" in r.json()["detail"]
    close_due_edition(session, CLOSING)
    body = logged.get("/api/me/une").json()
    assert (body["edition_date"], body["open"], body["topic_ids"]) == ("2026-11-28", True, [])
    assert logged.put(f"/api/me/une/topics/{a.id}").status_code == 200


def _hold(monkeypatch, module, name, started, release):
    """Wrap module.name so that it signals `started`, then waits for `release`, before running."""
    real = getattr(module, name)

    def wrapper(*a, **kw):
        started.set()
        assert release.wait(20)
        return real(*a, **kw)

    monkeypatch.setattr(module, name, wrapper)


def test_a_write_in_flight_at_closing_is_counted(session, media, monkeypatch):
    """The write holds the shared lock after its checks; the closing (exclusive) waits for its commit."""
    from app.services import une
    from tests.helpers import make_accounts

    t = topic(session, media)
    [acct] = make_accounts(session, 1)
    previous_edition(session)
    started, release, out = threading.Event(), threading.Event(), {}
    _hold(monkeypatch, une, "_insert", started, release)

    def write():
        with Session(get_engine()) as s:
            une.add_topic(s, acct, t.id, CLOSING - timedelta(minutes=1))

    def close():
        with Session(get_engine()) as s:
            edition = close_due_edition(s, CLOSING)
            out["edition"] = edition and edition.participants

    writer = threading.Thread(target=write)
    writer.start()
    assert started.wait(20)
    closer = threading.Thread(target=close)
    closer.start()
    closer.join(1)
    assert closer.is_alive(), "the closing must wait for the write in flight"
    release.set()
    writer.join(20)
    closer.join(20)
    assert out["edition"] == 1
    session.expire_all()
    assert session.scalar(select(EditionTopic.approvals)) == 1


def test_a_write_started_during_the_closing_goes_to_tomorrow(session, media, monkeypatch):
    from app.models.entities import Selection
    from app.services import une
    from tests.helpers import make_accounts

    t = topic(session, media)
    [acct] = make_accounts(session, 1)
    previous_edition(session)
    session.commit()
    started, release, out = threading.Event(), threading.Event(), {}
    _hold(monkeypatch, edition_close, "aggregate", started, release)

    def close():
        with Session(get_engine()) as s:
            edition = close_due_edition(s, CLOSING)
            out["edition"] = edition and edition.participants

    def write():
        with Session(get_engine()) as s:
            out["une"] = une.add_topic(s, acct, t.id, CLOSING + timedelta(seconds=1))

    closer = threading.Thread(target=close)
    closer.start()
    assert started.wait(20)
    writer = threading.Thread(target=write)
    writer.start()
    writer.join(1)
    assert writer.is_alive(), "the write must wait for the closing"
    release.set()
    closer.join(20)
    writer.join(20)
    assert out["edition"] == 0
    assert out["une"].state.edition_date == date(2026, 11, 28) and out["une"].state.open
    session.expire_all()
    assert [s.edition_date for s in session.scalars(select(Selection))] == [date(2026, 11, 28)]


# --- a stopped worker: days with unes are never skipped, empty days have no ghost edition ----------

DAY1, DAY2, DAY3 = date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26)
LATE = datetime(2026, 11, 26, 20, 0, tzinfo=UTC)  # three closings (24, 25, 26) have passed


def stopped_worker(session, media, days):
    previous_edition(session, date(2026, 11, 23))
    t = topic(session, media, "T", now=LATE)
    # covered by two media within the pool of every day (from the day before at noon to the closing)
    for day in days:
        for k, source in enumerate(media[:2]):
            make_article(session, source, f"{day}-{k}", "T", hours_ago=0, now=datetime(day.year, day.month, day.day, 9, tzinfo=UTC), topic_id=t.id)
    for day in days:
        [acct] = make_accounts(session, 1)
        put_une(session, acct, day, [t.id])
    session.commit()
    return t


def preview_ranking(client, now):
    client.app.dependency_overrides[clock] = lambda: now
    assert client.post("/api/admin/login", json={"password": __import__("tests.test_admin_auth", fromlist=["x"]).PASSWORD}).status_code == 200
    body = client.get("/api/admin/edition/preview").json()
    return body["edition_date"], body["participants"], [(t["topic_id"], t["approvals"]) for t in body["topics"]]


def test_stopped_three_days_with_unes_on_day_one_only(session, media, client):
    t = stopped_worker(session, media, [DAY1])
    assert preview_ranking(client, LATE) == ("2026-11-24", 1, [(t.id, 1)])
    first = close_due_edition(session, LATE)
    assert (first.edition_date, first.participants) == (DAY1, 1)  # the day with unes is published, not skipped
    assert preview_ranking(client, LATE) == ("2026-11-26", 0, [])  # the most recent due one, empty
    second = close_due_edition(session, LATE)
    assert (second.edition_date, second.participants) == (DAY3, 0)
    assert [e.edition_date for e in editions(session)] == [date(2026, 11, 23), DAY1, DAY3]  # no ghost for the 25th
    assert close_due_edition(session, LATE) is None


def test_unes_on_days_one_and_three_give_two_editions_in_order(session, media, client):
    t = stopped_worker(session, media, [DAY1, DAY3])
    expected = [(DAY1, "2026-11-24"), (DAY3, "2026-11-26")]
    for day, shown in expected:
        assert preview_ranking(client, LATE)[0] == shown  # the preview is what the next tick publishes
        edition = close_due_edition(session, LATE)
        assert (edition.edition_date, edition.participants) == (day, 1)
        rows = session.scalars(select(EditionTopic).where(EditionTopic.edition_id == edition.id)).all()
        assert [(r.topic_id, r.approvals) for r in rows] == [(t.id, 1)]
    assert close_due_edition(session, LATE) is None
    assert [e.edition_date for e in editions(session)] == [date(2026, 11, 23), DAY1, DAY3]


def test_unes_on_every_day_are_published_one_per_tick(session, media):
    stopped_worker(session, media, [DAY1, DAY2, DAY3])
    published = [close_due_edition(session, LATE).edition_date for _ in range(3)]
    assert published == [DAY1, DAY2, DAY3] and close_due_edition(session, LATE) is None


def test_late_closing_counts_nothing_dated_after_the_closing(session, media):
    """A worker that closes the 24th on the 26th: articles dated after the 24th closing do not count."""
    previous_edition(session, date(2026, 11, 23))
    covered = topic(session, media, "couvert à temps", now=datetime(2026, 11, 24, 15, 0, tzinfo=UTC))  # 2 media, 15:00 UTC
    late = topic(session, media, "couvert trop tard", now=datetime(2026, 11, 24, 18, 0, tzinfo=UTC))  # after the 16:00 closing
    [a, b] = make_accounts(session, 2)
    put_une(session, a, DAY1, [covered.id, late.id])
    put_une(session, b, DAY1, [late.id])
    session.commit()
    edition = close_due_edition(session, LATE)
    assert edition.edition_date == DAY1
    rows = session.scalars(select(EditionTopic).where(EditionTopic.edition_id == edition.id)).all()
    assert [(r.topic_id, r.approvals) for r in rows] == [(covered.id, 1)]
