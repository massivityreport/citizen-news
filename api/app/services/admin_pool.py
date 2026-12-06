"""Back office: monitoring of the topic pool (its size, its turnover, the age of its topics).

The past pools are REPLAYED with today's rule (`pool.pool_history`) at each edition closing, counting only the
articles already fetched at that moment: after a rule change, the history shows what the new rule would have
given, not what citizens saw. "Now" is the live pool of the edition being composed (`eligible_pool`,
`composing_edition`). "Window" figures count the articles dated since the pool start (the day before at
POOL_START_HOUR).

Age of a topic = time since its first article (published_at, else fetched_at) among the articles known then.
A constant number of queries whatever the number of days or topics.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Article, MediaSource, Topic
from app.schemas import AdminPool, AdminPoolAgeRow, AdminPoolAges, AdminPoolArticle, AdminPoolDay, AdminPoolTopic
from app.services.edition_calendar import closing_time, composing_edition
from app.services.pool import ARTICLE_DAY, eligible_pool, in_window, pool_bounds, pool_history
from config.clustering import load_clustering_params
from config.settings import get_settings

HISTORY_DAYS = 14
OLDEST_LIMIT = 25
OLDEST_WITH_ARTICLES = 5
DAY = timedelta(days=1)
# (key, upper bound of the age): the last bucket has none.
AGE_BUCKETS: list[tuple[str, timedelta | None]] = [("lt_1d", DAY), ("d1_2", 2 * DAY), ("d2_4", 4 * DAY), ("d4_plus", None)]


def bucket_of(age: timedelta) -> str:
    return next(key for key, bound in AGE_BUCKETS if bound is None or age < bound)


def closings(now: datetime, days: int) -> list[tuple[date, datetime]]:
    """(edition date, closing instant) of the last `days` local dates whose closing has passed, oldest first."""
    today = now.astimezone(ZoneInfo(get_settings().edition_timezone)).date()
    dates = [today - timedelta(days=n) for n in range(days, -1, -1)]
    return [(d, c) for d in dates if (c := closing_time(d)) <= now][-days:]


@dataclass
class _Facts:
    """What was known of a topic at an instant: its articles fetched by then ("window": dated within the pool bounds)."""

    first: datetime | None = None
    articles: int = 0
    media: set[int] = field(default_factory=set)
    window_articles: int = 0
    window_media: set[int] = field(default_factory=set)


def _facts(rows, topic_id: int, at: datetime, bounds: tuple[datetime, datetime] | None = None) -> _Facts:
    f = _Facts()
    for day, source_id, fetched_at in rows[topic_id]:
        if fetched_at > at:
            continue
        f.first = day if f.first is None else min(f.first, day)
        f.articles += 1
        f.media.add(source_id)
        if bounds is not None and bounds[0] <= day <= bounds[1]:
            f.window_articles += 1
            f.window_media.add(source_id)
    return f


def pool_report(session: Session, now: datetime | None = None) -> AdminPool:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    # One closing more than displayed: the first displayed day is compared with the day before.
    snaps = closings(now, HISTORY_DAYS + 1)
    history = pool_history(session, snaps)
    edition = composing_edition(now)
    bounds = pool_bounds(edition, now)
    current = {e.topic_id for e in eligible_pool(session, now, edition_date=edition)}

    topic_ids = set(current).union(*history.values()) if history else set(current)
    rows: dict[int, list[tuple[datetime, int, datetime]]] = defaultdict(list)
    if topic_ids:
        for topic_id, day, source_id, fetched_at in session.execute(
            select(Article.topic_id, ARTICLE_DAY, Article.source_id, Article.fetched_at).where(Article.topic_id.in_(topic_ids))
        ):
            rows[topic_id].append((day, source_id, fetched_at))

    def age(topic_id: int, at: datetime) -> timedelta:
        first = _facts(rows, topic_id, at).first
        return at - first if first is not None else timedelta(0)

    days: list[AdminPoolDay] = []
    for (_, prev_closes_at), (edition_date, closes_at) in zip(snaps, snaps[1:]):
        pool, prev = history[closes_at], history[prev_closes_at]
        ages = {key: 0 for key, _ in AGE_BUCKETS}
        for topic_id in pool:
            ages[bucket_of(age(topic_id, closes_at))] += 1
        days.append(
            AdminPoolDay(
                edition_date=edition_date.isoformat(),
                closes_at=closes_at,
                pool=len(pool),
                entered=len(pool - prev),
                stayed=len(pool & prev),
                left=len(prev - pool),
                ages=AdminPoolAges(**ages),
            )
        )

    facts = {t: _facts(rows, t, now, bounds) for t in current}
    by_bucket: dict[str, list[_Facts]] = defaultdict(list)
    for t, f in facts.items():
        by_bucket[bucket_of(now - f.first if f.first else timedelta(0))].append(f)
    by_age = [
        AdminPoolAgeRow(
            bucket=key,
            topics=len(fs),
            avg_articles=round(sum(f.articles for f in fs) / len(fs), 1),
            avg_sources=round(sum(len(f.media) for f in fs) / len(fs), 1),
            avg_window_articles=round(sum(f.window_articles for f in fs) / len(fs), 1),
            avg_window_sources=round(sum(len(f.window_media) for f in fs) / len(fs), 1),
        )
        for key, _ in AGE_BUCKETS
        if (fs := by_bucket.get(key))
    ]

    oldest_ids = sorted(current, key=lambda t: (facts[t].first or now, t))[:OLDEST_LIMIT]
    titles = dict(session.execute(select(Topic.id, Topic.title).where(Topic.id.in_(oldest_ids))).all()) if oldest_ids else {}
    closing_pools = [history[c] for _, c in snaps[1:]]  # the displayed days
    oldest = [
        AdminPoolTopic(
            id=t,
            title=titles.get(t, ""),
            first_seen_at=facts[t].first or now,
            age_hours=round((now - (facts[t].first or now)).total_seconds() / 3600, 1),
            article_count=facts[t].articles,
            source_count=len(facts[t].media),
            window_articles=facts[t].window_articles,
            window_sources=len(facts[t].window_media),
            days_in_pool=sum(1 for p in closing_pools if t in p),
        )
        for t in oldest_ids
    ]

    detail_ids = oldest_ids[:OLDEST_WITH_ARTICLES]
    rank = {t: i for i, t in enumerate(detail_ids)}
    articles = []
    if detail_ids:
        found = session.execute(
            select(Article.topic_id, ARTICLE_DAY, MediaSource.name, Article.title, Article.url)
            .join(MediaSource, MediaSource.id == Article.source_id)
            .where(Article.topic_id.in_(detail_ids), Article.fetched_at <= now, in_window(*bounds))
        ).all()
        articles = [
            AdminPoolArticle(topic_id=t, date=day, media=media, title=title, url=url)
            for t, day, media, title, url in sorted(found, key=lambda r: (rank[r[0]], r[1], r[4]))
        ]

    return AdminPool(
        now=now,
        start_hour=get_settings().pool_start_hour,
        min_sources=load_clustering_params().min_sources_for_front,
        current_size=len(current),
        days=days,
        by_age=by_age,
        oldest=oldest,
        oldest_articles=articles,
    )
