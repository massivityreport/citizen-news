"""The pool of topics of an edition and its tabs.

`eligible_pool` is THE eligibility rule: the pool endpoint, the une writes, the AI users, the themes and the closing
(aggregation) all call it, never a copy of it. The pool of the edition of date D (local date of its closing):
- a topic is in it when at least `min_sources_for_front` DISTINCT media published articles dated within
  [D-1 at POOL_START_HOUR:00 local time, end] (article date = published_at, else fetched_at);
- end = the instant considered + 1 h (tolerance for feed clocks slightly ahead), but never after D's closing: a
  worker that closes late counts nothing dated after the closing.
The start is FIXED for the whole edition: articles keep their date and their topic, so a topic can enter the pool
while the une is composed but never leaves it. The card still shows all the topic's articles and media.
One aggregated query whatever the number of topics.

`pool_history` replays the same rule at past instants (admin monitoring), counting only the articles already fetched.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, column, func, select, values
from sqlalchemy.orm import Session

from app.models.entities import Article, Topic
from app.services.edition_calendar import closing_time
from config.clustering import load_clustering_params
from config.settings import get_settings
from config.themes import get_themes

POOL_CAP = 300
FUTURE_TOLERANCE = timedelta(hours=1)
Tab = Literal["random", "recent", "theme"]


@dataclass(frozen=True)
class PoolEntry:
    topic_id: int
    updated_at: datetime
    article_count: int
    source_count: int
    theme: str | None = None  # key of config/themes.yaml, None while not classified


ARTICLE_DAY = func.coalesce(Article.published_at, Article.fetched_at)


def pool_start(edition_date: date) -> datetime:
    """Start (UTC) of the pool of the edition of `edition_date`: the day before, POOL_START_HOUR:00 local time
    (zoneinfo: right across daylight saving changes)."""
    settings = get_settings()
    local = datetime.combine(edition_date - timedelta(days=1), time(settings.pool_start_hour), tzinfo=ZoneInfo(settings.edition_timezone))
    return local.astimezone(UTC)


def pool_bounds(edition_date: date, at: datetime) -> tuple[datetime, datetime]:
    """(start, end) of the article dates counted for the pool of `edition_date` at the instant `at`."""
    return pool_start(edition_date), min(at + FUTURE_TOLERANCE, closing_time(edition_date))


def in_window(start, end):
    """SQL condition: the article is dated within [start, end] (datetimes or columns)."""
    return ARTICLE_DAY.between(start, end)


def _enough_media(condition=None):
    """HAVING clause: enough distinct media among the group's articles (those matching `condition` when given)."""
    media = func.count(func.distinct(Article.source_id))
    if condition is not None:
        media = media.filter(condition)
    return media >= load_clustering_params().min_sources_for_front


def eligible_pool(
    session: Session, now: datetime | None = None, topic_ids: list[int] | None = None, *, edition_date: date
) -> list[PoolEntry]:
    """Topics in the pool of the edition of `edition_date` at `now`, unordered. `topic_ids` restricts the check to
    those topics (same rule). article_count / source_count are over ALL the topic's articles, as in the cards.
    `edition_date`: the edition being composed for the pool, the writes, the AI users and the themes; the edition
    being closed for the closing and the admin preview."""
    now = now or datetime.now(UTC)
    query = (
        select(Topic.id, Topic.updated_at, func.count(Article.id), func.count(func.distinct(Article.source_id)), Topic.theme)
        .join(Article, Article.topic_id == Topic.id)
        .group_by(Topic.id)
        .having(_enough_media(in_window(*pool_bounds(edition_date, now))))
    )
    if topic_ids is not None:
        query = query.where(Topic.id.in_(topic_ids))
    return [PoolEntry(*row) for row in session.execute(query)]


def pool_history(session: Session, snapshots: Sequence[tuple[date, datetime]]) -> dict[datetime, set[int]]:
    """Topic ids of the pool of each (edition date, instant) of `snapshots`, keyed by instant, replaying
    `eligible_pool`'s rule with the articles fetched by then (an article fetched later did not exist yet).
    One aggregated query whatever the number of snapshots; only the articles of each window are read."""
    result: dict[datetime, set[int]] = {t: set() for _, t in snapshots}
    if not snapshots:
        return result
    rows = [(t, *pool_bounds(d, t)) for d, t in snapshots]
    snaps = values(
        column("t", DateTime(timezone=True)), column("start", DateTime(timezone=True)), column("stop", DateTime(timezone=True)),
        name="snaps",
    ).data(rows)
    query = (
        select(snaps.c.t, Article.topic_id)
        .join(
            Article,
            # Index range on fetched_at: ingestion never dates an article after its fetch (future feed dates are
            # capped), so an article dated in the window was fetched in it too. Same result, bounded scan.
            Article.fetched_at.between(snaps.c.start, snaps.c.t)
            & in_window(snaps.c.start, snaps.c.stop)
            & Article.topic_id.is_not(None),
        )
        .group_by(snaps.c.t, Article.topic_id)
        .having(_enough_media())  # the join already keeps the window's articles only
    )
    for t, topic_id in session.execute(query):
        result[t].add(topic_id)  # aware datetimes hash by instant, whatever the timezone the database hands back
    return result


def random_key(seed: str, topic_id: int) -> str:
    return hashlib.sha256(f"{seed}:{topic_id}".encode()).hexdigest()


def tab_entries(entries: list[PoolEntry], tab: Tab, seed: str | None, theme: str | None = None) -> list[PoolEntry]:
    """Entries of the tab, in display order (not capped). "theme": classified topics only (with a known theme
    key), restricted to `theme` when given, most recent first like "recent"."""
    if tab == "random":
        return sorted(entries, key=lambda e: random_key(seed or "", e.topic_id))
    if tab == "theme":
        known = set(get_themes().keys)
        entries = [e for e in entries if e.theme in known and (theme is None or e.theme == theme)]
    return sorted(entries, key=lambda e: (e.updated_at, e.topic_id), reverse=True)


def theme_counts(entries: list[PoolEntry]) -> list[tuple[str, int]]:
    """(theme key, number of topics) for the themes present in `entries`, in the order of config/themes.yaml."""
    counts: dict[str, int] = {}
    for e in entries:
        if e.theme is not None:
            counts[e.theme] = counts.get(e.theme, 0) + 1
    return [(key, counts[key]) for key in get_themes().keys if counts.get(key)]
