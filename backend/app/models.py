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


class AlertStatus(str, enum.Enum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(100))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.family)
    language: Mapped[str] = mapped_column(String(10), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    care_links: Mapped[list["CareLink"]] = relationship(back_populates="user", cascade="all, delete-orphan")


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
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    contacts: Mapped[list["EmergencyContact"]] = relationship(
        back_populates="elder", cascade="all, delete-orphan", order_by="EmergencyContact.priority"
    )
    care_links: Mapped[list["CareLink"]] = relationship(back_populates="elder", cascade="all, delete-orphan")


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
    recipient: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text)
    success: Mapped[bool] = mapped_column(Boolean)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    alert: Mapped[Alert] = relationship(back_populates="events")


class OtpCode(Base):
    __tablename__ = "otp_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    code_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
