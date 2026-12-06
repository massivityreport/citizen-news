"""A citizen's personal une for the edition in progress.

Every write runs in ONE transaction that first locks the account row (SELECT ... FOR UPDATE): two writes of
the same account are serialised, so the 10-place limit cannot be exceeded by concurrent requests, and the
open/closed check and the count are made on the state the write really sees. Uniqueness
(account, edition_date, topic) is also enforced by the database.
"""

from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.entities import MAX_UNE_TOPICS, Account, Edition, EditionTopic, Selection, Topic
from app.services.edition_calendar import EditionState, edition_state
from app.services.edition_close import LOCK_KEY
from app.services.pool import eligible_pool


class UneError(Exception):
    """A business refusal; `detail` is the French message sent to the client."""

    status = 400
    detail = ""

    def __init__(self, detail: str | None = None):
        super().__init__(detail or self.detail)
        self.detail = detail or self.detail


class UneClosed(UneError):
    status = 409
    detail = "La clôture est passée, la une du jour n'est plus modifiable"


class UneFull(UneError):
    status = 409
    detail = "Votre une est complète"


class TopicNotFound(UneError):
    status = 404
    detail = "Sujet introuvable"


class TopicNotInPool(UneError):
    status = 422
    detail = "Ce sujet n'est plus au bassin du jour"


class InvalidTopics(UneError):
    status = 422
    detail = "Sujet inconnu"


@dataclass(frozen=True)
class Une:
    state: EditionState
    topic_ids: list[int]
    # When the latest topic still in the une was added (None: empty une). Removals do not change it.
    last_added_at: datetime | None = None


@dataclass(frozen=True)
class MergeResult:
    added: int
    ignored: int
    une: Une


def dedupe(topic_ids: list[int]) -> list[int]:
    return list(dict.fromkeys(topic_ids))


def current_une(session: Session, account_id: int, now: datetime) -> Une:
    state = edition_state(session, now)
    return Une(state, _topic_ids(session, account_id, state), _last_added_at(session, account_id, state))


def _last_added_at(session: Session, account_id: int, state: EditionState) -> datetime | None:
    return session.scalar(
        select(func.max(Selection.created_at)).where(
            Selection.account_id == account_id, Selection.edition_date == state.edition_date
        )
    )


def _done(session: Session, account_id: int, state: EditionState, topic_ids: list[int]) -> Une:
    """Read the date of the latest addition in the write's transaction, then commit."""
    last = _last_added_at(session, account_id, state)
    session.commit()
    return Une(state, topic_ids, last)


def _topic_ids(session: Session, account_id: int, state: EditionState) -> list[int]:
    return list(
        session.scalars(
            select(Selection.topic_id)
            .where(Selection.account_id == account_id, Selection.edition_date == state.edition_date)
            .order_by(Selection.id)  # order of addition
        )
    )


def _begin_write(session: Session, account_id: int, now: datetime) -> tuple[EditionState, list[int]]:
    """Take the closing lock (shared), read the edition state, lock the account, read the une. Raises UneClosed.

    The shared advisory lock is the same key the closing takes exclusively: a write in flight makes the closing wait for
    its commit (its une is counted), and a write that starts during the closing waits, then sees the edition published
    (tomorrow, open) and writes on tomorrow. Fixed order everywhere: advisory lock, then account row. Held until
    commit/rollback of this short transaction only (no slow call under it).
    """
    session.execute(select(func.pg_advisory_xact_lock_shared(LOCK_KEY)))
    state = edition_state(session, now)
    session.scalar(select(Account.id).where(Account.id == account_id).with_for_update())
    if not state.open:
        session.rollback()
        raise UneClosed()
    return state, _topic_ids(session, account_id, state)


def _insert(
    session: Session, account_id: int, state: EditionState, topic_ids: list[int], reasons: dict[int, str] | None = None
) -> None:
    reasons = reasons or {}
    if topic_ids:
        session.execute(
            pg_insert(Selection)
            .values([
                {"account_id": account_id, "edition_date": state.edition_date, "topic_id": t, "reason": reasons.get(t)}
                for t in topic_ids
            ])
            .on_conflict_do_nothing(constraint="uq_selections_account_id_edition_date_topic_id")
        )


def _existing(session: Session, topic_ids: list[int]) -> set[int]:
    return set(session.scalars(select(Topic.id).where(Topic.id.in_(topic_ids)))) if topic_ids else set()


def _fail(session: Session, error: UneError):
    session.rollback()
    raise error


def add_topic(session: Session, account_id: int, topic_id: int, now: datetime) -> Une:
    """Idempotent. 404 unknown topic, 422 topic out of the pool, 409 full une."""
    state, current = _begin_write(session, account_id, now)
    if topic_id not in current:
        if topic_id not in _existing(session, [topic_id]):
            _fail(session, TopicNotFound())
        if not eligible_pool(session, now, [topic_id], edition_date=state.edition_date):
            _fail(session, TopicNotInPool())
        if len(current) >= MAX_UNE_TOPICS:
            _fail(session, UneFull())
        _insert(session, account_id, state, [topic_id])
        current = current + [topic_id]
    return _done(session, account_id, state, current)


def remove_topic(session: Session, account_id: int, topic_id: int, now: datetime) -> Une:
    """Idempotent."""
    state, current = _begin_write(session, account_id, now)
    session.execute(
        delete(Selection).where(
            Selection.account_id == account_id, Selection.edition_date == state.edition_date, Selection.topic_id == topic_id
        )
    )
    return _done(session, account_id, state, [t for t in current if t != topic_id])


def replace(
    session: Session, account_id: int, topic_ids: list[int], now: datetime, reasons: dict[int, str] | None = None
) -> Une:
    """Make the une exactly `topic_ids` (deduplicated, <= 10, existing topics; the pool is not required here:
    the CLOSING only counts the topics that pass `eligible_pool` at closing time, others stay but score nothing).
    Topics already in the une keep their place; new ones follow in the given order.
    `reasons` (AI users only): why each new topic was picked, stored with it."""
    topic_ids = dedupe(topic_ids)
    if len(topic_ids) > MAX_UNE_TOPICS:
        raise InvalidTopics(f"Une une compte {MAX_UNE_TOPICS} sujets au plus")
    state, current = _begin_write(session, account_id, now)
    if len(_existing(session, topic_ids)) != len(topic_ids):
        _fail(session, InvalidTopics())
    keep = [t for t in current if t in topic_ids]
    session.execute(
        delete(Selection).where(
            Selection.account_id == account_id,
            Selection.edition_date == state.edition_date,
            Selection.topic_id.not_in(topic_ids),
        )
    )
    new = [t for t in topic_ids if t not in current]
    _insert(session, account_id, state, new, reasons)
    return _done(session, account_id, state, keep + new)


def merge(session: Session, account_id: int, topic_ids: list[int], now: datetime) -> MergeResult:
    """Add the topics that are in the pool, without touching what is already there, up to 10 places.
    `ignored` = topics unknown, out of the pool, or that no longer fit; topics already in the une count for nothing."""
    topic_ids = dedupe(topic_ids)
    state, current = _begin_write(session, account_id, now)
    in_pool = {e.topic_id for e in eligible_pool(session, now, topic_ids, edition_date=state.edition_date)} if topic_ids else set()
    candidates = [t for t in topic_ids if t not in current]
    ignored = sum(1 for t in candidates if t not in in_pool)
    fitting = [t for t in candidates if t in in_pool]
    room = MAX_UNE_TOPICS - len(current)
    ignored += max(len(fitting) - room, 0)
    new = fitting[: max(room, 0)]
    _insert(session, account_id, state, new)
    return MergeResult(len(new), ignored, _done(session, account_id, state, current + new))


# --- Draft at login ---


@dataclass(frozen=True)
class DraftConflict:
    """The account already has a une for the edition and the draft would change it: the citizen decides."""

    state: EditionState
    une_count: int
    une_last_added_at: datetime | None
    topic_ids: list[int]  # draft topics that are in the pool and not already in the une, in the draft's order
    ignored: int  # draft topics not in the une that are unknown or out of the pool (as in `merge`)


def draft_conflict(session: Session, account_id: int, topic_ids: list[int], now: datetime) -> DraftConflict | None:
    """None when the draft can be merged without asking: closed edition, empty une, or nothing new in the draft.
    Read only (no lock): the decision is taken later through the usual writes, which re-check everything."""
    state = edition_state(session, now)
    if not state.open:
        return None
    current = _topic_ids(session, account_id, state)
    if not current:
        return None
    candidates = [t for t in dedupe(topic_ids) if t not in current]
    in_pool = {e.topic_id for e in eligible_pool(session, now, candidates, edition_date=state.edition_date)} if candidates else set()
    usable = [t for t in candidates if t in in_pool]
    if not usable:
        return None
    return DraftConflict(
        state, len(current), _last_added_at(session, account_id, state), usable, len(candidates) - len(usable)
    )


# --- Personal archives ---


@dataclass(frozen=True)
class ArchivedTopic:
    topic_id: int
    title: str
    rank: int | None  # rank in the published collective une, None if it did not make it


@dataclass(frozen=True)
class ArchivedUne:
    edition_date: date
    published: bool
    participants: int | None
    topics: list[ArchivedTopic] = field(default_factory=list)


def archived_unes(
    session: Session, account_id: int, now: datetime, limit: int, before: date | None = None
) -> tuple[list[ArchivedUne], date | None]:
    """The account's unes of CLOSED editions, newest first, `limit` editions per page (cursor: `before`, exclusive).
    Returns the page and the cursor of the next page (None: last page).

    Titles: the frozen title of the published edition when the topic made the collective une, else the topic's
    current title (topics are never deleted outside the development demo; their title can still follow the
    clustering for a day or two)."""
    state = edition_state(session, now)
    query = select(Selection.edition_date).where(Selection.account_id == account_id)
    if state.open:
        # Everything but the edition being composed. With no open edition (closing passed, publication pending),
        # every recorded une is closed, including the ones of later pending days.
        query = query.where(Selection.edition_date < state.edition_date)
    if before is not None:
        query = query.where(Selection.edition_date < before)
    dates = list(session.scalars(query.distinct().order_by(Selection.edition_date.desc()).limit(limit + 1)))
    next_before = dates[limit - 1] if len(dates) > limit else None
    dates = dates[:limit]
    if not dates:
        return [], None
    rows = session.execute(
        select(Selection.edition_date, Selection.topic_id, Topic.title)
        .join(Topic, Topic.id == Selection.topic_id)
        .where(Selection.account_id == account_id, Selection.edition_date.in_(dates))
        .order_by(Selection.edition_date, Selection.id)
    ).all()
    editions = {e.edition_date: e for e in session.scalars(select(Edition).where(Edition.edition_date.in_(dates)))}
    frozen: dict[tuple[date, int], tuple[int, str]] = {}
    if editions:
        by_id = {e.id: e.edition_date for e in editions.values()}
        for et in session.scalars(select(EditionTopic).where(EditionTopic.edition_id.in_(list(by_id)))):
            if et.topic_id is not None:
                frozen[(by_id[et.edition_id], et.topic_id)] = (et.rank, et.title)
    topics: dict[date, list[ArchivedTopic]] = {d: [] for d in dates}
    for day, topic_id, title in rows:
        rank, frozen_title = frozen.get((day, topic_id), (None, title))
        topics[day].append(ArchivedTopic(topic_id, frozen_title, rank))
    page = [
        ArchivedUne(d, d in editions, editions[d].participants if d in editions else None, topics[d]) for d in dates
    ]
    return page, next_before
