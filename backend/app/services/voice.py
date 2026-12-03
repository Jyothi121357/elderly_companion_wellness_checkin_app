"""Voice reminder calls, for elders who can't read or write.

At each reminder time the elder's phone rings and a voice speaks a message in
their language: a daily check-in ("press 1 if you're okay"), their medicines,
or a message the family typed. If the call isn't answered it rings once more;
if that isn't answered either, the first emergency contact is told.

NOTIFY_MODE=console -> calls are only printed in the terminal (status "logged")
NOTIFY_MODE=live    -> a real calling service is needed (e.g. Exotel or Twilio).
                       Until one is plugged in below, calls are recorded as
                       "not_configured" and nobody is alerted about them.
The calling service reports back to /webhooks/voice/status (answered, no
answer, or which key was pressed).
"""
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Alert, AlertType, Elder, Medicine, VoiceCall, VoiceReminder, utcnow
from app.services import notifications as n
from app.services.escalation import elder_local_now
from app.services.notifications import SendResult

logger = logging.getLogger("voice")

VOICE_LANGUAGES = {"en": "English", "hi": "Hindi", "kn": "Kannada", "ta": "Tamil", "te": "Telugu"}

# Ready-made messages. NOTE: have a native speaker check these before real elders hear them.
TEMPLATES = {
    "checkin": {
        "en": "Hello {name}. This is your daily check-in call from Elder Companion. If you are okay, please press 1.",
        "hi": "नमस्ते {name}। यह एल्डर कम्पेनियन से आपकी रोज़ की कॉल है। अगर आप ठीक हैं, तो कृपया 1 दबाएँ।",
        "kn": "ನಮಸ್ಕಾರ {name}. ಇದು ಎಲ್ಡರ್ ಕಂಪ್ಯಾನಿಯನ್‌ನಿಂದ ನಿಮ್ಮ ದಿನದ ಕರೆ. ನೀವು ಚೆನ್ನಾಗಿದ್ದರೆ, ದಯವಿಟ್ಟು 1 ಒತ್ತಿರಿ.",
        "ta": "வணக்கம் {name}. இது எல்டர் கம்பானியனின் தினசரி அழைப்பு. நீங்கள் நலமாக இருந்தால், தயவுசெய்து 1 ஐ அழுத்தவும்.",
        "te": "నమస్కారం {name}. ఇది ఎల్డర్ కంపానియన్ నుండి మీ రోజువారీ కాల్. మీరు బాగుంటే, దయచేసి 1 నొక్కండి.",
    },
    "medicine": {
        "en": "Hello {name}. It is time to take your medicine: {meds}. Please take it now.",
        "hi": "नमस्ते {name}। आपकी दवा लेने का समय हो गया है: {meds}। कृपया अभी ले लीजिए।",
        "kn": "ನಮಸ್ಕಾರ {name}. ನಿಮ್ಮ ಔಷಧಿ ತೆಗೆದುಕೊಳ್ಳುವ ಸಮಯವಾಗಿದೆ: {meds}. ದಯವಿಟ್ಟು ಈಗ ತೆಗೆದುಕೊಳ್ಳಿ.",
        "ta": "வணக்கம் {name}. உங்கள் மருந்து எடுத்துக்கொள்ளும் நேரம் வந்துவிட்டது: {meds}. தயவுசெய்து இப்போது எடுத்துக்கொள்ளுங்கள்.",
        "te": "నమస్కారం {name}. మీ మందు వేసుకునే సమయం అయింది: {meds}. దయచేసి ఇప్పుడే వేసుకోండి.",
    },
}
MEDICINE_FALLBACK = {"en": "your medicines", "hi": "आपकी दवाइयाँ", "kn": "ನಿಮ್ಮ ಔಷಧಿಗಳು",
                     "ta": "உங்கள் மருந்துகள்", "te": "మీ మందులు"}

# ---------- Calling providers ----------
class ConsoleVoice:
    def call(self, to: str, message: str, language: str, ref: int) -> SendResult:
        logger.warning("[VOICE CALL -> %s] (%s) %s", to, VOICE_LANGUAGES.get(language, language), message)
        return SendResult(True, "printed in the terminal (NOTIFY_MODE=console)")


class NotConfiguredVoice:
    def call(self, to: str, message: str, language: str, ref: int) -> SendResult:
        return SendResult(False, "no calling service is set up yet")


def get_voice_provider():
    if get_settings().notify_mode == "console":
        return ConsoleVoice()
    # TODO: plug in a real calling service here (Exotel / Twilio text-to-speech call with a "press 1" menu)
    return NotConfiguredVoice()


# ---------- Messages ----------
def build_message(db: Session, reminder: VoiceReminder, elder: Elder, at: time | None) -> str:
    lang = reminder.language if reminder.language in VOICE_LANGUAGES else "en"
    if reminder.kind == "custom":
        return reminder.message or ""
    if reminder.kind == "medicine":
        meds = db.scalars(select(Medicine).where(Medicine.elder_id == elder.id, Medicine.is_active.is_(True))).all()
        due = [m for m in meds if at is not None and at in m.time_list()] or meds
        names = ", ".join(m.name for m in due) or MEDICINE_FALLBACK[lang]
        return TEMPLATES["medicine"][lang].format(name=elder.name, meds=names)
    return TEMPLATES["checkin"][lang].format(name=elder.name)


def place_call(db: Session, reminder: VoiceReminder, elder: Elder, day: date, at: time | None, attempt: int) -> VoiceCall:
    call = VoiceCall(reminder_id=reminder.id, elder_id=elder.id, local_date=day, scheduled_time=at,
                     attempt=attempt, language=reminder.language, message=build_message(db, reminder, elder, at))
    db.add(call)
    db.flush()
    provider = get_voice_provider()
    try:
        result = provider.call(elder.phone, call.message, call.language, call.id)
    except Exception as exc:
        logger.exception("Voice call failed for elder %s", elder.id)
        result = SendResult(False, f"{type(exc).__name__}: {exc}")
    if isinstance(provider, ConsoleVoice):
        call.status = "logged"
    elif isinstance(provider, NotConfiguredVoice):
        call.status = "not_configured"
    else:
        call.status = "calling" if result.success else "failed"
    call.detail = result.detail
    call.updated_at = utcnow()
    return call


def _alert_family_unanswered(db: Session, elder: Elder, reminder: VoiceReminder, call: VoiceCall) -> None:
    when = call.scheduled_time.strftime("%H:%M") if call.scheduled_time else "today"
    message = (f"📞 {elder.name} didn't answer the {reminder.label} reminder call at {when}, "
               f"even after a second try. Please check on them.")
    alert = Alert(elder_id=elder.id, type=AlertType.wellbeing, rule="voice_unanswered",
                  local_date=call.local_date, message=message)
    db.add(alert)
    db.flush()
    contacts = sorted(elder.contacts, key=lambda c: (c.priority, c.id))
    if contacts:
        n.notify_contact(db, alert, contacts[0], f"{message}\n{n.reach_links(elder)}")
        alert.escalation_level = 1
        alert.last_escalated_at = utcnow()
    call.family_alerted = True


# ---------- Scheduler ----------
def process_reminder(db: Session, reminder: VoiceReminder, elder: Elder, now_utc: datetime) -> None:
    local_now = elder_local_now(elder, now_utc)
    today = local_now.date()
    if today.weekday() not in reminder.day_list():
        return
    created_local = elder_local_now(elder, reminder.created_at)
    retry_after = timedelta(minutes=get_settings().voice_retry_minutes)
    for t in reminder.time_list():
        due = datetime.combine(today, t, tzinfo=local_now.tzinfo)
        if local_now < due or created_local > due:
            continue
        calls = {c.attempt: c for c in db.scalars(select(VoiceCall).where(
            VoiceCall.reminder_id == reminder.id, VoiceCall.local_date == today, VoiceCall.scheduled_time == t))}
        first, second = calls.get(1), calls.get(2)
        if first is None:
            if local_now < due + timedelta(minutes=30):  # don't ring hours late (e.g. after the server was off)
                place_call(db, reminder, elder, today, t, attempt=1)
            continue
        unanswered = ("no_answer", "failed")
        if first.status in unanswered and second is None and now_utc >= first.updated_at + retry_after:
            place_call(db, reminder, elder, today, t, attempt=2)
        elif second is not None and second.status in unanswered and not second.family_alerted:
            _alert_family_unanswered(db, elder, reminder, second)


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
