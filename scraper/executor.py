"""
Task execution coordinator for ScrapeFlow.
Handles lock acquisition (preventing overlapping runs), executing static or dynamic
scrapers, detecting data/price changes against historical records, and recording logs.
"""

import json
import threading
import time

from config import Config
from models import (
    AppSetting,
    ExecutionLog,
    Schedule,
    ScrapingResult,
    ScrapingTask,
    db,
    now_ist,
)
from scraper.dynamic_scraper import DynamicScraper
from scraper.static_scraper import StaticScraper
from scraper.utils import (
    compute_change_summary,
    compute_record_hash,
    detect_item_key,
)


def get_runtime_settings() -> dict:
    """Load runtime scraper settings from app_settings table with Config fallbacks."""
    defaults = {
        "request_timeout": str(Config.REQUEST_TIMEOUT),
        "max_retries": str(Config.MAX_RETRIES),
        "rate_limit_delay": str(Config.RATE_LIMIT_DELAY),
        "respect_robots_txt": "true" if Config.RESPECT_ROBOTS_TXT else "false",
        "headless_chrome": "true" if Config.HEADLESS_CHROME else "false",
        "theme": "light",
    }
    try:
        rows = AppSetting.query.all()
        for row in rows:
            defaults[row.key] = row.value
    except Exception:
        pass
    return {
        "request_timeout": int(float(defaults["request_timeout"])),
        "max_retries": int(float(defaults["max_retries"])),
        "rate_limit_delay": float(defaults["rate_limit_delay"]),
        "respect_robots_txt": defaults["respect_robots_txt"].lower() in ("true", "1", "yes"),
        "headless_chrome": defaults["headless_chrome"].lower() in ("true", "1", "yes"),
        "theme": defaults["theme"],
    }


def _acquire_task_lock(task: ScrapingTask) -> bool:
    """
    Prevent overlapping executions of the same task.
    Auto-releases stale locks older than Config.STALE_LOCK_TIMEOUT.
    """
    if task.is_locked:
        if task.locked_at and (now_ist() - task.locked_at) > Config.STALE_LOCK_TIMEOUT:
            task.is_locked = False
            task.locked_at = None
        else:
            return False

    task.is_locked = True
    task.locked_at = now_ist()
    task.status = "running"
    db.session.commit()
    return True


def _store_results_with_change_detection(
    task_id: int,
    execution_id: int,
    records: list[dict],
) -> tuple[int, int]:
    """
    Save extracted records and compare against the most recent historical snapshot
    for each item_key to detect new items and field/price updates.
    Returns (new_count, changed_count).
    """
    new_count = 0
    changed_count = 0
    timestamp = now_ist()

    for record in records:
        rhash = compute_record_hash(record)
        item_key = detect_item_key(record)

        prev_record = None
        if item_key:
            prev_record = (
                ScrapingResult.query.filter_by(task_id=task_id, item_key=item_key)
                .order_by(ScrapingResult.scraped_at.desc(), ScrapingResult.id.desc())
                .first()
            )

        if prev_record is None:
            change_status = "new"
            change_summary = "Newly added record"
            new_count += 1
        elif prev_record.record_hash == rhash:
            change_status = "unchanged"
            change_summary = ""
        else:
            change_status, change_summary = compute_change_summary(prev_record.data, record)
            if change_status == "updated":
                changed_count += 1

        result_row = ScrapingResult(
            task_id=task_id,
            execution_id=execution_id,
            record_hash=rhash,
            item_key=item_key,
            data_json=json.dumps(record, ensure_ascii=False),
            change_status=change_status,
            change_summary=change_summary,
            scraped_at=timestamp,
        )
        db.session.add(result_row)

    return new_count, changed_count


def execute_task_sync(task_id: int, trigger_type: str = "manual") -> dict:
    """
    Execute a scraping task synchronously inside the active Flask app context.
    Used both by Celery workers and by local fallback threads.
    """
    task = db.session.get(ScrapingTask, task_id)
    if task is None:
        return {"status": "error", "message": f"Task {task_id} not found."}

    if not _acquire_task_lock(task):
        return {
            "status": "skipped",
            "message": f"Task '{task.name}' is already running. Overlapping execution prevented.",
        }

    start_wall = time.monotonic()
    started_at = now_ist()
    log_entry = ExecutionLog(
        task_id=task.id,
        status="running",
        started_at=started_at,
        trigger_type=trigger_type,
    )
    db.session.add(log_entry)
    db.session.commit()

    settings = get_runtime_settings()
    fields = [f.to_dict() for f in task.fields]

    try:
        if not fields:
            raise ValueError("Task has no extraction fields configured.")

        if task.method == "dynamic":
            scraper = DynamicScraper(
                timeout=settings["request_timeout"],
                max_retries=settings["max_retries"],
                rate_limit_delay=settings["rate_limit_delay"],
                respect_robots=settings["respect_robots_txt"],
                headless=settings["headless_chrome"],
            )
            outcome = scraper.scrape(
                url=task.url,
                fields=fields,
                item_selector=task.item_selector,
                wait_selector=task.wait_selector,
            )
        else:
            scraper = StaticScraper(
                timeout=settings["request_timeout"],
                max_retries=settings["max_retries"],
                rate_limit_delay=settings["rate_limit_delay"],
                respect_robots=settings["respect_robots_txt"],
            )
            outcome = scraper.scrape(
                url=task.url,
                fields=fields,
                item_selector=task.item_selector,
            )

        records = outcome.get("records", [])
        new_count, changed_count = _store_results_with_change_detection(
            task_id=task.id,
            execution_id=log_entry.id,
            records=records,
        )

        completed_at = now_ist()
        duration = round(time.monotonic() - start_wall, 2)

        log_entry.status = "success"
        log_entry.completed_at = completed_at
        log_entry.duration_seconds = duration
        log_entry.records_extracted = len(records)
        log_entry.new_records_count = new_count
        log_entry.changed_records_count = changed_count
        log_entry.retry_count = outcome.get("retry_count", 0)
        log_entry.error_message = None

        task.status = "completed"
        task.is_locked = False
        task.locked_at = None

        if task.schedule:
            task.schedule.last_run_at = started_at
            if task.schedule.is_active and not task.schedule.is_paused:
                task.schedule.next_run_at = task.schedule.compute_next_run(completed_at)

        db.session.commit()
        return {
            "status": "success",
            "task_id": task.id,
            "execution_id": log_entry.id,
            "records_extracted": len(records),
            "new_records": new_count,
            "changed_records": changed_count,
            "duration_seconds": duration,
        }

    except Exception as exc:
        completed_at = now_ist()
        duration = round(time.monotonic() - start_wall, 2)

        log_entry.status = "failed"
        log_entry.completed_at = completed_at
        log_entry.duration_seconds = duration
        log_entry.error_message = str(exc)

        task.status = "failed"
        task.is_locked = False
        task.locked_at = None

        if task.schedule:
            task.schedule.last_run_at = started_at
            if task.schedule.is_active and not task.schedule.is_paused:
                task.schedule.next_run_at = task.schedule.compute_next_run(completed_at)

        db.session.commit()
        return {
            "status": "failed",
            "task_id": task.id,
            "execution_id": log_entry.id,
            "error": str(exc),
            "duration_seconds": duration,
        }


def run_task_in_background_thread(app, task_id: int, trigger_type: str = "manual") -> None:
    """Fallback asynchronous runner when Redis/Celery worker is offline."""

    def _worker():
        with app.app_context():
            execute_task_sync(task_id, trigger_type=trigger_type)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
