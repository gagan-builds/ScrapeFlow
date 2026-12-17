"""
ScrapeFlow Web Scraping Engine package.
Provides static (Requests + BeautifulSoup) and dynamic (Selenium) scrapers
along with URL security validation, robots.txt checking, and change detection.
"""

from scraper.static_scraper import StaticScraper
from scraper.dynamic_scraper import DynamicScraper
from scraper.utils import (
    ScraperError,
    ScraperSecurityError,
    ScraperPermissionError,
    validate_target_url,
    check_robots_txt,
    compute_record_hash,
    detect_item_key,
    compute_change_summary,
)

__all__ = [
    "StaticScraper",
    "DynamicScraper",
    "ScraperError",
    "ScraperSecurityError",
    "ScraperPermissionError",
    "validate_target_url",
    "check_robots_txt",
    "compute_record_hash",
    "detect_item_key",
    "compute_change_summary",
]
