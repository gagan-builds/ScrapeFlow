"""
Configuration module for ScrapeFlow.
Loads environment variables and provides application, database, Celery, and scraper defaults.
"""

import os
from datetime import timedelta
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _str_to_bool(value: str, default: bool = True) -> bool:
    """Convert common string representations to boolean."""
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class Config:
    """Base application configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "scrapeflow-academic-secret-key")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(BASE_DIR, 'scrapeflow.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"check_same_thread": False, "timeout": 30}
    }

    # Redis & Celery configuration
    REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", REDIS_URL)
    CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", REDIS_URL)
    CELERY_TIMEZONE = "Asia/Kolkata"

    # Scraper defaults
    REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", 15))
    MAX_RETRIES = int(os.environ.get("MAX_RETRIES", 2))
    RATE_LIMIT_DELAY = float(os.environ.get("RATE_LIMIT_DELAY", 1.0))
    RESPECT_ROBOTS_TXT = _str_to_bool(os.environ.get("RESPECT_ROBOTS_TXT"), True)
    ALLOW_LOCAL_DEMO = _str_to_bool(os.environ.get("ALLOW_LOCAL_DEMO"), True)
    HEADLESS_CHROME = _str_to_bool(os.environ.get("HEADLESS_CHROME"), True)

    # Local / Railway server settings
    APP_HOST = os.environ.get(
        "APP_HOST",
        "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1",
    )
    APP_PORT = int(os.environ.get("PORT") or os.environ.get("APP_PORT", 5000))

    # User-Agent used for polite scraping
    SCRAPER_USER_AGENT = (
        "ScrapeFlowBot/1.0 (+http://127.0.0.1:5000/about; Academic Project)"
    )

    # Frequency presets mapped to minutes
    SCHEDULE_PRESETS = {
        "every_15_mins": 15,
        "every_30_mins": 30,
        "hourly": 60,
        "every_6_hours": 360,
        "daily": 1440,
        "weekly": 10080,
    }

    STALE_LOCK_TIMEOUT = timedelta(minutes=30)
