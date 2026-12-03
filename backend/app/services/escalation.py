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
from app.models import Alert, AlertStatus, AlertType, CheckIn, Elder, utcnow
from app.services import notifications as n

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
    alert.escalation_level = len(elder.contacts)
    alert.last_escalated_at = utcnow()
    db.commit()
    db.refresh(alert)
    return alert
