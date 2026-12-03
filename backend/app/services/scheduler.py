"""Background scheduler that runs the escalation engine every minute.

For a single server this in-process scheduler is enough. When the app runs on
several servers, move this job to Celery beat (or a single worker) so it only
runs once.
"""
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.config import get_settings
from app.database import SessionLocal
from app.services.escalation import run_escalation_cycle
from app.services.medicines import run_medicine_cycle
from app.services.voice import run_voice_cycle
from app.services.wellbeing import run_wellbeing_cycle

logger = logging.getLogger("scheduler")
_scheduler: BackgroundScheduler | None = None


def _job() -> None:
    db = SessionLocal()
    try:
        run_escalation_cycle(db)
        run_medicine_cycle(db)
        run_wellbeing_cycle(db)
        run_voice_cycle(db)
    finally:
        db.close()


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    interval = get_settings().scheduler_interval_seconds
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(_job, "interval", seconds=interval, id="escalation",
                       max_instances=1, coalesce=True)
    _scheduler.start()
    logger.info("Escalation scheduler started (every %ss)", interval)


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
