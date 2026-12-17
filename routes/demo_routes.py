"""Demo blueprint serving local static and JS-rendered pages for offline demonstration."""

from flask import Blueprint, jsonify, render_template, request

from demo.sample_data import (
    BASE_PRODUCTS,
    BOOKS_CATALOG,
    NEWS_ARTICLES,
    UPDATED_PRODUCTS,
)

demo_bp = Blueprint(
    "demo",
    __name__,
    url_prefix="/demo",
    template_folder="../demo/templates",
)

# In-memory toggle for demonstrating price drops and new product detection
_DEMO_PRICE_DROP_ACTIVE = False


@demo_bp.route("/")
def demo_index():
    return render_template("demo_index.html", price_drop_active=_DEMO_PRICE_DROP_ACTIVE)


@demo_bp.route("/products")
def demo_products():
    return render_template("demo_products.html", price_drop_active=_DEMO_PRICE_DROP_ACTIVE)


@demo_bp.route("/news")
def demo_news():
    return render_template("demo_news.html", articles=NEWS_ARTICLES)


@demo_bp.route("/books")
def demo_books():
    return render_template("demo_books.html", books=BOOKS_CATALOG)


@demo_bp.route("/api/products")
def demo_products_api():
    use_updated = _DEMO_PRICE_DROP_ACTIVE or request.args.get("updated") == "1"
    items = UPDATED_PRODUCTS if use_updated else BASE_PRODUCTS
    return jsonify({"products": items, "updated_mode": use_updated})


@demo_bp.route("/api/products/toggle-update", methods=["POST"])
def demo_toggle_update():
    global _DEMO_PRICE_DROP_ACTIVE
    _DEMO_PRICE_DROP_ACTIVE = not _DEMO_PRICE_DROP_ACTIVE
    return jsonify({
        "price_drop_active": _DEMO_PRICE_DROP_ACTIVE,
        "message": (
            "Price drop & new product simulation enabled."
            if _DEMO_PRICE_DROP_ACTIVE
            else "Restored baseline demo product prices."
        ),
    })
