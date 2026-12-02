"""A citizen's own archive (GET /api/me/unes) and the date of the latest addition in GET /api/me/une."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.deps import clock
from app.models.entities import Edition, EditionTopic
from app.services import une
from tests.helpers import make_accounts, make_sources, make_topic, put_une

NOW = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)  # 11:00 Paris: the edition of the 27th is open
DAY = date(2026, 11, 27)
UNES = "/api/me/unes"
UNE = "/api/me/une"


@pytest.fixture(autouse=True)
def now(client):
    client.app.dependency_overrides[clock] = lambda: NOW


@pytest.fixture
def topics(session):
    media = make_sources(session, "A", "B")
    out = [make_topic(session, f"Sujet {i}", media, hours_ago=1 + i / 10, now=NOW) for i in range(6)]
    session.commit()
    return out


def publish(session, day, ranked, participants=3):
    """A published edition whose collective une is `ranked` (list of (topic, frozen title))."""
    edition = Edition(edition_date=day, participants=participants)
    session.add(edition)
    session.flush()
    for rank, (topic, title) in enumerate(ranked, start=1):
        session.add(EditionTopic(
            edition_id=edition.id, rank=rank, topic_id=topic.id, title=title, summary="", sources=[],
            source_count=2, article_count=2, approvals=1, proportion=0.5,
        ))
    session.flush()


def test_session_required(client):
    assert client.get(UNES).status_code == 401


def test_empty_archive(logged):
    r = logged.get(UNES)
    assert r.status_code == 200 and r.json() == {"items": [], "next_before": None}
    assert r.headers["cache-control"] == "no-store"


def test_past_unes_newest_first_with_rank_and_frozen_title(logged, session, topics):
    me = logged.account_id
    put_une(session, me, DAY - timedelta(days=2), [topics[0].id, topics[1].id])
    put_une(session, me, DAY - timedelta(days=1), [topics[2].id, topics[3].id])
    put_une(session, me, DAY, [topics[4].id])  # the open edition: not in the archive
    publish(session, DAY - timedelta(days=2), [(topics[1], "Titre figé 1"), (topics[5], "Autre")])
    publish(session, DAY - timedelta(days=1), [(topics[3], "Titre figé 3")])
    session.commit()

    body = logged.get(UNES).json()
    assert [u["edition_date"] for u in body["items"]] == ["2026-11-26", "2026-11-25"]
    latest, older = body["items"]
    assert latest["published"] is True and latest["participants"] == 3
    assert latest["topics"] == [
        {"topic_id": topics[2].id, "title": "Sujet 2", "rank": None},  # did not make it: live title
        {"topic_id": topics[3].id, "title": "Titre figé 3", "rank": 1},  # made it: the edition's frozen title
    ]
    assert older["topics"] == [
        {"topic_id": topics[0].id, "title": "Sujet 0", "rank": None},
        {"topic_id": topics[1].id, "title": "Titre figé 1", "rank": 1},
    ]
    assert body["next_before"] is None


def test_closed_unpublished_edition_is_archived_as_pending(logged, session, topics):
    logged.app.dependency_overrides[clock] = lambda: datetime(2026, 11, 27, 16, 5, tzinfo=UTC)  # closed, not published
    session.add(Edition(edition_date=DAY - timedelta(days=1), participants=1))
    put_une(session, logged.account_id, DAY, [topics[0].id])
    session.commit()
    items = logged.get(UNES).json()["items"]
    assert [(u["edition_date"], u["published"], u["participants"]) for u in items] == [("2026-11-27", False, None)]


def test_pagination_with_before(logged, session, topics):
    for n in range(1, 6):
        put_une(session, logged.account_id, DAY - timedelta(days=n), [topics[n % 6].id])
    session.commit()
    first = logged.get(UNES, params={"limit": 2}).json()
    assert [u["edition_date"] for u in first["items"]] == ["2026-11-26", "2026-11-25"]
    assert first["next_before"] == "2026-11-25"
    second = logged.get(UNES, params={"limit": 2, "before": first["next_before"]}).json()
    assert [u["edition_date"] for u in second["items"]] == ["2026-11-24", "2026-11-23"]
    third = logged.get(UNES, params={"limit": 2, "before": second["next_before"]}).json()
    assert [u["edition_date"] for u in third["items"]] == ["2026-11-22"] and third["next_before"] is None


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"before": "hier"}])
def test_invalid_parameters(logged, params):
    assert logged.get(UNES, params=params).status_code == 422


def test_private_to_the_account(logged, session, topics):
    (other,) = make_accounts(session, 1)
    put_une(session, other, DAY - timedelta(days=1), [topics[0].id])
    session.commit()
    assert logged.get(UNES).json()["items"] == []


# --- last_added_at ---


def test_last_added_at_follows_additions(logged, session, topics):
    assert logged.get(UNE).json()["last_added_at"] is None
    first = logged.put(f"{UNE}/topics/{topics[0].id}").json()["last_added_at"]
    assert first is not None
    assert logged.get(UNE).json()["last_added_at"] == first
    assert logged.delete(f"{UNE}/topics/{topics[0].id}").json()["last_added_at"] is None  # empty again


def test_last_added_at_in_the_service(session, topics):
    (account,) = make_accounts(session, 1)
    session.commit()
    assert une.current_une(session, account, NOW).last_added_at is None
    u = une.replace(session, account, [topics[0].id, topics[1].id], NOW)
    assert u.last_added_at is not None
    assert une.current_une(session, account, NOW).last_added_at == u.last_added_at
