"""
Celery application and Celery Beat schedule configuration for ScrapeFlow.
Start worker (Windows):
    celery -A celery_app.celery worker --pool=solo --loglevel=info
Start beat scheduler:
    celery -A celery_app.celery beat --loglevel=info
"""

from celery import Celery
import redis

from config import Config

celery = Celery(
    "scrapeflow",
    broker=Config.CELERY_BROKER_URL,
    backend=Config.CELERY_RESULT_BACKEND,
    include=["tasks"],
)

celery.conf.update(
    timezone=Config.CELERY_TIMEZONE,
    enable_utc=False,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "scrapeflow-dispatch-due-schedules": {
            "task": "tasks.dispatch_due_schedules",
            "schedule": 30.0,
        }
    },
)


def is_redis_available() -> bool:
    """Check whether the Redis broker is reachable within a short timeout."""
    try:
        client = redis.Redis.from_url(
            Config.REDIS_URL,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        return bool(client.ping())
    except Exception:
        return False


def get_flask_app():
    """Lazily obtain the shared Flask app instance for Celery task database context."""
    from app import app

    return app
