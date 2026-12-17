"""Local demonstration dataset for ScrapeFlow."""

BASE_PRODUCTS = [
    {
        "id": 101,
        "name": "AeroBook Pro 14 Laptop",
        "price": "₹64,990",
        "description": "14-inch IPS display, 16GB RAM, 512GB NVMe SSD, aluminum chassis.",
        "rating": "4.7 / 5",
        "image": "/static/images/product-laptop.svg",
    },
    {
        "id": 102,
        "name": "SonicWave ANC Headphones",
        "price": "₹8,499",
        "description": "Hybrid active noise cancellation with 40-hour battery backup.",
        "rating": "4.5 / 5",
        "image": "/static/images/product-audio.svg",
    },
    {
        "id": 103,
        "name": "PulseFit Smart Watch S3",
        "price": "₹5,999",
        "description": "AMOLED display, SpO2 sensor, GPS tracking, 5ATM water resistance.",
        "rating": "4.4 / 5",
        "image": "/static/images/product-watch.svg",
    },
    {
        "id": 104,
        "name": "DevStation Mechanical Keyboard",
        "price": "₹4,299",
        "description": "Hot-swappable tactile switches, white backlight, USB-C detachable cable.",
        "rating": "4.8 / 5",
        "image": "/static/images/product-laptop.svg",
    },
]

UPDATED_PRODUCTS = [
    {
        "id": 101,
        "name": "AeroBook Pro 14 Laptop",
        "price": "₹59,990",  # Price drop!
        "description": "14-inch IPS display, 16GB RAM, 512GB NVMe SSD, aluminum chassis.",
        "rating": "4.8 / 5",
        "image": "/static/images/product-laptop.svg",
    },
    {
        "id": 102,
        "name": "SonicWave ANC Headphones",
        "price": "₹7,999",  # Price drop!
        "description": "Hybrid active noise cancellation with 40-hour battery backup.",
        "rating": "4.6 / 5",
        "image": "/static/images/product-audio.svg",
    },
    {
        "id": 103,
        "name": "PulseFit Smart Watch S3",
        "price": "₹5,999",
        "description": "AMOLED display, SpO2 sensor, GPS tracking, 5ATM water resistance.",
        "rating": "4.4 / 5",
        "image": "/static/images/product-watch.svg",
    },
    {
        "id": 104,
        "name": "DevStation Mechanical Keyboard",
        "price": "₹4,299",
        "description": "Hot-swappable tactile switches, white backlight, USB-C detachable cable.",
        "rating": "4.8 / 5",
        "image": "/static/images/product-laptop.svg",
    },
    {
        "id": 105,
        "name": "UltraView 27 USB-C Monitor",  # Newly added item!
        "price": "₹21,490",
        "description": "27-inch QHD IPS panel, 99% sRGB, 65W USB-C power delivery.",
        "rating": "4.6 / 5",
        "image": "/static/images/product-laptop.svg",
    },
]

NEWS_ARTICLES = [
    {
        "title": "Open-Source Distributed Task Queues Gain Traction in Academic Labs",
        "category": "Infrastructure",
        "date": "17 Dec 2026",
        "summary": "Engineering departments increasingly adopt Celery and Redis architectures to teach asynchronous job orchestration.",
        "url": "/demo/news#article-1",
    },
    {
        "title": "Python 3.14 Brings Performance Gains for Data Parsing Pipelines",
        "category": "Programming",
        "date": "16 Dec 2026",
        "summary": "Benchmarks show improved throughput in HTML parsing, JSON serialization, and lightweight ETL scripts.",
        "url": "/demo/news#article-2",
    },
    {
        "title": "Ethical Web Scraping Standards Highlight robots.txt Compliance",
        "category": "Web Standards",
        "date": "15 Dec 2026",
        "summary": "Researchers emphasize rate limiting, transparent User-Agent headers, and strict adherence to site permissions.",
        "url": "/demo/news#article-3",
    },
    {
        "title": "Headless Browser Automation Simplifies Dynamic SPA Testing",
        "category": "Automation",
        "date": "14 Dec 2026",
        "summary": "Explicit DOM waits remain key to reliably capturing JavaScript-rendered storefronts and dashboards.",
        "url": "/demo/news#article-4",
    },
]

BOOKS_CATALOG = [
    {
        "title": "Distributed Systems Architecture",
        "author": "Dr. Kavita Nair",
        "price": "₹699",
        "rating": "4.8 / 5",
        "description": "Comprehensive introduction to message brokers, consensus, and fault tolerance.",
        "cover": "/static/images/book-cover.svg",
    },
    {
        "title": "Practical Python Web Scraping",
        "author": "Rohan Deshmukh",
        "price": "₹549",
        "rating": "4.6 / 5",
        "description": "Hands-on guide to Requests, BeautifulSoup, Selenium, and data cleaning with Pandas.",
        "cover": "/static/images/book-cover.svg",
    },
    {
        "title": "Relational Database Internals",
        "author": "Ananya Iyer",
        "price": "₹620",
        "rating": "4.7 / 5",
        "description": "Covers indexing, SQLite storage engines, foreign keys, and query optimization.",
        "cover": "/static/images/book-cover.svg",
    },
    {
        "title": "Modern Frontend Engineering with Bootstrap",
        "author": "Vikram Kulkarni",
        "price": "₹480",
        "rating": "4.5 / 5",
        "description": "Designing clean responsive SaaS dashboards and accessible data tables.",
        "cover": "/static/images/book-cover.svg",
    },
]
