"""
ScrapeFlow – Automated Web Scraper with Scheduler
Main Flask application factory and database initialization.
"""

from flask import Flask

from config import Config
from models import (
    AppSetting,
    Schedule,
    ScrapingField,
    ScrapingTask,
    db,
    now_ist,
)
from routes.api_routes import api_bp
from routes.demo_routes import demo_bp
from routes.page_routes import page_bp


def seed_sample_tasks() -> None:
    """
    Seed the 3 built-in offline demonstration tasks on first startup:
    1. Product price monitoring (Dynamic JS-rendered demo)
    2. News headline collection (Static HTML demo)
    3. Book information collection (Static HTML demo)
    """
    if ScrapingTask.query.count() > 0:
        return

    base_demo = f"http://127.0.0.1:{Config.APP_PORT}/demo"

    # 1. Product price monitoring (Dynamic)
    t1 = ScrapingTask(
        name="TechMart Product Price Monitor",
        url=f"{base_demo}/products",
        method="dynamic",
        item_selector=".product-card",
        wait_selector=".product-card",
        status="idle",
    )
    db.session.add(t1)
    db.session.flush()
    for idx, (fname, sel, attr) in enumerate([
        ("Product name", ".product-title", "text"),
        ("Price", ".product-price", "text"),
        ("Description", ".product-description", "text"),
        ("Rating", ".product-rating", "text"),
        ("Image URL", "img.product-image", "src"),
    ]):
        db.session.add(
            ScrapingField(
                task_id=t1.id,
                field_name=fname,
                css_selector=sel,
                attribute=attr,
                order_index=idx,
            )
        )
    s1 = Schedule(
        task_id=t1.id,
        frequency="every_30_mins",
        interval_minutes=30,
        is_active=True,
        is_paused=False,
    )
    s1.next_run_at = s1.compute_next_run(now_ist())
    db.session.add(s1)

    # 2. News headline collection (Static)
    t2 = ScrapingTask(
        name="DailyTech Wire News Collector",
        url=f"{base_demo}/news",
        method="static",
        item_selector=".news-card",
        status="idle",
    )
    db.session.add(t2)
    db.session.flush()
    for idx, (fname, sel, attr) in enumerate([
        ("Article title", ".article-title", "text"),
        ("Category", ".article-category", "text"),
        ("Date", ".article-date", "text"),
        ("Description", ".article-summary", "text"),
        ("Article URL", "a.article-link", "href"),
    ]):
        db.session.add(
            ScrapingField(
                task_id=t2.id,
                field_name=fname,
                css_selector=sel,
                attribute=attr,
                order_index=idx,
            )
        )
    s2 = Schedule(
        task_id=t2.id,
        frequency="hourly",
        interval_minutes=60,
        is_active=True,
        is_paused=False,
    )
    s2.next_run_at = s2.compute_next_run(now_ist())
    db.session.add(s2)

    # 3. Book information collection (Static)
    t3 = ScrapingTask(
        name="ScholarShelf Book Catalog",
        url=f"{base_demo}/books",
        method="static",
        item_selector=".book-card",
        status="idle",
    )
    db.session.add(t3)
    db.session.flush()
    for idx, (fname, sel, attr) in enumerate([
        ("Book title", ".book-title", "text"),
        ("Author", ".book-author", "text"),
        ("Price", ".book-price", "text"),
        ("Rating", ".book-rating", "text"),
        ("Description", ".book-description", "text"),
        ("Image URL", "img.book-cover", "src"),
    ]):
        db.session.add(
            ScrapingField(
                task_id=t3.id,
                field_name=fname,
                css_selector=sel,
                attribute=attr,
                order_index=idx,
            )
        )

    # Seed default settings
    default_settings = {
        "request_timeout": str(Config.REQUEST_TIMEOUT),
        "max_retries": str(Config.MAX_RETRIES),
        "rate_limit_delay": str(Config.RATE_LIMIT_DELAY),
        "respect_robots_txt": "true" if Config.RESPECT_ROBOTS_TXT else "false",
        "headless_chrome": "true" if Config.HEADLESS_CHROME else "false",
        "theme": "light",
    }
    for key, val in default_settings.items():
        if db.session.get(AppSetting, key) is None:
            db.session.add(AppSetting(key=key, value=val))

    db.session.commit()


def create_app(config_override: dict | None = None, seed_demo: bool = True) -> Flask:
    """Flask application factory."""
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(Config)
    if config_override:
        app.config.update(config_override)

    db.init_app(app)

    app.register_blueprint(page_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(demo_bp)

    with app.app_context():
        db.create_all()
        if seed_demo:
            seed_sample_tasks()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=Config.APP_HOST,
        port=Config.APP_PORT,
        debug=True,
        use_reloader=False,
    )
