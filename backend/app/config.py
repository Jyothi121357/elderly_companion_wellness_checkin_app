"""Application settings, loaded from environment variables or a .env file."""
from functools import lru_cache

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
    escalation_step_minutes: int = 30
    medicine_missed_after_minutes: int = 60  # a dose not taken this long after its time counts as missed
    wellbeing_check_time: str = "21:00"  # elder's local time when the daily wellbeing rules run
    wellbeing_cooldown_days: int = 3  # the same rule won't alert again within this many days
    default_timezone: str = "Asia/Kolkata"

    # Notifications: "console" logs every message; "live" uses real providers
    notify_mode: str = "console"

    # Shared secret for IVR / missed-call provider webhooks
    webhook_secret: str = "change-me-webhook-secret"

    cors_origins: str = "*"


@lru_cache
def get_settings() -> Settings:
    return Settings()
