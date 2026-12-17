"""
Static Web Scraper using Requests and BeautifulSoup4.
Best suited for server-rendered HTML pages.
"""

import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from config import Config
from scraper.utils import (
    ScraperError,
    ScraperPermissionError,
    ScraperSecurityError,
    check_restricted_content,
    check_robots_txt,
    enforce_rate_limit,
    extract_records_from_soup,
    validate_target_url,
)


class StaticScraper:
    """Fetches and parses static HTML pages with retries, timeouts, and safety checks."""

    def __init__(
        self,
        timeout: int | None = None,
        max_retries: int | None = None,
        rate_limit_delay: float | None = None,
        respect_robots: bool | None = None,
        allow_local_demo: bool | None = None,
        app_port: int | None = None,
    ):
        self.timeout = Config.REQUEST_TIMEOUT if timeout is None else int(timeout)
        self.max_retries = Config.MAX_RETRIES if max_retries is None else int(max_retries)
        self.rate_limit_delay = (
            Config.RATE_LIMIT_DELAY if rate_limit_delay is None else float(rate_limit_delay)
        )
        self.respect_robots = (
            Config.RESPECT_ROBOTS_TXT if respect_robots is None else bool(respect_robots)
        )
        self.allow_local_demo = (
            Config.ALLOW_LOCAL_DEMO if allow_local_demo is None else bool(allow_local_demo)
        )
        self.app_port = Config.APP_PORT if app_port is None else int(app_port)

    def _safe_get(self, url: str) -> requests.Response:
        """
        Perform HTTP GET while validating every redirect hop against SSRF rules.
        """
        headers = {
            "User-Agent": Config.SCRAPER_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        current_url = url
        max_redirects = 5

        for _ in range(max_redirects + 1):
            validate_target_url(
                current_url,
                allow_local_demo=self.allow_local_demo,
                app_port=self.app_port,
            )
            enforce_rate_limit(current_url, self.rate_limit_delay)

            resp = requests.get(
                current_url,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=False,
            )

            if resp.is_redirect or resp.is_permanent_redirect:
                location = resp.headers.get("Location")
                if not location:
                    break
                current_url = urljoin(current_url, location)
                continue

            return resp

        raise ScraperError("Exceeded maximum safe redirect hops (5).")

    def scrape(
        self,
        url: str,
        fields: list[dict],
        item_selector: str | None = None,
    ) -> dict:
        """
        Execute a static scrape and return records plus execution metadata.
        """
        normalized_url = validate_target_url(
            url,
            allow_local_demo=self.allow_local_demo,
            app_port=self.app_port,
        )
        check_robots_txt(
            normalized_url,
            timeout=self.timeout,
            respect_robots=self.respect_robots,
        )

        last_error: Exception | None = None
        retries_used = 0

        for attempt in range(self.max_retries + 1):
            try:
                response = self._safe_get(normalized_url)
                check_restricted_content(response.text, response.status_code)

                if response.status_code >= 400:
                    raise ScraperError(
                        f"HTTP {response.status_code} returned while fetching '{normalized_url}'."
                    )

                soup = BeautifulSoup(response.text, "html.parser")
                records = extract_records_from_soup(
                    soup=soup,
                    fields=fields,
                    item_selector=item_selector,
                    base_url=response.url or normalized_url,
                )

                return {
                    "records": records,
                    "retry_count": retries_used,
                    "status_code": response.status_code,
                    "final_url": response.url or normalized_url,
                }

            except (ScraperSecurityError, ScraperPermissionError):
                # Never retry security or policy rejections
                raise
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = ScraperError(f"Network error fetching '{normalized_url}': {exc}")
                if attempt < self.max_retries:
                    retries_used += 1
                    time.sleep(min(2.0 * (attempt + 1), 5.0))
                else:
                    raise last_error from exc
            except ScraperError:
                raise
            except Exception as exc:
                last_error = ScraperError(f"Unexpected static scraping error: {exc}")
                if attempt < self.max_retries:
                    retries_used += 1
                    time.sleep(1.0)
                else:
                    raise last_error from exc

        raise last_error or ScraperError("Static scraping failed.")
