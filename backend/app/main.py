"""App entry point.  Run with:  uvicorn app.main:app --reload"""
import logging
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import engine
from app.migrate import upgrade_database
from app.routers import (alerts, auth, checkins, cron, elders, medicines, notifications, photos, push, setup, summary,
                         voice, webhooks)
from app.services.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("apscheduler").setLevel(logging.WARNING)  # hide the every-minute job logs
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.environment == "production":
        if settings.jwt_secret.startswith("dev-only") or settings.webhook_secret.startswith("change-me"):
            raise RuntimeError("Set JWT_SECRET and WEBHOOK_SECRET before running in production")
        if settings.otp_dev_mode:
            raise RuntimeError("OTP_DEV_MODE must be false in production")
    # Creates new tables and adds new columns, keeping existing data (see app/migrate.py)
    try:
        upgrade_database(engine)
    except Exception:  # e.g. a brief database hiccup: try once more before giving up
        logging.getLogger("migrate").exception("Database upgrade failed; trying again")
        upgrade_database(engine)
    if settings.scheduler_enabled:
        start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title=settings.app_name, version="0.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, elders.router, checkins.router, alerts.router, medicines.router, voice.router,
          notifications.router, push.router, setup.router, photos.router, summary.router, cron.router, webhooks.router):
    app.include_router(r)


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "environment": settings.environment, "demo_mode": settings.otp_dev_mode,
            # The "Demo numbers" shortcuts on the login page: only on a developer's own computer
            "demo_numbers": settings.otp_dev_mode and settings.environment == "development"}


@app.middleware("http")
async def always_fresh_web_app(request, call_next):
    """Make browsers re-check the web app files, so updates show without a hard refresh."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/app"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# Web app (login, elder screen, family dashboard) served at /app
app.mount("/app", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="web")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/app/")
