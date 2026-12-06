"""HTTP response models (see docs/api-contract.md)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class SourceOut(BaseModel):
    name: str
    url: str
    title: str
    published_at: datetime | None


class TopicCard(BaseModel):
    id: int
    title: str
    summary: str
    sources: list[SourceOut]
    article_count: int
    source_count: int
    first_seen_at: datetime
    updated_at: datetime
    image_url: str | None
    theme: str | None  # key of config/themes.yaml, null while not classified


class ThemeCount(BaseModel):
    key: str
    label: str
    count: int  # topics of the whole pool with this theme (whatever the tab)


class PoolOut(BaseModel):
    edition_date: date
    closes_at: datetime
    open: bool
    total: int  # topics of the tab (items is capped at 300)
    items: list[TopicCard]
    themes: list[ThemeCount]  # non-empty themes of the pool, in display order


class UneOut(BaseModel):
    edition_date: date
    closes_at: datetime
    open: bool
    topic_ids: list[int]
    last_added_at: datetime | None = None  # latest addition still in the une (null: empty une)


class ArchivedTopicOut(BaseModel):
    topic_id: int
    title: str
    rank: int | None  # rank in the published collective une, null if it did not make it


class ArchivedUneOut(BaseModel):
    edition_date: date
    published: bool  # false while the closed edition waits for its publication
    participants: int | None
    topics: list[ArchivedTopicOut]


class ArchivedUneList(BaseModel):
    items: list[ArchivedUneOut]
    next_before: date | None  # pass it as `before` for the next page; null: last page


class MergeOut(BaseModel):
    added: int
    ignored: int
    une: UneOut


# --- Authentication ---

import re
from typing import Annotated

from pydantic import ConfigDict, field_validator, model_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")


TopicId = Annotated[int, Field(gt=0, le=2_147_483_647)]


class TopicIds(BaseModel):
    """A list of topic ids typed by a citizen: positive integers, deduplicated (order kept), at most 10 once
    deduplicated (the raw length is capped too, to protect the parser)."""

    topic_ids: list[TopicId] = Field(max_length=100)

    @field_validator("topic_ids")
    @classmethod
    def _dedupe(cls, value: list[int]) -> list[int]:
        value = list(dict.fromkeys(value))
        if len(value) > 10:
            raise ValueError("10 sujets au plus")
        return value


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("adresse e-mail invalide")
    return email


class MagicLinkRequest(BaseModel):
    email: str
    draft: TopicIds | None = None  # the une typed before logging in; merged by /auth/verify

    @field_validator("email")
    @classmethod
    def _normalize(cls, value: str) -> str:
        return normalize_email(value)


FEEDBACK_MAX_LENGTH = 2000
FEEDBACK_MAX_ACTIONS = 20


def _clean_line(value: str) -> str:
    value = value.strip()
    if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("valeur invalide")
    return value


# A page of the site as the browser shows it, without parameters: "/", "/une/2026-11-26". No scheme, host, query,
# fragment, space or backslash: the admin reads it, and it must never carry what the visitor typed in a search.
SITE_PATH = re.compile(r"^/(?!/)[^?#\s\\]*$")


def _site_path(value: str) -> str:
    value = _clean_line(value)
    if not SITE_PATH.match(value):
        raise ValueError("chemin du site sans paramètres attendu")
    return value


class RecentAction(BaseModel):
    """One step of the visitor's recent journey: a page opened, a topic added to / removed from the front page, a login."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["page", "topic_added", "topic_removed", "login"]
    at: str = Field(max_length=40)
    page: str | None = Field(None, max_length=500)
    topic_id: int | None = Field(None, ge=1, le=2**31 - 1)

    @field_validator("at")
    @classmethod
    def _line(cls, value: str) -> str:
        return _clean_line(value)

    @field_validator("page")
    @classmethod
    def _page(cls, value: str | None) -> str | None:
        return None if value is None else _site_path(value)

    @model_validator(mode="after")
    def _fields_match_type(self) -> "RecentAction":
        if (self.type == "page") != (self.page is not None):
            raise ValueError("page attendue pour une page, interdite sinon")
        if (self.type in ("topic_added", "topic_removed")) != (self.topic_id is not None):
            raise ValueError("topic_id attendu pour un sujet, interdit sinon")
        return self


class FeedbackRequest(BaseModel):
    """An opinion typed on the site. `email` is only read for visitors without a session."""

    kind: Literal["problem", "idea", "other"] = "other"
    message: str = Field(max_length=FEEDBACK_MAX_LENGTH * 2)  # raw cap protects the parser; the real one applies after strip
    email: str | None = Field(None, max_length=400)
    page_name: str = Field(max_length=200)
    page_url: str = Field(max_length=500)
    screen: str = Field(pattern=r"^\d{1,4}x\d{1,4}$")
    recent_actions: list[RecentAction] | None = Field(None, max_length=FEEDBACK_MAX_ACTIONS)  # sent only if the visitor ticked the box

    @field_validator("message")
    @classmethod
    def _message(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > FEEDBACK_MAX_LENGTH:
            raise ValueError("message invalide")
        return value

    @field_validator("page_name")
    @classmethod
    def _no_control_chars(cls, value: str) -> str:
        return _clean_line(value)

    @field_validator("page_url")
    @classmethod
    def _page_url(cls, value: str) -> str:
        return _site_path(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str | None) -> str | None:
        return None if value is None else normalize_email(value)


class VerifyRequest(BaseModel):
    token: str


class EmailOut(BaseModel):
    email: str


class DraftConflictOut(BaseModel):
    edition_date: date
    une_count: int
    une_last_added_at: datetime | None
    topic_ids: list[int]  # draft topics in the pool and not in the une: what replacing or merging would bring


class DraftResult(BaseModel):
    added: int
    ignored: int
    # Not null: the account already has a une for this edition and the draft would change it. Nothing was written;
    # the client asks the citizen (keep / PUT /me/une to replace / POST /me/une/merge to merge).
    conflict: DraftConflictOut | None = None


class VerifyOut(BaseModel):
    email: str
    draft: DraftResult | None


class AdminLoginRequest(BaseModel):
    password: str = Field(max_length=1024)


# --- Back office: sources ---

class AdminSourceCreate(BaseModel):
    # Loose limits here (protect the parser): the precise rules, with their French messages, are in services/sources.py.
    name: str = Field(max_length=1000)
    feed_url: str = Field(max_length=5000)


class AdminSourceOut(BaseModel):
    id: int
    name: str
    feed_url: str
    active: bool
    article_count: int
    last_article_at: datetime | None


class AdminSourceDeleted(BaseModel):
    id: int
    deleted_articles: int


# --- Back office: articles, topics (read only; never any personal data) ---


class AdminSourceRef(BaseModel):
    id: int
    name: str
    active: bool


class AdminTopicRef(BaseModel):
    id: int
    title: str


class AdminArticleOut(BaseModel):
    id: int
    title: str
    url: str
    source: AdminSourceRef
    published_at: datetime | None
    fetched_at: datetime
    topic: AdminTopicRef | None
    grouped: bool


class AdminArticlePage(BaseModel):
    items: list[AdminArticleOut]
    total: int
    page: int
    page_size: int


class AdminTopicRow(BaseModel):
    id: int
    title: str
    article_count: int
    source_count: int
    updated_at: datetime
    approvals: int  # accounts that have the topic in their une of the edition in progress
    image_url: str | None


class AdminTopicPage(BaseModel):
    items: list[AdminTopicRow]
    total: int
    page: int
    page_size: int


class AdminStatsCounts(BaseModel):
    articles: int
    selections: int  # selection rows (topics put in a une)


class AdminStatsDay(BaseModel):
    date: str  # YYYY-MM-DD, UTC (first key, as in the contract)
    articles: int
    selections: int
    pool: int | None  # topics in the pool at that date's edition closing (replayed); None before the closing


class AdminStats(BaseModel):
    last_24h: AdminStatsCounts
    total: AdminStatsCounts
    pool_now: int  # topics in the pool right now
    series: list[AdminStatsDay]


class AdminPoolAges(BaseModel):
    lt_1d: int
    d1_2: int
    d2_4: int
    d4_plus: int


class AdminPoolDay(BaseModel):
    edition_date: str  # local date of the closing
    closes_at: datetime
    pool: int
    entered: int  # in the pool at this closing, not at the previous one
    stayed: int
    left: int  # in the pool at the previous closing, not at this one
    ages: AdminPoolAges


class AdminPoolAgeRow(BaseModel):
    bucket: Literal["lt_1d", "d1_2", "d2_4", "d4_plus"]  # < 1 day, 1-2 days, 2-4 days, 4 days and more
    topics: int
    avg_articles: float
    avg_sources: float
    avg_window_articles: float  # articles dated since the pool start (the day before at POOL_START_HOUR)
    avg_window_sources: float  # distinct media since the pool start


class AdminPoolTopic(BaseModel):
    id: int
    title: str
    first_seen_at: datetime
    age_hours: float
    article_count: int
    source_count: int
    window_articles: int  # since the pool start
    window_sources: int  # since the pool start
    days_in_pool: int  # displayed closings at which it was in the pool


class AdminPoolArticle(BaseModel):
    topic_id: int
    date: datetime
    media: str
    title: str
    url: str


class AdminPool(BaseModel):
    now: datetime
    start_hour: int  # the pool of edition D counts the articles dated from D-1 at this hour (local time)
    min_sources: int
    current_size: int
    days: list[AdminPoolDay]  # oldest first
    by_age: list[AdminPoolAgeRow]  # current pool
    oldest: list[AdminPoolTopic]  # current pool, oldest first
    oldest_articles: list[AdminPoolArticle]  # articles since the pool start of the oldest topics


class AdminTopicArticle(BaseModel):
    id: int
    title: str
    url: str
    source: AdminSourceRef
    published_at: datetime | None


class AdminTopicHistory(BaseModel):
    edition_date: date
    rank: int | None  # None: had approvals but did not make the published une
    approvals: int
    proportion: float


class AdminTopicDetail(BaseModel):
    id: int
    title: str
    summary: str
    first_seen_at: datetime
    updated_at: datetime
    article_count: int
    source_count: int
    articles: list[AdminTopicArticle]
    articles_truncated: bool
    approvals: int
    history: list[AdminTopicHistory]


# --- Published editions (public) ---


class EditionTopicOut(BaseModel):
    rank: int
    topic_id: int | None  # None once the live topic was deleted
    title: str
    summary: str
    sources: list[SourceOut]
    source_count: int
    article_count: int
    approvals: int
    proportion: float  # approvals / participants, rounded to 3 decimals
    image_url: str | None


class EditionOut(BaseModel):
    date: date
    published_at: datetime
    participants: int  # AI users included
    ai_participants: int  # of which AI users
    topics: list[EditionTopicOut]


class CurrentEditionOut(BaseModel):
    edition: EditionOut | None
    next_close_at: datetime
    server_time: datetime
    # Start of the "day" that ends at next_close_at (day_start_hour local time): before it, it is the "evening".
    day_starts_at: datetime
    # Citizens (AI users excluded) with a non-empty une for the open edition; None below the display threshold
    # or while no edition is open.
    composers: int | None = None


class TopicArticlesOut(BaseModel):
    topic_id: int
    articles: list[SourceOut]  # every article of the topic, newest first


class EditionSummary(BaseModel):
    date: date
    published_at: datetime
    participants: int  # AI users included
    ai_participants: int  # of which AI users
    topic_count: int


class EditionList(BaseModel):
    items: list[EditionSummary]


# --- Admin: editions ---


class AdminEditionPage(BaseModel):
    items: list[EditionSummary]
    total: int
    page: int
    page_size: int


class AdminItem(BaseModel):
    rank: int
    topic_id: int
    title: str
    approvals: int
    proportion: float
    source_count: int
    article_count: int
    updated_at: datetime
    tied_with: list[int]
    broken_by: Literal["source_count", "updated_at", "id"] | None
    image_url: str | None  # hotlinked, validated at ingestion (https only)


class AdminTie(BaseModel):
    approvals: int
    topic_ids: list[int]
    broken_by: Literal["source_count", "updated_at", "id"]
    crosses_cut: bool


class AdminPreview(BaseModel):
    computed_at: datetime
    edition_date: date
    participants: int  # AI users included
    ai_participants: int  # of which AI users
    topics: list[AdminItem]
    next: list[AdminItem]
    ties: list[AdminTie]


class AdminFeedbackItem(BaseModel):
    """One row of the opinions list. `answered`: at least one reply was e-mailed."""

    id: int
    created_at: datetime
    kind: Literal["problem", "idea", "other"]
    email: str
    page_name: str
    page_url: str
    excerpt: str
    is_read: bool
    answered: bool = False


class AdminFeedbackPage(BaseModel):
    items: list[AdminFeedbackItem]
    total: int
    unread_count: int
    page: int
    page_size: int


FEEDBACK_REPLY_MAX_LENGTH = 5000


class AdminFeedbackReplyOut(BaseModel):
    id: int
    created_at: datetime
    message: str


class AdminFeedbackReplyRequest(BaseModel):
    message: str = Field(max_length=FEEDBACK_REPLY_MAX_LENGTH * 2)  # raw cap protects the parser

    @field_validator("message")
    @classmethod
    def _message(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > FEEDBACK_REPLY_MAX_LENGTH:
            raise ValueError("réponse invalide")
        return value


class AdminFeedbackDetail(BaseModel):
    id: int
    created_at: datetime
    kind: Literal["problem", "idea", "other"]
    email: str
    message: str
    page_name: str
    page_url: str
    screen: str
    browser: str
    recent_actions: list[dict] | None
    is_read: bool
    answered: bool = False
    replies: list[AdminFeedbackReplyOut] = []


class AdminUnreadCount(BaseModel):
    unread_count: int


# --- AI users (public page /ia) ---


class AiPickOut(BaseModel):
    topic_id: int
    title: str
    reason: str
    rank: int | None  # rank in the published collective une, null when the topic is not in it


class AiUserOut(BaseModel):
    key: str
    cluster: int
    name: str  # name of the cluster, e.g. "Les Centristes"
    display_name: str  # "Utilisateur IA · Cluster 8 « Les Centristes » (inspiré par Cluster17)"
    share: int  # approximate share of the French population, per Cluster17 (%)
    url: str  # the cluster's page on cluster17.com
    portrait: str
    picks: list[AiPickOut]  # its une for `edition_date` (the latest published edition)
    composed_today: bool  # its une for the edition in progress is recorded (content hidden until the closing)


class CreditOut(BaseModel):
    name: str
    url: str


class AiUsersOut(BaseModel):
    source: CreditOut
    edition_date: date | None
    current_edition_date: date
    users: list[AiUserOut]


# --- Notifications (Web Push) ---


class PushConfigOut(BaseModel):
    enabled: bool
    public_key: str | None  # VAPID public key (applicationServerKey), base64url
    reminder_hours: list[int]


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=100)
    auth: str = Field(min_length=1, max_length=40)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=1000)
    keys: PushKeys
    publication: bool = True
    reminder_hour: Literal[9, 12, 16] | None = None


class PushEndpoint(BaseModel):
    endpoint: str = Field(min_length=1, max_length=1000)


class PushPreferencesOut(BaseModel):
    publication: bool
    reminder_hour: int | None
