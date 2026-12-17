"""
Railway container entrypoint for ScrapeFlow.
Initializes SQLite database, launches Celery worker & Celery Beat when Redis
is reachable, and starts Gunicorn WSGI server on $PORT.
"""

import os
import subprocess
import sys
import time

import redis


def wait_for_redis(redis_url: str, retries: int = 8, delay: float = 1.5) -> bool:
    """Wait briefly for the Railway Redis service to accept connections."""
    for _ in range(retries):
        try:
            client = redis.Redis.from_url(
                redis_url,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            if client.ping():
                return True
        except Exception:
            time.sleep(delay)
    return False


def main() -> None:
    port = os.environ.get("PORT", "5000")
    redis_url = os.environ.get("REDIS_URL", "")

    # Ensure database and demo tasks are seeded before starting workers
    from app import app  # noqa: F401

    if redis_url and "localhost" not in redis_url and "127.0.0.1" not in redis_url:
        if wait_for_redis(redis_url):
            print("[ScrapeFlow] Redis connected. Starting Celery Worker and Beat...")
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "celery",
                    "-A",
                    "celery_app.celery",
                    "worker",
                    "--pool=solo",
                    "--loglevel=info",
                ]
            )
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "celery",
                    "-A",
                    "celery_app.celery",
                    "beat",
                    "--schedule=/tmp/celerybeat-schedule",
                    "--loglevel=info",
                ]
            )
        else:
            print("[ScrapeFlow] Redis not reachable yet; running with thread fallback.")

    print(f"[ScrapeFlow] Starting Gunicorn on 0.0.0.0:{port}...")
    os.execvp(
        "gunicorn",
        [
            "gunicorn",
            "--bind",
            f"0.0.0.0:{port}",
            "--workers",
            "1",
            "--threads",
            "4",
            "--timeout",
            "120",
            "app:app",
        ],
    )


if __name__ == "__main__":
    main()
