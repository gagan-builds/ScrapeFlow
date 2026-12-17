"""
Celery background tasks and Celery Beat periodic schedule dispatcher.
"""

from celery_app import celery, get_flask_app
from models import Schedule, db, now_ist
from scraper.executor import execute_task_sync


@celery.task(name="tasks.run_scraping_task", bind=True)
def run_scraping_task(self, task_id: int, trigger_type: str = "celery") -> dict:
    """
    Celery task that runs a configured scraping job inside Flask app context.
    """
    app = get_flask_app()
    with app.app_context():
        return execute_task_sync(task_id=task_id, trigger_type=trigger_type)


@celery.task(name="tasks.dispatch_due_schedules")
def dispatch_due_schedules() -> dict:
    """
    Triggered every 30 seconds by Celery Beat.
    Queries active, unpaused SQLite schedules whose next_run_at <= now_ist(),
    prevents overlapping runs, advances next_run_at, and queues run_scraping_task.
    """
    app = get_flask_app()
    dispatched = []
    skipped = []

    with app.app_context():
        current_time = now_ist()
        due_schedules = (
            Schedule.query.filter(
                Schedule.is_active.is_(True),
                Schedule.is_paused.is_(False),
                Schedule.next_run_at.isnot(None),
                Schedule.next_run_at <= current_time,
            )
            .all()
        )

        for schedule in due_schedules:
            task = schedule.task
            if task is None:
                continue

            if task.is_locked:
                skipped.append(task.id)
                continue

            # Advance next_run_at immediately so the next Beat tick won't double-queue
            schedule.next_run_at = schedule.compute_next_run(current_time)
            db.session.commit()

            run_scraping_task.delay(task.id, trigger_type="scheduled")
            dispatched.append(task.id)

    return {
        "checked_at": now_ist().isoformat(),
        "dispatched_task_ids": dispatched,
        "skipped_locked_task_ids": skipped,
    }
