"""Integration tests for Flask APIs, static scraping, scheduler controls, and Pandas exports."""

import io
import json
import pandas as pd

from models import Schedule, ScrapingTask, db, now_ist
from scraper.executor import execute_task_sync


def test_pages_render_successfully(client):
    for route in ("/", "/create", "/tasks", "/scheduler", "/explorer", "/logs", "/settings", "/demo/", "/demo/news", "/demo/books", "/demo/products"):
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} failed with {resp.status_code}"


def test_seeded_tasks_and_dashboard_stats(client):
    resp = client.get("/api/dashboard")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["metrics"]["total_tasks"] == 3
    assert data["metrics"]["active_schedules"] == 2
    assert "trend_labels" in data["charts"]


def test_static_scraper_preview_and_task_execution(app, client, live_demo_server):
    # Test live preview against /demo/news
    preview_resp = client.post(
        "/api/scraper/test",
        json={
            "url": f"{live_demo_server}/demo/news",
            "method": "static",
            "item_selector": ".news-card",
            "fields": [
                {"field_name": "Article title", "css_selector": ".article-title", "attribute": "text"},
                {"field_name": "Date", "css_selector": ".article-date", "attribute": "text"},
                {"field_name": "Article URL", "css_selector": "a.article-link", "attribute": "href"},
            ],
        },
    )
    assert preview_resp.status_code == 200, preview_resp.get_json()
    pdata = preview_resp.get_json()
    assert pdata["success"] is True
    assert pdata["count"] == 4
    assert pdata["records"][0]["Article URL"].startswith("http://127.0.0.1:")

    # Create task and run synchronously
    create_resp = client.post(
        "/api/tasks",
        json={
            "name": "Test Books Task",
            "url": f"{live_demo_server}/demo/books",
            "method": "static",
            "item_selector": ".book-card",
            "frequency": "hourly",
            "fields": [
                {"field_name": "Book title", "css_selector": ".book-title", "attribute": "text"},
                {"field_name": "Price", "css_selector": ".book-price", "attribute": "text"},
            ],
        },
    )
    assert create_resp.status_code == 201
    task_id = create_resp.get_json()["task"]["id"]

    with app.app_context():
        result = execute_task_sync(task_id, trigger_type="manual")
        assert result["status"] == "success"
        assert result["records_extracted"] == 4
        assert result["new_records"] == 4

    # Verify Data Explorer & Exports (CSV, Excel, JSON)
    res_list = client.get(f"/api/results?task_id={task_id}")
    assert res_list.status_code == 200
    assert res_list.get_json()["total"] == 4

    csv_resp = client.get(f"/api/results/export?format=csv&task_id={task_id}")
    assert csv_resp.status_code == 200
    df_csv = pd.read_csv(io.BytesIO(csv_resp.data))
    assert len(df_csv) == 4
    assert "Book title" in df_csv.columns

    xlsx_resp = client.get(f"/api/results/export?format=xlsx&task_id={task_id}")
    assert xlsx_resp.status_code == 200
    df_xlsx = pd.read_excel(io.BytesIO(xlsx_resp.data))
    assert len(df_xlsx) == 4

    json_resp = client.get(f"/api/results/export?format=json&task_id={task_id}")
    assert json_resp.status_code == 200
    jdata = json.loads(json_resp.data.decode("utf-8"))
    assert jdata["total_records"] == 4


def test_schedule_lifecycle_and_overlap_lock(app, client):
    with app.app_context():
        task = ScrapingTask.query.first()
        task_id = task.id

    # Pause -> Resume -> Edit -> Delete
    assert client.post(f"/api/schedules/{task_id}/pause", json={}).status_code == 200
    assert client.post(f"/api/schedules/{task_id}/resume", json={}).status_code == 200
    edit_resp = client.put(
        f"/api/schedules/{task_id}",
        json={"frequency": "custom", "interval_minutes": 25},
    )
    assert edit_resp.status_code == 200
    assert edit_resp.get_json()["schedule"]["interval_minutes"] == 25

    assert client.delete(f"/api/schedules/{task_id}").status_code == 200
    assert client.post(
        f"/api/schedules/{task_id}/start",
        json={"frequency": "every_15_mins"},
    ).status_code == 200

    # Overlap lock test
    with app.app_context():
        t = db.session.get(ScrapingTask, task_id)
        t.is_locked = True
        t.locked_at = now_ist()
        db.session.commit()

        run_resp = client.post(f"/api/tasks/{task_id}/run", json={})
        assert run_resp.status_code == 409
