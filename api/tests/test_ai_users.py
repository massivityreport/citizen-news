"""AI users: personas, daily composition (fake model), counting at the closing, public page, no login."""

import json
import re
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.deps import clock
from app.models.entities import Account, Edition, Selection
from app.services import ai_users
from app.services.ai_users import compose_ai_unes, load_personas, parse_choices
from app.services.edition_close import close_due_edition
from tests.helpers import ask, make_accounts, make_sources, make_topic, put_une

DAY = date(2026, 11, 27)
CLOSING = datetime(2026, 11, 27, 16, 0, tzinfo=UTC)  # 17:00 Paris, winter
DUE = CLOSING - timedelta(minutes=30)  # inside the default 60 min lead
EARLY = CLOSING - timedelta(hours=3)


@pytest.fixture
def pool(session):
    media = make_sources(session, "A", "B", "C")
    topics = [make_topic(session, f"Sujet {i}", media[: 2 + i % 2], hours_ago=5, now=CLOSING) for i in range(12)]
    session.commit()
    return [t.id for t in topics]


class FakeModel:
    """Picks the first `n` topics of the list it is shown, plus an unknown id (must be ignored)."""

    def __init__(self, n=3, fail_for=()):
        self.n, self.fail_for, self.calls = n, set(fail_for), []

    def __call__(self, messages):
        self.calls.append(messages)
        if any(f"(cluster {k}," in messages[0]["content"] for k in self.fail_for):
            raise RuntimeError("panne du fournisseur")
        ids = [int(i) for i in re.findall(r"- id (\d+)", messages[1]["content"])][: self.n]
        return "Voici :\n" + json.dumps({"choix": [{"id": i, "raison": f"Raison {i}"} for i in ids + [999999]]})


def ai_selections(session):
    session.expire_all()
    return session.execute(
        select(Account.persona_key, Selection.topic_id, Selection.reason)
        .join(Account, Account.id == Selection.account_id)
        .where(Account.is_ai, Selection.edition_date == DAY)
    ).all()


def test_personas_file_has_the_16_clusters_with_their_source():
    personas = load_personas()
    assert [p.number for p in personas.personas] == list(range(1, 17))
    assert len({p.key for p in personas.personas}) == 16
    assert personas.source_url.startswith("https://cluster17.com/")
    for p in personas.personas:
        assert p.url.startswith("https://cluster17.com/les-clusters/") and p.portrait
        assert p.display_name.startswith("Utilisateur IA · Cluster ") and "Cluster17" in p.display_name
        assert p.email.endswith(".invalid")


def test_parse_choices_keeps_known_ids_once_and_at_most_ten():
    allowed = set(range(1, 30))
    text = json.dumps({"choix": [{"id": i, "raison": "  une   raison "} for i in [1, 1, 99, "2", None, *range(3, 20)]]})
    picks = parse_choices("```json\n" + text + "\n```", allowed)
    assert [t for t, _ in picks] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert picks[0][1] == "une raison"
    assert parse_choices("pas de JSON", allowed) == []
    assert parse_choices('{"choix": "nope"}', allowed) == []
    assert parse_choices("{cassé", allowed) == []


def test_nothing_before_the_lead_time(session, pool):
    model = FakeModel()
    report = compose_ai_unes(session, EARLY, model)
    assert report.skipped == "trop tôt" and model.calls == []
    assert ai_selections(session) == []


def test_force_composes_early_while_the_edition_is_open(session, pool):
    report = compose_ai_unes(session, EARLY, FakeModel(), force=True)
    assert len(report.composed) == 16


def test_composes_every_persona_once_with_reasons(session, pool):
    model = FakeModel()
    report = compose_ai_unes(session, DUE, model)
    assert len(report.composed) == 16 and report.failed == []
    rows = ai_selections(session)
    assert len(rows) == 16 * 3  # the unknown id was dropped
    assert all(topic_id in pool and reason == f"Raison {topic_id}" for _, topic_id, reason in rows)
    accounts = session.scalars(select(Account).where(Account.is_ai)).all()
    assert len(accounts) == 16 and all(a.display_name.startswith("Utilisateur IA") for a in accounts)

    again = FakeModel()
    report = compose_ai_unes(session, DUE + timedelta(minutes=5), again)
    assert report.composed == [] and report.already == 16 and again.calls == []
    assert len(ai_selections(session)) == 16 * 3


def test_a_failing_persona_does_not_stop_the_others_and_is_retried(session, pool):
    report = compose_ai_unes(session, DUE, FakeModel(fail_for=[3]))
    assert report.failed == ["cluster-03"] and len(report.composed) == 15
    retry = FakeModel()
    report = compose_ai_unes(session, DUE + timedelta(minutes=5), retry)
    assert report.composed == ["cluster-03"] and len(retry.calls) == 1


def test_empty_answer_counts_as_a_failure(session, pool):
    report = compose_ai_unes(session, DUE, lambda messages: "Je ne sais pas.")
    assert len(report.failed) == 16 and ai_selections(session) == []


def test_closed_edition_is_left_alone(session, pool):
    session.add(Edition(edition_date=DAY - timedelta(days=1), participants=0))
    session.commit()
    report = compose_ai_unes(session, CLOSING + timedelta(seconds=30), FakeModel())  # due, not yet published
    assert report.skipped == "édition fermée"


def test_ai_users_count_at_the_closing_and_are_reported(session, pool, client):
    compose_ai_unes(session, DUE, FakeModel(n=2))
    (citizen,) = make_accounts(session, 1)
    put_une(session, citizen, DAY, [pool[5]])
    session.commit()
    close_due_edition(session, CLOSING + timedelta(minutes=1))
    edition = session.scalar(select(Edition).where(Edition.edition_date == DAY))
    assert (edition.participants, edition.ai_participants) == (17, 16)

    body = client.get(f"/api/editions/{DAY}").json()
    assert (body["participants"], body["ai_participants"]) == (17, 16)
    assert body["topics"][0]["approvals"] == 16
    assert client.get("/api/editions").json()["items"][0]["ai_participants"] == 16


def test_public_page_shows_the_published_picks_only(session, pool, client):
    client.app.dependency_overrides[clock] = lambda: DUE
    body = client.get("/api/ia").json()
    assert body["source"]["name"] == "Cluster17" and body["edition_date"] is None
    assert len(body["users"]) == 16 and body["users"][0]["picks"] == [] and not body["users"][0]["composed_today"]

    compose_ai_unes(session, DUE, FakeModel(n=2))
    body = client.get("/api/ia").json()
    assert body["users"][0]["composed_today"] and body["users"][0]["picks"] == []  # hidden until the closing

    close_due_edition(session, CLOSING + timedelta(minutes=1))
    client.app.dependency_overrides[clock] = lambda: CLOSING + timedelta(minutes=2)
    body = client.get("/api/ia").json()
    assert body["edition_date"] == DAY.isoformat()
    assert body["current_edition_date"] == (DAY + timedelta(days=1)).isoformat()
    user = body["users"][0]
    assert user["display_name"] == "Utilisateur IA · Cluster 1 « Les Multiculturalistes » (inspiré par Cluster17)"
    assert not user["composed_today"]
    assert [p["reason"] for p in user["picks"]] == [f"Raison {p['topic_id']}" for p in user["picks"]]
    assert {p["rank"] for p in user["picks"]} <= {1, 2}


def test_nobody_can_log_in_as_an_ai_user(session, api, mails):
    ai_users.sync_accounts(session)
    session.commit()
    email = load_personas().personas[0].email
    assert ask(api, email).status_code == 202
    response = api.post("/api/auth/verify", json={"token": mails.last_token()})
    assert response.status_code == 400 and "cn_session" not in response.cookies
    assert session.scalar(select(func.count(Account.id))) == 16
