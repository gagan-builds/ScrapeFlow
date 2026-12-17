# ScrapeFlow – Automated Web Scraper with Scheduler

**ScrapeFlow** is a full-stack B.Tech Information Science and Engineering academic project that automates static and JavaScript-rendered web scraping, schedules recurring jobs with Celery and Celery Beat, tracks historical data & price changes in SQLite, and exports filtered datasets to CSV, Excel, and JSON.

---

## Features Overview

- **SaaS Dashboard**: Live KPIs (total tasks, active schedules, completed/failed tasks, total records), 7-day collection trend line chart, success/failure doughnut chart, and real-time activity feed via periodic API polling.
- **Static & Dynamic Scraping Engine**:
  - **Static Scraper** (`Requests` + `BeautifulSoup4`) for server-rendered HTML pages.
  - **Dynamic Scraper** (`Selenium WebDriver` + Headless Chrome + `WebDriverWait`) for JavaScript-rendered SPAs.
- **Security & Ethical Compliance**:
  - Blocks unsafe URL schemes (`file://`, `ftp://`, `javascript:`), private IPs, and localhost (except explicitly scoped local `/demo/` targets).
  - Respects `robots.txt` policies and enforces per-domain rate limiting.
  - Detects authentication walls (HTTP 401/403) and CAPTCHAs without bypassing access controls.
- **Automated Scheduler (Celery + Celery Beat + Redis)**:
  - Supports Every 15 Minutes, Every 30 Minutes, Hourly, Every 6 Hours, Daily, Weekly, and Custom Intervals.
  - Start, Pause, Resume, Edit, and Delete schedules directly from the UI.
  - Prevents overlapping runs of the same task using database execution locks.
  - Displays all timestamps in **Indian Standard Time (IST)**.
- **Change Detection & Price Tracking**:
  - Compares each run against previous snapshots by `item_key` and SHA-256 `record_hash`.
  - Highlights newly discovered records and computes numeric price-change deltas.
- **Data Explorer & Multi-Format Export**:
  - Search, filter by task/date/change status, sort, inspect individual records, bulk delete, and export filtered records to **CSV**, **Excel (`.xlsx`)**, and **JSON** using Pandas.
- **Built-in Offline Demonstration Portal (`/demo/`)**:
  - Self-contained TechMart Storefront (JS-rendered), DailyTech Wire (static news), and ScholarShelf Bookstore (static books) so demonstrations work reliably without third-party internet dependencies.

---

## Project Structure

```text
ScrapeFlow/
├── app.py                     # Flask application factory & DB seeding
├── config.py                  # Environment & default configuration
├── models.py                  # SQLAlchemy relational models (IST timestamps)
├── celery_app.py              # Celery app & Celery Beat schedule config
├── tasks.py                   # Celery background tasks & due-schedule dispatcher
├── pytest.ini                 # Pytest configuration
├── requirements.txt           # Python dependencies
├── .env.example               # Sample environment variables
├── .gitignore
├── scraper/
│   ├── __init__.py
│   ├── static_scraper.py      # Requests + BeautifulSoup4 scraper
│   ├── dynamic_scraper.py     # Selenium Headless Chrome scraper
│   ├── executor.py            # Lock manager, change detector, log recorder
│   └── utils.py               # SSRF guard, robots.txt, hashing, price diff
├── routes/
│   ├── __init__.py
│   ├── page_routes.py         # HTML page routes
│   ├── api_routes.py          # REST API & Pandas CSV/Excel/JSON exports
│   └── demo_routes.py         # Offline local demonstration routes
├── templates/                 # Bootstrap 5 + Chart.js + Lucide UI templates
├── static/
│   ├── css/style.css          # SaaS light/dark theme stylesheet
│   ├── js/app.js              # Shared fetch, toast, modal, theme, IST clock
│   └── images/                # Local SVG assets for demo portal
├── demo/
│   ├── sample_data.py         # Sample products, news, and book datasets
│   └── templates/             # Demo storefront, news, and book pages
└── tests/                     # Automated Pytest suite
```

---

## System Architecture Diagram

```mermaid
flowchart LR
    U["User Browser (Bootstrap 5 + Chart.js)"] -->|HTTP / REST JSON| F["Flask Web Server (app.py + routes/)"]
    F -->|Read / Write| DB[("SQLite Database (scrapeflow.db)")]
    F -->|Enqueue Task| R[("Redis Message Broker")]
    B["Celery Beat (30s Poll)"] -->|Check Due Schedules| DB
    B -->|Queue Task| R
    R -->|Deliver Task| W["Celery Worker (tasks.py)"]
    W -->|Static HTML| S1["StaticScraper (Requests + BS4)"]
    W -->|JS-Rendered| S2["DynamicScraper (Selenium Chrome)"]
    S1 & S2 -->|Store Results & Logs| DB
    F -->|Pandas DataFrame| E["CSV / Excel / JSON Export"]
```

---

## Database ER Diagram

```mermaid
erDiagram
    SCRAPING_TASKS ||--o{ SCRAPING_FIELDS : has
    SCRAPING_TASKS ||--o| SCHEDULES : has
    SCRAPING_TASKS ||--o{ EXECUTION_LOGS : generates
    SCRAPING_TASKS ||--o{ SCRAPING_RESULTS : stores
    EXECUTION_LOGS ||--o{ SCRAPING_RESULTS : produces

    SCRAPING_TASKS {
        int id PK
        string name
        string url
        string method
        string item_selector
        string wait_selector
        string status
        bool is_locked
        datetime locked_at
        datetime created_at
    }

    SCRAPING_FIELDS {
        int id PK
        int task_id FK
        string field_name
        string css_selector
        string attribute
        int order_index
    }

    SCHEDULES {
        int id PK
        int task_id FK
        string frequency
        int interval_minutes
        bool is_active
        bool is_paused
        datetime last_run_at
        datetime next_run_at
    }

    EXECUTION_LOGS {
        int id PK
        int task_id FK
        string status
        datetime started_at
        datetime completed_at
        float duration_seconds
        int records_extracted
        int new_records_count
        int changed_records_count
        int retry_count
        text error_message
        string trigger_type
    }

    SCRAPING_RESULTS {
        int id PK
        int task_id FK
        int execution_id FK
        string record_hash
        string item_key
        text data_json
        string change_status
        text change_summary
        datetime scraped_at
    }
```

---

## Project Workflow

1. **Task Configuration**: User enters target URL, selects `Static` or `Dynamic`, defines CSS selectors and custom field names, and clicks **Test Scraper** to inspect a live preview before saving.
2. **Validation & Safety**: `validate_target_url()` verifies `http`/`https` schemes and resolves DNS to block private/loopback networks (allowing only `/demo/` locally). `check_robots_txt()` checks crawl permissions.
3. **Scheduling & Execution**:
   - Manual runs click **Run**, dispatching via Celery + Redis (or a background thread fallback if Redis is offline).
   - Automated schedules are checked every 30 seconds by Celery Beat (`tasks.dispatch_due_schedules`), which verifies `is_locked == False` before queuing `tasks.run_scraping_task`.
4. **Extraction & Change Detection**: Extracted records are deduplicated within the run using SHA-256 (`record_hash`) and compared against the previous run by `item_key` to classify items as `new`, `updated` (with price diff summary), or `unchanged`.
5. **Visualization & Export**: Results appear in **Data Explorer**, metrics update in **Dashboard**, errors are logged in **Execution Logs**, and filtered datasets download as CSV, `.xlsx`, or JSON.

---

## Windows 11 Installation & Setup Guide

### Prerequisites
- **Python 3.10+** (verified on Python 3.14.4)
- **Google Chrome** installed (for Selenium dynamic scraping)
- **Docker Desktop** (for running Redis on Windows 11)

### 1. Create and Activate Virtual Environment
Open PowerShell inside the `ScrapeFlow` folder:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

*(If PowerShell blocks script activation, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.)*

### 2. Install Python Dependencies
```powershell
pip install -r requirements.txt
```

### 3. Configure Environment Variables
```powershell
Copy-Item .env.example .env
```

### 4. Start Redis Using Docker
Make sure Docker Desktop is running, then run:

```powershell
docker run -d --name scrapeflow-redis -p 6379:6379 redis:7-alpine
```

Verify Redis is running:
```powershell
docker exec -it scrapeflow-redis redis-cli ping
# Expected output: PONG
```

### 5. Initialize the Database
The database (`scrapeflow.db`) and the 3 built-in demonstration tasks initialize automatically on first import/start, or you can initialize explicitly:

```powershell
python -c "from app import app; print('Database initialized successfully')"
```

---

## Startup Commands (4 Terminals for Full Stack)

Activate `.\venv\Scripts\Activate.ps1` in each terminal:

**Terminal 1 — Flask Web Application:**
```powershell
python app.py
```
Open in browser: `http://127.0.0.1:5000`

**Terminal 2 — Celery Worker (Windows requires `--pool=solo`):**
```powershell
celery -A celery_app.celery worker --pool=solo --loglevel=info
```

**Terminal 3 — Celery Beat Scheduler:**
```powershell
celery -A celery_app.celery beat --loglevel=info
```

*(Note: If Redis is not started, ScrapeFlow automatically detects Redis offline and still runs manual "Run" triggers using a local background thread fallback, while displaying `Redis Offline (Local Mode)` in the top bar.)*

---

## Sample Inputs and Expected Outputs

### Example 1: Product Price Monitoring (Dynamic JS)
- **URL**: `http://127.0.0.1:5000/demo/products`
- **Method**: `dynamic`
- **Item Container Selector**: `.product-card`
- **Wait Selector**: `.product-card`
- **Fields**: `Product name` (`.product-title`), `Price` (`.product-price`), `Rating` (`.product-rating`), `Image URL` (`img.product-image` -> `src`)
- **Expected Output**: Extracts 4 products (`AeroBook Pro 14 Laptop`, `SonicWave ANC Headphones`, etc.). Clicking **Simulate Price Drop & New Product** on `/demo/products` and re-running detects 2 price updates (`↓ 5000.00` and `↓ 500.00`) and 1 newly added product (`UltraView 27 USB-C Monitor`).

### Example 2: News Headline Collection (Static HTML)
- **URL**: `http://127.0.0.1:5000/demo/news`
- **Method**: `static`
- **Item Container Selector**: `.news-card`
- **Fields**: `Article title` (`.article-title`), `Date` (`.article-date`), `Description` (`.article-summary`), `Article URL` (`a.article-link` -> `href`)
- **Expected Output**: Extracts 4 technology articles with resolved absolute URLs.

### Example 3: Book Information Collection (Static HTML)
- **URL**: `http://127.0.0.1:5000/demo/books`
- **Method**: `static`
- **Item Container Selector**: `.book-card`
- **Fields**: `Book title` (`.book-title`), `Author` (`.book-author`), `Price` (`.book-price`), `Rating` (`.book-rating`)
- **Expected Output**: Extracts 4 engineering books ready for CSV/Excel/JSON export.

---

## Testing Instructions

Run the automated `pytest` suite covering SSRF security, static scraping, Selenium dynamic scraping, price change detection, Celery Beat schedule dispatching, overlap locking, and Pandas exports:

```powershell
.\venv\Scripts\pytest.exe -v
```

---

## Common Errors and Troubleshooting

1. **Celery worker crashes on Windows with `ValueError: not enough values to unpack` or prefork errors**
   - **Cause**: Celery's default `prefork` pool is not supported on Windows.
   - **Fix**: Always start the worker with `--pool=solo` (or `--pool=threads`).
2. **Header shows `Redis Offline (Local Mode)`**
   - **Cause**: Docker Redis container is not running on port `6379`.
   - **Fix**: Start Docker Desktop and run `docker start scrapeflow-redis` (or `docker run -d --name scrapeflow-redis -p 6379:6379 redis:7-alpine`).
3. **Selenium fails to launch Chrome**
   - **Cause**: Google Chrome is missing or Selenium Manager cannot download ChromeDriver on an offline network.
   - **Fix**: Ensure Google Chrome is installed and run once with internet access so Selenium caches ChromeDriver in `%USERPROFILE%\.cache\selenium`.
4. **URL blocked with `Access to localhost and local network hostnames is blocked`**
   - **Cause**: ScrapeFlow's SSRF protection blocks private IPs (`127.0.0.1`, `192.168.x.x`, `10.x.x.x`) except `/demo/` routes on `APP_PORT`.
   - **Fix**: Test public `http://` / `https://` URLs or use `/demo/products`, `/demo/news`, and `/demo/books`.

---

## 15 Viva Questions and Answers

1. **What problem does ScrapeFlow solve?**
   It automates extracting structured data from both static HTML and JavaScript-rendered websites on recurring schedules, tracking historical changes and exporting clean datasets without manual copy-pasting.
2. **Why do you support both BeautifulSoup and Selenium instead of just one?**
   `Requests + BeautifulSoup` is lightweight and fast for server-rendered HTML, while `Selenium` runs a real headless browser needed when content is loaded asynchronously via JavaScript (`fetch`/AJAX).
3. **What is an explicit wait in Selenium, and why use it instead of `time.sleep()`?**
   `WebDriverWait` with `expected_conditions` polls the DOM only until the target CSS selector appears (up to a timeout), making scraping faster and more reliable than fixed `sleep` delays.
4. **Why are Celery and Redis used alongside Flask?**
   Web scraping takes seconds and can block HTTP request threads. Offloading jobs through a Redis message broker to Celery workers keeps the Flask UI responsive and enables background scheduling.
5. **What is the difference between Celery Worker and Celery Beat?**
   **Celery Beat** is the scheduler process that periodically checks due tasks (`dispatch_due_schedules` every 30s) and pushes messages to Redis; **Celery Worker** pulls tasks from Redis and executes them.
6. **Why is `--pool=solo` required for Celery on Windows?**
   Celery's default Unix `prefork` pool uses `os.fork()`, which Windows does not support. `--pool=solo` runs tasks sequentially inside the worker process cleanly on Windows.
7. **How does ScrapeFlow prevent overlapping executions of the same task?**
   Each `scraping_tasks` row has `is_locked` and `locked_at` columns. Before running, `_acquire_task_lock()` checks and sets the lock (with a 30-minute stale-lock safety timeout) and rejects or skips duplicate runs.
8. **How is SSRF (Server-Side Request Forgery) prevented?**
   `validate_target_url()` restricts schemes to `http`/`https`, resolves hostnames via `socket.getaddrinfo()`, and blocks private, loopback, link-local, and reserved IP ranges (permitting only local `/demo/` routes).
9. **How does ScrapeFlow handle ethical scraping and `robots.txt`?**
   `check_robots_txt()` parses the target domain's `/robots.txt` via `RobotFileParser`, `enforce_rate_limit()` spaces consecutive requests per domain, and HTTP 401/403 or CAPTCHA pages abort immediately.
10. **How are duplicate records prevented within a single scraping run?**
    `compute_record_hash()` generates a deterministic SHA-256 hash of each normalized JSON record; identical hashes within the same run are filtered out using a `seen_hashes` set.
11. **How does ScrapeFlow detect price drops and new items across runs?**
    Each record derives an `item_key` (e.g., product name). On a new run, ScrapeFlow fetches the latest stored record for `(task_id, item_key)` and compares `record_hash` and numeric price values to generate a diff summary.
12. **Why store `data_json` in `scraping_results` instead of fixed columns for every scraped attribute?**
    Users configure arbitrary custom fields (prices, titles, ratings, authors). Storing fields as JSON in `data_json` gives schema flexibility while preserving relational foreign keys (`task_id`, `execution_id`).
13. **How are timestamps standardized across the system?**
    `now_ist()` uses Python's `zoneinfo.ZoneInfo("Asia/Kolkata")` so all execution logs, schedules, and exports display consistent Indian Standard Time (IST).
14. **How does Pandas help with exporting data?**
    Filtered SQLite records are flattened into dictionaries, loaded into a `pandas.DataFrame`, and exported directly to UTF-8 CSV (`to_csv`) or Excel `.xlsx` (`to_excel` with `openpyxl`) in memory via `BytesIO`.
15. **How does the real-time UI status update work without page reloads?**
    Frontend pages use JavaScript `fetch()` polling (`/api/dashboard`, `/api/tasks`, `/api/logs`) to refresh metrics, charts, and task badges (`running` -> `completed`/`failed`) automatically.
