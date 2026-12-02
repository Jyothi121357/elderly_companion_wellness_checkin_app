"""Nightly wellbeing rules: spot slow, silent decline and tell the family early.

Once a day (after WELLBEING_CHECK_TIME in the elder's timezone) each rule looks
at the last few days. If a rule matches, the first emergency contact gets a
gentle alert. The same rule won't alert again for WELLBEING_COOLDOWN_DAYS.

Rules:
  low_mood        "not great" mood on each of the last 3 days
  missed_medicine 2 or more missed doses in the last 7 days
  poor_sleep      didn't sleep well on 4 or more of the last 7 days
  repeated_pain   pain reported on each of the last 3 days
"""
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Alert, AlertType, CheckIn, Elder, MedicineLog, MedicineLogStatus, Mood, utcnow
from app.services import notifications as n
from app.services.escalation import elder_local_now

logger = logging.getLogger("wellbeing")


def latest_checkins_by_day(db: Session, elder_id: int, first_day: date, last_day: date) -> dict[date, CheckIn]:
    """The last check-in of each day (a later check-in replaces an earlier one)."""
    rows = db.scalars(
        select(CheckIn)
        .where(CheckIn.elder_id == elder_id, CheckIn.local_date >= first_day, CheckIn.local_date <= last_day)
        .order_by(CheckIn.created_at)
    )
    return {c.local_date: c for c in rows}


def find_patterns(db: Session, elder: Elder, today: date) -> list[tuple[str, str]]:
    """Returns (rule, message) for every rule that matches today."""
    name = elder.name
    week = latest_checkins_by_day(db, elder.id, today - timedelta(days=6), today)
    last3 = [week.get(today - timedelta(days=i)) for i in range(3)]
    found = []

    if all(c is not None and c.mood == Mood.low for c in last3):
        found.append(("low_mood",
                      f"💛 {name} has said they're not feeling great for 3 days in a row. A call or visit might help."))

    missed = db.scalar(select(func.count(MedicineLog.id)).where(
        MedicineLog.elder_id == elder.id,
        MedicineLog.status == MedicineLogStatus.missed,
        MedicineLog.local_date >= today - timedelta(days=6),
        MedicineLog.local_date <= today,
    )) or 0
    if missed >= 2:
        found.append(("missed_medicine", f"💊 {name} has missed {missed} medicine doses in the last 7 days."))

    bad_nights = sum(1 for c in week.values() if c.slept_well is False)
    if bad_nights >= 4:
        found.append(("poor_sleep", f"😴 {name} hasn't slept well on {bad_nights} of the last 7 days."))

    if all(c is not None and c.pain for c in last3):
        found.append(("repeated_pain",
                      f"🩺 {name} has reported pain 3 days in a row. It may be worth checking in with their doctor."))
    return found


def process_elder_wellbeing(db: Session, elder: Elder, now_utc: datetime) -> None:
    settings = get_settings()
    local_now = elder_local_now(elder, now_utc)
    if local_now.time() < time.fromisoformat(settings.wellbeing_check_time):
        return
    today = local_now.date()
    cooldown_start = today - timedelta(days=settings.wellbeing_cooldown_days - 1)
    contacts = sorted(elder.contacts, key=lambda c: (c.priority, c.id))

    for rule, message in find_patterns(db, elder, today):
        recent = db.scalar(select(Alert.id).where(
            Alert.elder_id == elder.id, Alert.type == AlertType.wellbeing,
            Alert.rule == rule, Alert.local_date >= cooldown_start,
        ))
        if recent is not None:
            continue  # already told the family about this recently
        alert = Alert(elder_id=elder.id, type=AlertType.wellbeing, rule=rule, local_date=today, message=message)
        db.add(alert)
        db.flush()
        if contacts:
            n.notify_contact(db, alert, contacts[0], f"{message}\n{n.reach_links(elder)}")
            alert.escalation_level = 1
            alert.last_escalated_at = now_utc
        logger.info("Wellbeing alert for elder %s: %s", elder.id, rule)


def run_wellbeing_cycle(db: Session, now_utc: datetime | None = None) -> None:
    """Safe to run every minute: each rule alerts at most once per cooldown period."""
    now_utc = now_utc or utcnow()
    for elder in db.scalars(select(Elder).where(Elder.is_active.is_(True))):
        try:
            process_elder_wellbeing(db, elder, now_utc)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Wellbeing check failed for elder %s", elder.id)
