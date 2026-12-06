from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import clock
from app.models.entities import Article, MediaSource, Topic
from app.schemas import PoolOut, SourceOut, ThemeCount, TopicArticlesOut
from app.services.edition_calendar import edition_state
from app.services.pool import POOL_CAP, Tab, eligible_pool, tab_entries, theme_counts
from app.services.topics import build_cards
from config.themes import get_themes

router = APIRouter()


@router.get("/topics/pool", response_model=PoolOut)
def pool(
    response: Response,
    tab: Tab = "random",
    seed: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{8,64}$")] = None,
    theme: Annotated[str | None, Query(max_length=30)] = None,
    db: Session = Depends(get_session),
    now: datetime = Depends(clock),
) -> PoolOut:
    if tab == "random" and seed is None:
        raise HTTPException(status_code=422, detail="Requête invalide (champ : seed)")
    themes = get_themes()
    if theme is not None and (tab != "theme" or theme not in themes.keys):
        raise HTTPException(status_code=422, detail="Requête invalide (champ : theme)")
    # The answer depends on the seed and on the time: no shared cache.
    response.headers["Cache-Control"] = "no-store"
    state = edition_state(db, now)
    pool_entries = eligible_pool(db, now, edition_date=state.edition_date)
    entries = tab_entries(pool_entries, tab, seed, theme)
    shown = entries[:POOL_CAP]
    by_id = {t.id: t for t in db.scalars(select(Topic).where(Topic.id.in_([e.topic_id for e in shown])))}
    cards = build_cards(db, [by_id[e.topic_id] for e in shown])
    counts = [ThemeCount(key=k, label=themes.label(k), count=n) for k, n in theme_counts(pool_entries)]
    return PoolOut(
        edition_date=state.edition_date, closes_at=state.closes_at, open=state.open, total=len(entries), items=cards, themes=counts,
    )


MAX_TOPIC_ARTICLES = 500


@router.get("/topics/{topic_id}/articles", response_model=TopicArticlesOut)
def topic_articles(
    response: Response, topic_id: Annotated[int, Path(ge=1, le=2_147_483_647)], db: Session = Depends(get_session)
) -> TopicArticlesOut:
    """Every article of a topic (several per medium), newest first: the topic page lists all the sources.
    Public and counter-free; 404 once the topic is deleted (the page then shows the frozen sources of the edition)."""
    if db.get(Topic, topic_id) is None:
        raise HTTPException(status_code=404, detail="Sujet introuvable.")
    rows = db.execute(
        select(MediaSource.name, Article.url, Article.title, Article.published_at)
        .join(MediaSource, MediaSource.id == Article.source_id)
        .where(Article.topic_id == topic_id)
        .order_by(Article.published_at.desc().nulls_last(), Article.fetched_at.desc(), Article.id.desc())
        .limit(MAX_TOPIC_ARTICLES)
    ).all()
    response.headers["Cache-Control"] = "public, max-age=60"
    return TopicArticlesOut(
        topic_id=topic_id,
        articles=[SourceOut(name=n, url=u, title=t, published_at=p) for n, u, t, p in rows],
    )
