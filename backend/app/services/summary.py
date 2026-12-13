"""The weekly summary email.

Every Sunday evening (the elder's local time, WEEKLY_SUMMARY_TIME) each family member linked to an
elder gets one email about that elder's last 7 days: daily check-ins, medicine doses, spoken
reminders, alerts, and medicines running low. Family members can turn it off on the People page.
It runs as part of the every-minute checks, so nothing extra needs scheduling.
"""
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (Alert, AlertType, CareLink, CheckIn, Elder, Medicine, MedicineLog, MedicineLogStatus,
                        User, UserRole, VoiceCall, utcnow)
from app.services import notifications as n
from app.services.escalation import elder_local_now

logger = logging.getLogger("summary")

ALERT_NAMES = {
    AlertType.missed_checkin: "missed check-in",
    AlertType.sos: "SOS",
    AlertType.fall: "possible fall",
    AlertType.wellbeing: "wellbeing",
}
FOOTER = ("\n\n- Elder Companion\nYou get this summary every Sunday evening. "
          "To stop it, open the app and go to People > Weekly summary email.")


@dataclass
class Week:
    elder_name: str
    first: date
    last: date
    checked_in: list[date] = field(default_factory=list)
    missed_days: list[date] = field(default_factory=list)
    doses_taken: int = 0
    doses_missed: int = 0
    reminders_done: int = 0
    reminders_unanswered: int = 0
    alerts: dict[str, int] = field(default_factory=dict)
    running_low: list[tuple[str, int]] = field(default_factory=list)


def _day(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def collect_week(db: Session, elder: Elder, last: date) -> Week:
    """The 7 days ending on `last` (the elder's calendar days)."""
    first = last - timedelta(days=6)
    week = Week(elder.name, first, last)
    days = [first + timedelta(days=i) for i in range(7)]
    checked = set(db.scalars(select(CheckIn.local_date).where(
        CheckIn.elder_id == elder.id, CheckIn.local_date >= first, CheckIn.local_date <= last)))
    started = elder_local_now(elder, elder.created_at).date()  # days before they joined don't count as missed
    week.checked_in = [d for d in days if d in checked]
    week.missed_days = [d for d in days if d not in checked and d >= started]

    for status in db.scalars(select(MedicineLog.status).where(
            MedicineLog.elder_id == elder.id, MedicineLog.local_date >= first, MedicineLog.local_date <= last)):
        if status == MedicineLogStatus.taken:
            week.doses_taken += 1
        elif status == MedicineLogStatus.missed:
            week.doses_missed += 1

    # One result per reminder time: done, or not answered (asked twice and still not done)
    for status, attempt in db.execute(select(VoiceCall.status, VoiceCall.attempt).where(
            VoiceCall.elder_id == elder.id, VoiceCall.local_date >= first, VoiceCall.local_date <= last)):
        if status == "done":
            week.reminders_done += 1
        elif status == "ignored":
            week.reminders_unanswered += 1

    tz = ZoneInfo(elder.timezone)
    start_utc = datetime.combine(first, time(0), tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = datetime.combine(last + timedelta(days=1), time(0), tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    for kind in db.scalars(select(Alert.type).where(
            Alert.elder_id == elder.id, Alert.created_at >= start_utc, Alert.created_at < end_utc)):
        name = ALERT_NAMES.get(kind, kind.value)
        week.alerts[name] = week.alerts.get(name, 0) + 1

    low = get_settings().low_stock_days
    for med in db.scalars(select(Medicine).where(Medicine.elder_id == elder.id, Medicine.is_active.is_(True))):
        days_left = med.remaining_days()
        if days_left is not None and days_left <= low:
            week.running_low.append((med.name, days_left))
    return week


def app_link() -> str:
    """The web app's address, if known (APP_URL, or Vercel's own production address)."""
    url = get_settings().app_url or os.environ.get("VERCEL_PROJECT_PRODUCTION_URL", "")
    if not url:
        return ""
    if not url.startswith("http"):
        url = "https://" + url
    return url.rstrip("/") + "/app/"


def write_email(week: Week, reader_name: str | None) -> tuple[str, str]:
    """(subject, body) in plain words."""
    name = week.elder_name
    span = f"{_day(week.first)} to {_day(week.last)}"
    subject = f"Elder Companion: {name}'s week ({week.first.day} {week.first:%b} to {week.last.day} {week.last:%b})"
    lines = [f"Hi {reader_name}," if reader_name else "Hi,", "", f"Here's how {name}'s week went ({span}).", ""]

    counted = len(week.checked_in) + len(week.missed_days)
    if counted:
        lines.append(f"Daily check-in: {len(week.checked_in)} of {counted} day{'s' if counted != 1 else ''}")
        if week.missed_days:
            lines.append("  No check-in on: " + ", ".join(_day(d) for d in week.missed_days))
    doses = week.doses_taken + week.doses_missed
    if doses:
        extra = f" ({week.doses_missed} missed)" if week.doses_missed else ""
        lines.append(f"Medicines: {week.doses_taken} of {doses} doses taken{extra}")
    if week.reminders_done or week.reminders_unanswered:
        extra = f", {week.reminders_unanswered} not answered" if week.reminders_unanswered else ""
        lines.append(f"Spoken reminders: {week.reminders_done} done{extra}")
    if week.alerts:
        total = sum(week.alerts.values())
        kinds = ", ".join(f"{count} {kind}" for kind, count in week.alerts.items())
        lines.append(f"Alerts: {total} ({kinds})")
    else:
        lines.append("Alerts: none")
    for med, days_left in week.running_low:
        left = "has run out" if days_left <= 0 else f"about {days_left} day{'s' if days_left != 1 else ''} left"
        lines.append(f"Running low: {med}, {left}")

    if not counted and not doses and not week.alerts:
        lines += ["", f"Nothing was recorded for {name} this week. If they haven't set up their phone yet, "
                      "you can do it from the People page with a QR code."]
    link = app_link()
    if link:
        lines += ["", f"See more in the app: {link}"]
    return subject, "\n".join(lines)


def family_readers(db: Session, elder: Elder) -> list[User]:
    """Family members linked to the elder who have an email address and want the summary."""
    return list(db.scalars(select(User).join(CareLink, CareLink.user_id == User.id).where(
        CareLink.elder_id == elder.id, User.role == UserRole.family, User.email.is_not(None),
        User.weekly_summary.is_(True))))


def send_summary(db: Session, elder: Elder, last: date, readers: list[User]) -> list[tuple[str, bool]]:
    week = collect_week(db, elder, last)
    results = []
    for reader in readers:
        subject, body = write_email(week, reader.name)
        res = n.send_email(reader.email, subject, body, FOOTER)
        if not res.success:
            logger.warning("Weekly summary to %s failed: %s", reader.email, res.detail)
        results.append((reader.email, res.success))
    return results


def run_summary_cycle(db: Session, now_utc: datetime | None = None) -> None:
    """Send this week's summary for every elder whose Sunday-evening time has come (once a week)."""
    s = get_settings()
    send_at = time.fromisoformat(s.weekly_summary_time)
    now_utc = now_utc or utcnow()
    for elder in db.scalars(select(Elder).where(Elder.is_active.is_(True))).all():
        local = elder_local_now(elder, now_utc)
        today = local.date()
        if today.weekday() != s.weekly_summary_day or local.time() < send_at:
            continue
        if elder.weekly_summary_sent_on == today:
            continue
        elder.weekly_summary_sent_on = today  # mark first, so a slow send isn't repeated next minute
        db.commit()
        try:
            send_summary(db, elder, today, family_readers(db, elder))
        except Exception:
            logger.exception("Weekly summary for elder %s failed", elder.id)
