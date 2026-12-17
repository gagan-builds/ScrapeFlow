"""Tests for Celery Beat schedule dispatcher and Selenium dynamic scraping."""

from unittest.mock import patch

from models import Schedule, ScrapingTask, db, now_ist
from scraper.dynamic_scraper import DynamicScraper
from scraper.executor import execute_task_sync


def test_celery_beat_dispatcher_queues_due_schedules(app):
    """Verify dispatch_due_schedules finds due tasks and skips locked ones."""
    from datetime import timedelta
    import tasks as celery_tasks

    with app.app_context():
        schedules = Schedule.query.all()
        assert len(schedules) >= 2
        due_sched = schedules[0]
        due_sched.next_run_at = now_ist() - timedelta(minutes=5)
        due_sched.is_active = True
        due_sched.is_paused = False

        locked_sched = schedules[1]
        locked_sched.next_run_at = now_ist() - timedelta(minutes=5)
        locked_sched.is_active = True
        locked_sched.is_paused = False
        locked_sched.task.is_locked = True
        db.session.commit()

        due_task_id = due_sched.task_id
        locked_task_id = locked_sched.task_id

    with patch("tasks.get_flask_app", return_value=app), patch(
        "tasks.run_scraping_task.delay"
    ) as mock_delay:
        result = celery_tasks.dispatch_due_schedules()
        assert due_task_id in result["dispatched_task_ids"]
        assert locked_task_id in result["skipped_locked_task_ids"]
        mock_delay.assert_called_once_with(due_task_id, trigger_type="scheduled")


def test_dynamic_selenium_scraper_and_price_change_detection(app, client, live_demo_server):
    """
    Test Selenium headless Chrome against the JS-rendered /demo/products page
    and verify price drop + new item change detection across two runs.
    """
    scraper = DynamicScraper(timeout=15, max_retries=0, rate_limit_delay=0, respect_robots=False)
    fields = [
        {"field_name": "Product name", "css_selector": ".product-title", "attribute": "text"},
        {"field_name": "Price", "css_selector": ".product-price", "attribute": "text"},
        {"field_name": "Rating", "css_selector": ".product-rating", "attribute": "text"},
    ]
    res1 = scraper.scrape(
        url=f"{live_demo_server}/demo/products",
        fields=fields,
        item_selector=".product-card",
        wait_selector=".product-card",
    )
    assert len(res1["records"]) == 4

    # Create task and run twice (second run after toggling demo price update)
    create_resp = client.post(
        "/api/tasks",
        json={
            "name": "Dynamic Product Monitor Test",
            "url": f"{live_demo_server}/demo/products",
            "method": "dynamic",
            "item_selector": ".product-card",
            "wait_selector": ".product-card",
            "frequency": "manual",
            "fields": fields,
        },
    )
    task_id = create_resp.get_json()["task"]["id"]

    with app.app_context():
        run1 = execute_task_sync(task_id, trigger_type="manual")
        assert run1["status"] == "success"
        assert run1["new_records"] == 4

    # Toggle price drop + new item on demo API
    toggle = client.post("/demo/api/products/toggle-update")
    assert toggle.status_code == 200
    assert toggle.get_json()["price_drop_active"] is True

    try:
        with app.app_context():
            run2 = execute_task_sync(task_id, trigger_type="manual")
            assert run2["status"] == "success"
            assert run2["records_extracted"] == 5
            assert run2["new_records"] == 1
            assert run2["changed_records"] == 2
    finally:
        # Restore baseline demo state
        client.post("/demo/api/products/toggle-update")
