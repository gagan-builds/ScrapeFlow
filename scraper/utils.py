"""
Utility functions for ScrapeFlow's web scraping engine.
Includes:
- URL validation and SSRF protection (blocks private IPs & unsafe schemes)
- robots.txt compliance checks
- Domain-level rate limiting
- Element extraction and relative URL resolution
- Deduplication hashing and historical change / price diff detection
"""

import hashlib
import ipaddress
import json
import re
import socket
import threading
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup, Tag

from config import Config


class ScraperError(Exception):
    """Base exception for scraping failures."""


class ScraperSecurityError(ScraperError):
    """Raised when a URL fails security or SSRF validation."""


class ScraperPermissionError(ScraperError):
    """Raised when robots.txt or access restrictions forbid scraping."""


# Thread-safe per-domain rate limit tracker
_domain_last_request: dict[str, float] = {}
_rate_limit_lock = threading.Lock()


def is_local_demo_url(url: str, app_port: int | None = None) -> bool:
    """
    Check if a URL points strictly to ScrapeFlow's built-in /demo/ showcase.
    This lets the local demonstration run without third-party sites while
    keeping all other localhost/private network addresses blocked.
    """
    parsed = urlparse(url)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    expected_port = app_port or Config.APP_PORT
    host = (parsed.hostname or "").lower()
    if host in ("127.0.0.1", "localhost") and port == expected_port:
        if parsed.path.startswith("/demo"):
            return True
    return False


def _is_forbidden_ip(ip_str: str) -> bool:
    """Return True if the IP address is private, loopback, link-local, or reserved."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_target_url(
    url: str,
    allow_local_demo: bool | None = None,
    app_port: int | None = None,
) -> str:
    """
    Validate URL syntax, scheme, and resolved IP addresses to prevent SSRF.
    Returns the normalized URL or raises ScraperSecurityError.
    """
    if not url or not isinstance(url, str):
        raise ScraperSecurityError("URL cannot be empty.")

    cleaned = url.strip()
    parsed = urlparse(cleaned)

    if parsed.scheme.lower() not in ("http", "https"):
        raise ScraperSecurityError(
            f"Unsupported URL scheme '{parsed.scheme or 'none'}'. Only http and https are permitted."
        )

    if not parsed.netloc or not parsed.hostname:
        raise ScraperSecurityError("Invalid URL: missing hostname.")

    if parsed.username or parsed.password:
        raise ScraperSecurityError("URLs containing embedded credentials are not allowed.")

    demo_allowed = Config.ALLOW_LOCAL_DEMO if allow_local_demo is None else allow_local_demo
    if demo_allowed and is_local_demo_url(cleaned, app_port=app_port):
        return cleaned

    hostname = parsed.hostname.lower()
    if hostname in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or hostname.endswith(".local"):
        raise ScraperSecurityError(
            "Access to localhost and local network hostnames is blocked for security (only /demo/ routes are permitted locally)."
        )

    # Check direct IP literal
    try:
        ipaddress.ip_address(hostname)
        if _is_forbidden_ip(hostname):
            raise ScraperSecurityError(f"Private or reserved IP address '{hostname}' is blocked.")
        return cleaned
    except ValueError:
        pass

    # Resolve DNS and verify all returned A/AAAA records
    try:
        addr_info = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ScraperSecurityError(f"Could not resolve hostname '{hostname}': {exc}") from exc

    resolved_ips = {item[4][0] for item in addr_info if item and len(item) >= 5}
    if not resolved_ips:
        raise ScraperSecurityError(f"Hostname '{hostname}' did not resolve to any IP address.")

    for ip in resolved_ips:
        # Strip IPv6 zone ID if present
        clean_ip = ip.split("%")[0]
        if _is_forbidden_ip(clean_ip):
            raise ScraperSecurityError(
                f"Hostname '{hostname}' resolves to a restricted private/internal IP ({clean_ip})."
            )

    return cleaned


def enforce_rate_limit(url: str, delay_seconds: float | None = None) -> None:
    """Enforce a polite per-domain delay between consecutive requests."""
    delay = Config.RATE_LIMIT_DELAY if delay_seconds is None else float(delay_seconds)
    if delay <= 0:
        return

    domain = urlparse(url).netloc.lower()
    with _rate_limit_lock:
        last_ts = _domain_last_request.get(domain, 0.0)
        elapsed = time.monotonic() - last_ts
        if elapsed < delay:
            time.sleep(delay - elapsed)
        _domain_last_request[domain] = time.monotonic()


def check_robots_txt(
    url: str,
    user_agent: str = Config.SCRAPER_USER_AGENT,
    timeout: int = 8,
    respect_robots: bool = True,
) -> None:
    """
    Fetch and evaluate robots.txt for the target URL.
    Raises ScraperPermissionError if disallowed.
    """
    if not respect_robots:
        return

    parsed = urlparse(url)
    # Local demo routes are explicitly intended for local testing
    if is_local_demo_url(url):
        return

    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    rp.set_url(robots_url)

    try:
        resp = requests.get(
            robots_url,
            headers={"User-Agent": user_agent},
            timeout=min(timeout, 8),
            allow_redirects=False,
        )
        if resp.status_code == 200:
            rp.parse(resp.text.splitlines())
            if not rp.can_fetch(user_agent, url) or not rp.can_fetch("*", url):
                # Check specific UA first, then wildcard
                if not rp.can_fetch(user_agent, url):
                    raise ScraperPermissionError(
                        f"Scraping '{parsed.path or '/'}' is disallowed by {parsed.netloc}/robots.txt."
                    )
        elif resp.status_code in (401, 403):
            raise ScraperPermissionError(
                f"Access to {robots_url} returned HTTP {resp.status_code}; respecting restricted access."
            )
    except ScraperPermissionError:
        raise
    except requests.RequestException:
        # If robots.txt does not exist or times out, allow public page fetch to proceed
        return


def check_restricted_content(html: str, status_code: int = 200) -> None:
    """
    Detect obvious login gates, CAPTCHAs, or HTTP access restrictions.
    ScrapeFlow never bypasses authentication or anti-bot challenges.
    """
    if status_code in (401, 403):
        raise ScraperPermissionError(
            f"Access denied by target server (HTTP {status_code}). ScrapeFlow does not bypass authentication."
        )
    if status_code == 429:
        raise ScraperPermissionError(
            "Target server returned HTTP 429 (Too Many Requests). Please increase rate-limit delay."
        )

    lowered = (html or "")[:25000].lower()
    captcha_markers = (
        "g-recaptcha",
        "h-captcha",
        "cf-turnstile",
        "verify you are human",
        "captcha-delivery",
    )
    for marker in captcha_markers:
        if marker in lowered:
            raise ScraperPermissionError(
                "Target webpage displays a CAPTCHA or anti-bot challenge. Scraping aborted per policy."
            )


def _extract_element_value(element: Tag | None, field_name: str, attribute: str, base_url: str) -> str:
    """Extract text or attribute value cleanly from a BeautifulSoup Tag."""
    if element is None:
        return ""

    attr = (attribute or "text").strip().lower()
    lower_name = (field_name or "").lower()

    # Smart auto-extraction when user leaves attribute as 'text' on <img> or <a> image/link fields
    if attr in ("text", "auto"):
        if element.name == "img":
            src = element.get("src") or element.get("data-src") or ""
            return urljoin(base_url, src.strip()) if src else ""
        if element.name == "a" and any(k in lower_name for k in ("url", "link", "href")):
            href = element.get("href") or ""
            return urljoin(base_url, href.strip()) if href else ""
        return element.get_text(" ", strip=True)

    raw_val = element.get(attribute) or element.get(attr) or ""
    if isinstance(raw_val, list):
        raw_val = " ".join(str(v) for v in raw_val)
    raw_val = str(raw_val).strip()

    if attr in ("src", "href", "data-src") and raw_val:
        return urljoin(base_url, raw_val)
    return raw_val


def extract_records_from_soup(
    soup: BeautifulSoup,
    fields: list[dict],
    item_selector: str | None = None,
    base_url: str = "",
) -> list[dict]:
    """
    Extract structured records from parsed HTML using configured CSS selectors.

    Modes:
    1. Container mode (item_selector provided): Finds all container elements matching
       item_selector and extracts each field selector relative to each container.
    2. Flat/List mode (item_selector empty): Evaluates each field selector across the
       document and zips aligned items by index.
    """
    if not fields:
        raise ScraperError("At least one extraction field with a CSS selector is required.")

    raw_records: list[dict] = []
    container_sel = (item_selector or "").strip()

    if container_sel:
        try:
            containers = soup.select(container_sel)
        except Exception as exc:
            raise ScraperError(f"Invalid item container CSS selector '{container_sel}': {exc}") from exc

        for container in containers:
            row = {}
            has_value = False
            for field in fields:
                fname = field["field_name"]
                fsel = (field["css_selector"] or "").strip()
                fattr = field.get("attribute", "text")
                try:
                    el = container.select_one(fsel) if fsel else None
                except Exception as exc:
                    raise ScraperError(f"Invalid CSS selector '{fsel}' for field '{fname}': {exc}") from exc
                val = _extract_element_value(el, fname, fattr, base_url)
                if val:
                    has_value = True
                row[fname] = val
            if has_value:
                raw_records.append(row)
    else:
        column_values: dict[str, list[str]] = {}
        max_len = 0
        for field in fields:
            fname = field["field_name"]
            fsel = (field["css_selector"] or "").strip()
            fattr = field.get("attribute", "text")
            try:
                elements = soup.select(fsel) if fsel else []
            except Exception as exc:
                raise ScraperError(f"Invalid CSS selector '{fsel}' for field '{fname}': {exc}") from exc
            vals = [_extract_element_value(el, fname, fattr, base_url) for el in elements]
            column_values[fname] = vals
            if len(vals) > max_len:
                max_len = len(vals)

        for idx in range(max_len):
            row = {}
            has_value = False
            for field in fields:
                fname = field["field_name"]
                vals = column_values.get(fname, [])
                val = vals[idx] if idx < len(vals) else ""
                if val:
                    has_value = True
                row[fname] = val
            if has_value:
                raw_records.append(row)

    # Prevent duplicate records within the same scraping run
    unique_records: list[dict] = []
    seen_hashes: set[str] = set()
    for record in raw_records:
        rhash = compute_record_hash(record)
        if rhash not in seen_hashes:
            seen_hashes.add(rhash)
            unique_records.append(record)

    return unique_records


def compute_record_hash(record: dict) -> str:
    """Compute a deterministic SHA-256 hash of a normalized scraped record."""
    normalized = {str(k).strip(): str(v).strip() for k, v in sorted(record.items())}
    payload = json.dumps(normalized, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def detect_item_key(record: dict) -> str:
    """
    Determine a stable identifier key for change detection across runs
    (e.g., Product name, Article title, Book title, or the first non-empty value).
    """
    preferred_keys = (
        "product name",
        "product_name",
        "title",
        "article title",
        "article_title",
        "book title",
        "book_title",
        "name",
        "headline",
    )
    lower_map = {k.lower().strip(): v for k, v in record.items()}
    for pref in preferred_keys:
        if pref in lower_map and str(lower_map[pref]).strip():
            return str(lower_map[pref]).strip()[:255]

    for val in record.values():
        text = str(val).strip()
        if text:
            return text[:255]
    return ""


def _parse_numeric_price(value: str) -> float | None:
    """Extract a numeric value from a currency/price string such as '₹1,299.00' or '$49.99'."""
    if not value:
        return None
    cleaned = re.sub(r"[^\d.]", "", str(value).replace(",", ""))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def compute_change_summary(previous_data: dict, current_data: dict) -> tuple[str, str]:
    """
    Compare previous and current record dictionaries.
    Returns (change_status, change_summary) where change_status is 'unchanged' or 'updated'.
    Generates rich diffs for price changes.
    """
    diffs: list[str] = []
    all_keys = list(dict.fromkeys(list(previous_data.keys()) + list(current_data.keys())))

    for key in all_keys:
        old_val = str(previous_data.get(key, "")).strip()
        new_val = str(current_data.get(key, "")).strip()
        if old_val == new_val:
            continue

        if "price" in key.lower():
            old_num = _parse_numeric_price(old_val)
            new_num = _parse_numeric_price(new_val)
            if old_num is not None and new_num is not None and old_num != 0:
                delta = new_num - old_num
                pct = (delta / old_num) * 100
                direction = "↑" if delta > 0 else "↓"
                diffs.append(
                    f"{key}: {old_val} -> {new_val} ({direction} {abs(delta):.2f}, {pct:+.1f}%)"
                )
                continue

        diffs.append(f"{key}: '{old_val}' -> '{new_val}'")

    if not diffs:
        return "unchanged", ""
    return "updated", "; ".join(diffs)
