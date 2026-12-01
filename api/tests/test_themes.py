"""Themes of the topics: config, parsing of the model answer, classification runs (fake model), retry policy,
worker switch, CLI and migration 0014."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import inspect, select

from app import cli
from app.db import get_engine
from app.models.entities import Topic
from app.services import themes as themes_service
from app.services.themes import (
    THEME_MAX_ATTEMPTS,
    THEME_MAX_CONSECUTIVE_ERRORS,
    THEME_RETRY_MINUTES,
    build_messages,
    classify_themes,
    parse_theme,
)
from config.themes import get_themes, load_themes
from tests.helpers import make_article, make_sources, make_topic

NOW = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)
KEYS = ("politique", "international", "economie", "societe", "environnement", "sciences", "culture", "sport")


class FakeModel:
    """Per topic title: a theme key is answered as {"theme": key}, any other text is answered as is.
    Raises for the titles in `fail`."""

    def __init__(self, answers=None, fail=(), default="societe"):
        self.answers, self.fail, self.default, self.calls = dict(answers or {}), set(fail), default, []

    def __call__(self, messages):
        self.calls.append(messages)
        title = messages[1]["content"].splitlines()[0].removeprefix("Sujet : ")
        if title in self.fail:
            raise RuntimeError("panne du fournisseur")
        answer = self.answers.get(title, self.default)
        return f'{{"theme": "{answer}"}}' if answer in KEYS else answer


@pytest.fixture
def media(session):
    return make_sources(session, "A", "B", "C")


def topic(session, media, title, hours_ago=1.0, **kw):
    return make_topic(session, title, media[:2], hours_ago=hours_ago, now=NOW, **kw)


def themes_of(session):
    session.expire_all()
    return {t.title: (t.theme, t.theme_attempts) for t in session.scalars(select(Topic))}


# --- Config ---


def test_the_eight_themes_in_display_order():
    themes = get_themes()
    assert themes.keys == KEYS
    assert [t.label for t in themes.themes] == [
        "Politique", "International", "Économie", "Société", "Environnement", "Sciences et tech", "Culture", "Sport",
    ]
    assert all(t.hint for t in themes.themes)


def test_theme_file_is_validated(tmp_path):
    bad = tmp_path / "themes.yaml"
    bad.write_text("themes:\n  - {key: a1, label: A, hint: x}\n  - {key: a1, label: B, hint: y}\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_themes(bad)
    bad.write_text("themes:\n  - {key: Pas-Bon, label: A, hint: x}\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_themes(bad)


# --- The model answer ---


@pytest.mark.parametrize("answer, expected", [
    ('{"theme": "sport"}', "sport"),
    ('Voici ma réponse :\n{"theme": "Politique"}', "politique"),
    ('{"theme": " culture "}', "culture"),
    ("economie", "economie"),
    ('"sciences".', "sciences"),
    ('{"theme": "faits_divers"}', None),  # not a key
    ('{"theme": 3}', None),
    ('{"thème": "sport"}', None),
    ('{"theme": "sport"', None),  # broken JSON
    ("politique et société", None),
    ("", None),
    (None, None),
])
def test_parse_theme_accepts_one_known_key_only(answer, expected):
    assert parse_theme(answer, KEYS) == expected


def test_messages_list_every_theme_and_the_article_titles():
    messages = build_messages(get_themes(), "Budget voté", ["Le budget adopté", "Vote du budget"])
    assert all(f"- {k} :" in messages[0]["content"] for k in KEYS)
    assert '{"theme": "<clé>"}' in messages[0]["content"]
    assert messages[1]["content"] == "Sujet : Budget voté\nTitres des articles :\n- Le budget adopté\n- Vote du budget"


# --- Classification runs ---


def test_classifies_unclassified_pool_topics_only(session, media):
    topic(session, media, "Budget voté", theme=None)
    topic(session, media, "Match nul", theme=None)
    topic(session, media, "Déjà classé", theme="culture")
    make_topic(session, "Un seul média", media[:1], hours_ago=1, now=NOW)  # not in the pool
    topic(session, media, "Trop vieux", hours_ago=30)  # not in the pool
    session.commit()
    model = FakeModel({"Budget voté": "politique", "Match nul": "sport"})
    report = classify_themes(session, NOW, model)
    assert sorted(report.classified.values()) == ["politique", "sport"]
    assert len(model.calls) == 2 and not report.failed
    got = themes_of(session)
    assert got["Budget voté"] == ("politique", 0) and got["Match nul"] == ("sport", 0)
    assert got["Déjà classé"] == ("culture", 0) and got["Un seul média"] == (None, 0) and got["Trop vieux"] == (None, 0)
    # nothing left to do: no call at all
    assert classify_themes(session, NOW, model).classified == {} and len(model.calls) == 2


def test_model_sees_the_title_and_distinct_article_titles(session, media):
    t = topic(session, media, "Grève SNCF")
    make_article(session, media[2], "extra", "Grève SNCF (A)", hours_ago=0.5, now=NOW, topic_id=t.id)  # duplicate title
    session.commit()
    model = FakeModel()
    classify_themes(session, NOW, model)
    user = model.calls[0][1]["content"]
    assert user.startswith("Sujet : Grève SNCF\nTitres des articles :\n")
    assert user.count("- Grève SNCF (A)") == 1 and "- Grève SNCF (B)" in user


def test_invalid_answer_leaves_the_topic_unclassified_and_counts_an_attempt(session, media):
    topic(session, media, "Flou")
    session.commit()
    report = classify_themes(session, NOW, FakeModel({"Flou": "Je ne sais pas"}))
    assert report.failed and not report.classified
    assert themes_of(session)["Flou"] == (None, 1)


def test_failure_is_retried_after_the_cooldown_then_given_up(session, media):
    topic(session, media, "Panne")
    session.commit()
    failing = FakeModel(fail={"Panne"})
    at = NOW
    classify_themes(session, at, failing)
    assert themes_of(session)["Panne"] == (None, 1)
    # inside the cooldown: not retried
    classify_themes(session, at + timedelta(minutes=THEME_RETRY_MINUTES - 1), failing)
    assert len(failing.calls) == 1
    # after the cooldown: retried, and it succeeds
    later = at + timedelta(minutes=THEME_RETRY_MINUTES)
    assert classify_themes(session, later, FakeModel({"Panne": "economie"})).classified
    assert themes_of(session)["Panne"] == ("economie", 1)


def test_gives_up_after_the_maximum_attempts(session, media):
    topic(session, media, "Insoluble", hours_ago=0.1)
    session.commit()
    model = FakeModel({"Insoluble": "politique et société"})
    at = NOW
    for _ in range(THEME_MAX_ATTEMPTS + 2):
        classify_themes(session, at, model)
        at += timedelta(minutes=THEME_RETRY_MINUTES)
    assert len(model.calls) == THEME_MAX_ATTEMPTS
    assert themes_of(session)["Insoluble"] == (None, THEME_MAX_ATTEMPTS)
    # the backfill command ignores the limit (e.g. after fixing the configuration)
    assert classify_themes(session, at, FakeModel({"Insoluble": "societe"}), force=True).classified
    assert themes_of(session)["Insoluble"][0] == "societe"


def test_repeated_provider_errors_stop_the_run_without_charging_the_others(session, media):
    titles = [f"Sujet {i}" for i in range(THEME_MAX_CONSECUTIVE_ERRORS + 3)]
    for i, title in enumerate(titles):
        topic(session, media, title, hours_ago=1 + i / 10)  # most recent first: Sujet 0, Sujet 1...
    session.commit()
    report = classify_themes(session, NOW, FakeModel(fail=set(titles)))
    assert report.stopped and len(report.failed) == THEME_MAX_CONSECUTIVE_ERRORS
    got = themes_of(session)
    assert [got[t][1] for t in titles] == [1] * THEME_MAX_CONSECUTIVE_ERRORS + [0] * 3


def test_one_failure_does_not_stop_the_others(session, media):
    topic(session, media, "KO", hours_ago=1)
    topic(session, media, "OK", hours_ago=2)
    session.commit()
    report = classify_themes(session, NOW, FakeModel({"OK": "sport"}, fail={"KO"}))
    assert not report.stopped and len(report.failed) == 1 and list(report.classified.values()) == ["sport"]


def test_batch_limit_takes_the_most_recent_first(session, media):
    for i in range(5):
        topic(session, media, f"T{i}", hours_ago=1 + i)
    session.commit()
    model = FakeModel()
    report = classify_themes(session, NOW, model, limit=2)
    assert len(report.classified) == 2
    got = themes_of(session)
    assert [got[f"T{i}"][0] for i in range(5)] == ["societe", "societe", None, None, None]


def test_a_theme_set_meanwhile_is_not_overwritten(session, media, monkeypatch):
    t = topic(session, media, "Course")
    session.commit()

    def model(messages):  # another run classifies the topic during the model call
        with get_engine().begin() as conn:
            conn.execute(Topic.__table__.update().where(Topic.__table__.c.id == t.id).values(theme="sport"))
        return '{"theme": "culture"}'

    classify_themes(session, NOW, model)
    assert themes_of(session)["Course"][0] == "sport"


def test_no_transaction_is_open_during_the_model_call(session, media):
    topic(session, media, "Calme")
    session.commit()
    seen = []
    classify_themes(session, NOW, lambda m: (seen.append(session.in_transaction()), '{"theme": "sport"}')[1])
    assert seen == [False]


# --- Worker and CLI ---


def test_worker_starts_the_themes_tick_only_when_enabled(monkeypatch):
    for enabled in (False, True):
        monkeypatch.setenv("THEMES_ENABLED", "true" if enabled else "false")
        cli.get_settings.cache_clear()
        stop = threading.Event()
        seen = set()
        ticked = threading.Event()
        monkeypatch.setattr(cli, "run_close", lambda: None)
        monkeypatch.setattr(cli, "run_themes", lambda: (seen.add(threading.current_thread().name), ticked.set()))

        def refresh():
            ticked.wait(0.5 if not enabled else 10)
            stop.set()

        monkeypatch.setattr(cli, "run_refresh", refresh)
        cli.run_worker(0.0001, stop)
        assert seen == ({"themes-tick"} if enabled else set())
    cli.get_settings.cache_clear()


def test_themes_loop_survives_errors(monkeypatch):
    stop = threading.Event()
    calls = []

    def boom():
        calls.append(1)
        if len(calls) == 2:
            stop.set()
        raise RuntimeError("panne")

    monkeypatch.setattr(cli, "run_themes", boom)
    assert cli.run_themes_loop(stop, interval_seconds=0) == 0
    assert len(calls) == 2


def test_classify_themes_command_forces_and_limits(monkeypatch):
    got = {}
    monkeypatch.setattr(cli, "run_themes", lambda limit, force: got.update(limit=limit, force=force) or 0)
    assert cli.main(["classify-themes", "--limit", "7"]) == 0
    assert got == {"limit": 7, "force": True}
    with pytest.raises(SystemExit):
        cli.main(["classify-themes", "--limit", "0"])


def test_run_themes_reports_failures_in_the_exit_code(session, media, monkeypatch):
    topic(session, media, "Sujet")
    session.commit()
    monkeypatch.setattr(themes_service, "litellm_completer", lambda **_: FakeModel({"Sujet": "nimporte"}))
    assert cli.run_themes(now=NOW) == 1
    monkeypatch.setattr(themes_service, "litellm_completer", lambda **_: FakeModel({"Sujet": "sport"}))
    assert cli.run_themes(now=NOW, force=True) == 0


# --- Migration 0014 ---


def _columns():
    return {c["name"] for c in inspect(get_engine()).get_columns("topics")}


def test_migration_0014_adds_and_removes_the_theme_columns(session):
    session.rollback()
    session.close()
    cfg = Config("alembic.ini")
    try:
        command.downgrade(cfg, "0013")
        assert not {"theme", "theme_attempts", "theme_checked_at"} & _columns()
        with get_engine().begin() as c:
            c.exec_driver_sql("INSERT INTO topics (title) VALUES ('Avant 0014')")
        command.upgrade(cfg, "0014")
        assert {"theme", "theme_attempts", "theme_checked_at"} <= _columns()
        with get_engine().connect() as c:
            assert c.exec_driver_sql("SELECT theme, theme_attempts, theme_checked_at FROM topics").all() == [(None, 0, None)]
    finally:
        command.upgrade(cfg, "head")
