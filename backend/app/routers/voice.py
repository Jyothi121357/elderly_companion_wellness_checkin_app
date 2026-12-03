"""Voice reminders: the family sets up calls; the elder's phone rings and a voice speaks the message."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, VoiceCall, VoiceReminder, utcnow
from app.schemas import (VoiceCallOut, VoiceReminderIn, VoiceReminderOut, VoiceReminderUpdate,
                         times_to_str)
from app.security import get_current_user, get_elder_or_404, require_family
from app.services.escalation import elder_local_now
from app.services.voice import build_message, place_call

router = APIRouter(prefix="/elders/{elder_id}/voice", tags=["voice reminders"])


def to_out(db: Session, reminder: VoiceReminder) -> VoiceReminderOut:
    out = VoiceReminderOut.model_validate(reminder)
    first = reminder.time_list()[0] if reminder.time_list() else None
    out.preview = build_message(db, reminder, reminder.elder, first)
    return out


def _get(db: Session, elder_id: int, reminder_id: int) -> VoiceReminder:
    r = db.get(VoiceReminder, reminder_id)
    if r is None or r.elder_id != elder_id:
        raise HTTPException(status_code=404, detail="Reminder not found")
    return r


@router.get("/reminders", response_model=list[VoiceReminderOut])
def list_reminders(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    rows = db.scalars(select(VoiceReminder).where(VoiceReminder.elder_id == elder.id).order_by(VoiceReminder.id))
    return [to_out(db, r) for r in rows]


@router.post("/reminders", response_model=VoiceReminderOut, status_code=201)
def add_reminder(elder_id: int, body: VoiceReminderIn, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    r = VoiceReminder(elder_id=elder.id, label=body.label, kind=body.kind,
                      message=body.message.strip() if body.message else None, language=body.language,
                      times=times_to_str(body.times), days="".join(str(d) for d in body.days))
    db.add(r)
    db.commit()
    db.refresh(r)
    return to_out(db, r)


@router.patch("/reminders/{reminder_id}", response_model=VoiceReminderOut)
def update_reminder(elder_id: int, reminder_id: int, body: VoiceReminderUpdate,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    r = _get(db, elder.id, reminder_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("times") is not None:
        changes["times"] = times_to_str(changes["times"])
    if changes.get("days") is not None:
        changes["days"] = "".join(str(d) for d in changes["days"])
    for field, value in changes.items():
        if value is not None:
            setattr(r, field, value)
    if r.kind == "custom" and not (r.message and r.message.strip()):
        raise HTTPException(status_code=422, detail="Type the message to be spoken")
    db.commit()
    db.refresh(r)
    return to_out(db, r)


@router.delete("/reminders/{reminder_id}", status_code=204)
def delete_reminder(elder_id: int, reminder_id: int, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    db.delete(_get(db, elder.id, reminder_id))
    db.commit()
    return Response(status_code=204)


@router.post("/reminders/{reminder_id}/test", response_model=VoiceCallOut)
def test_call(elder_id: int, reminder_id: int, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """Ring the elder right now with this reminder, to try it out."""
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    r = _get(db, elder.id, reminder_id)
    today = elder_local_now(elder, utcnow()).date()
    call = place_call(db, r, elder, today, at=None, attempt=0)  # attempt 0 = test call
    db.commit()
    db.refresh(call)
    return call


@router.get("/calls", response_model=list[VoiceCallOut])
def call_history(elder_id: int, days: int = Query(7, ge=1, le=90),
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    since = elder_local_now(elder, utcnow()).date() - timedelta(days=days - 1)
    return db.scalars(select(VoiceCall).where(VoiceCall.elder_id == elder.id, VoiceCall.local_date >= since)
                      .order_by(VoiceCall.created_at.desc()).limit(100)).all()
