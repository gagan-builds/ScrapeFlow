"""Tests for URL validation, SSRF protection, extraction deduplication, and change detection."""

from bs4 import BeautifulSoup
import pytest

from scraper.utils import (
    ScraperPermissionError,
    ScraperSecurityError,
    check_restricted_content,
    compute_change_summary,
    extract_records_from_soup,
    validate_target_url,
)


def test_blocks_unsafe_schemes():
    for bad in ("file:///etc/passwd", "ftp://example.com/file", "javascript:alert(1)", ""):
        with pytest.raises(ScraperSecurityError):
            validate_target_url(bad)


def test_blocks_private_network_and_localhost():
    blocked = (
        "http://127.0.0.1:5000/admin",
        "http://localhost:8000/api",
        "http://192.168.1.10/router",
        "http://10.0.0.5/internal",
        "http://169.254.169.254/latest/meta-data/",
    )
    for url in blocked:
        with pytest.raises(ScraperSecurityError):
            validate_target_url(url, allow_local_demo=True, app_port=5000)


def test_allows_local_demo_route():
    url = "http://127.0.0.1:5000/demo/products"
    assert validate_target_url(url, allow_local_demo=True, app_port=5000) == url


def test_captcha_and_auth_detection():
    with pytest.raises(ScraperPermissionError):
        check_restricted_content("<html><div class='g-recaptcha'></div></html>", 200)
    with pytest.raises(ScraperPermissionError):
        check_restricted_content("Forbidden", 403)


def test_extract_deduplicates_within_run():
    html = """
    <div class="card"><span class="name">Widget A</span><span class="price">₹500</span></div>
    <div class="card"><span class="name">Widget A</span><span class="price">₹500</span></div>
    <div class="card"><span class="name">Widget B</span><span class="price">₹700</span></div>
    """
    soup = BeautifulSoup(html, "html.parser")
    fields = [
        {"field_name": "Product name", "css_selector": ".name", "attribute": "text"},
        {"field_name": "Price", "css_selector": ".price", "attribute": "text"},
    ]
    records = extract_records_from_soup(soup, fields, item_selector=".card")
    assert len(records) == 2
    assert records[0]["Product name"] == "Widget A"
    assert records[1]["Product name"] == "Widget B"


def test_price_change_detection_summary():
    prev = {"Product name": "AeroBook Pro", "Price": "₹64,990"}
    curr = {"Product name": "AeroBook Pro", "Price": "₹59,990"}
    status, summary = compute_change_summary(prev, curr)
    assert status == "updated"
    assert "Price:" in summary
    assert "5000.00" in summary
