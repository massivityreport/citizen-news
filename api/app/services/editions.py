"""Read side of the published editions: always the frozen copy, never recomputed from live topics."""

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Account, Edition, EditionTopic, Selection
from app.schemas import EditionOut, EditionSummary, EditionTopicOut, SourceOut
from app.services.edition_calendar import edition_state
from config.settings import get_settings


def edition_out(session: Session, edition: Edition) -> EditionOut:
    rows = session.scalars(select(EditionTopic).where(EditionTopic.edition_id == edition.id).order_by(EditionTopic.rank))
    return EditionOut(
        date=edition.edition_date,
        published_at=edition.published_at,
        participants=edition.participants,
        ai_participants=edition.ai_participants,
        topics=[
            EditionTopicOut(
                rank=t.rank,
                topic_id=t.topic_id,
                title=t.title,
                summary=t.summary,
                sources=[SourceOut(**s) for s in t.sources],
                source_count=t.source_count,
                article_count=t.article_count,
                approvals=t.approvals,
                proportion=round(t.proportion, 3),
                image_url=t.image_url,
            )
            for t in rows
        ],
    )


def latest_edition(session: Session) -> EditionOut | None:
    edition = session.scalar(select(Edition).order_by(Edition.edition_date.desc()).limit(1))
    return edition_out(session, edition) if edition else None


def edition_by_date(session: Session, day: date) -> EditionOut | None:
    edition = session.scalar(select(Edition).where(Edition.edition_date == day))
    return edition_out(session, edition) if edition else None


def edition_summaries(session: Session, limit: int) -> list[EditionSummary]:
    return edition_summaries_page(session, limit, 0)


def edition_summaries_page(session: Session, limit: int, offset: int) -> list[EditionSummary]:
    count = select(func.count(EditionTopic.id)).where(EditionTopic.edition_id == Edition.id).correlate(Edition).scalar_subquery()
    rows = session.execute(
        select(Edition.edition_date, Edition.published_at, Edition.participants, Edition.ai_participants, count)
        .order_by(Edition.edition_date.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        EditionSummary(date=d, published_at=p, participants=n, ai_participants=ai, topic_count=c) for d, p, n, ai, c in rows
    ]


def composers(session: Session, now: datetime) -> int | None:
    """Citizens (AI users excluded) who already have a non-empty une for the open edition, or None while no edition
    is open or below COMPOSERS_DISPLAY_THRESHOLD (a small number would rather discourage than encourage)."""
    state = edition_state(session, now)
    if not state.open:
        return None
    count = session.scalar(
        select(func.count(func.distinct(Selection.account_id)))
        .join(Account, Account.id == Selection.account_id)
        .where(Selection.edition_date == state.edition_date, Account.is_ai.is_(False))
    ) or 0
    return count if count >= get_settings().composers_display_threshold else None
