"""Voice reminders: the family types or records a message; the elder's phone/tablet gives it to them at the set
time (text, spoken aloud, or the recorded voice) with a big Done button."""
import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.languages import DONE_WORD
from app.models import User, VoiceCall, VoiceReminder, utcnow
from app.schemas import (MAX_RECORDING_BYTES, TranslateIn, TranslateOut, VoiceCallOut, VoicePromptOut,
                         VoiceReminderIn, VoiceReminderOut,
                         VoiceReminderUpdate, times_to_str)
from app.security import get_current_user, get_elder_or_404, require_family
from app.services.escalation import elder_local_now
from app.services.translate import TranslationError, translate
from app.services.voice import (WAITING, build_message, create_prompt, due_prompts, mark_done,
                                mark_spoken)

logger = logging.getLogger("voice")

router = APIRouter(prefix="/elders/{elder_id}/voice", tags=["voice reminders"])


def to_out(db: Session, reminder: VoiceReminder) -> VoiceReminderOut:
    out = VoiceReminderOut.model_validate(reminder)
    out.has_recording = reminder.audio_type is not None
    first = reminder.time_list()[0] if reminder.time_list() else None
    out.preview = build_message(db, reminder, reminder.elder, first)
    return out


def _auto_translate(r: VoiceReminder) -> None:
    """Translate the typed message into the elder's language if the family didn't (keeps the original on failure)."""
    if not r.message or r.source_language == r.language:
        return
    try:
        r.translated = translate(r.message, r.source_language, r.language).text
    except TranslationError as exc:
        logger.warning("Reminder %s not translated: %s", r.id, exc)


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
                      source_language=body.source_language,
                      translated=(body.translated or "").strip() or None,
                      times=times_to_str(body.times), days="".join(str(d) for d in body.days),
                      delivery=body.delivery, once_date=body.once_date)
    if r.kind == "custom" and r.message and not r.translated:
        _auto_translate(r)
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
    if changes.pop("repeat", None):  # back to repeating on the chosen days
        r.once_date = None
    for field, value in changes.items():
        if value is not None:
            setattr(r, field, value)
    if "message" in changes and changes["message"] is not None:
        r.message = changes["message"].strip() or None
    if "translated" in changes:
        r.translated = (changes["translated"] or "").strip() or None
    elif r.kind == "custom" and ({"message", "language", "source_language"} & changes.keys()):
        r.translated = None  # the old translation no longer matches
        _auto_translate(r)
    if r.kind == "custom" and r.delivery != "recording" and not r.message:
        raise HTTPException(status_code=422, detail="Type the message, or choose to record your voice")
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
def test_reminder(elder_id: int, reminder_id: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Send this reminder to the elder's device right now, to try it out (nothing is recorded as done)."""
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    r = _get(db, elder.id, reminder_id)
    today = elder_local_now(elder, utcnow()).date()
    prompt = create_prompt(db, r, elder, today, at=None, attempt=0)  # attempt 0 = test
    db.commit()
    db.refresh(prompt)
    return prompt


# ---------- Used by the elder's screen ----------
def _prompt_out(p: VoiceCall) -> VoicePromptOut:
    r = p.reminder
    return VoicePromptOut(id=p.id, label=r.label if r else "Reminder", kind=r.kind if r else "custom",
                          language=p.language, message=p.message, status=p.status, attempt=p.attempt,
                          scheduled_time=p.scheduled_time, done_word=DONE_WORD.get(p.language, "Done"),
                          delivery=r.delivery if r else "both", reminder_id=p.reminder_id,
                          has_recording=bool(r and r.audio_type),
                          original=r.message if r and r.message and r.message != p.message else None,
                          original_language=(r.source_language or "en") if r and r.message else None)


def _elder_prompt(db: Session, user: User, elder_id: int, prompt_id: int):
    elder = get_elder_or_404(db, user, elder_id)
    if elder.user_id != user.id:
        raise HTTPException(status_code=403, detail="Only the elder's own app can answer a reminder")
    p = db.get(VoiceCall, prompt_id)
    if p is None or p.elder_id != elder.id:
        raise HTTPException(status_code=404, detail="Reminder not found")
    return elder, p


@router.get("/due", response_model=list[VoicePromptOut])
def due(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Reminders the elder's screen should speak now (the screen asks every 30 seconds)."""
    elder = get_elder_or_404(db, user, elder_id)
    return [_prompt_out(p) for p in due_prompts(db, elder)]


@router.post("/prompts/{prompt_id}/spoken", response_model=VoicePromptOut)
def spoken(elder_id: int, prompt_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _, p = _elder_prompt(db, user, elder_id, prompt_id)
    mark_spoken(p)
    db.commit()
    return _prompt_out(p)


@router.post("/prompts/{prompt_id}/done", response_model=VoicePromptOut)
def done(elder_id: int, prompt_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder, p = _elder_prompt(db, user, elder_id, prompt_id)
    if p.status not in WAITING and p.status != "repeated":
        raise HTTPException(status_code=409, detail="This reminder is already finished")
    mark_done(db, p, elder)
    db.commit()
    return _prompt_out(p)


@router.get("/calls", response_model=list[VoiceCallOut])
def history(elder_id: int, days: int = Query(7, ge=1, le=90),
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    since = elder_local_now(elder, utcnow()).date() - timedelta(days=days - 1)
    return db.scalars(select(VoiceCall).where(VoiceCall.elder_id == elder.id, VoiceCall.local_date >= since)
                      .order_by(VoiceCall.created_at.desc()).limit(100)).all()


# ---------- Recorded voice messages ----------
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/aac")


@router.put("/reminders/{reminder_id}/recording", response_model=VoiceReminderOut)
async def save_recording(elder_id: int, reminder_id: int, request: Request, user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """Save the family's recorded voice for this reminder (the raw audio file is the request body)."""
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    r = _get(db, elder.id, reminder_id)
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind not in AUDIO_TYPES:
        raise HTTPException(status_code=415, detail="That isn't an audio recording")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=422, detail="The recording is empty")
    if len(data) > MAX_RECORDING_BYTES:
        raise HTTPException(status_code=413, detail="The recording is too long. Please keep it under a minute.")
    r.audio, r.audio_type = data, kind
    r.delivery = "voice"  # a recording is heard, so it's a voice reminder
    db.commit()
    db.refresh(r)
    return to_out(db, r)


@router.get("/reminders/{reminder_id}/recording")
def get_recording(elder_id: int, reminder_id: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """The recorded voice, for the family to listen back and for the elder's screen to play."""
    elder = get_elder_or_404(db, user, elder_id)
    r = _get(db, elder.id, reminder_id)
    if r.audio_type is None or not r.audio:
        raise HTTPException(status_code=404, detail="No recording for this reminder")
    return Response(content=r.audio, media_type=r.audio_type, headers={"Cache-Control": "private, max-age=300"})


@router.delete("/reminders/{reminder_id}/recording", response_model=VoiceReminderOut)
def delete_recording(elder_id: int, reminder_id: int, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    r = _get(db, elder.id, reminder_id)
    r.audio, r.audio_type = None, None
    if r.kind == "custom" and not r.message:
        r.message = r.label  # something to show and say instead
    db.commit()
    db.refresh(r)
    return to_out(db, r)


# ---------- Translation ----------
@router.post("/translate", response_model=TranslateOut)
def translate_message(elder_id: int, body: TranslateIn, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """Translate a message into the elder's language, so the family can check it before saving."""
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    try:
        t = translate(body.text, body.source, body.target)
    except TranslationError as exc:
        raise HTTPException(status_code=502, detail=f"{exc} You can type the translation yourself.") from exc
    return TranslateOut(text=t.text, provider=t.provider)
