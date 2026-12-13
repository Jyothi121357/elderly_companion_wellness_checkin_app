"""Request / response schemas."""
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import AlertStatus, AlertType, CheckInMethod, Mood, UserRole

PHONE_RE = re.compile(r"^\+\d{10,15}$")
SUPPORTED_LANGUAGES = {"en", "kn", "hi", "ta", "te", "ml", "mr", "bn"}


def normalize_phone(value: str) -> str:
    """Normalise to E.164. Bare 10-digit numbers are treated as Indian (+91)."""
    cleaned = re.sub(r"[\s\-()]", "", value or "")
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if re.fullmatch(r"\d{10}", cleaned):
        cleaned = "+91" + cleaned
    elif re.fullmatch(r"91\d{10}", cleaned):
        cleaned = "+" + cleaned
    if not PHONE_RE.fullmatch(cleaned):
        raise ValueError("Invalid phone number. Use a 10-digit Indian number or +<country code><number>.")
    return cleaned


class PhoneModel(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return normalize_phone(v)


def normalize_indian_mobile(value: str) -> str:
    """Exactly 10 digits, starting with 6-9 (an Indian mobile number). Stored as +91XXXXXXXXXX."""
    cleaned = re.sub(r"[\s\-]", "", value or "")
    if not re.fullmatch(r"[6-9]\d{9}", cleaned):
        raise ValueError("Enter a 10-digit mobile number")
    return "+91" + cleaned


def normalize_email(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if len(cleaned) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
        raise ValueError("Enter a valid email address")
    return cleaned


# ---------- Auth ----------
class LoginTarget(BaseModel):
    """Log in with a 10-digit mobile number OR an email address (exactly one)."""
    phone: str | None = None
    email: str | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return normalize_indian_mobile(v) if v and v.strip() else None

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        return normalize_email(v) if v and v.strip() else None

    @model_validator(mode="after")
    def _exactly_one(self):
        if bool(self.phone) == bool(self.email):
            raise ValueError("Enter either a mobile number or an email address")
        return self

    @property
    def target(self) -> str:
        return self.phone or self.email


class OtpRequest(LoginTarget):
    pass


class OtpRequestResponse(BaseModel):
    message: str
    sent_to: str
    expires_in_seconds: int
    dev_otp: str | None = None  # only populated when OTP_DEV_MODE=true
    delivered: bool | None = None  # did the email / SMS with the code actually go out?
    delivery_error: str | None = None  # why it failed (demo mode only, to help testing)


class OtpVerify(LoginTarget):
    code: str = Field(min_length=4, max_length=8)
    name: str | None = Field(default=None, max_length=100)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    phone: str | None
    email: str | None = None
    name: str | None
    role: UserRole
    language: str
    consent_needed: bool = True  # show the privacy consent screen before anything else
    consent_at: datetime | None = None
    weekly_summary: bool = True  # gets the Sunday summary email (family accounts)


class UserSettingsIn(BaseModel):
    weekly_summary: bool | None = None


# ---------- Setting up the elder's phone with a QR code ----------
class SetupLinkIn(BaseModel):
    # Where the web app is open (e.g. https://elder-companion.vercel.app), so the QR code opens the same site
    origin: str = Field(pattern=r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?$", max_length=200)


class SetupLinkOut(BaseModel):
    url: str
    qr_svg: str
    expires_at: datetime


class SetupLinkStatus(BaseModel):
    active: bool
    expires_at: datetime | None = None


class SetupLoginIn(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class ConsentIn(BaseModel):
    agree: bool


class DeleteAccountIn(BaseModel):
    confirm: str  # must be the word DELETE, so it can't happen by accident


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    elder_id: int | None = None  # set when the user is an elder


# ---------- Elders & contacts ----------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ContactIn(PhoneModel):
    name: str = Field(min_length=1, max_length=100)
    relation: str | None = Field(default=None, max_length=50)
    priority: int = Field(default=1, ge=1, le=10)
    whatsapp_enabled: bool = True
    email: str | None = Field(default=None, max_length=254)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().lower()
        if not EMAIL_RE.fullmatch(v):
            raise ValueError("Invalid email address")
        return v


class ContactUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    phone: str | None = None
    relation: str | None = Field(default=None, max_length=50)
    priority: int | None = Field(default=None, ge=1, le=10)
    email: str | None = Field(default=None, max_length=254)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return None if v is None else normalize_phone(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        return normalize_email(v) if v and v.strip() else v


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    phone: str
    relation: str | None
    priority: int
    whatsapp_enabled: bool
    email: str | None = None


def _validate_tz(v: str) -> str:
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown timezone: {v}") from exc
    return v


def _validate_lang(v: str) -> str:
    if v not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language. Choose from {sorted(SUPPORTED_LANGUAGES)}")
    return v


class ElderCreate(PhoneModel):
    @field_validator("phone")
    @classmethod
    def _elder_phone(cls, v: str) -> str:
        # PhoneModel has already turned it into +91XXXXXXXXXX; the elder's own number must be Indian
        return normalize_indian_mobile(v.removeprefix("+91"))

    name: str = Field(min_length=1, max_length=100)
    language: str = "en"
    timezone: str = "Asia/Kolkata"
    checkin_deadline: time = time(10, 0)
    relation: str | None = Field(default=None, max_length=50, description="Your relation to the elder")
    contacts: list[ContactIn] = Field(default_factory=list)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return _validate_tz(v)

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        return _validate_lang(v)


class ElderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    language: str | None = None
    timezone: str | None = None
    checkin_deadline: time | None = None
    is_active: bool | None = None
    address: str | None = Field(default=None, max_length=500)
    date_of_birth: date | None = None
    doctor_name: str | None = Field(default=None, max_length=100)
    doctor_phone: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("address", "doctor_name", "doctor_phone", "notes")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return v.strip() or None if isinstance(v, str) else v

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v: date | None) -> date | None:
        if v is not None and not (date(1900, 1, 1) <= v <= date.today()):
            raise ValueError("Enter a real date of birth")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return None if v is None else _validate_tz(v)

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str | None) -> str | None:
        return None if v is None else _validate_lang(v)


class ElderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    phone: str
    language: str
    timezone: str
    checkin_deadline: time
    is_active: bool
    address: str | None = None
    date_of_birth: date | None = None
    doctor_name: str | None = None
    doctor_phone: str | None = None
    notes: str | None = None
    has_app: bool = False
    contacts: list[ContactOut] = []


# ---------- Check-ins ----------
class CheckInCreate(BaseModel):
    method: CheckInMethod = CheckInMethod.app
    mood: Mood | None = None
    slept_well: bool | None = None
    pain: bool | None = None
    note: str | None = Field(default=None, max_length=1000)


class CheckInOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    elder_id: int
    created_at: datetime
    local_date: date
    method: CheckInMethod
    mood: Mood | None
    slept_well: bool | None
    pain: bool | None
    note: str | None


# ---------- Alerts ----------
class LocationIn(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class AlertEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    contact_id: int | None
    channel: str
    recipient: str
    success: bool
    detail: str | None
    created_at: datetime


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    elder_id: int
    type: AlertType
    status: AlertStatus
    local_date: date | None
    escalation_level: int
    latitude: float | None
    longitude: float | None
    message: str | None
    created_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolution_note: str | None
    rule: str | None = None
    events: list[AlertEventOut] = []


class EmergencyOut(BaseModel):
    """An unanswered SOS or fall alert, for the family's alarm screen."""
    id: int
    elder_id: int
    elder_name: str
    elder_phone: str
    type: AlertType
    created_at: datetime
    latitude: float | None = None
    longitude: float | None = None


# ---------- Medicines ----------
MEDICINE_CATEGORIES = {"bp", "diabetes", "thyroid", "heart", "cholesterol", "other"}


def _check_category(v: str | None) -> str | None:
    if v is not None and v not in MEDICINE_CATEGORIES:
        raise ValueError(f"Category must be one of {sorted(MEDICINE_CATEGORIES)}")
    return v


class MedicineIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    dose: str | None = Field(default=None, max_length=50)
    times: list[time] = Field(min_length=1, max_length=6, description="Local times, e.g. ['08:00', '20:00']")
    instructions: str | None = Field(default=None, max_length=300)
    category: str = "other"
    tablets_per_dose: float = Field(default=1.0, ge=0.25, le=10)
    stock: float | None = Field(default=None, ge=0, le=10000, description="Tablets in hand (leave empty to not track)")

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        return _check_category(v)

    @field_validator("times")
    @classmethod
    def _clean_times(cls, v: list[time]) -> list[time]:
        # drop seconds, remove duplicates, keep them in order of the day
        return sorted({t.replace(second=0, microsecond=0) for t in v})


class MedicineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    dose: str | None = Field(default=None, max_length=50)
    times: list[time] | None = Field(default=None, min_length=1, max_length=6)
    instructions: str | None = Field(default=None, max_length=300)
    category: str | None = None
    tablets_per_dose: float | None = Field(default=None, ge=0.25, le=10)
    stock: float | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @field_validator("category")
    @classmethod
    def _category(cls, v: str | None) -> str | None:
        return _check_category(v)

    @field_validator("times")
    @classmethod
    def _clean_times(cls, v: list[time] | None) -> list[time] | None:
        return None if v is None else sorted({t.replace(second=0, microsecond=0) for t in v})


def times_to_str(times: list[time]) -> str:
    """[08:00, 20:00] -> "08:00,20:00" (how it's stored in the database)."""
    return ",".join(t.strftime("%H:%M") for t in times)


class MedicineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    elder_id: int
    name: str
    dose: str | None
    times: list[str]
    instructions: str | None
    category: str = "other"
    tablets_per_dose: float = 1.0
    stock: float | None = None
    days_left: int | None = None
    low_stock: bool = False
    is_active: bool

    @field_validator("times", mode="before")
    @classmethod
    def _split(cls, v):
        return v.split(",") if isinstance(v, str) else v


class StockAdd(BaseModel):
    """Bought more: give the number of tablets OR how many days it will last (exactly one)."""
    tablets: float | None = Field(default=None, gt=0, le=10000)
    days: int | None = Field(default=None, gt=0, le=365)

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.tablets is None) == (self.days is None):
            raise ValueError("Enter either the number of tablets or the number of days")
        return self


class DoseOut(BaseModel):
    """One dose in today's schedule."""
    medicine_id: int
    name: str
    dose: str | None
    instructions: str | None
    scheduled_time: time
    status: str  # "taken" | "missed" | "due" (time has come) | "upcoming"
    taken_at: datetime | None = None


class DoseTake(BaseModel):
    scheduled_time: time


# ---------- Voice reminders ----------
VOICE_KINDS = {"checkin", "medicine", "custom"}
# How the elder gets a reminder: voice (read aloud fully, or the family's recording) or text (shown, with a ring)
VOICE_DELIVERIES = {"voice", "text"}
MAX_RECORDING_BYTES = 1_000_000  # about a minute of speech
def _check_voice_lang(v: str) -> str:
    from app.languages import LANGUAGES
    if v not in LANGUAGES:
        raise ValueError("That language isn't supported")
    return v


_TIME_RE = re.compile(r"^(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?(am|pm|a\.m\.|p\.m\.)?$")


def _read_times(v):
    """Accept times written any common way: "18:34", "6:34pm", "6:34 PM", "18:34pm", "8 am", "8.30".

    Runs before the normal time check, so whatever the browser sends is understood.
    """
    if v is None:
        return v
    items = v.split(",") if isinstance(v, str) else list(v)
    # An older page splits "6:40 pm" on the space into "6:40" and "pm": put them back together
    merged = []
    for item in items:
        if isinstance(item, str) and item.strip().lower().rstrip(".") in ("am", "pm", "a.m", "p.m") and merged:
            merged[-1] = f"{merged[-1]}{item.strip()}"
        else:
            merged.append(item)
    items = merged
    out = []
    for item in items:
        if not isinstance(item, str):
            out.append(item)
            continue
        raw = item.strip()
        m = _TIME_RE.match(raw.lower().replace(" ", ""))
        if not m:
            raise ValueError(f'"{raw}" isn\'t a time. Try 8:00 am, 6:30 pm or 18:30')
        h, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "")[:1]
        if ampm == "p" and h < 12:
            h += 12
        elif ampm == "a" and h == 12:
            h = 0
        if h > 23 or minute > 59 or (ampm and int(m.group(1)) == 0):
            raise ValueError(f'"{raw}" isn\'t a time. Try 8:00 am, 6:30 pm or 18:30')
        out.append(time(h, minute))
    return out


def _clean_voice_times(v: list[time]) -> list[time]:
    return sorted({t.replace(second=0, microsecond=0) for t in v})


def _clean_days(v: list[int]) -> list[int]:
    if any(d < 0 or d > 6 for d in v):
        raise ValueError("Days are 0 (Monday) to 6 (Sunday)")
    return sorted(set(v))


def _check_delivery(v: str) -> str:
    if v not in VOICE_DELIVERIES:
        raise ValueError(f"Delivery must be one of {sorted(VOICE_DELIVERIES)}")
    return v


class VoiceReminderIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    kind: str = "custom"
    message: str | None = Field(default=None, max_length=500)  # exactly what the family typed
    source_language: str = "en"  # the language it was typed in
    translated: str | None = Field(default=None, max_length=1500)  # in the elder's language, checked by the family
    language: str = "en"  # the elder's language
    times: list[time] = Field(min_length=1, max_length=8)
    days: list[int] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    delivery: str = "voice"
    once_date: date | None = None  # set = only on this date instead of repeating on days
    with_recording: bool = False  # a voice recording is uploaded right after saving

    @field_validator("source_language")
    @classmethod
    def _source(cls, v: str) -> str:
        return _check_voice_lang(v)

    @field_validator("delivery")
    @classmethod
    def _delivery(cls, v: str) -> str:
        return _check_delivery(v)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in VOICE_KINDS:
            raise ValueError(f"Kind must be one of {sorted(VOICE_KINDS)}")
        return v

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        return _check_voice_lang(v)

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[time]) -> list[time]:
        return _clean_voice_times(v)

    @field_validator("times", mode="before")
    @classmethod
    def _read(cls, v):
        return _read_times(v)

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        return _clean_days(v)

    @model_validator(mode="after")
    def _custom_needs_message(self):
        # A recorded voice message may have no typed text; the recording is uploaded right after saving.
        if self.kind == "custom" and not self.with_recording and not (self.message and self.message.strip()):
            raise ValueError("Type the message, or record your voice")
        return self


class VoiceReminderUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=100)
    message: str | None = Field(default=None, max_length=500)
    language: str | None = None
    times: list[time] | None = Field(default=None, min_length=1, max_length=8)
    days: list[int] | None = Field(default=None, min_length=1, max_length=7)
    is_active: bool | None = None
    delivery: str | None = None
    once_date: date | None = None
    repeat: bool | None = None  # true = switch from "just once" back to repeating on days
    source_language: str | None = None
    translated: str | None = Field(default=None, max_length=1500)

    @field_validator("source_language")
    @classmethod
    def _source(cls, v: str | None) -> str | None:
        return None if v is None else _check_voice_lang(v)

    @field_validator("delivery")
    @classmethod
    def _delivery(cls, v: str | None) -> str | None:
        return None if v is None else _check_delivery(v)

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str | None) -> str | None:
        return None if v is None else _check_voice_lang(v)

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[time] | None) -> list[time] | None:
        return None if v is None else _clean_voice_times(v)

    @field_validator("times", mode="before")
    @classmethod
    def _read(cls, v):
        return _read_times(v)

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int] | None) -> list[int] | None:
        return None if v is None else _clean_days(v)


class VoiceReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    elder_id: int
    label: str
    kind: str
    message: str | None
    language: str
    times: list[str]
    days: list[int]
    is_active: bool
    delivery: str = "voice"
    once_date: date | None = None
    has_recording: bool = False
    message: str | None = None  # as the family typed it
    source_language: str = "en"
    translated: str | None = None
    preview: str = ""  # the message the elder will get (in their language)

    @field_validator("times", mode="before")
    @classmethod
    def _split_times(cls, v):
        return v.split(",") if isinstance(v, str) else v

    @field_validator("days", mode="before")
    @classmethod
    def _split_days(cls, v):
        return [int(d) for d in v] if isinstance(v, str) else v


class VoiceCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    reminder_id: int | None
    local_date: date
    scheduled_time: time | None
    attempt: int
    status: str
    language: str
    message: str
    detail: str | None
    created_at: datetime


class VoicePromptOut(BaseModel):
    """A reminder for the elder's screen to speak now, with its big Done button."""
    id: int
    label: str
    kind: str
    language: str
    message: str
    status: str  # pending (not spoken yet) | spoken
    attempt: int  # 0 = test from the family, 1 = on time, 2 = repeat
    scheduled_time: time | None
    done_word: str  # the word on the Done button, in the elder's language
    delivery: str = "voice"  # voice | text
    reminder_id: int | None = None  # to fetch the recording
    has_recording: bool = False
    # What the family typed, before translation: spoken instead if the phone has no voice for `language`
    original: str | None = None
    original_language: str | None = None


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    source: str = "en"
    target: str

    @field_validator("source", "target")
    @classmethod
    def _lang(cls, v: str) -> str:
        return _check_voice_lang(v)


class TranslateOut(BaseModel):
    text: str
    provider: str  # same language | bhashini | mymemory


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class PushSubscribeIn(BaseModel):
    """What the browser's Push API gives back after the user allows notifications."""
    endpoint: str = Field(min_length=10, max_length=2000)
    keys: PushKeys


class VoiceStatusIn(BaseModel):
    """Sent by the calling service when a call ends."""
    call_id: int
    status: str  # answered | no_answer | failed
    digit: str | None = None


# ---------- Notifications ----------
class NotificationOut(AlertOut):
    elder_name: str
    unread: bool = False


class NotificationsOut(BaseModel):
    unread: int
    items: list[NotificationOut]


class ResolveIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ElderStatus(BaseModel):
    elder_id: int
    local_date: date
    checkin_deadline: time
    checked_in_today: bool
    deadline_passed: bool
    last_checkin: CheckInOut | None
    open_alerts: list[AlertOut]


# ---------- Webhooks ----------
class IvrCheckIn(PhoneModel):
    digit: str | None = Field(default="1", max_length=2, description="Key pressed on the IVR call")
    method: CheckInMethod = CheckInMethod.ivr
