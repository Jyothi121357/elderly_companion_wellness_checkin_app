"""Application settings, loaded from environment variables or a .env file."""
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Elderly Companion Wellness Check-in API"
    environment: str = "development"  # development | production

    # Database: SQLite for local dev, PostgreSQL in production
    # e.g. postgresql+psycopg://user:pass@host:5432/elderly_companion
    database_url: str = "sqlite:///./elderly_companion.db"

    # Auth
    jwt_secret: str = "dev-only-secret-change-me-before-production-0000"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7
    otp_expire_minutes: int = 5
    otp_max_attempts: int = 5
    otp_dev_mode: bool = True  # returns the OTP in the API response instead of sending an SMS

    # Escalation engine
    scheduler_enabled: bool = True
    scheduler_interval_seconds: int = 60
    # Servers that don't stay running (e.g. Vercel) can't use the built-in clock. Instead an outside
    # service (e.g. cron-job.org) calls /cron/tick every minute with this secret.
    cron_secret: str = ""
    escalation_step_minutes: int = 30
    medicine_missed_after_minutes: int = 60  # a dose not taken this long after its time counts as missed
    wellbeing_check_time: str = "21:00"  # elder's local time when the daily wellbeing rules run
    wellbeing_cooldown_days: int = 3  # the same rule won't alert again within this many days
    low_stock_days: int = 5  # warn the family when a medicine will run out within this many days
    voice_retry_minutes: int = 10  # repeat a spoken reminder this long after it was ignored (once)
    push_contact: str = "mailto:support@elder-companion.app"  # shown to phone push services (Web Push)
    # Translation: Bhashini for Indian languages once approved; MyMemory otherwise (free, no sign-up)
    bhashini_inference_api_key: str = ""
    translate_contact_email: str = ""  # given to MyMemory for the larger free limit (defaults to GMAIL_ADDRESS)
    default_timezone: str = "Asia/Kolkata"
    # Weekly summary email to the family: day (0 = Monday ... 6 = Sunday) and the elder's local time
    weekly_summary_day: int = 6
    weekly_summary_time: str = "19:00"
    app_url: str = ""  # the web app's address for links in emails; on Vercel it's found automatically
    # Login page pictures from Pollinations.ai. Optional free key (enter.pollinations.ai) removes their mark.
    pollinations_key: str = ""
    login_photo_seconds: int = 60  # make a new picture at most this often

    # Notifications: "console" logs every message; "live" uses real providers
    notify_mode: str = "console"

    # Email alerts via AWS SES (used when NOTIFY_MODE=live). Keys come from .env - never commit them.
    # Email: "gmail" sends from a Gmail account (App Password), "ses" uses AWS SES,
    # "auto" uses Gmail when GMAIL_ADDRESS and GMAIL_APP_PASSWORD are set, otherwise SES.
    email_provider: str = "auto"
    gmail_address: str = ""
    gmail_app_password: str = ""  # a 16-letter App Password from your Google account, not your normal password
    aws_region: str = "ap-south-1"
    ses_from_email: str = ""  # a sender address you verified in SES
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""

    # SMS via Fast2SMS (used when NOTIFY_MODE=live). Get the key from fast2sms.com -> Dev API. Never commit it.
    fast2sms_api_key: str = ""
    fast2sms_route: str = "q"  # "q" = Quick SMS (no DLT needed, costs more). Switch after DLT approval.

    # Shared secret for IVR / missed-call provider webhooks
    webhook_secret: str = "change-me-webhook-secret"

    cors_origins: str = "*"

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, v: str) -> str:
        # Render/Neon give "postgres://" or "postgresql://"; SQLAlchemy needs the psycopg driver name
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
