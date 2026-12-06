"""Back office: home page statistics (aggregated counts only, nothing personal).

Everything is computed by the database: aggregate queries whatever the volume, never a table loaded in
memory. Days are UTC calendar days (`admin_topics.day_bucket`). Selections = selection rows (topics put in a une),
dated by `selections.created_at`. Pool = topics in the pool at the edition closing of that date, replayed with
today's rule (`pool.pool_history`); None while that closing has not passed. `pool_now`: the pool of the edition
being composed (`composing_edition`).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Article, Selection
from app.schemas import AdminStats, AdminStatsCounts, AdminStatsDay
from app.services.admin_topics import day_bucket, utc_midnight
from app.services.edition_calendar import closing_time, composing_edition
from app.services.pool import eligible_pool, pool_history

SERIES_DAYS = 30
WINDOW = timedelta(hours=24)


def stats(session: Session, now: datetime | None = None) -> AdminStats:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    since = now - WINDOW  # sliding window [now - 24 h, now]
    today = now.date()
    first = today - timedelta(days=SERIES_DAYS - 1)
    lo, hi = utc_midnight(first), utc_midnight(today + timedelta(days=1))

    in_24h = Article.fetched_at.between(since, now)
    articles_total, articles_24h = session.execute(select(func.count(), func.count().filter(in_24h))).one()

    # Ingestion day (fetched_at).
    a_day = day_bucket(Article.fetched_at)
    per_article = dict(
        session.execute(select(a_day, func.count()).where(Article.fetched_at >= lo, Article.fetched_at < hi).group_by(a_day)).all()
    )
    in_24h_sel = Selection.created_at.between(since, now)
    sel_total, sel_24h = session.execute(select(func.count(), func.count().filter(in_24h_sel))).one()
    s_day = day_bucket(Selection.created_at)
    per_selection = dict(
        session.execute(
            select(s_day, func.count()).where(Selection.created_at >= lo, Selection.created_at < hi).group_by(s_day)
        ).all()
    )

    days = [first + timedelta(days=n) for n in range(SERIES_DAYS)]
    closes = {d: c for d in days if (c := closing_time(d)) <= now}
    pools = pool_history(session, list(closes.items()))
    series = [
        AdminStatsDay(
            date=d.isoformat(),
            articles=per_article.get(d, 0),
            selections=per_selection.get(d, 0),
            pool=len(pools[closes[d]]) if d in closes else None,
        )
        for d in days
    ]
    return AdminStats(
        last_24h=AdminStatsCounts(articles=articles_24h, selections=sel_24h),
        total=AdminStatsCounts(articles=articles_total, selections=sel_total),
        pool_now=len(eligible_pool(session, now, edition_date=composing_edition(now))),
        series=series,
    )
