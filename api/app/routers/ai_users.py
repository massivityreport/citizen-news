"""Public page of the AI users: who they are (Cluster17 personas) and their une of the latest published edition."""

from datetime import datetime

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import clock
from app.schemas import AiPickOut, AiUserOut, AiUsersOut, CreditOut
from app.services.ai_users import ai_users_view

router = APIRouter()


@router.get("/ia", response_model=AiUsersOut)
def ai_users(response: Response, db: Session = Depends(get_session), now: datetime = Depends(clock)) -> AiUsersOut:
    view = ai_users_view(db, now)
    response.headers["Cache-Control"] = "public, max-age=30"
    return AiUsersOut(
        source=CreditOut(name=view.source_name, url=view.source_url),
        edition_date=view.edition_date,
        current_edition_date=view.current_edition_date,
        users=[
            AiUserOut(
                key=u.persona.key,
                cluster=u.persona.number,
                name=u.persona.name,
                display_name=u.display_name,
                share=u.persona.share,
                url=u.persona.url,
                portrait=u.persona.portrait,
                picks=[AiPickOut(topic_id=p.topic_id, title=p.title, reason=p.reason, rank=p.rank) for p in u.picks],
                composed_today=u.composed_today,
            )
            for u in view.users
        ],
    )
