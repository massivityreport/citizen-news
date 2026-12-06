"""Themes of the topics ("Par thème" tab): one key of config/themes.yaml per topic, chosen by the model.

- Model: the same LiteLLM configuration as the AI users (AI_MODEL, AI_API_BASE, provider key, AI_TIMEOUT_SECONDS),
  called with temperature 0. Input: the topic title and the titles of its articles; expected answer: {"theme": "<key>"}.
  Anything that is not one of the keys leaves the topic unclassified.
- Which topics: only those of the daily pool (`eligible_pool`), unclassified, most recent first, at most
  THEME_BATCH per run. A topic is classified once: it keeps its theme when it later gains articles.
- When: a worker thread (THEMES_ENABLED, see cli.py), every few minutes, apart from the ingestion and the closing.
- Failures (provider error, invalid answer): the topic stays NULL and is retried after THEME_RETRY_MINUTES, at most
  THEME_MAX_ATTEMPTS times. After THEME_MAX_CONSECUTIVE_ERRORS provider errors in a row the run stops (provider down,
  missing key): the remaining topics are not charged an attempt. `python -m app.cli classify-themes` ignores the
  cooldown and the attempt limit (backfill, or after fixing the configuration).
- The model calls happen OUTSIDE any transaction; each answer is written in its own short transaction.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models.entities import Article, Topic
from app.services.ai_users import Completer, Messages, litellm_completer
from app.services.edition_calendar import composing_edition
from app.services.pool import eligible_pool
from config.themes import ThemeList, get_themes

log = logging.getLogger(__name__)

THEME_BATCH = 40
THEME_RETRY_MINUTES = 30
THEME_MAX_ATTEMPTS = 5
THEME_MAX_CONSECUTIVE_ERRORS = 3
ARTICLE_TITLES = 8

SYSTEM = """Tu classes des sujets d'actualité, tirés de médias français, par thème. Thèmes possibles (clé : ce qu'il \
contient) :
{themes}

Choisis le thème principal du sujet, un seul, d'après son titre et les titres des articles qui en parlent.
Réponds uniquement par un objet JSON, sans texte autour : {{"theme": "<clé>"}}
Utilise seulement une clé de la liste."""


def build_messages(themes: ThemeList, title: str, article_titles: list[str]) -> Messages:
    system = SYSTEM.format(themes="\n".join(f"- {t.key} : {t.hint}" for t in themes.themes))
    user = f"Sujet : {title}\nTitres des articles :\n" + "\n".join(f"- {a}" for a in article_titles)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_theme(text: str, allowed: set[str] | tuple[str, ...]) -> str | None:
    """The theme key of a model answer: {"theme": "<key>"} (possibly surrounded by text), or the bare key alone.
    None for anything else. Never raises."""
    text = (text or "").strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
        except ValueError:
            return None
        value = data.get("theme") if isinstance(data, dict) else None
        key = value.strip().lower() if isinstance(value, str) else None
    else:
        key = text.strip("\"'`. ").lower()
    return key if key in allowed else None


@dataclass
class ClassifyReport:
    classified: dict[int, str] = field(default_factory=dict)
    failed: list[int] = field(default_factory=list)
    stopped: bool = False  # the run stopped on repeated provider errors


def pending_topics(session: Session, now: datetime, limit: int, *, force: bool = False) -> list[int]:
    """Unclassified topics of the pool to try now, most recent first. `force`: ignore cooldown and attempt limit."""
    pool = [e.topic_id for e in eligible_pool(session, now, edition_date=composing_edition(now))]
    if not pool:
        return []
    query = select(Topic.id).where(Topic.id.in_(pool), Topic.theme.is_(None))
    if not force:
        query = query.where(
            Topic.theme_attempts < THEME_MAX_ATTEMPTS,
            or_(Topic.theme_checked_at.is_(None), Topic.theme_checked_at <= now - timedelta(minutes=THEME_RETRY_MINUTES)),
        )
    return list(session.scalars(query.order_by(Topic.updated_at.desc(), Topic.id.desc()).limit(limit)))


def _inputs(session: Session, ids: list[int]) -> dict[int, tuple[str, list[str]]]:
    titles = dict(session.execute(select(Topic.id, Topic.title).where(Topic.id.in_(ids))).all())
    articles: dict[int, list[str]] = {i: [] for i in titles}
    rows = session.execute(
        select(Article.topic_id, Article.title)
        .where(Article.topic_id.in_(ids))
        .order_by(Article.published_at.desc().nulls_last(), Article.id.desc())
    )
    for topic_id, title in rows:
        title = " ".join(title.split())
        if title and title not in articles[topic_id] and len(articles[topic_id]) < ARTICLE_TITLES:
            articles[topic_id].append(title)
    return {i: (titles[i], articles[i]) for i in ids if i in titles}


def classify_themes(
    session: Session, now: datetime, complete: Completer | None = None, *, limit: int = THEME_BATCH, force: bool = False
) -> ClassifyReport:
    report = ClassifyReport()
    ids = pending_topics(session, now, limit, force=force)
    inputs = _inputs(session, ids) if ids else {}
    session.rollback()  # no transaction open during the (slow) model calls
    if not inputs:
        return report
    themes = get_themes()
    allowed = set(themes.keys)
    complete = complete or litellm_completer(temperature=0)
    errors = 0
    for topic_id in ids:
        if topic_id not in inputs:
            continue
        title, article_titles = inputs[topic_id]
        try:
            key = parse_theme(complete(build_messages(themes, title, article_titles)), allowed)
            errors = 0
        except Exception:
            errors += 1
            key = None
            log.exception("thèmes : échec du modèle pour le sujet %s", topic_id)
        values = {"theme_checked_at": now}
        if key:
            values["theme"] = key
            report.classified[topic_id] = key
        else:
            values["theme_attempts"] = Topic.theme_attempts + 1
            report.failed.append(topic_id)
        # `theme IS NULL`: never overwrite a theme set meanwhile (another run, an admin).
        session.execute(update(Topic).where(Topic.id == topic_id, Topic.theme.is_(None)).values(**values))
        session.commit()
        if errors >= THEME_MAX_CONSECUTIVE_ERRORS:
            report.stopped = True
            log.warning("thèmes : %d erreurs du modèle de suite, arrêt jusqu'au prochain passage", errors)
            break
    return report
