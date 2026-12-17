"""
REST API endpoints for ScrapeFlow.
Powers dashboard analytics, task CRUD, test scraping, Celery/background execution,
schedule management, data exploration, Pandas CSV/Excel/JSON export, logs, and settings.
"""

from datetime import datetime, timedelta
import io
import json
import re
import sys

from flask import Blueprint, Response, current_app, jsonify, request, send_file
import pandas as pd
from sqlalchemy import func

from celery_app import is_redis_available
from config import Config
from models import (
    AppSetting,
    ExecutionLog,
    Schedule,
    ScrapingField,
    ScrapingResult,
    ScrapingTask,
    db,
    format_ist,
    now_ist,
)
from scraper.dynamic_scraper import DynamicScraper
from scraper.executor import (
    execute_task_sync,
    get_runtime_settings,
    run_task_in_background_thread,
)
from scraper.static_scraper import StaticScraper
from scraper.utils import ScraperError

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _resolve_interval_minutes(frequency: str, custom_minutes: int | None) -> int:
    """Map frequency string to positive integer minutes."""
    if frequency == "custom":
        return max(1, int(custom_minutes or 15))
    return Config.SCHEDULE_PRESETS.get(frequency, 60)


def _apply_results_filters(query, args):
    """Apply common task, date, change_status, and search filters to ScrapingResult query."""
    task_id = args.get("task_id", type=int)
    change_status = (args.get("change_status") or "").strip().lower()
    date_from = (args.get("date_from") or "").strip()
    date_to = (args.get("date_to") or "").strip()
    search = (args.get("search") or "").strip()

    if task_id:
        query = query.filter(ScrapingResult.task_id == task_id)
    if change_status in ("new", "updated", "unchanged"):
        query = query.filter(ScrapingResult.change_status == change_status)
    if date_from:
        try:
            dt_from = datetime.strptime(date_from, "%Y-%m-%d")
            query = query.filter(ScrapingResult.scraped_at >= dt_from)
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
            query = query.filter(ScrapingResult.scraped_at < dt_to)
        except ValueError:
            pass
    if search:
        like_term = f"%{search}%"
        query = query.filter(
            (ScrapingResult.data_json.ilike(like_term))
            | (ScrapingResult.item_key.ilike(like_term))
            | (ScrapingResult.change_summary.ilike(like_term))
        )
    return query


# ---------------------------------------------------------------------------
# Dashboard & Live Status
# ---------------------------------------------------------------------------


@api_bp.route("/dashboard", methods=["GET"])
def get_dashboard_stats():
    """Return real database statistics and Chart.js datasets."""
    total_tasks = ScrapingTask.query.count()
    active_schedules = Schedule.query.filter_by(is_active=True, is_paused=False).count()
    completed_tasks = ScrapingTask.query.filter_by(status="completed").count()
    failed_tasks = ScrapingTask.query.filter_by(status="failed").count()
    running_tasks = ScrapingTask.query.filter_by(status="running").count()
    total_records = ScrapingResult.query.count()

    successful_runs = ExecutionLog.query.filter_by(status="success").count()
    failed_runs = ExecutionLog.query.filter_by(status="failed").count()

    recent_logs = (
        ExecutionLog.query.order_by(ExecutionLog.started_at.desc())
        .limit(8)
        .all()
    )

    # Build 7-day data collection trend in IST
    today = now_ist().date()
    day_labels = []
    day_counts_map = {}
    for offset in range(6, -1, -1):
        d = today - timedelta(days=offset)
        iso_day = d.strftime("%Y-%m-%d")
        day_labels.append({"iso": iso_day, "label": d.strftime("%d %b")})
        day_counts_map[iso_day] = 0

    start_window = datetime.combine(today - timedelta(days=6), datetime.min.time())
    grouped = (
        db.session.query(
            func.date(ScrapingResult.scraped_at).label("day"),
            func.count(ScrapingResult.id).label("cnt"),
        )
        .filter(ScrapingResult.scraped_at >= start_window)
        .group_by(func.date(ScrapingResult.scraped_at))
        .all()
    )
    for row in grouped:
        day_str = str(row.day)
        if day_str in day_counts_map:
            day_counts_map[day_str] = int(row.cnt)

    return jsonify({
        "metrics": {
            "total_tasks": total_tasks,
            "active_schedules": active_schedules,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "running_tasks": running_tasks,
            "total_records": total_records,
            "successful_runs": successful_runs,
            "failed_runs": failed_runs,
        },
        "charts": {
            "trend_labels": [item["label"] for item in day_labels],
            "trend_values": [day_counts_map[item["iso"]] for item in day_labels],
            "success_failure": {
                "success": successful_runs,
                "failed": failed_runs,
            },
        },
        "recent_activity": [log.to_dict() for log in recent_logs],
        "redis_connected": is_redis_available(),
        "server_time_ist": format_ist(now_ist(), "%d %b %Y, %I:%M:%S %p IST"),
    })


# ---------------------------------------------------------------------------
# Test Scraper (Live Preview Before Saving)
# ---------------------------------------------------------------------------


@api_bp.route("/scraper/test", methods=["POST"])
def test_scraper():
    """Run a live non-persisted scrape preview against the target URL."""
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    method = (payload.get("method") or "static").strip().lower()
    item_selector = (payload.get("item_selector") or "").strip() or None
    wait_selector = (payload.get("wait_selector") or "").strip() or None
    fields = payload.get("fields") or []

    if not url:
        return jsonify({"error": "Website URL is required."}), 400
    if method not in ("static", "dynamic"):
        return jsonify({"error": "Scraping method must be 'static' or 'dynamic'."}), 400

    valid_fields = [
        {
            "field_name": (f.get("field_name") or "").strip(),
            "css_selector": (f.get("css_selector") or "").strip(),
            "attribute": (f.get("attribute") or "text").strip(),
        }
        for f in fields
        if (f.get("field_name") or "").strip() and (f.get("css_selector") or "").strip()
    ]
    if not valid_fields:
        return jsonify({"error": "Provide at least one extraction field with a field name and CSS selector."}), 400

    settings = get_runtime_settings()
    try:
        if method == "dynamic":
            scraper = DynamicScraper(
                timeout=settings["request_timeout"],
                max_retries=1,
                rate_limit_delay=0.2,
                respect_robots=settings["respect_robots_txt"],
                headless=settings["headless_chrome"],
            )
            outcome = scraper.scrape(
                url=url,
                fields=valid_fields,
                item_selector=item_selector,
                wait_selector=wait_selector,
            )
        else:
            scraper = StaticScraper(
                timeout=settings["request_timeout"],
                max_retries=1,
                rate_limit_delay=0.2,
                respect_robots=settings["respect_robots_txt"],
            )
            outcome = scraper.scrape(
                url=url,
                fields=valid_fields,
                item_selector=item_selector,
            )

        records = outcome.get("records", [])
        return jsonify({
            "success": True,
            "count": len(records),
            "records": records[:25],
            "final_url": outcome.get("final_url", url),
        })
    except ScraperError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": f"Preview failed: {exc}"}), 500


# ---------------------------------------------------------------------------
# Scraping Tasks CRUD & Execution
# ---------------------------------------------------------------------------


@api_bp.route("/tasks", methods=["GET"])
def list_tasks():
    """List scraping tasks with search, method/status filters, sorting, and pagination."""
    search = (request.args.get("search") or "").strip()
    method = (request.args.get("method") or "").strip().lower()
    status = (request.args.get("status") or "").strip().lower()
    sort_by = (request.args.get("sort_by") or "id").strip().lower()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = min(100, max(1, request.args.get("per_page", default=10, type=int)))

    query = ScrapingTask.query
    if search:
        like_term = f"%{search}%"
        query = query.filter(
            (ScrapingTask.name.ilike(like_term)) | (ScrapingTask.url.ilike(like_term))
        )
    if method in ("static", "dynamic"):
        query = query.filter(ScrapingTask.method == method)
    if status in ("idle", "running", "completed", "failed", "paused"):
        query = query.filter(ScrapingTask.status == status)

    sort_columns = {
        "id": ScrapingTask.id,
        "name": ScrapingTask.name,
        "method": ScrapingTask.method,
        "status": ScrapingTask.status,
        "created_at": ScrapingTask.created_at,
    }
    col = sort_columns.get(sort_by, ScrapingTask.id)
    query = query.order_by(col.asc() if sort_dir == "asc" else col.desc())

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    return jsonify({
        "items": [t.to_dict(include_fields=False) for t in pagination.items],
        "total": pagination.total,
        "page": pagination.page,
        "pages": pagination.pages or 1,
        "per_page": per_page,
    })


@api_bp.route("/tasks/<int:task_id>", methods=["GET"])
def get_task(task_id: int):
    task = db.session.get(ScrapingTask, task_id)
    if task is None:
        return jsonify({"error": "Task not found."}), 404
    return jsonify(task.to_dict(include_fields=True))


@api_bp.route("/tasks", methods=["POST"])
def create_task():
    """Create a scraping task, its extraction fields, and optional schedule."""
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    url = (payload.get("url") or "").strip()
    method = (payload.get("method") or "static").strip().lower()
    item_selector = (payload.get("item_selector") or "").strip() or None
    wait_selector = (payload.get("wait_selector") or "").strip() or None
    fields = payload.get("fields") or []
    frequency = (payload.get("frequency") or "manual").strip().lower()
    try:
        interval_minutes = int(payload.get("interval_minutes") or 60)
    except (TypeError, ValueError):
        interval_minutes = 60
    run_now = bool(payload.get("run_now", False))

    if not name or not url:
        return jsonify({"error": "Task name and website URL are required."}), 400
    if method not in ("static", "dynamic"):
        return jsonify({"error": "Invalid scraping method."}), 400

    valid_fields = [
        f for f in fields
        if (f.get("field_name") or "").strip() and (f.get("css_selector") or "").strip()
    ]
    if not valid_fields:
        return jsonify({"error": "At least one extraction field is required."}), 400

    task = ScrapingTask(
        name=name,
        url=url,
        method=method,
        item_selector=item_selector,
        wait_selector=wait_selector,
        status="idle",
    )
    db.session.add(task)
    db.session.flush()

    for idx, f in enumerate(valid_fields):
        db.session.add(
            ScrapingField(
                task_id=task.id,
                field_name=f["field_name"].strip(),
                css_selector=f["css_selector"].strip(),
                attribute=(f.get("attribute") or "text").strip(),
                order_index=idx,
            )
        )

    if frequency != "manual":
        resolved_mins = _resolve_interval_minutes(frequency, interval_minutes)
        schedule = Schedule(
            task_id=task.id,
            frequency=frequency,
            interval_minutes=resolved_mins,
            is_active=True,
            is_paused=False,
        )
        schedule.next_run_at = schedule.compute_next_run(now_ist())
        db.session.add(schedule)

    db.session.commit()

    dispatch_info = None
    if run_now:
        dispatch_info = _dispatch_task_execution(task.id)

    return jsonify({
        "message": "Scraping task created successfully.",
        "task": task.to_dict(include_fields=True),
        "dispatch": dispatch_info,
    }), 201


@api_bp.route("/tasks/<int:task_id>", methods=["PUT"])
def update_task(task_id: int):
    """Update an existing scraping task and its fields/schedule."""
    task = db.session.get(ScrapingTask, task_id)
    if task is None:
        return jsonify({"error": "Task not found."}), 404

    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    url = (payload.get("url") or "").strip()
    method = (payload.get("method") or task.method).strip().lower()
    item_selector = (payload.get("item_selector") or "").strip() or None
    wait_selector = (payload.get("wait_selector") or "").strip() or None
    fields = payload.get("fields") or []
    frequency = (payload.get("frequency") or "manual").strip().lower()
    try:
        interval_minutes = int(payload.get("interval_minutes") or 60)
    except (TypeError, ValueError):
        interval_minutes = 60

    if not name or not url:
        return jsonify({"error": "Task name and website URL are required."}), 400

    valid_fields = [
        f for f in fields
        if (f.get("field_name") or "").strip() and (f.get("css_selector") or "").strip()
    ]
    if not valid_fields:
        return jsonify({"error": "At least one extraction field is required."}), 400

    task.name = name
    task.url = url
    task.method = method
    task.item_selector = item_selector
    task.wait_selector = wait_selector

    ScrapingField.query.filter_by(task_id=task.id).delete()
    for idx, f in enumerate(valid_fields):
        db.session.add(
            ScrapingField(
                task_id=task.id,
                field_name=f["field_name"].strip(),
                css_selector=f["css_selector"].strip(),
                attribute=(f.get("attribute") or "text").strip(),
                order_index=idx,
            )
        )

    if frequency == "manual":
        if task.schedule:
            db.session.delete(task.schedule)
    else:
        resolved_mins = _resolve_interval_minutes(frequency, interval_minutes)
        if task.schedule is None:
            schedule = Schedule(
                task_id=task.id,
                frequency=frequency,
                interval_minutes=resolved_mins,
                is_active=True,
                is_paused=False,
            )
            schedule.next_run_at = schedule.compute_next_run(now_ist())
            db.session.add(schedule)
        else:
            task.schedule.frequency = frequency
            task.schedule.interval_minutes = resolved_mins
            task.schedule.is_active = True
            task.schedule.is_paused = False
            task.schedule.next_run_at = task.schedule.compute_next_run(now_ist())

    db.session.commit()
    return jsonify({
        "message": "Task updated successfully.",
        "task": task.to_dict(include_fields=True),
    })


@api_bp.route("/tasks/<int:task_id>", methods=["DELETE"])
def delete_task(task_id: int):
    task = db.session.get(ScrapingTask, task_id)
    if task is None:
        return jsonify({"error": "Task not found."}), 404
    db.session.delete(task)
    db.session.commit()
    return jsonify({"message": "Task deleted successfully."})


def _dispatch_task_execution(task_id: int, sync: bool = False) -> dict:
    """
    Dispatch a task either synchronously, via Celery+Redis, or via background thread fallback.
    """
    if sync:
        return execute_task_sync(task_id, trigger_type="manual")

    if is_redis_available():
        from tasks import run_scraping_task

        async_result = run_scraping_task.delay(task_id, trigger_type="celery")
        return {
            "mode": "celery",
            "celery_task_id": async_result.id,
            "message": "Task queued in Celery via Redis broker.",
        }

    run_task_in_background_thread(current_app._get_current_object(), task_id, trigger_type="manual")
    return {
        "mode": "background_thread",
        "message": "Redis offline — running in local background worker thread.",
    }


@api_bp.route("/tasks/<int:task_id>/run", methods=["POST"])
def run_task_now(task_id: int):
    """Trigger immediate execution of a task while preventing overlapping runs."""
    task = db.session.get(ScrapingTask, task_id)
    if task is None:
        return jsonify({"error": "Task not found."}), 404

    if task.is_locked:
        if task.locked_at and (now_ist() - task.locked_at) > Config.STALE_LOCK_TIMEOUT:
            task.is_locked = False
            task.locked_at = None
            db.session.commit()
        else:
            return jsonify({
                "error": f"Task '{task.name}' is already running. Overlapping execution prevented."
            }), 409

    payload = request.get_json(silent=True) or {}
    sync_mode = bool(payload.get("sync", False))
    result = _dispatch_task_execution(task_id, sync=sync_mode)
    return jsonify({"success": True, **result}), 202 if not sync_mode else 200


# ---------------------------------------------------------------------------
# Automated Scheduler (Celery Beat Controls)
# ---------------------------------------------------------------------------


@api_bp.route("/schedules", methods=["GET"])
def list_schedules():
    """Return all configured schedules plus tasks currently set to manual."""
    schedules = Schedule.query.order_by(Schedule.id.desc()).all()
    scheduled_task_ids = {s.task_id for s in schedules}
    unscheduled_tasks = (
        ScrapingTask.query.filter(~ScrapingTask.id.in_(scheduled_task_ids))
        .order_by(ScrapingTask.name.asc())
        .all()
        if scheduled_task_ids
        else ScrapingTask.query.order_by(ScrapingTask.name.asc()).all()
    )

    return jsonify({
        "schedules": [s.to_dict() for s in schedules],
        "unscheduled_tasks": [
            {"id": t.id, "name": t.name, "url": t.url, "method": t.method}
            for t in unscheduled_tasks
        ],
        "redis_connected": is_redis_available(),
    })


@api_bp.route("/schedules/<int:task_id>/start", methods=["POST"])
def start_schedule(task_id: int):
    """Create or start an automated schedule for a task."""
    task = db.session.get(ScrapingTask, task_id)
    if task is None:
        return jsonify({"error": "Task not found."}), 404

    payload = request.get_json(silent=True) or {}
    frequency = (payload.get("frequency") or (task.schedule.frequency if task.schedule else "hourly")).strip().lower()
    if frequency == "manual":
        frequency = "hourly"
    try:
        interval_minutes = int(
            payload.get("interval_minutes")
            or (task.schedule.interval_minutes if task.schedule else 60)
        )
    except (TypeError, ValueError):
        interval_minutes = 60

    resolved_mins = _resolve_interval_minutes(frequency, interval_minutes)

    if task.schedule is None:
        schedule = Schedule(
            task_id=task.id,
            frequency=frequency,
            interval_minutes=resolved_mins,
            is_active=True,
            is_paused=False,
        )
        db.session.add(schedule)
    else:
        schedule = task.schedule
        schedule.frequency = frequency
        schedule.interval_minutes = resolved_mins
        schedule.is_active = True
        schedule.is_paused = False

    schedule.next_run_at = schedule.compute_next_run(now_ist())
    if task.status == "paused":
        task.status = "idle"
    db.session.commit()
    return jsonify({"message": "Schedule started.", "schedule": schedule.to_dict()})


@api_bp.route("/schedules/<int:task_id>/pause", methods=["POST"])
def pause_schedule(task_id: int):
    schedule = Schedule.query.filter_by(task_id=task_id).first()
    if schedule is None:
        return jsonify({"error": "Schedule not found for this task."}), 404

    schedule.is_paused = True
    schedule.next_run_at = None
    if schedule.task and schedule.task.status != "running":
        schedule.task.status = "paused"
    db.session.commit()
    return jsonify({"message": "Schedule paused.", "schedule": schedule.to_dict()})


@api_bp.route("/schedules/<int:task_id>/resume", methods=["POST"])
def resume_schedule(task_id: int):
    schedule = Schedule.query.filter_by(task_id=task_id).first()
    if schedule is None:
        return jsonify({"error": "Schedule not found for this task."}), 404

    schedule.is_active = True
    schedule.is_paused = False
    schedule.next_run_at = schedule.compute_next_run(now_ist())
    if schedule.task and schedule.task.status == "paused":
        schedule.task.status = "idle"
    db.session.commit()
    return jsonify({"message": "Schedule resumed.", "schedule": schedule.to_dict()})


@api_bp.route("/schedules/<int:task_id>", methods=["PUT"])
def edit_schedule(task_id: int):
    schedule = Schedule.query.filter_by(task_id=task_id).first()
    if schedule is None:
        return jsonify({"error": "Schedule not found for this task."}), 404

    payload = request.get_json(silent=True) or {}
    frequency = (payload.get("frequency") or schedule.frequency).strip().lower()
    if frequency == "manual":
        return jsonify({"error": "Use Delete to remove a schedule instead of setting manual."}), 400
    try:
        interval_minutes = int(payload.get("interval_minutes") or schedule.interval_minutes)
    except (TypeError, ValueError):
        interval_minutes = schedule.interval_minutes

    schedule.frequency = frequency
    schedule.interval_minutes = _resolve_interval_minutes(frequency, interval_minutes)
    if schedule.is_active and not schedule.is_paused:
        schedule.next_run_at = schedule.compute_next_run(now_ist())
    db.session.commit()
    return jsonify({"message": "Schedule updated.", "schedule": schedule.to_dict()})


@api_bp.route("/schedules/<int:task_id>", methods=["DELETE"])
def delete_schedule(task_id: int):
    schedule = Schedule.query.filter_by(task_id=task_id).first()
    if schedule is None:
        return jsonify({"error": "Schedule not found."}), 404
    if schedule.task and schedule.task.status == "paused":
        schedule.task.status = "idle"
    db.session.delete(schedule)
    db.session.commit()
    return jsonify({"message": "Schedule deleted."})


# ---------------------------------------------------------------------------
# Data Explorer & Export (CSV / Excel / JSON)
# ---------------------------------------------------------------------------


@api_bp.route("/results", methods=["GET"])
def list_results():
    """Paginated, filterable, sortable collected data explorer endpoint."""
    sort_by = (request.args.get("sort_by") or "scraped_at").strip().lower()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = min(100, max(1, request.args.get("per_page", default=15, type=int)))

    query = _apply_results_filters(ScrapingResult.query, request.args)

    sort_map = {
        "id": ScrapingResult.id,
        "task_id": ScrapingResult.task_id,
        "change_status": ScrapingResult.change_status,
        "scraped_at": ScrapingResult.scraped_at,
    }
    col = sort_map.get(sort_by, ScrapingResult.scraped_at)
    query = query.order_by(col.asc() if sort_dir == "asc" else col.desc(), ScrapingResult.id.desc())

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    # Collect unique field keys across visible items for table headers
    dynamic_columns: list[str] = []
    for item in pagination.items:
        for key in item.data.keys():
            if key not in dynamic_columns:
                dynamic_columns.append(key)

    tasks_list = [
        {"id": t.id, "name": t.name}
        for t in ScrapingTask.query.order_by(ScrapingTask.name.asc()).all()
    ]

    return jsonify({
        "items": [r.to_dict() for r in pagination.items],
        "columns": dynamic_columns,
        "tasks": tasks_list,
        "total": pagination.total,
        "page": pagination.page,
        "pages": pagination.pages or 1,
        "per_page": per_page,
    })


@api_bp.route("/results/<int:result_id>", methods=["GET"])
def get_result_detail(result_id: int):
    row = db.session.get(ScrapingResult, result_id)
    if row is None:
        return jsonify({"error": "Record not found."}), 404
    return jsonify(row.to_dict())


@api_bp.route("/results/delete", methods=["POST"])
def delete_results():
    """Bulk delete selected records from Data Explorer."""
    payload = request.get_json(silent=True) or {}
    ids = payload.get("ids") or []
    clean_ids = [int(i) for i in ids if str(i).isdigit()]
    if not clean_ids:
        return jsonify({"error": "No valid record IDs provided."}), 400

    deleted = ScrapingResult.query.filter(ScrapingResult.id.in_(clean_ids)).delete(
        synchronize_session=False
    )
    db.session.commit()
    return jsonify({"message": f"Deleted {deleted} record(s).", "deleted_count": deleted})


@api_bp.route("/results/export", methods=["GET"])
def export_results():
    """Export filtered scraping_results to CSV, Excel (.xlsx), or JSON."""
    fmt = (request.args.get("format") or "csv").strip().lower()
    if fmt == "excel":
        fmt = "xlsx"
    if fmt not in ("csv", "xlsx", "json"):
        return jsonify({"error": "Export format must be csv, xlsx, or json."}), 400

    query = _apply_results_filters(ScrapingResult.query, request.args)
    rows = query.order_by(ScrapingResult.scraped_at.desc(), ScrapingResult.id.desc()).all()

    task_id = request.args.get("task_id", type=int)
    task_slug = "all_tasks"
    if task_id:
        task_obj = db.session.get(ScrapingTask, task_id)
        if task_obj:
            task_slug = re.sub(r"[^a-z0-9]+", "_", task_obj.name.lower()).strip("_") or f"task_{task_id}"

    ts_label = now_ist().strftime("%Y%m%d_%H%M%S_IST")
    filename = f"scrapeflow_{task_slug}_{ts_label}.{fmt}"

    flat_records = []
    for row in rows:
        entry = {
            "Record ID": row.id,
            "Task Name": row.task.name if row.task else f"Task #{row.task_id}",
            "Scraped At (IST)": format_ist(row.scraped_at, "%Y-%m-%d %H:%M:%S IST"),
            "Change Status": row.change_status,
            "Change Summary": row.change_summary or "",
        }
        entry.update(row.data)
        flat_records.append(entry)

    if fmt == "json":
        json_bytes = json.dumps(
            {
                "exported_at_ist": format_ist(now_ist(), "%Y-%m-%d %H:%M:%S IST"),
                "total_records": len(flat_records),
                "records": flat_records,
            },
            indent=2,
            ensure_ascii=False,
        ).encode("utf-8")
        return Response(
            json_bytes,
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    df = pd.DataFrame(flat_records)
    if df.empty:
        df = pd.DataFrame(
            columns=["Record ID", "Task Name", "Scraped At (IST)", "Change Status", "Change Summary"]
        )

    if fmt == "csv":
        csv_buffer = io.BytesIO()
        df.to_csv(csv_buffer, index=False, encoding="utf-8-sig")
        csv_buffer.seek(0)
        return send_file(
            csv_buffer,
            mimetype="text/csv",
            as_attachment=True,
            download_name=filename,
        )

    # Excel export (.xlsx)
    xlsx_buffer = io.BytesIO()
    with pd.ExcelWriter(xlsx_buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Scraped Data")
    xlsx_buffer.seek(0)
    return send_file(
        xlsx_buffer,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


# ---------------------------------------------------------------------------
# Execution Logs
# ---------------------------------------------------------------------------


@api_bp.route("/logs", methods=["GET"])
def list_logs():
    """List execution history logs with filtering and pagination."""
    task_id = request.args.get("task_id", type=int)
    status = (request.args.get("status") or "").strip().lower()
    search = (request.args.get("search") or "").strip()
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = min(100, max(1, request.args.get("per_page", default=15, type=int)))

    query = ExecutionLog.query.join(ScrapingTask, ExecutionLog.task_id == ScrapingTask.id)
    if task_id:
        query = query.filter(ExecutionLog.task_id == task_id)
    if status in ("running", "success", "failed"):
        query = query.filter(ExecutionLog.status == status)
    if search:
        like_term = f"%{search}%"
        query = query.filter(
            (ScrapingTask.name.ilike(like_term))
            | (ExecutionLog.error_message.ilike(like_term))
        )

    query = query.order_by(ExecutionLog.started_at.desc(), ExecutionLog.id.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    tasks_list = [
        {"id": t.id, "name": t.name}
        for t in ScrapingTask.query.order_by(ScrapingTask.name.asc()).all()
    ]

    return jsonify({
        "items": [log.to_dict() for log in pagination.items],
        "tasks": tasks_list,
        "total": pagination.total,
        "page": pagination.page,
        "pages": pagination.pages or 1,
        "per_page": per_page,
    })


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@api_bp.route("/settings", methods=["GET"])
def get_settings():
    settings = get_runtime_settings()
    return jsonify({
        "settings": settings,
        "system": {
            "python_version": sys.version.split()[0],
            "redis_connected": is_redis_available(),
            "broker_url": Config.CELERY_BROKER_URL,
            "timezone": Config.CELERY_TIMEZONE,
            "allow_local_demo": Config.ALLOW_LOCAL_DEMO,
        },
    })


@api_bp.route("/settings", methods=["PUT"])
def update_settings():
    payload = request.get_json(silent=True) or {}
    allowed_keys = {
        "request_timeout": lambda v: str(max(3, min(120, int(v)))),
        "max_retries": lambda v: str(max(0, min(5, int(v)))),
        "rate_limit_delay": lambda v: str(max(0.0, min(30.0, float(v)))),
        "respect_robots_txt": lambda v: "true" if str(v).lower() in ("true", "1", "yes") else "false",
        "headless_chrome": lambda v: "true" if str(v).lower() in ("true", "1", "yes") else "false",
        "theme": lambda v: "dark" if str(v).lower() == "dark" else "light",
    }

    for key, sanitizer in allowed_keys.items():
        if key in payload:
            try:
                clean_val = sanitizer(payload[key])
            except (TypeError, ValueError):
                return jsonify({"error": f"Invalid value for '{key}'."}), 400
            row = db.session.get(AppSetting, key)
            if row is None:
                db.session.add(AppSetting(key=key, value=clean_val))
            else:
                row.value = clean_val

    db.session.commit()
    return jsonify({
        "message": "Settings saved successfully.",
        "settings": get_runtime_settings(),
    })
