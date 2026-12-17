"""Pytest fixtures for ScrapeFlow automated testing."""

import socket
import threading
import pytest
from werkzeug.serving import make_server

from app import create_app
from config import Config
from models import db


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def app(tmp_path):
    """Create a fresh Flask app backed by a temporary SQLite database."""
    db_path = tmp_path / "test_scrapeflow.db"
    test_app = create_app(
        config_override={
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
        },
        seed_demo=True,
    )
    yield test_app
    with test_app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture()
def client(app):
    """Flask test client."""
    return app.test_client()


@pytest.fixture()
def live_demo_server(app):
    """
    Start a temporary local HTTP server for testing real Requests and Selenium scraping
    against the built-in /demo/ pages without external network dependencies.
    """
    port = _find_free_port()
    prev_port = Config.APP_PORT
    Config.APP_PORT = port

    server = make_server("127.0.0.1", port, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield f"http://127.0.0.1:{port}"

    server.shutdown()
    Config.APP_PORT = prev_port
