"""Database models.

All datetimes are stored as naive UTC. Each elder has their own timezone,
used to decide what "today" and "the check-in deadline" mean for them.
"""
import enum
from datetime import date, datetime, time, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    LargeBinary,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Change this date whenever the privacy policy or terms change: everyone is asked to agree again.
PRIVACY_POLICY_VERSION = "2026-12-13"


class UserRole(str, enum.Enum):
    family = "family"
    elder = "elder"


class CheckInMethod(str, enum.Enum):
    app = "app"
    voice = "voice"
    ivr = "ivr"
    missed_call = "missed_call"
    caregiver = "caregiver"  # a family member confirmed they spoke to the elder


class Mood(str, enum.Enum):
    good = "good"
    okay = "okay"
    low = "low"


class AlertType(str, enum.Enum):
    missed_checkin = "missed_checkin"
    sos = "sos"
    fall = "fall"
    wellbeing = "wellbeing"  # pattern alerts: low mood, missed medicines, poor sleep, repeated pain


class MedicineLogStatus(str, enum.Enum):
    reminded = "reminded"  # reminder sent, not taken yet
    taken = "taken"
    missed = "missed"


class AlertStatus(str, enum.Enum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(100))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.family)
    language: Mapped[str] = mapped_column(String(10), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    alerts_seen_at: Mapped[datetime | None] = mapped_column(DateTime)  # last time they opened Notifications
    consent_at: Mapped[datetime | None] = mapped_column(DateTime)  # when they agreed to the privacy policy
    consent_version: Mapped[str | None] = mapped_column(String(20))  # which version they agreed to
    weekly_summary: Mapped[bool] = mapped_column(Boolean, default=True)  # Sunday summary email (family)

    care_links: Mapped[list["CareLink"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    @property
    def consent_needed(self) -> bool:
        """True until they agree to the current privacy policy (asked again when the policy changes)."""
        return self.consent_version != PRIVACY_POLICY_VERSION


class Elder(Base):
    __tablename__ = "elders"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Linked app account. Null for elders who only use IVR / missed calls.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(20), index=True)
    language: Mapped[str] = mapped_column(String(10), default="en")
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Kolkata")
    checkin_deadline: Mapped[time] = mapped_column(Time, default=time(10, 0))
    # Details the family keeps handy (People page)
    address: Mapped[str | None] = mapped_column(Text)
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    doctor_name: Mapped[str | None] = mapped_column(String(100))
    doctor_phone: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    weekly_summary_sent_on: Mapped[date | None] = mapped_column(Date)  # elder's date of the last weekly email

    contacts: Mapped[list["EmergencyContact"]] = relationship(
        back_populates="elder", cascade="all, delete-orphan", order_by="EmergencyContact.priority"
    )
    care_links: Mapped[list["CareLink"]] = relationship(back_populates="elder", cascade="all, delete-orphan")
    medicines: Mapped[list["Medicine"]] = relationship(back_populates="elder", cascade="all, delete-orphan")
    voice_reminders: Mapped[list["VoiceReminder"]] = relationship(back_populates="elder", cascade="all, delete-orphan")


class CareLink(Base):
    """Gives a family/caregiver account access to an elder."""

    __tablename__ = "care_links"
    __table_args__ = (UniqueConstraint("user_id", "elder_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"))
    relation: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped[User] = relationship(back_populates="care_links")
    elder: Mapped[Elder] = relationship(back_populates="care_links")


class EmergencyContact(Base):
    __tablename__ = "emergency_contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(20))
    relation: Mapped[str | None] = mapped_column(String(50))
    priority: Mapped[int] = mapped_column(Integer, default=1)  # 1 = contacted first
    whatsapp_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    email: Mapped[str | None] = mapped_column(String(254))  # alerts are emailed here (AWS SES)

    elder: Mapped[Elder] = relationship(back_populates="contacts")


class CheckIn(Base):
    __tablename__ = "checkins"

    id: Mapped[int] = mapped_column(primary_key=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    local_date: Mapped[date] = mapped_column(Date, index=True)  # the elder's calendar day
    method: Mapped[CheckInMethod] = mapped_column(Enum(CheckInMethod), default=CheckInMethod.app)
    mood: Mapped[Mood | None] = mapped_column(Enum(Mood))
    slept_well: Mapped[bool | None] = mapped_column(Boolean)
    pain: Mapped[bool | None] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(Text)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    type: Mapped[AlertType] = mapped_column(Enum(AlertType))
    status: Mapped[AlertStatus] = mapped_column(Enum(AlertStatus), default=AlertStatus.open, index=True)
    local_date: Mapped[date | None] = mapped_column(Date)
    # -1 = nothing sent yet, 0 = elder reminded, N = contact with priority N notified
    escalation_level: Mapped[int] = mapped_column(Integer, default=-1)
    last_escalated_at: Mapped[datetime | None] = mapped_column(DateTime)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    rule: Mapped[str | None] = mapped_column(String(50))  # which wellbeing rule raised it, e.g. "low_mood"

    events: Mapped[list["AlertEvent"]] = relationship(
        back_populates="alert", cascade="all, delete-orphan", order_by="AlertEvent.id"
    )


class AlertEvent(Base):
    """Every notification attempt made for an alert (audit log)."""

    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("emergency_contacts.id"))
    channel: Mapped[str] = mapped_column(String(20))
    recipient: Mapped[str] = mapped_column(String(254))  # phone number or email address
    message: Mapped[str] = mapped_column(Text)
    success: Mapped[bool] = mapped_column(Boolean)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    alert: Mapped[Alert] = relationship(back_populates="events")


class Medicine(Base):
    __tablename__ = "medicines"

    id: Mapped[int] = mapped_column(primary_key=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    dose: Mapped[str | None] = mapped_column(String(50))  # e.g. "1 tablet", "5 ml"
    times: Mapped[str] = mapped_column(String(100))       # elder's local times, e.g. "08:00,20:00"
    instructions: Mapped[str | None] = mapped_column(Text)  # e.g. "after food"
    category: Mapped[str] = mapped_column(String(30), default="other")  # bp, diabetes, thyroid, ...
    tablets_per_dose: Mapped[float] = mapped_column(Float, default=1.0)
    stock: Mapped[float | None] = mapped_column(Float)  # tablets in hand; None = not tracking stock
    low_stock_notified: Mapped[bool] = mapped_column(Boolean, default=False)
    out_of_stock_notified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    elder: Mapped[Elder] = relationship(back_populates="medicines")
    logs: Mapped[list["MedicineLog"]] = relationship(back_populates="medicine", cascade="all, delete-orphan")

    def time_list(self) -> list[time]:
        return [time.fromisoformat(t) for t in self.times.split(",") if t]

    def tablets_per_day(self) -> float:
        return self.tablets_per_dose * len(self.time_list())

    def remaining_days(self) -> int | None:
        """Whole days the tablets in hand will last, or None if stock isn't tracked."""
        per_day = self.tablets_per_day()
        if self.stock is None or per_day <= 0:
            return None
        return int(self.stock // per_day)


class MedicineLog(Base):
    """One row per scheduled dose: taken, or marked missed by the scheduler."""

    __tablename__ = "medicine_logs"
    __table_args__ = (UniqueConstraint("medicine_id", "local_date", "scheduled_time"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    local_date: Mapped[date] = mapped_column(Date, index=True)
    scheduled_time: Mapped[time] = mapped_column(Time)
    status: Mapped[MedicineLogStatus] = mapped_column(Enum(MedicineLogStatus))
    taken_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    medicine: Mapped[Medicine] = relationship(back_populates="logs")


class VoiceReminder(Base):
    """At set times the elder's phone/tablet gives them a message: shown as text, spoken aloud, or both,
    or a voice message the family recorded."""

    __tablename__ = "voice_reminders"

    id: Mapped[int] = mapped_column(primary_key=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    label: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default="checkin")  # checkin | medicine | custom
    message: Mapped[str | None] = mapped_column(Text)  # what the family typed (kind=custom)
    source_language: Mapped[str] = mapped_column(String(10), default="en")  # the language it was typed in
    translated: Mapped[str | None] = mapped_column(Text)  # the message in the elder's language (checked by the family)
    # How the elder gets it: voice (read aloud fully, or the family's recording) | text (shown, with a ring)
    delivery: Mapped[str] = mapped_column(String(12), default="voice")
    audio: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)  # the recording, loaded only when played
    audio_type: Mapped[str | None] = mapped_column(String(40))  # e.g. audio/webm
    once_date: Mapped[date | None] = mapped_column(Date)  # set = only on this date (then it switches off)
    language: Mapped[str] = mapped_column(String(10), default="en")
    times: Mapped[str] = mapped_column(String(100))  # elder's local times, e.g. "08:00,21:00"
    days: Mapped[str] = mapped_column(String(7), default="0123456")  # 0=Monday ... 6=Sunday
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    elder: Mapped[Elder] = relationship(back_populates="voice_reminders")
    calls: Mapped[list["VoiceCall"]] = relationship(back_populates="reminder", cascade="all, delete-orphan")

    def time_list(self) -> list[time]:
        return [time.fromisoformat(t) for t in self.times.split(",") if t]

    def day_list(self) -> list[int]:
        return [int(d) for d in self.days]


class VoiceCall(Base):
    """Every spoken reminder and what happened: spoken on the elder's device, Done tapped, or ignored.

    (Named "call" because reminders started as phone calls; older rows may still have call statuses.)
    """

    __tablename__ = "voice_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    reminder_id: Mapped[int | None] = mapped_column(ForeignKey("voice_reminders.id"), index=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id"), index=True)
    local_date: Mapped[date] = mapped_column(Date, index=True)
    scheduled_time: Mapped[time | None] = mapped_column(Time)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    # pending (waiting for the elder's device) | spoken | done | repeated | ignored
    # (older phone-call rows: logged | calling | answered | pressed_1 | no_answer | failed | not_configured)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    language: Mapped[str] = mapped_column(String(10), default="en")
    message: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    family_alerted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    reminder: Mapped[VoiceReminder | None] = relationship(back_populates="calls")


class PushSubscription(Base):
    """A browser/phone that agreed to show reminder notifications (Web Push), for one user."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ServerKey(Base):
    """Small server secrets the app makes for itself on first start (e.g. the Web Push key pair)."""

    __tablename__ = "server_keys"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class OtpCode(Base):
    __tablename__ = "otp_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(254), index=True)  # the phone number OR email the code was sent to
    code_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SetupLink(Base):
    """A one-time link (shown as a QR code) that logs the elder's phone straight into their account.

    Only a hash of the link's secret is stored. It works once, and only until it expires.
    """

    __tablename__ = "setup_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    elder_id: Mapped[int] = mapped_column(ForeignKey("elders.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)


class LoginPhoto(Base):
    """AI pictures for the login page. The server makes at most one a minute and keeps the last few."""

    __tablename__ = "login_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    content_type: Mapped[str] = mapped_column(String(40), default="image/jpeg")
    scene: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
