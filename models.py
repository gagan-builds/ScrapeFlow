"""
Database models for ScrapeFlow using Flask-SQLAlchemy and SQLite.

Tables:
- scraping_tasks: Core task configuration and locking state
- scraping_fields: CSS selector extraction fields per task
- schedules: Automated schedule settings and execution timestamps
- execution_logs: Historical run status, duration, counts, and errors
- scraping_results: Extracted records with change detection metadata
- app_settings: Persistent runtime settings configurable from the UI
"""

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

IST_ZONE = ZoneInfo("Asia/Kolkata")


def now_ist() -> datetime:
    """Return the current date and time in Indian Standard Time (naive for SQLite)."""
    return datetime.now(IST_ZONE).replace(tzinfo=None)


def format_ist(dt: datetime | None, fmt: str = "%d %b %Y, %I:%M %p IST") -> str | None:
    """Format a datetime object as a readable IST string."""
    if dt is None:
        return None
    return dt.strftime(fmt)


def to_ist_iso(dt: datetime | None) -> str | None:
    """Format a datetime object as an ISO-8601 string with +05:30 offset."""
    if dt is None:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%S+05:30")


class ScrapingTask(db.Model):
    """Represents a configured web scraping job."""

    __tablename__ = "scraping_tasks"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    url = db.Column(db.String(1000), nullable=False)
    method = db.Column(db.String(20), nullable=False, default="static")  # static | dynamic
    item_selector = db.Column(db.String(255), nullable=True)  # Optional container selector
    wait_selector = db.Column(db.String(255), nullable=True)  # Optional explicit wait selector
    status = db.Column(db.String(30), nullable=False, default="idle")  # idle|running|completed|failed|paused
    is_locked = db.Column(db.Boolean, nullable=False, default=False)
    locked_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=now_ist)
    updated_at = db.Column(db.DateTime, nullable=False, default=now_ist, onupdate=now_ist)

    fields = db.relationship(
        "ScrapingField",
        backref="task",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="ScrapingField.order_index",
    )
    schedule = db.relationship(
        "Schedule",
        backref="task",
        uselist=False,
        lazy=True,
        cascade="all, delete-orphan",
    )
    logs = db.relationship(
        "ExecutionLog",
        backref="task",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="ExecutionLog.started_at.desc()",
    )
    results = db.relationship(
        "ScrapingResult",
        backref="task",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="ScrapingResult.scraped_at.desc()",
    )

    def to_dict(self, include_fields: bool = True) -> dict:
        """Serialize task with schedule metadata."""
        schedule_data = self.schedule.to_dict() if self.schedule else None
        latest_log = (
            ExecutionLog.query.filter_by(task_id=self.id)
            .order_by(ExecutionLog.started_at.desc())
            .first()
        )
        record_count = ScrapingResult.query.filter_by(task_id=self.id).count()

        data = {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "method": self.method,
            "item_selector": self.item_selector or "",
            "wait_selector": self.wait_selector or "",
            "status": self.status,
            "is_locked": self.is_locked,
            "record_count": record_count,
            "created_at": to_ist_iso(self.created_at),
            "created_at_display": format_ist(self.created_at),
            "updated_at": to_ist_iso(self.updated_at),
            "schedule": schedule_data,
            "last_execution": (
                format_ist(self.schedule.last_run_at)
                if self.schedule and self.schedule.last_run_at
                else (format_ist(latest_log.started_at) if latest_log else "Never")
            ),
            "next_execution": (
                format_ist(self.schedule.next_run_at)
                if self.schedule and self.schedule.next_run_at and self.schedule.is_active and not self.schedule.is_paused
                else ("Paused" if self.schedule and self.schedule.is_paused else "Manual only")
            ),
        }
        if include_fields:
            data["fields"] = [f.to_dict() for f in self.fields]
        return data


class ScrapingField(db.Model):
    """Represents a single CSS selector extraction rule for a task."""

    __tablename__ = "scraping_fields"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("scraping_tasks.id", ondelete="CASCADE"), nullable=False)
    field_name = db.Column(db.String(100), nullable=False)
    css_selector = db.Column(db.String(255), nullable=False)
    attribute = db.Column(db.String(50), nullable=False, default="text")
    order_index = db.Column(db.Integer, nullable=False, default=0)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "field_name": self.field_name,
            "css_selector": self.css_selector,
            "attribute": self.attribute,
            "order_index": self.order_index,
        }


class Schedule(db.Model):
    """Stores automated Celery Beat schedule configuration per task."""

    __tablename__ = "schedules"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("scraping_tasks.id", ondelete="CASCADE"), nullable=False, unique=True)
    frequency = db.Column(db.String(40), nullable=False, default="manual")
    interval_minutes = db.Column(db.Integer, nullable=False, default=60)
    is_active = db.Column(db.Boolean, nullable=False, default=False)
    is_paused = db.Column(db.Boolean, nullable=False, default=False)
    last_run_at = db.Column(db.DateTime, nullable=True)
    next_run_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=now_ist)
    updated_at = db.Column(db.DateTime, nullable=False, default=now_ist, onupdate=now_ist)

    FREQUENCY_LABELS = {
        "manual": "Manual Only",
        "every_15_mins": "Every 15 Minutes",
        "every_30_mins": "Every 30 Minutes",
        "hourly": "Every Hour",
        "every_6_hours": "Every 6 Hours",
        "daily": "Daily",
        "weekly": "Weekly",
        "custom": "Custom Interval",
    }

    def compute_next_run(self, from_time: datetime | None = None) -> datetime | None:
        """Compute next execution timestamp in IST based on interval_minutes."""
        if not self.is_active or self.is_paused or self.frequency == "manual":
            return None
        base = from_time or now_ist()
        minutes = max(1, int(self.interval_minutes or 60))
        return base + timedelta(minutes=minutes)

    def to_dict(self) -> dict:
        label = self.FREQUENCY_LABELS.get(self.frequency, self.frequency)
        if self.frequency == "custom":
            label = f"Every {self.interval_minutes} min"
        return {
            "id": self.id,
            "task_id": self.task_id,
            "task_name": self.task.name if self.task else None,
            "task_url": self.task.url if self.task else None,
            "task_method": self.task.method if self.task else None,
            "task_status": self.task.status if self.task else None,
            "frequency": self.frequency,
            "frequency_label": label,
            "interval_minutes": self.interval_minutes,
            "is_active": self.is_active,
            "is_paused": self.is_paused,
            "last_run_at": to_ist_iso(self.last_run_at),
            "last_run_display": format_ist(self.last_run_at) or "Never",
            "next_run_at": to_ist_iso(self.next_run_at),
            "next_run_display": (
                format_ist(self.next_run_at)
                if self.is_active and not self.is_paused and self.next_run_at
                else ("Paused" if self.is_paused else "Inactive")
            ),
        }


class ExecutionLog(db.Model):
    """Tracks every scraping execution attempt, duration, and errors."""

    __tablename__ = "execution_logs"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("scraping_tasks.id", ondelete="CASCADE"), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="running")  # running | success | failed
    started_at = db.Column(db.DateTime, nullable=False, default=now_ist, index=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    duration_seconds = db.Column(db.Float, nullable=False, default=0.0)
    records_extracted = db.Column(db.Integer, nullable=False, default=0)
    new_records_count = db.Column(db.Integer, nullable=False, default=0)
    changed_records_count = db.Column(db.Integer, nullable=False, default=0)
    retry_count = db.Column(db.Integer, nullable=False, default=0)
    error_message = db.Column(db.Text, nullable=True)
    trigger_type = db.Column(db.String(30), nullable=False, default="manual")

    results = db.relationship(
        "ScrapingResult",
        backref="execution",
        lazy=True,
        cascade="all, delete-orphan",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "task_name": self.task.name if self.task else f"Task #{self.task_id}",
            "status": self.status,
            "started_at": to_ist_iso(self.started_at),
            "started_at_display": format_ist(self.started_at, "%d %b %Y, %I:%M:%S %p IST"),
            "completed_at": to_ist_iso(self.completed_at),
            "completed_at_display": format_ist(self.completed_at, "%d %b %Y, %I:%M:%S %p IST"),
            "duration_seconds": round(self.duration_seconds or 0.0, 2),
            "records_extracted": self.records_extracted,
            "new_records_count": self.new_records_count,
            "changed_records_count": self.changed_records_count,
            "retry_count": self.retry_count,
            "error_message": self.error_message or "",
            "trigger_type": self.trigger_type,
        }


class ScrapingResult(db.Model):
    """Stores extracted records for historical tracking, data exploration, and change detection."""

    __tablename__ = "scraping_results"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("scraping_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id = db.Column(db.Integer, db.ForeignKey("execution_logs.id", ondelete="CASCADE"), nullable=True, index=True)
    record_hash = db.Column(db.String(64), nullable=False, index=True)
    item_key = db.Column(db.String(255), nullable=True, index=True)
    data_json = db.Column(db.Text, nullable=False)
    change_status = db.Column(db.String(20), nullable=False, default="new")  # new | updated | unchanged
    change_summary = db.Column(db.Text, nullable=True)
    scraped_at = db.Column(db.DateTime, nullable=False, default=now_ist, index=True)

    @property
    def data(self) -> dict:
        try:
            return json.loads(self.data_json)
        except Exception:
            return {}

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "task_name": self.task.name if self.task else f"Task #{self.task_id}",
            "execution_id": self.execution_id,
            "record_hash": self.record_hash,
            "item_key": self.item_key,
            "data": self.data,
            "change_status": self.change_status,
            "change_summary": self.change_summary or "",
            "scraped_at": to_ist_iso(self.scraped_at),
            "scraped_at_display": format_ist(self.scraped_at, "%d %b %Y, %I:%M:%S %p IST"),
        }


class AppSetting(db.Model):
    """Key-value store for user-editable scraper and UI settings."""

    __tablename__ = "app_settings"

    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=now_ist, onupdate=now_ist)
