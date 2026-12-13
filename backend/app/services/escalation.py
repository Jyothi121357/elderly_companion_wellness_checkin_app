"""The safety-net engine.

Missed check-in escalation, run every minute by the scheduler:

  deadline passed, no check-in today
    -> level 0: remind the elder (push + voice call)
    -> +1 step (default 30 min): alert contact with priority 1
    -> +2 steps: alert contact with priority 2  ... and so on
  Escalation stops as soon as the elder checks in (alert auto-resolves)
  or a family member acknowledges the alert.

SOS and fall alerts skip the ladder and notify every contact at once.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (Alert, AlertEvent, AlertStatus, AlertType, CareLink, CheckIn, Elder, User, UserRole,
                        utcnow)
from app.services import notifications as n
from app.services import push

logger = logging.getLogger("escalation")


def elder_local_now(elder: Elder, now_utc: datetime) -> datetime:
    """Convert a naive-UTC timestamp into the elder's local (aware) time."""
    return now_utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(elder.timezone))


def elder_local_date(elder: Elder, now_utc: datetime | None = None) -> date:
    return elder_local_now(elder, now_utc or utcnow()).date()


def has_checked_in(db: Session, elder_id: int, day: date) -> bool:
    return db.scalar(select(CheckIn.id).where(CheckIn.elder_id == elder_id, CheckIn.local_date == day)) is not None


def resolve_missed_alerts(db: Session, elder_id: int, day: date, note: str) -> None:
    """Close any open/acknowledged missed-check-in alert for that day."""
    alerts = db.scalars(select(Alert).where(
        Alert.elder_id == elder_id,
        Alert.type == AlertType.missed_checkin,
        Alert.local_date == day,
        Alert.status != AlertStatus.resolved,
    ))
    for alert in alerts:
        alert.status = AlertStatus.resolved
        alert.resolved_at = utcnow()
        alert.resolution_note = note


def process_elder(db: Session, elder: Elder, now_utc: datetime, step: timedelta) -> None:
    local_now = elder_local_now(elder, now_utc)
    today = local_now.date()
    deadline = datetime.combine(today, elder.checkin_deadline, tzinfo=local_now.tzinfo)

    if local_now < deadline:
        return
    if has_checked_in(db, elder.id, today):
        return
    # Don't alert on the day an elder was added after that day's deadline
    created_local = elder_local_now(elder, elder.created_at)
    if created_local.date() == today and created_local >= deadline:
        return

    alert = db.scalars(select(Alert).where(
        Alert.elder_id == elder.id,
        Alert.type == AlertType.missed_checkin,
        Alert.local_date == today,
    )).first()
    if alert is None:
        alert = Alert(elder_id=elder.id, type=AlertType.missed_checkin, local_date=today,
                      message=f"No check-in by {elder.checkin_deadline.strftime('%H:%M')}")
        db.add(alert)
        db.flush()  # get alert.id for the event log
    if alert.status != AlertStatus.open:
        return  # someone acknowledged it, or it's resolved

    contacts = sorted(elder.contacts, key=lambda c: (c.priority, c.id))
    minutes_late = int((local_now - deadline).total_seconds() // 60)
    target_level = min(int((local_now - deadline) / step), len(contacts))

    while alert.escalation_level < target_level or alert.escalation_level < 0:
        level = alert.escalation_level + 1
        if level == 0:
            n.notify_elder(db, alert, elder, n.msg_elder_reminder(elder))
        else:
            n.notify_contact(db, alert, contacts[level - 1], n.msg_missed_checkin(elder, minutes_late))
        alert.escalation_level = level
        alert.last_escalated_at = now_utc
        logger.info("Elder %s missed check-in: escalated to level %s", elder.id, level)


def run_escalation_cycle(db: Session, now_utc: datetime | None = None) -> None:
    """One pass over every active elder. Safe to run repeatedly (idempotent)."""
    now_utc = now_utc or utcnow()
    step = timedelta(minutes=get_settings().escalation_step_minutes)
    for elder in db.scalars(select(Elder).where(Elder.is_active.is_(True))):
        try:
            process_elder(db, elder, now_utc, step)
            db.commit()
        except Exception:  # one bad record must not stop alerts for everyone else
            db.rollback()
            logger.exception("Escalation failed for elder %s", elder.id)


def raise_emergency(db: Session, elder: Elder, alert_type: AlertType,
                    lat: float | None, lng: float | None) -> Alert:
    """SOS / fall: notify the elder's contacts immediately, all at once."""
    message = n.msg_sos(elder, lat, lng) if alert_type == AlertType.sos else n.msg_fall(elder, lat, lng)
    alert = Alert(elder_id=elder.id, type=alert_type, latitude=lat, longitude=lng,
                  local_date=elder_local_date(elder), message=message)
    db.add(alert)
    db.flush()
    for contact in elder.contacts:
        n.notify_contact(db, alert, contact, message, every_channel=True)  # emergency: email AND SMS etc.
    what = "pressed SOS" if alert_type == AlertType.sos else "may have fallen and didn't answer"
    tell_family(db, alert, elder, message, f"🚨 {elder.name} {what}", "Open the app to see where they are and call them.")
    alert.escalation_level = len(elder.contacts)
    alert.last_escalated_at = utcnow()
    db.commit()
    db.refresh(alert)
    return alert


def family_accounts(db: Session, elder: Elder) -> list[User]:
    """Family members who use the app for this elder."""
    return list(db.scalars(select(User).join(CareLink, CareLink.user_id == User.id).where(
        CareLink.elder_id == elder.id, User.role == UserRole.family)))


def tell_family(db: Session, alert: Alert, elder: Elder, message: str, title: str, short: str,
                kind: str = "emergency") -> None:
    """Emergencies also reach every family member who uses the app, even if they aren't on the
    caregiver list or have no email saved there: by email (unless already sent) and as a phone or
    laptop notification. Every attempt is logged with the alert."""
    emailed = {c.email.lower() for c in elder.contacts if c.email}
    for user in family_accounts(db, elder):
        if user.email and user.email.lower() not in emailed:
            n.notify(db, alert, message, [("email", user.email)], every_channel=True)
            emailed.add(user.email.lower())
        try:
            sent = push.send_to_user(db, user.id, title, short, url="/app/#/family", kind=kind)
            detail = f"{sent} device(s)" if sent else "no device has notifications turned on"
        except Exception as exc:
            sent, detail = 0, f"error: {exc}"
        db.add(AlertEvent(alert_id=alert.id, channel="push", recipient=user.email or user.phone or str(user.id),
                          message=title, success=sent > 0, detail=detail))


def cancel_emergency(db: Session, alert: Alert, elder: Elder) -> Alert:
    """The elder pressed "I'm safe" after an SOS or fall alert: close it and tell everyone."""
    alert.status = AlertStatus.resolved
    alert.resolved_at = utcnow()
    alert.resolution_note = f"Cancelled by {elder.name}: they said they're safe"
    when = elder_local_now(elder, alert.created_at).strftime("%I:%M %p").lstrip("0")
    what = "SOS" if alert.type == AlertType.sos else "fall alert"
    message = f"✅ {elder.name} says they're safe. The {what} at {when} was cancelled from their phone."
    for contact in elder.contacts:
        if contact.email:
            n.notify(db, alert, message, [("email", contact.email)], contact)
    tell_family(db, alert, elder, message, f"✅ {elder.name} is safe", f"The {what} at {when} was cancelled.",
                kind="update")
    db.commit()
    db.refresh(alert)
    return alert
