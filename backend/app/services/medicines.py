"""Today's medicine schedule, reminders, and marking missed doses."""
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Alert, AlertType, Elder, Medicine, MedicineLog, MedicineLogStatus, utcnow
from app.schemas import DoseOut
from app.services import notifications as n
from app.services.escalation import elder_local_date, elder_local_now

logger = logging.getLogger("medicines")


def todays_doses(db: Session, elder: Elder, now_utc: datetime | None = None) -> list[DoseOut]:
    """Every dose due today, with its status: taken, missed, due (time has come) or upcoming."""
    local_now = elder_local_now(elder, now_utc or utcnow())
    today = local_now.date()
    medicines = db.scalars(
        select(Medicine).where(Medicine.elder_id == elder.id, Medicine.is_active.is_(True))
    ).all()
    logs = {
        (log.medicine_id, log.scheduled_time): log
        for log in db.scalars(
            select(MedicineLog).where(MedicineLog.elder_id == elder.id, MedicineLog.local_date == today)
        )
    }
    doses = []
    for med in medicines:
        for t in med.time_list():
            log = logs.get((med.id, t))
            if log is not None and log.status != MedicineLogStatus.reminded:
                status = log.status.value
            else:
                status = "due" if local_now.time() >= t else "upcoming"
            doses.append(DoseOut(
                medicine_id=med.id, name=med.name, dose=med.dose, instructions=med.instructions,
                scheduled_time=t, status=status, taken_at=log.taken_at if log else None,
            ))
    return sorted(doses, key=lambda d: (d.scheduled_time, d.name))


def process_elder_medicines(db: Session, elder: Elder, now_utc: datetime) -> None:
    """For each dose today: remind at its time; mark it missed if still not taken later."""
    local_now = elder_local_now(elder, now_utc)
    today = local_now.date()
    missed_after = timedelta(minutes=get_settings().medicine_missed_after_minutes)
    for med in db.scalars(select(Medicine).where(Medicine.elder_id == elder.id, Medicine.is_active.is_(True))):
        added_local = elder_local_now(elder, med.created_at)
        for t in med.time_list():
            due = datetime.combine(today, t, tzinfo=local_now.tzinfo)
            if local_now < due or added_local > due:
                continue  # not time yet, or the medicine was added after this dose time
            log = db.scalars(select(MedicineLog).where(
                MedicineLog.medicine_id == med.id, MedicineLog.local_date == today, MedicineLog.scheduled_time == t,
            )).first()
            if log is not None and log.status in (MedicineLogStatus.taken, MedicineLogStatus.missed):
                continue
            if local_now >= due + missed_after:
                if log is None:
                    log = MedicineLog(medicine_id=med.id, elder_id=elder.id, local_date=today, scheduled_time=t,
                                      status=MedicineLogStatus.missed)
                    db.add(log)
                log.status = MedicineLogStatus.missed
                logger.info("Elder %s missed %s at %s", elder.id, med.name, t)
            elif log is None:
                n.get_provider("push").send(elder.phone, n.msg_medicine_reminder(elder, med.name, med.dose, med.instructions))
                db.add(MedicineLog(medicine_id=med.id, elder_id=elder.id, local_date=today, scheduled_time=t,
                                   status=MedicineLogStatus.reminded))


def run_medicine_cycle(db: Session, now_utc: datetime | None = None) -> None:
    """One pass over every active elder. Safe to run every minute."""
    now_utc = now_utc or utcnow()
    for elder in db.scalars(select(Elder).where(Elder.is_active.is_(True))):
        try:
            process_elder_medicines(db, elder, now_utc)
            db.commit()
        except Exception:  # one bad record must not stop reminders for everyone else
            db.rollback()
            logger.exception("Medicine check failed for elder %s", elder.id)


def _stock_alert(db: Session, elder: Elder, med: Medicine, rule: str, message: str) -> None:
    """Tell the first emergency contact (and show it on the dashboard)."""
    alert = Alert(elder_id=elder.id, type=AlertType.wellbeing, rule=rule,
                  local_date=elder_local_date(elder), message=message)
    db.add(alert)
    db.flush()
    contacts = sorted(elder.contacts, key=lambda c: (c.priority, c.id))
    if contacts:
        n.notify_contact(db, alert, contacts[0], f"{message}\n{n.reach_links(elder)}")
        alert.escalation_level = 1
        alert.last_escalated_at = utcnow()
    logger.info("Stock alert for elder %s: %s %s", elder.id, med.name, rule)


def check_stock(db: Session, elder: Elder, med: Medicine, refilled: bool = False) -> None:
    """Warn once when a medicine is running low, and once when it runs out.
    After a refill, the warnings are reset so they can fire again next time."""
    days = med.remaining_days()
    if days is None:
        return
    threshold = get_settings().low_stock_days
    if refilled:
        if med.stock > 0:
            med.out_of_stock_notified = False
        if days > threshold:
            med.low_stock_notified = False
    what = f"{elder.name}'s {med.name}"
    if med.stock <= 0:
        if not med.out_of_stock_notified:
            _stock_alert(db, elder, med, "out_of_stock", f"⛔ {what} has run out. Please buy more today.")
            med.out_of_stock_notified = True
            med.low_stock_notified = True
    elif days <= threshold and not med.low_stock_notified:
        when = "today" if days == 0 else ("in about 1 day" if days == 1 else f"in about {days} days")
        _stock_alert(db, elder, med, "low_stock", f"💊 {what} will run out {when}. Please buy more soon.")
        med.low_stock_notified = True


def mark_dose_taken(db: Session, elder: Elder, med: Medicine, slot: time, today: date) -> MedicineLog | None:
    """Mark one of today's doses as taken (also after it was marked missed) and count down the stock.

    Returns None if it was already taken. Used by the "Taken" button and by spoken reminders.
    """
    log = db.scalars(select(MedicineLog).where(
        MedicineLog.medicine_id == med.id, MedicineLog.local_date == today, MedicineLog.scheduled_time == slot
    )).first()
    if log is not None and log.status == MedicineLogStatus.taken:
        return None
    if log is None:
        log = MedicineLog(medicine_id=med.id, elder_id=elder.id, local_date=today, scheduled_time=slot,
                          status=MedicineLogStatus.taken)
        db.add(log)
    log.status = MedicineLogStatus.taken
    log.taken_at = utcnow()
    if med.stock is not None:
        med.stock = max(0.0, med.stock - med.tablets_per_dose)
        check_stock(db, elder, med)
    return log
