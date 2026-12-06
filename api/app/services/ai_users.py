"""AI users: one persona per cluster of the Cluster17 typology (config/ai_personas.yaml), composing their une every day.

Why: with few citizens, the collective une would be thin. The AI users are a public, labelled prior: each one counts
as ONE participant like any citizen, so their weight fades as real citizens join (16 of 20 participants at launch,
16 of 2 000 later). They only pick topics; the short reason of each pick is public after the closing (page /ia), never
before (no herding: approval counters are never shown before the publication).

- Accounts: `is_ai`, a public `display_name`, `persona_key`; e-mail in a reserved `.invalid` domain, and the login
  refuses them (routers/auth.py): nobody can act as an AI user.
- When: `AI_UNE_LEAD_MINUTES` before the closing (worker tick, see cli.py), once per edition: a persona whose une is
  already recorded is skipped, a failed one is retried at the next tick until the closing.
- Model: any LiteLLM model (`AI_MODEL`), provider key from its usual environment variable. The model call happens
  OUTSIDE any transaction; the write goes through `une.replace` (same locks and closing rules as a citizen).
"""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.entities import MAX_UNE_TOPICS, Account, Edition, EditionTopic, Selection, Topic
from app.services import une
from app.services.edition_calendar import edition_state
from app.services.pool import eligible_pool
from config.settings import get_settings

log = logging.getLogger(__name__)

PERSONAS_PATH = Path(__file__).resolve().parents[2] / "config" / "ai_personas.yaml"
EMAIL_DOMAIN = "ia.citizen-news.invalid"  # reserved TLD: no mail can ever reach it
SUMMARY_CHARS = 240
REASON_CHARS = 200

Messages = list[dict[str, str]]
Completer = Callable[[Messages], str]


@dataclass(frozen=True)
class Persona:
    key: str
    number: int
    name: str
    share: int
    url: str
    portrait: str

    @property
    def display_name(self) -> str:
        return f"Utilisateur IA · Cluster {self.number} « {self.name} » (inspiré par Cluster17)"

    @property
    def email(self) -> str:
        return f"{self.key}@{EMAIL_DOMAIN}"


@dataclass(frozen=True)
class PersonaFile:
    source_name: str
    source_url: str
    personas: tuple[Persona, ...]


@lru_cache
def load_personas(path: Path = PERSONAS_PATH) -> PersonaFile:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    personas = tuple(
        Persona(key=p["key"], number=p["number"], name=p["name"], share=p["share"], url=p["url"], portrait=" ".join(p["portrait"].split()))
        for p in data["personas"]
    )
    keys = [p.key for p in personas]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{path} : clés de persona en double")
    return PersonaFile(data["source"]["name"], data["source"]["url"], personas)


def sync_accounts(session: Session) -> dict[str, int]:
    """Create or update one account per persona (idempotent). Returns persona key -> account id. Does not commit."""
    ids = {}
    for p in load_personas().personas:
        values = {"email": p.email, "is_ai": True, "display_name": p.display_name, "persona_key": p.key}
        session.execute(
            pg_insert(Account)
            .values(**values)
            .on_conflict_do_update(index_elements=["persona_key"], set_={"email": p.email, "is_ai": True, "display_name": p.display_name})
        )
        ids[p.key] = session.scalar(select(Account.id).where(Account.persona_key == p.key))
    return ids


# --- The model ---


def litellm_completer(**options) -> Completer:
    """The configured model (AI_MODEL, AI_API_BASE, AI_TIMEOUT_SECONDS). `options`: extra completion parameters
    (e.g. temperature), dropped by LiteLLM when the provider does not support them. Also used by services/themes.py."""
    settings = get_settings()

    def complete(messages: Messages) -> str:
        import litellm  # heavy import: only in the worker, only when used

        response = litellm.completion(
            model=settings.ai_model,
            messages=messages,
            api_base=settings.ai_api_base or None,
            timeout=settings.ai_timeout_seconds,
            drop_params=True,
            **options,
        )
        return response.choices[0].message.content or ""

    return complete


SYSTEM = """Tu incarnes un utilisateur IA de Citizen News, clairement présenté comme tel au public. Citizen News est un \
journal dont la une est composée chaque jour par les citoyens : chacun choisit, parmi les sujets d'actualité du jour, \
les {n} sujets qui devraient selon lui faire la une. Tu représentes un profil d'électeurs français inspiré de la \
typologie de l'institut Cluster17 : « {name} » (cluster {number}, environ {share} % de la population).

Portrait du profil : {portrait}

Ta tâche : parmi les sujets proposés, choisis jusqu'à {n} sujets qu'une personne de ce profil jugerait les plus \
importants à mettre en une aujourd'hui, compte tenu de ses préoccupations et de ce qui compte dans sa vie. Choisir un \
sujet ne veut pas dire approuver ce qu'il raconte : c'est juger qu'on doit en parler. Reste plausible et nuancé, sans \
caricature ; une personne réelle s'intéresse aussi aux grands événements du jour, pas seulement à ses thèmes favoris.

Pour chaque sujet, donne une raison courte (une phrase, {reason} caractères au plus), sobre et respectueuse, sans \
inventer de faits absents du titre ou du résumé.

Réponds uniquement par un objet JSON, sans texte autour :
{{"choix": [{{"id": 123, "raison": "…"}}]}}
Utilise seulement des identifiants de la liste."""


def build_messages(persona: Persona, topics: list[Topic], sources: dict[int, int], edition_date: date) -> Messages:
    lines = []
    for t in topics:
        summary = " ".join((t.summary or "").split())[:SUMMARY_CHARS]
        lines.append(f"- id {t.id} · {sources[t.id]} médias · {t.title}" + (f" — {summary}" if summary else ""))
    system = SYSTEM.format(
        n=MAX_UNE_TOPICS, name=persona.name, number=persona.number, share=persona.share, portrait=persona.portrait,
        reason=REASON_CHARS,
    )
    user = f"Sujets du jour (édition du {edition_date.isoformat()}) :\n" + "\n".join(lines)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_choices(text: str, allowed: set[int]) -> list[tuple[int, str]]:
    """The valid picks of a model answer, in order: known ids only, no duplicates, at most 10. Never raises."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return []
    items = data.get("choix") if isinstance(data, dict) else None
    picks: list[tuple[int, str]] = []
    seen = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            topic_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        if topic_id not in allowed or topic_id in seen:
            continue
        seen.add(topic_id)
        reason = " ".join(str(item.get("raison") or "").split())[:REASON_CHARS]
        picks.append((topic_id, reason))
        if len(picks) == MAX_UNE_TOPICS:
            break
    return picks


# --- The daily composition ---


@dataclass
class ComposeReport:
    edition_date: date | None = None
    composed: list[str] = field(default_factory=list)
    already: int = 0
    failed: list[str] = field(default_factory=list)
    skipped: str | None = None  # why nothing was attempted


def is_due(state, now: datetime) -> bool:
    return state.open and (state.closes_at - now).total_seconds() <= get_settings().ai_une_lead_minutes * 60


def compose_ai_unes(session: Session, now: datetime, complete: Completer | None = None, *, force: bool = False) -> ComposeReport:
    """Compose the une of every AI user that has none yet for the edition in progress.
    `force`: do not wait for the lead time before the closing (the edition must still be open)."""
    report = ComposeReport()
    state = edition_state(session, now)
    report.edition_date = state.edition_date
    if not state.open:
        session.rollback()
        report.skipped = "édition fermée"
        return report
    if not force and not is_due(state, now):
        session.rollback()
        report.skipped = "trop tôt"
        return report

    accounts = sync_accounts(session)
    session.commit()
    done = set(
        session.scalars(
            select(Selection.account_id).where(
                Selection.edition_date == state.edition_date, Selection.account_id.in_(accounts.values())
            )
        )
    )
    todo = [p for p in load_personas().personas if accounts[p.key] not in done]
    report.already = len(accounts) - len(todo)
    if not todo:
        session.rollback()
        return report
    pool = eligible_pool(session, now, edition_date=state.edition_date)
    sources = {e.topic_id: e.source_count for e in pool}
    order = {e.topic_id: (-e.source_count, -e.updated_at.timestamp(), e.topic_id) for e in pool}
    topics = sorted(session.scalars(select(Topic).where(Topic.id.in_(list(sources)))), key=lambda t: order[t.id]) if pool else []
    session.rollback()  # no transaction open during the (slow) model calls
    if not topics:
        report.skipped = "bassin vide"
        return report

    complete = complete or litellm_completer()
    allowed = {t.id for t in topics}
    for persona in todo:
        try:
            picks = parse_choices(complete(build_messages(persona, topics, sources, state.edition_date)), allowed)
            if not picks:
                raise ValueError("aucun choix valide dans la réponse du modèle")
            une.replace(session, accounts[persona.key], [t for t, _ in picks], now, reasons=dict(picks))
            report.composed.append(persona.key)
        except une.UneClosed:
            report.failed.append(persona.key)
            log.info("utilisateurs IA : la clôture est passée, arrêt")
            break
        except Exception:  # one persona failing never stops the others; retried at the next tick
            session.rollback()
            report.failed.append(persona.key)
            log.exception("utilisateurs IA : échec pour %s", persona.key)
    return report


# --- Public page (/api/ia) ---


@dataclass(frozen=True)
class AiPick:
    topic_id: int
    title: str
    reason: str
    rank: int | None  # rank in the published collective une, None when not in it


@dataclass(frozen=True)
class AiUser:
    persona: Persona
    display_name: str
    picks: list[AiPick]
    composed_today: bool  # une recorded for the edition in progress (its content stays hidden until the closing)


@dataclass(frozen=True)
class AiUsersView:
    source_name: str
    source_url: str
    edition_date: date | None  # the latest published edition, whose picks are shown
    current_edition_date: date
    users: list[AiUser]


def ai_users_view(session: Session, now: datetime) -> AiUsersView:
    personas = load_personas()
    accounts = {a.persona_key: a for a in session.scalars(select(Account).where(Account.is_ai, Account.persona_key.is_not(None)))}
    edition = session.scalar(select(Edition).order_by(Edition.edition_date.desc()).limit(1))
    current = edition_state(session, now).edition_date
    ids = [a.id for a in accounts.values()]
    picks: dict[int, list[AiPick]] = {}
    if edition and ids:
        ranks = dict(session.execute(select(EditionTopic.topic_id, EditionTopic.rank).where(EditionTopic.edition_id == edition.id)).all())
        rows = session.execute(
            select(Selection.account_id, Selection.topic_id, Topic.title, Selection.reason)
            .join(Topic, Topic.id == Selection.topic_id)
            .where(Selection.edition_date == edition.edition_date, Selection.account_id.in_(ids))
            .order_by(Selection.account_id, Selection.id)
        )
        for account_id, topic_id, title, reason in rows:
            picks.setdefault(account_id, []).append(AiPick(topic_id, title, reason or "", ranks.get(topic_id)))
    composed = set(
        session.scalars(select(Selection.account_id).where(Selection.edition_date == current, Selection.account_id.in_(ids)))
    ) if ids else set()
    users = []
    for p in personas.personas:
        account = accounts.get(p.key)
        users.append(
            AiUser(
                persona=p,
                display_name=account.display_name if account and account.display_name else p.display_name,
                picks=picks.get(account.id, []) if account else [],
                composed_today=bool(account and account.id in composed),
            )
        )
    return AiUsersView(personas.source_name, personas.source_url, edition.edition_date if edition else None, current, users)
