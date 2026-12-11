"""Spoken reminders, for elders who can't read or write.

At each reminder time the elder's phone or tablet speaks a message aloud in their
language (a daily check-in, their medicines, or a message the family typed) and
shows a big "Done" button:

  1. At the time, a reminder is created (status "pending") and a notification is
     sent to wake the elder's phone. The elder's screen asks for due reminders every
     30 seconds, speaks them and reports "spoken".
  2. Tapping Done marks it "done". For a check-in reminder that counts as today's
     check-in; for a medicine reminder the doses due at that time are marked taken.
  3. Not done after VOICE_RETRY_MINUTES: it is said again (a second reminder).
  4. Still not done after another VOICE_RETRY_MINUTES: the first caregiver is told.

The speaking itself happens on the elder's device (the browser's built-in voice), so
it costs nothing and works without any calling service.
"""
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (Alert, AlertType, CheckIn, CheckInMethod, Elder, Medicine, VoiceCall,
                        VoiceReminder, utcnow)
from app.services import notifications as n
from app.services import push
from app.services.escalation import elder_local_now, has_checked_in, resolve_missed_alerts
from app.services.medicines import mark_dose_taken

logger = logging.getLogger("voice")

VOICE_LANGUAGES = {"en": "English", "hi": "Hindi", "kn": "Kannada", "ta": "Tamil", "te": "Telugu"}
WAITING = ("pending", "spoken")  # said (or about to be said) but Done not tapped yet

# Word on the big button, so the message can say "tap the green Done button" in each language
DONE_WORD = {"en": "Done", "hi": "हो गया", "kn": "ಆಯಿತು", "ta": "முடிந்தது", "te": "అయింది"}

# Ready-made messages. NOTE: have a native speaker check these before real elders hear them.
TEMPLATES = {
    "checkin": {
        "en": "Hello {name}. This is Elder Companion. If you are okay, please tap the green Done button.",
        "hi": "नमस्ते {name}। यह एल्डर कम्पेनियन है। अगर आप ठीक हैं, तो कृपया हरे रंग का 'हो गया' बटन दबाएँ।",
        "kn": "ನಮಸ್ಕಾರ {name}. ಇದು ಎಲ್ಡರ್ ಕಂಪ್ಯಾನಿಯನ್. ನೀವು ಚೆನ್ನಾಗಿದ್ದರೆ, ದಯವಿಟ್ಟು ಹಸಿರು 'ಆಯಿತು' ಬಟನ್ ಒತ್ತಿರಿ.",
        "ta": "வணக்கம் {name}. இது எல்டர் கம்பானியன். நீங்கள் நலமாக இருந்தால், தயவுசெய்து பச்சை 'முடிந்தது' பொத்தானை அழுத்தவும்.",
        "te": "నమస్కారం {name}. ఇది ఎల్డర్ కంపానియన్. మీరు బాగుంటే, దయచేసి ఆకుపచ్చ 'అయింది' బటన్ నొక్కండి.",
    },
    "medicine": {
        "en": "Hello {name}. It is time to take your medicine: {meds}. After you take it, please tap the green Done button.",
        "hi": "नमस्ते {name}। आपकी दवा लेने का समय हो गया है: {meds}। दवा लेने के बाद, कृपया हरे रंग का 'हो गया' बटन दबाएँ।",
        "kn": "ನಮಸ್ಕಾರ {name}. ನಿಮ್ಮ ಔಷಧಿ ತೆಗೆದುಕೊಳ್ಳುವ ಸಮಯವಾಗಿದೆ: {meds}. ತೆಗೆದುಕೊಂಡ ನಂತರ, ದಯವಿಟ್ಟು ಹಸಿರು 'ಆಯಿತು' ಬಟನ್ ಒತ್ತಿರಿ.",
        "ta": "வணக்கம் {name}. உங்கள் மருந்து எடுத்துக்கொள்ளும் நேரம் வந்துவிட்டது: {meds}. எடுத்துக்கொண்ட பிறகு, தயவுசெய்து பச்சை 'முடிந்தது' பொத்தானை அழுத்தவும்.",
        "te": "నమస్కారం {name}. మీ మందు వేసుకునే సమయం అయింది: {meds}. వేసుకున్న తర్వాత, దయచేసి ఆకుపచ్చ 'అయింది' బటన్ నొక్కండి.",
    },
}
MEDICINE_FALLBACK = {"en": "your medicines", "hi": "आपकी दवाइयाँ", "kn": "ನಿಮ್ಮ ಔಷಧಿಗಳು",
                     "ta": "உங்கள் மருந்துகள்", "te": "మీ మందులు"}


# ---------- Messages ----------
def _due_medicines(db: Session, elder: Elder, at: time | None) -> list[Medicine]:
    meds = db.scalars(select(Medicine).where(Medicine.elder_id == elder.id, Medicine.is_active.is_(True))).all()
    return [m for m in meds if at is not None and at in m.time_list()]


def build_message(db: Session, reminder: VoiceReminder, elder: Elder, at: time | None) -> str:
    lang = reminder.language if reminder.language in VOICE_LANGUAGES else "en"
    if reminder.kind == "custom":
        return reminder.message or reminder.label
    if reminder.kind == "medicine":
        due = _due_medicines(db, elder, at) or db.scalars(select(Medicine).where(
            Medicine.elder_id == elder.id, Medicine.is_active.is_(True))).all()
        names = ", ".join(m.name for m in due) or MEDICINE_FALLBACK[lang]
        return TEMPLATES["medicine"][lang].format(name=elder.name, meds=names)
    return TEMPLATES["checkin"][lang].format(name=elder.name)


# ---------- Creating and finishing reminders ----------
def create_prompt(db: Session, reminder: VoiceReminder, elder: Elder, day: date, at: time | None,
                  attempt: int) -> VoiceCall:
    """Queue a reminder for the elder's device to speak, and wake their phone with a notification.

    attempt: 1 = at the reminder time, 2 = the repeat, 0 = a test sent by the family.
    """
    prompt = VoiceCall(reminder_id=reminder.id, elder_id=elder.id, local_date=day, scheduled_time=at,
                       attempt=attempt, status="pending", language=reminder.language,
                       message=build_message(db, reminder, elder, at))
    db.add(prompt)
    db.flush()
    logger.warning("[SPOKEN REMINDER -> %s] (%s) %s", elder.name,
                   VOICE_LANGUAGES.get(prompt.language, prompt.language), prompt.message)
    try:
        sent = push.send_to_user(db, elder.user_id, f"🔔 {reminder.label}", prompt.message)
        prompt.detail = f"notification sent to {sent} device(s)" if sent else "waiting for the elder's screen"
    except Exception as exc:  # a notification problem must never stop the reminder itself
        logger.exception("Push notification failed for elder %s", elder.id)
        prompt.detail = f"notification failed: {type(exc).__name__}"
    return prompt


def due_prompts(db: Session, elder: Elder) -> list[VoiceCall]:
    """Today's reminders the elder's screen should speak or keep showing (Done not tapped yet)."""
    today = elder_local_now(elder, utcnow()).date()
    return db.scalars(select(VoiceCall).where(
        VoiceCall.elder_id == elder.id, VoiceCall.local_date == today, VoiceCall.status.in_(WAITING)
    ).order_by(VoiceCall.created_at)).all()


def mark_spoken(prompt: VoiceCall) -> None:
    if prompt.status == "pending":
        prompt.status = "spoken"
        prompt.updated_at = utcnow()


def mark_done(db: Session, prompt: VoiceCall, elder: Elder) -> None:
    """The elder tapped Done: count it as a check-in, or mark the doses taken."""
    prompt.status = "done"
    prompt.updated_at = utcnow()
    reminder = prompt.reminder
    if reminder is None or prompt.attempt == 0:  # a test reminder changes nothing else
        return
    if reminder.kind == "checkin" and not has_checked_in(db, elder.id, prompt.local_date):
        db.add(CheckIn(elder_id=elder.id, local_date=prompt.local_date, method=CheckInMethod.voice))
        resolve_missed_alerts(db, elder.id, prompt.local_date, note="Elder tapped Done on a spoken reminder")
    elif reminder.kind == "medicine":
        for med in _due_medicines(db, elder, prompt.scheduled_time):
            mark_dose_taken(db, elder, med, prompt.scheduled_time, prompt.local_date)


def _alert_family_ignored(db: Session, elder: Elder, reminder: VoiceReminder, prompt: VoiceCall) -> None:
    when = prompt.scheduled_time.strftime("%H:%M") if prompt.scheduled_time else "today"
    message = (f"🔊 {elder.name} didn't respond to the \"{reminder.label}\" reminder at {when}, "
               f"even after it was said twice. Please check on them.")
    alert = Alert(elder_id=elder.id, type=AlertType.wellbeing, rule="voice_unanswered",
                  local_date=prompt.local_date, message=message)
    db.add(alert)
    db.flush()
    contacts = sorted(elder.contacts, key=lambda c: (c.priority, c.id))
    if contacts:
        n.notify_contact(db, alert, contacts[0], f"{message}\n{n.reach_links(elder)}")
        alert.escalation_level = 1
        alert.last_escalated_at = utcnow()
    prompt.status = "ignored"
    prompt.family_alerted = True
    prompt.updated_at = utcnow()


# ---------- Scheduler ----------
def process_reminder(db: Session, reminder: VoiceReminder, elder: Elder, now_utc: datetime) -> None:
    local_now = elder_local_now(elder, now_utc)
    today = local_now.date()
    if reminder.once_date is not None:  # "just once" on a date
        if today > reminder.once_date:  # the day has passed: switch it off
            reminder.is_active = False
            return
        if today < reminder.once_date:
            return
    elif today.weekday() not in reminder.day_list():
        return
    created_local = elder_local_now(elder, reminder.created_at)
    wait = timedelta(minutes=get_settings().voice_retry_minutes)
    for t in reminder.time_list():
        due = datetime.combine(today, t, tzinfo=local_now.tzinfo)
        if local_now < due or created_local > due:
            continue
        prompts = {p.attempt: p for p in db.scalars(select(VoiceCall).where(
            VoiceCall.reminder_id == reminder.id, VoiceCall.local_date == today, VoiceCall.scheduled_time == t))}
        first, second = prompts.get(1), prompts.get(2)
        if first is None:
            if local_now < due + timedelta(minutes=30):  # don't remind hours late (e.g. after the server was off)
                create_prompt(db, reminder, elder, today, t, attempt=1)
            continue
        if first.status in WAITING and second is None and now_utc >= first.created_at + wait:
            first.status = "repeated"
            first.updated_at = utcnow()
            create_prompt(db, reminder, elder, today, t, attempt=2)
        elif (second is not None and second.status in WAITING and not second.family_alerted
              and now_utc >= second.created_at + wait):
            _alert_family_ignored(db, elder, reminder, second)


def run_voice_cycle(db: Session, now_utc: datetime | None = None) -> None:
    now_utc = now_utc or utcnow()
    reminders = db.scalars(select(VoiceReminder).join(Elder).where(
        VoiceReminder.is_active.is_(True), Elder.is_active.is_(True)))
    for reminder in reminders.all():
        try:
            process_reminder(db, reminder, reminder.elder, now_utc)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Voice reminder %s failed", reminder.id)
