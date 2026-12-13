"""The every-minute checks: missed check-ins, medicines, wellbeing rules, spoken reminders and the
Sunday summary email.

On a normal server (your laptop, Render) a built-in background clock runs them every minute.
On Vercel nothing keeps running between requests, so the clock is switched off and an outside
service calls /cron/tick every minute instead (see app/routers/cron.py). Both run run_all_cycles().
"""
import os
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.config import get_settings
from app.database import SessionLocal
from app.services.escalation import run_escalation_cycle
from app.services.medicines import run_medicine_cycle
from app.services.summary import run_summary_cycle
from app.services.voice import run_voice_cycle
from app.services.wellbeing import run_wellbeing_cycle

logger = logging.getLogger("scheduler")
_scheduler: BackgroundScheduler | None = None


def run_all_cycles() -> None:
    db = SessionLocal()
    try:
        run_escalation_cycle(db)
        run_medicine_cycle(db)
        run_wellbeing_cycle(db)
        run_voice_cycle(db)
        run_summary_cycle(db)
    finally:
        db.close()


def on_serverless() -> bool:
    """True on Vercel, where a background clock would be frozen between requests."""
    return bool(os.environ.get("VERCEL"))


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    if on_serverless():
        logger.info("Running on Vercel: the built-in clock is off; /cron/tick is called from outside instead")
        return
    interval = get_settings().scheduler_interval_seconds
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(run_all_cycles, "interval", seconds=interval, id="escalation",
                       max_instances=1, coalesce=True)
    _scheduler.start()
    logger.info("Escalation scheduler started (every %ss)", interval)


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
