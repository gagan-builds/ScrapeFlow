"""
Dynamic Web Scraper using Selenium WebDriver (Headless Chrome) + BeautifulSoup4.
Best suited for JavaScript-rendered Single Page Applications and dynamic DOM pages.
"""

import os
import shutil
import time

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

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


class DynamicScraper:
    """Renders JS-heavy web pages in headless Chrome with explicit waits."""

    def __init__(
        self,
        timeout: int | None = None,
        max_retries: int | None = None,
        rate_limit_delay: float | None = None,
        respect_robots: bool | None = None,
        headless: bool | None = None,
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
        self.headless = Config.HEADLESS_CHROME if headless is None else bool(headless)
        self.allow_local_demo = (
            Config.ALLOW_LOCAL_DEMO if allow_local_demo is None else bool(allow_local_demo)
        )
        self.app_port = Config.APP_PORT if app_port is None else int(app_port)

    def _build_driver(self) -> webdriver.Chrome:
        """Create a configured Chrome/Chromium WebDriver instance."""
        options = Options()
        if self.headless:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--window-size=1920,1080")
        options.add_argument(f"--user-agent={Config.SCRAPER_USER_AGENT}")
        options.add_experimental_option("excludeSwitches", ["enable-logging"])

        chrome_bin = (
            os.environ.get("CHROME_BIN")
            or shutil.which("chromium")
            or shutil.which("chromium-browser")
            or shutil.which("google-chrome")
        )
        if chrome_bin:
            options.binary_location = chrome_bin

        driver_bin = os.environ.get("CHROMEDRIVER_PATH") or shutil.which("chromedriver")
        if driver_bin:
            driver = webdriver.Chrome(
                service=Service(executable_path=driver_bin),
                options=options,
            )
        else:
            driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(self.timeout)
        return driver

    def scrape(
        self,
        url: str,
        fields: list[dict],
        item_selector: str | None = None,
        wait_selector: str | None = None,
    ) -> dict:
        """
        Load a dynamic webpage using Selenium, wait for rendered DOM elements,
        and extract structured records.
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

        # Determine which CSS selector to wait on explicitly
        target_wait = (
            (wait_selector or "").strip()
            or (item_selector or "").strip()
            or (fields[0]["css_selector"].strip() if fields and fields[0].get("css_selector") else "")
            or "body"
        )

        last_error: Exception | None = None
        retries_used = 0

        for attempt in range(self.max_retries + 1):
            driver = None
            try:
                enforce_rate_limit(normalized_url, self.rate_limit_delay)
                driver = self._build_driver()
                driver.get(normalized_url)

                # Validate final URL after any client/server redirects
                final_url = driver.current_url or normalized_url
                validate_target_url(
                    final_url,
                    allow_local_demo=self.allow_local_demo,
                    app_port=self.app_port,
                )

                try:
                    WebDriverWait(driver, self.timeout).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, target_wait))
                    )
                except TimeoutException:
                    # Wait briefly for body as fallback before checking page content
                    WebDriverWait(driver, 3).until(
                        EC.presence_of_element_located((By.TAG_NAME, "body"))
                    )

                # Small buffer for any secondary JS rendering batches
                time.sleep(0.4)

                page_source = driver.page_source
                check_restricted_content(page_source, status_code=200)

                soup = BeautifulSoup(page_source, "html.parser")
                records = extract_records_from_soup(
                    soup=soup,
                    fields=fields,
                    item_selector=item_selector,
                    base_url=final_url,
                )

                return {
                    "records": records,
                    "retry_count": retries_used,
                    "status_code": 200,
                    "final_url": final_url,
                }

            except (ScraperSecurityError, ScraperPermissionError):
                raise
            except (TimeoutException, WebDriverException) as exc:
                last_error = ScraperError(f"Dynamic browser error for '{normalized_url}': {exc}")
                if attempt < self.max_retries:
                    retries_used += 1
                    time.sleep(min(2.0 * (attempt + 1), 5.0))
                else:
                    raise last_error from exc
            except ScraperError:
                raise
            except Exception as exc:
                last_error = ScraperError(f"Unexpected dynamic scraping error: {exc}")
                if attempt < self.max_retries:
                    retries_used += 1
                    time.sleep(1.0)
                else:
                    raise last_error from exc
            finally:
                if driver is not None:
                    try:
                        driver.quit()
                    except Exception:
                        pass

        raise last_error or ScraperError("Dynamic scraping failed.")
