"""Frontend page routes for ScrapeFlow dashboard and management views."""

from flask import Blueprint, render_template, request

page_bp = Blueprint("pages", __name__)


@page_bp.route("/")
def dashboard():
    return render_template("dashboard.html", active_page="dashboard")


@page_bp.route("/create")
def create_task():
    edit_id = request.args.get("edit", type=int)
    return render_template("create_task.html", active_page="create", edit_task_id=edit_id)


@page_bp.route("/tasks")
def tasks():
    return render_template("tasks.html", active_page="tasks")


@page_bp.route("/scheduler")
def scheduler():
    return render_template("scheduler.html", active_page="scheduler")


@page_bp.route("/explorer")
def explorer():
    return render_template("explorer.html", active_page="explorer")


@page_bp.route("/logs")
def logs():
    return render_template("logs.html", active_page="logs")


@page_bp.route("/settings")
def settings():
    return render_template("settings.html", active_page="settings")
