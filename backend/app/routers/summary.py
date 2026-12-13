"""Weekly summary email: send this week's summary to yourself now (to see what it looks like)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import get_current_user, get_elder_or_404, require_family
from app.services.escalation import elder_local_date
from app.services.summary import collect_week, send_summary, write_email

router = APIRouter(tags=["summary"])


class SummaryOut(BaseModel):
    sent_to: str
    delivered: bool
    subject: str
    body: str


@router.post("/elders/{elder_id}/weekly-summary/send", response_model=SummaryOut)
def send_now(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    if not user.email:
        raise HTTPException(status_code=400, detail="Your account has no email address. "
                                                    "Log in with your email to get the summary.")
    today = elder_local_date(elder)
    subject, body = write_email(collect_week(db, elder, today), user.name)
    [(_, ok)] = send_summary(db, elder, today, [user])
    return SummaryOut(sent_to=user.email, delivered=ok, subject=subject, body=body)
