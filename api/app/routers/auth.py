import logging

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import SESSION_COOKIE, clock, client_ip, current_account, session_token
from app.models.entities import Account
from app.schemas import DraftConflictOut, DraftResult, EmailOut, MagicLinkRequest, VerifyOut, VerifyRequest
from app.services import ai_users, auth, une
from app.services.ratelimit import RateLimiter, email_key, enforce, get_rate_limiter
from app.services.mailer import Mailer, get_mailer, login_message
from config.settings import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)


def _send_login_email(mailer: Mailer, email: str, link: str, ttl_minutes: int) -> None:
    subject, body = login_message(link, ttl_minutes)
    try:
        mailer.send(email, subject, body)
    except Exception:
        # Never log the link or the address here; a failure must not reveal anything to the caller either.
        logger.error("Échec de l'envoi du lien de connexion", exc_info=False)


@router.post("/auth/magic-link", status_code=202)
def magic_link(
    request: Request,
    body: MagicLinkRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_session),
    mailer: Mailer = Depends(get_mailer),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict:
    """Always the same answer, whether or not the account exists."""
    settings = get_settings()
    window = settings.rate_limit_window_seconds
    enforce(limiter, f"magic-link:ip:{client_ip(request)}", settings.rate_limit_magic_link_per_ip, window)
    enforce(limiter, f"magic-link:email:{email_key(body.email)}", settings.rate_limit_magic_link_per_email, window)
    auth.purge_expired(db)  # login_tokens hold e-mail addresses: do not wait for a successful verify
    token = auth.create_login_token(db, body.email, draft_topic_ids=body.draft.topic_ids if body.draft else None)
    background.add_task(
        _send_login_email, mailer, body.email, auth.login_link(token), settings.login_token_ttl_minutes
    )
    return {}


@router.post("/auth/verify", response_model=VerifyOut)
def verify(
    request: Request,
    body: VerifyRequest,
    response: Response,
    db: Session = Depends(get_session),
    limiter: RateLimiter = Depends(get_rate_limiter),
    at: datetime = Depends(clock),
):
    settings = get_settings()
    enforce(limiter, f"verify:ip:{client_ip(request)}", settings.rate_limit_verify_per_ip, settings.rate_limit_window_seconds)
    consumed = auth.consume_login_token(db, body.token)
    if consumed is None:
        raise HTTPException(status_code=400, detail="Lien de connexion invalide ou expiré")
    email, draft_topic_ids = consumed
    if email.lower().endswith("@" + ai_users.EMAIL_DOMAIN):  # nobody logs in as an AI user (nor pre-creates one)
        raise HTTPException(status_code=400, detail="Lien de connexion invalide ou expiré")
    account = auth.get_or_create_account(db, email)
    token, lifetime = auth.create_session(db, account)
    auth.purge_expired(db)
    response.set_cookie(SESSION_COOKIE, token, **_cookie_attrs(max_age=lifetime))
    return VerifyOut(email=account.email, draft=_merge_draft(db, account, draft_topic_ids, at))


def _merge_draft(db: Session, account: Account, topic_ids: list[int], at: datetime) -> DraftResult | None:
    """Merge the draft into the account's une if the edition is open (same rule as /me/une/merge), UNLESS the account
    already has a une for this edition and the draft would change it: then nothing is written and the conflict is
    returned, the citizen decides. Never fails the login (on failure: added 0, everything ignored), never logs the draft."""
    if not topic_ids:
        return None
    try:
        conflict = une.draft_conflict(db, account.id, topic_ids, at)
        db.rollback()  # read only: no transaction left open
        if conflict is not None:
            return DraftResult(
                added=0,
                ignored=conflict.ignored,
                conflict=DraftConflictOut(
                    edition_date=conflict.state.edition_date,
                    une_count=conflict.une_count,
                    une_last_added_at=conflict.une_last_added_at,
                    topic_ids=conflict.topic_ids,
                ),
            )
        result = une.merge(db, account.id, topic_ids, at)
    except une.UneClosed:
        return None  # closed edition: the draft is dropped, nothing is written
    except Exception:
        logger.error("Échec de la fusion du brouillon", exc_info=False)
        db.rollback()
        return DraftResult(added=0, ignored=len(topic_ids))  # the citizen learns the draft was not taken
    return DraftResult(added=result.added, ignored=result.ignored)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_session)) -> Response:
    token = session_token(request)
    if token:
        auth.revoke_session(db, token)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, **_cookie_attrs())
    return response


@router.get("/me", response_model=EmailOut)
def me(account: Account = Depends(current_account)):
    return EmailOut(email=account.email)


def _cookie_attrs(**extra) -> dict:
    return {"httponly": True, "samesite": "lax", "secure": get_settings().cookie_secure, "path": "/", **extra}
