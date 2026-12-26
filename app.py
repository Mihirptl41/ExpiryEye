"""
ExpiryEye – Smart Expiry Date Manager
Backend built with Python Flask and SQLite.

Features:
- Full CRUD for products with parameterized SQL queries and backend validation
- Timezone-safe dynamic expiry date calculation using local calendar dates
- Dashboard statistics, upcoming list, recently added, and category breakdown
- In-app reminder / notification system with individual dismissal & restore
- Persistent user preferences (reminder window, filters, date format, default view)
- CSV export and optional one-click sample dataset loader for quick exploration
"""

from __future__ import annotations

import csv
import io
import os
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from flask import Flask, Response, g, jsonify, render_template, request, send_from_directory

import scanner

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.environ.get("EXPIRYEYE_DB_PATH", os.path.join(BASE_DIR, "database.db"))

CATEGORIES: list[str] = [
    "Food and Beverages",
    "Medicines",
    "Personal Care",
    "Cosmetics",
    "Household",
    "Other",
]

VALID_SORTS = {
    "expiry_asc",
    "expiry_desc",
    "name_asc",
    "name_desc",
    "recent",
}

VALID_STATUSES = {
    "all",
    "expired",
    "today",
    "soon",
    "safe",
}

VALID_VIEWS = {"table", "grid"}
VALID_DATE_FORMATS = {"medium", "dmy", "iso"}

DEFAULT_SETTINGS: dict[str, str] = {
    "reminder_days": "7",
    "notify_expired": "true",
    "notify_today": "true",
    "notify_soon": "true",
    "default_view": "table",
    "default_sort": "expiry_asc",
    "date_format": "medium",
    "owner_name": "",
}

app = Flask(__name__)
app.json.sort_keys = False
# Raised to 8 MB to support Smart Scan image uploads (JSON routes remain small)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024


@app.after_request
def add_security_headers(response: Response) -> Response:
    """Attach standard browser security headers to every response."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
    )
    return response


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite connection with foreign keys enabled."""
    if "db" not in g:
        conn = sqlite3.connect(DATABASE_PATH, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exception: BaseException | None) -> None:
    """Close the SQLite connection at the end of the request."""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db() -> None:
    """Create database tables and default settings if they do not exist."""
    db_dir = os.path.dirname(os.path.abspath(DATABASE_PATH))
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)

    conn = sqlite3.connect(DATABASE_PATH, timeout=10.0)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            expiry_date TEXT NOT NULL,
            purchase_date TEXT,
            mfg_date TEXT,
            best_before TEXT,
            quantity TEXT,
            notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_products_expiry_date
            ON products (expiry_date);

        CREATE INDEX IF NOT EXISTS idx_products_category
            ON products (category);

        CREATE TABLE IF NOT EXISTS dismissed_notifications (
            product_id INTEGER NOT NULL,
            expiry_date TEXT NOT NULL,
            dismissed_at TEXT NOT NULL,
            PRIMARY KEY (product_id, expiry_date),
            FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )

    # Safe incremental migration for existing databases (preserves all records)
    existing_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(products)").fetchall()
    }
    if "mfg_date" not in existing_columns:
        conn.execute("ALTER TABLE products ADD COLUMN mfg_date TEXT;")
    if "best_before" not in existing_columns:
        conn.execute("ALTER TABLE products ADD COLUMN best_before TEXT;")

    for key, value in DEFAULT_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )

    conn.commit()
    conn.close()


# Ensure database is initialized immediately when app is imported/run
init_db()


# ---------------------------------------------------------------------------
# Settings Helpers
# ---------------------------------------------------------------------------

def _to_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def get_settings_dict(db: sqlite3.Connection | None = None) -> dict[str, Any]:
    """Load settings from SQLite and return typed values."""
    conn = db or get_db()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    raw = dict(DEFAULT_SETTINGS)
    for row in rows:
        raw[row["key"]] = row["value"]

    try:
        reminder_days = int(raw.get("reminder_days", "7"))
    except (TypeError, ValueError):
        reminder_days = 7
    reminder_days = max(1, min(30, reminder_days))

    default_view = raw.get("default_view", "table")
    if default_view not in VALID_VIEWS:
        default_view = "table"

    default_sort = raw.get("default_sort", "expiry_asc")
    if default_sort not in VALID_SORTS:
        default_sort = "expiry_asc"

    date_format = raw.get("date_format", "medium")
    if date_format not in VALID_DATE_FORMATS:
        date_format = "medium"

    return {
        "reminder_days": reminder_days,
        "notify_expired": _to_bool(raw.get("notify_expired", "true"), True),
        "notify_today": _to_bool(raw.get("notify_today", "true"), True),
        "notify_soon": _to_bool(raw.get("notify_soon", "true"), True),
        "default_view": default_view,
        "default_sort": default_sort,
        "date_format": date_format,
        "owner_name": (raw.get("owner_name") or "").strip()[:50],
    }


# ---------------------------------------------------------------------------
# Date & Expiry Calculation Helpers (Timezone-Safe)
# ---------------------------------------------------------------------------

def parse_iso_date(date_str: str | None) -> date | None:
    """Strictly parse a YYYY-MM-DD date string into a calendar date."""
    if not date_str or not isinstance(date_str, str):
        return None
    cleaned = date_str.strip()
    if len(cleaned) != 10:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def compute_expiry_info(
    expiry_date_str: str,
    reminder_days: int = 7,
    today: date | None = None,
) -> dict[str, Any]:
    """
    Dynamically calculate expiry status from today's local calendar date.

    Rules (with default reminder_days = 7):
    - days_remaining < 0            -> expired ("Expired", red)
    - days_remaining == 0           -> today ("Expires Today", yellow)
    - 1 <= days_remaining <= window -> soon ("Expiring Soon", orange)
    - days_remaining > window       -> safe ("Safe", green)
    """
    ref_today = today or date.today()
    exp_date = parse_iso_date(expiry_date_str)
    if exp_date is None:
        return {
            "days_remaining": 0,
            "status": "expired",
            "status_label": "Invalid Date",
            "days_label": "Invalid date",
            "urgency_rank": 0,
        }

    days_remaining = (exp_date - ref_today).days

    if days_remaining < 0:
        overdue = abs(days_remaining)
        days_label = "1 day ago" if overdue == 1 else f"{overdue} days ago"
        status = "expired"
        status_label = "Expired"
        urgency_rank = 0
    elif days_remaining == 0:
        days_label = "Today"
        status = "today"
        status_label = "Expires Today"
        urgency_rank = 1
    elif days_remaining <= reminder_days:
        days_label = "1 day left" if days_remaining == 1 else f"{days_remaining} days left"
        status = "soon"
        status_label = "Expiring Soon"
        urgency_rank = 2
    else:
        days_label = f"{days_remaining} days left"
        status = "safe"
        status_label = "Safe"
        urgency_rank = 3

    return {
        "days_remaining": days_remaining,
        "status": status,
        "status_label": status_label,
        "days_label": days_label,
        "urgency_rank": urgency_rank,
    }


def enrich_product_row(
    row: sqlite3.Row,
    reminder_days: int = 7,
    today: date | None = None,
) -> dict[str, Any]:
    """Attach dynamic expiry metadata to a product database row."""
    expiry_info = compute_expiry_info(row["expiry_date"], reminder_days, today)
    return {
        "id": row["id"],
        "name": row["name"],
        "category": row["category"],
        "expiry_date": row["expiry_date"],
        "purchase_date": row["purchase_date"] or "",
        "mfg_date": row["mfg_date"] or "",
        "best_before": row["best_before"] or "",
        "quantity": row["quantity"] or "",
        "notes": row["notes"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        **expiry_info,
    }


# ---------------------------------------------------------------------------
# Validation Helpers
# ---------------------------------------------------------------------------

def _read_optional_str(payload: dict[str, Any], key: str) -> tuple[str, bool]:
    """Read a string field safely, rejecting non-scalar JSON types (lists/dicts/bools)."""
    val = payload.get(key)
    if val is None:
        return "", True
    if isinstance(val, str):
        return val.strip(), True
    return "", False


def validate_product_payload(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """
    Validate incoming product JSON on the backend.
    Returns (cleaned_data, errors_dict).
    """
    errors: dict[str, str] = {}

    if not isinstance(payload, dict):
        return None, {"form": "Invalid request payload."}

    name, name_ok = _read_optional_str(payload, "name")
    if not name_ok:
        errors["name"] = "Product name must be text."
    elif not name:
        errors["name"] = "Product name is required."
    elif len(name) > 120:
        errors["name"] = "Product name must be 120 characters or fewer."

    category, cat_ok = _read_optional_str(payload, "category")
    if not cat_ok:
        errors["category"] = "Category must be text."
    elif not category:
        errors["category"] = "Please select a category."
    elif category not in CATEGORIES:
        errors["category"] = "Selected category is invalid."

    expiry_raw, exp_ok = _read_optional_str(payload, "expiry_date")
    expiry_parsed = parse_iso_date(expiry_raw) if exp_ok else None
    if not exp_ok:
        errors["expiry_date"] = "Expiry date must be text (YYYY-MM-DD)."
    elif not expiry_raw:
        errors["expiry_date"] = "Expiry date is required."
    elif expiry_parsed is None:
        errors["expiry_date"] = "Enter a valid expiry date (YYYY-MM-DD)."

    purchase_raw, pur_ok = _read_optional_str(payload, "purchase_date")
    purchase_parsed = None
    if not pur_ok:
        errors["purchase_date"] = "Purchase date must be text (YYYY-MM-DD)."
    elif purchase_raw:
        purchase_parsed = parse_iso_date(purchase_raw)
        if purchase_parsed is None:
            errors["purchase_date"] = "Enter a valid purchase date (YYYY-MM-DD)."
        elif expiry_parsed is not None and purchase_parsed > expiry_parsed:
            errors["purchase_date"] = "Purchase date cannot be after the expiry date."

    mfg_raw, mfg_ok = _read_optional_str(payload, "mfg_date")
    mfg_parsed = None
    if not mfg_ok:
        errors["mfg_date"] = "Manufacturing date must be text (YYYY-MM-DD)."
    elif mfg_raw:
        mfg_parsed = parse_iso_date(mfg_raw)
        if mfg_parsed is None:
            errors["mfg_date"] = "Enter a valid manufacturing date (YYYY-MM-DD)."
        elif expiry_parsed is not None and mfg_parsed > expiry_parsed:
            errors["mfg_date"] = "Manufacturing date cannot be after the expiry date."

    best_before, bb_ok = _read_optional_str(payload, "best_before")
    if not bb_ok:
        errors["best_before"] = "Best before info must be text."
    elif len(best_before) > 120:
        errors["best_before"] = "Best before info must be 120 characters or fewer."

    quantity, qty_ok = _read_optional_str(payload, "quantity")
    if not qty_ok:
        errors["quantity"] = "Quantity must be text."
    elif len(quantity) > 60:
        errors["quantity"] = "Quantity must be 60 characters or fewer."

    notes, notes_ok = _read_optional_str(payload, "notes")
    if not notes_ok:
        errors["notes"] = "Notes must be text."
    elif len(notes) > 500:
        errors["notes"] = "Notes must be 500 characters or fewer."

    if errors:
        return None, errors

    cleaned = {
        "name": name,
        "category": category,
        "expiry_date": expiry_parsed.isoformat() if expiry_parsed else expiry_raw,
        "purchase_date": purchase_parsed.isoformat() if purchase_parsed else None,
        "mfg_date": mfg_parsed.isoformat() if mfg_parsed else None,
        "best_before": best_before or None,
        "quantity": quantity or None,
        "notes": notes or None,
    }
    return cleaned, {}


# ---------------------------------------------------------------------------
# Query Builders for Dashboard & Notifications
# ---------------------------------------------------------------------------

def fetch_all_enriched_products(
    db: sqlite3.Connection,
    reminder_days: int,
    today: date | None = None,
) -> list[dict[str, Any]]:
    rows = db.execute("SELECT * FROM products ORDER BY expiry_date ASC, name ASC").fetchall()
    ref_today = today or date.today()
    return [enrich_product_row(row, reminder_days, ref_today) for row in rows]


def build_notifications_payload(
    db: sqlite3.Connection,
    settings: dict[str, Any],
    products: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Generate in-app reminder notifications from current product expiry states.

    Future extension point:
    External channels (email digests, browser Web Push) can consume this exact
    returned `items` list without changing expiry calculation or dismissal rules.
    """
    reminder_days = settings["reminder_days"]
    all_products = (
        products
        if products is not None
        else fetch_all_enriched_products(db, reminder_days)
    )

    dismissed_rows = db.execute(
        "SELECT product_id, expiry_date FROM dismissed_notifications"
    ).fetchall()
    dismissed_keys = {(r["product_id"], r["expiry_date"]) for r in dismissed_rows}

    active_items: list[dict[str, Any]] = []
    dismissed_count = 0

    for item in all_products:
        status = item["status"]
        if status == "safe":
            continue

        # Respect user's reminder category toggles
        if status == "expired" and not settings["notify_expired"]:
            continue
        if status == "today" and not settings["notify_today"]:
            continue
        if status == "soon" and not settings["notify_soon"]:
            continue

        if (item["id"], item["expiry_date"]) in dismissed_keys:
            dismissed_count += 1
            continue

        if status == "expired":
            overdue = abs(item["days_remaining"])
            title = f"{item['name']} has expired"
            message = (
                f"Expired {'yesterday' if overdue == 1 else f'{overdue} days ago'}. "
                "Please discard or replace it safely."
            )
            urgency_label = "Critical"
        elif status == "today":
            title = f"{item['name']} expires today"
            message = "Use or check this product before the end of the day."
            urgency_label = "Urgent"
        else:
            days_left = item["days_remaining"]
            title = f"{item['name']} expires in {days_left} {'day' if days_left == 1 else 'days'}"
            message = "Plan to use this soon to prevent waste."
            urgency_label = "Upcoming"

        active_items.append(
            {
                "product_id": item["id"],
                "product_name": item["name"],
                "category": item["category"],
                "expiry_date": item["expiry_date"],
                "quantity": item["quantity"],
                "status": status,
                "status_label": item["status_label"],
                "days_remaining": item["days_remaining"],
                "days_label": item["days_label"],
                "urgency_rank": item["urgency_rank"],
                "urgency_label": urgency_label,
                "title": title,
                "message": message,
            }
        )

    active_items.sort(key=lambda n: (n["urgency_rank"], n["days_remaining"], n["product_name"].lower()))

    return {
        "items": active_items,
        "count": len(active_items),
        "dismissed_count": dismissed_count,
        "counts": {
            "expired": sum(1 for n in active_items if n["status"] == "expired"),
            "today": sum(1 for n in active_items if n["status"] == "today"),
            "soon": sum(1 for n in active_items if n["status"] == "soon"),
        },
        "reminder_days": reminder_days,
    }


def build_dashboard_payload(
    db: sqlite3.Connection,
    settings: dict[str, Any],
    products: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute live dashboard statistics and lists from SQLite records."""
    reminder_days = settings["reminder_days"]
    all_products = (
        products
        if products is not None
        else fetch_all_enriched_products(db, reminder_days)
    )

    expired = [p for p in all_products if p["status"] == "expired"]
    today_items = [p for p in all_products if p["status"] == "today"]
    soon = [p for p in all_products if p["status"] == "soon"]
    safe = [p for p in all_products if p["status"] == "safe"]

    # Upcoming expiry list: products expiring today or in the future, ordered soonest first
    upcoming = sorted(
        [p for p in all_products if p["days_remaining"] >= 0],
        key=lambda p: (p["days_remaining"], p["name"].lower()),
    )[:8]

    # Recently added products (newest created_at / id first)
    recently_added = sorted(
        all_products,
        key=lambda p: (p["created_at"], p["id"]),
        reverse=True,
    )[:6]

    # Category-wise overview across all canonical categories
    category_map: dict[str, dict[str, Any]] = {
        cat: {
            "category": cat,
            "total": 0,
            "expired": 0,
            "today": 0,
            "soon": 0,
            "safe": 0,
        }
        for cat in CATEGORIES
    }
    for p in all_products:
        bucket = category_map.setdefault(
            p["category"],
            {"category": p["category"], "total": 0, "expired": 0, "today": 0, "soon": 0, "safe": 0},
        )
        bucket["total"] += 1
        if p["status"] in {"expired", "today", "soon", "safe"}:
            bucket[p["status"]] += 1

    categories_summary = list(category_map.values())
    notifications = build_notifications_payload(db, settings, all_products)

    return {
        "today": date.today().isoformat(),
        "reminder_days": reminder_days,
        "stats": {
            "total": len(all_products),
            "expired": len(expired),
            "today": len(today_items),
            "soon": len(soon),
            "safe": len(safe),
            "active_notifications": notifications["count"],
        },
        "expiring_today": sorted(today_items, key=lambda p: p["name"].lower()),
        "expired_preview": sorted(expired, key=lambda p: (p["days_remaining"], p["name"].lower()))[:5],
        "upcoming": upcoming,
        "recently_added": recently_added,
        "categories": categories_summary,
    }


def query_filtered_products(
    db: sqlite3.Connection,
    settings: dict[str, Any],
    search: str = "",
    category: str = "all",
    status: str = "all",
    sort: str = "expiry_asc",
) -> list[dict[str, Any]]:
    """Query products with parameterized SQL filtering and dynamic status filtering."""
    conditions: list[str] = []
    params: list[Any] = []

    search_clean = search.strip()
    if search_clean:
        like_term = f"%{search_clean}%"
        conditions.append(
            "(name LIKE ? OR category LIKE ? OR COALESCE(notes, '') LIKE ? "
            "OR COALESCE(quantity, '') LIKE ? OR COALESCE(best_before, '') LIKE ?)"
        )
        params.extend([like_term, like_term, like_term, like_term, like_term])

    category_clean = category.strip()
    if category_clean and category_clean.lower() != "all":
        if category_clean not in CATEGORIES:
            return []
        conditions.append("category = ?")
        params.append(category_clean)

    status_clean = status.strip().lower()
    if status_clean and status_clean != "all" and status_clean not in VALID_STATUSES:
        return []

    sql = "SELECT * FROM products"
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)

    rows = db.execute(sql, params).fetchall()
    reminder_days = settings["reminder_days"]
    ref_today = date.today()
    items = [enrich_product_row(row, reminder_days, ref_today) for row in rows]

    if status_clean in VALID_STATUSES and status_clean != "all":
        items = [p for p in items if p["status"] == status_clean]

    sort_clean = sort.strip().lower()
    if sort_clean not in VALID_SORTS:
        sort_clean = "expiry_asc"

    if sort_clean == "expiry_asc":
        items.sort(key=lambda p: (p["expiry_date"], p["name"].lower()))
    elif sort_clean == "expiry_desc":
        items.sort(key=lambda p: (p["expiry_date"], p["name"].lower()), reverse=True)
    elif sort_clean == "name_asc":
        items.sort(key=lambda p: (p["name"].lower(), p["expiry_date"]))
    elif sort_clean == "name_desc":
        items.sort(key=lambda p: (p["name"].lower(), p["expiry_date"]), reverse=True)
    elif sort_clean == "recent":
        items.sort(key=lambda p: (p["created_at"], p["id"]), reverse=True)

    return items


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------

def _is_api_request() -> bool:
    return request.path.startswith("/api/")


@app.errorhandler(404)
def handle_404(_err: Any):
    if _is_api_request():
        return jsonify({"error": "Resource not found."}), 404
    return render_page("dashboard"), 404


@app.errorhandler(405)
def handle_405(_err: Any):
    if _is_api_request():
        return jsonify({"error": "Method not allowed."}), 405
    return render_page("dashboard"), 405


@app.errorhandler(413)
def handle_413(_err: Any):
    if _is_api_request():
        return jsonify({"error": "Request payload is too large."}), 413
    return render_page("dashboard"), 413


@app.errorhandler(500)
def handle_500(_err: Any):
    if _is_api_request():
        return jsonify({"error": "An unexpected server error occurred."}), 500
    return render_page("dashboard"), 500


# ---------------------------------------------------------------------------
# Page Routes
# ---------------------------------------------------------------------------

def render_page(initial_section: str = "dashboard") -> str:
    db = get_db()
    settings = get_settings_dict(db)
    all_products = fetch_all_enriched_products(db, settings["reminder_days"])
    sorted_products = query_filtered_products(db, settings, sort=settings["default_sort"])
    dashboard = build_dashboard_payload(db, settings, all_products)
    notifications = build_notifications_payload(db, settings, all_products)

    bootstrap = {
        "initialSection": initial_section,
        "today": date.today().isoformat(),
        "categories": CATEGORIES,
        "settings": settings,
        "dashboard": dashboard,
        "products": sorted_products,
        "notifications": notifications,
    }
    return render_template(
        "index.html",
        bootstrap=bootstrap,
        categories=CATEGORIES,
        initial_section=initial_section,
        settings=settings,
    )


@app.route("/")
def index():
    return render_page("dashboard")


@app.route("/products")
def products_page():
    return render_page("products")


@app.route("/add")
def add_product_page():
    return render_page("add")


@app.route("/scan")
def scan_product_page():
    return render_page("scan")


@app.route("/notifications")
def notifications_page():
    return render_page("notifications")


@app.route("/settings")
def settings_page():
    return render_page("settings")


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        os.path.join(app.root_path, "static", "images"),
        "logo.svg",
        mimetype="image/svg+xml",
    )


# ---------------------------------------------------------------------------
# API Routes — Dashboard
# ---------------------------------------------------------------------------

@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    db = get_db()
    settings = get_settings_dict(db)
    return jsonify(build_dashboard_payload(db, settings))


# ---------------------------------------------------------------------------
# API Routes — Products CRUD
# ---------------------------------------------------------------------------

@app.route("/api/products", methods=["GET"])
def api_list_products():
    db = get_db()
    settings = get_settings_dict(db)
    search = request.args.get("search", "")
    category = request.args.get("category", "all")
    status = request.args.get("status", "all")
    sort = request.args.get("sort", settings["default_sort"])

    items = query_filtered_products(db, settings, search, category, status, sort)
    return jsonify(
        {
            "items": items,
            "count": len(items),
            "reminder_days": settings["reminder_days"],
            "today": date.today().isoformat(),
        }
    )


@app.route("/api/products/<int:product_id>", methods=["GET"])
def api_get_product(product_id: int):
    db = get_db()
    settings = get_settings_dict(db)
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        return jsonify({"error": "Product not found."}), 404
    return jsonify({"product": enrich_product_row(row, settings["reminder_days"])})


@app.route("/api/products", methods=["POST"])
def api_create_product():
    payload = request.get_json(silent=True)
    if payload is None:
        payload = request.form.to_dict()

    cleaned, errors = validate_product_payload(payload)
    if errors or cleaned is None:
        return jsonify({"error": "Please fix the highlighted fields.", "errors": errors}), 400

    now_iso = datetime.now().replace(microsecond=0).isoformat()
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO products (name, category, expiry_date, purchase_date, mfg_date, best_before, quantity, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            cleaned["name"],
            cleaned["category"],
            cleaned["expiry_date"],
            cleaned["purchase_date"],
            cleaned["mfg_date"],
            cleaned["best_before"],
            cleaned["quantity"],
            cleaned["notes"],
            now_iso,
            now_iso,
        ),
    )
    db.commit()

    settings = get_settings_dict(db)
    row = db.execute("SELECT * FROM products WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return (
        jsonify(
            {
                "message": f'"{cleaned["name"]}" added successfully.',
                "product": enrich_product_row(row, settings["reminder_days"]),
            }
        ),
        201,
    )


@app.route("/api/products/<int:product_id>", methods=["PUT", "PATCH"])
def api_update_product(product_id: int):
    db = get_db()
    existing = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if existing is None:
        return jsonify({"error": "Product not found."}), 404

    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid JSON payload."}), 400

    cleaned, errors = validate_product_payload(payload)
    if errors or cleaned is None:
        return jsonify({"error": "Please fix the highlighted fields.", "errors": errors}), 400

    now_iso = datetime.now().replace(microsecond=0).isoformat()
    db.execute(
        """
        UPDATE products
        SET name = ?, category = ?, expiry_date = ?, purchase_date = ?,
            mfg_date = ?, best_before = ?, quantity = ?, notes = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            cleaned["name"],
            cleaned["category"],
            cleaned["expiry_date"],
            cleaned["purchase_date"],
            cleaned["mfg_date"],
            cleaned["best_before"],
            cleaned["quantity"],
            cleaned["notes"],
            now_iso,
            product_id,
        ),
    )
    # If expiry date changed, remove prior dismissal so updated reminders surface cleanly
    if existing["expiry_date"] != cleaned["expiry_date"]:
        db.execute(
            "DELETE FROM dismissed_notifications WHERE product_id = ?",
            (product_id,),
        )
    db.commit()

    settings = get_settings_dict(db)
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    return jsonify(
        {
            "message": f'"{cleaned["name"]}" updated successfully.',
            "product": enrich_product_row(row, settings["reminder_days"]),
        }
    )


@app.route("/api/products/<int:product_id>", methods=["DELETE"])
def api_delete_product(product_id: int):
    db = get_db()
    existing = db.execute("SELECT id, name FROM products WHERE id = ?", (product_id,)).fetchone()
    if existing is None:
        return jsonify({"error": "Product not found."}), 404

    db.execute("DELETE FROM dismissed_notifications WHERE product_id = ?", (product_id,))
    db.execute("DELETE FROM products WHERE id = ?", (product_id,))
    db.commit()
    return jsonify({"message": f'"{existing["name"]}" deleted.', "deleted_id": product_id})


@app.route("/api/products", methods=["DELETE"])
def api_clear_all_products():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("confirm") is not True:
        return jsonify({"error": "Confirmation required to clear all products."}), 400

    db = get_db()
    db.execute("DELETE FROM dismissed_notifications")
    db.execute("DELETE FROM products")
    db.commit()
    return jsonify({"message": "All products have been removed."})


# ---------------------------------------------------------------------------
# API Routes — Notifications
# ---------------------------------------------------------------------------

@app.route("/api/notifications", methods=["GET"])
def api_get_notifications():
    db = get_db()
    settings = get_settings_dict(db)
    return jsonify(build_notifications_payload(db, settings))


@app.route("/api/notifications/<int:product_id>/dismiss", methods=["POST"])
def api_dismiss_notification(product_id: int):
    db = get_db()
    row = db.execute(
        "SELECT id, name, expiry_date FROM products WHERE id = ?",
        (product_id,),
    ).fetchone()
    if row is None:
        return jsonify({"error": "Product not found."}), 404

    now_iso = datetime.now().replace(microsecond=0).isoformat()
    db.execute(
        """
        INSERT OR REPLACE INTO dismissed_notifications (product_id, expiry_date, dismissed_at)
        VALUES (?, ?, ?)
        """,
        (row["id"], row["expiry_date"], now_iso),
    )
    db.commit()

    settings = get_settings_dict(db)
    return jsonify(
        {
            "message": f'Reminder for "{row["name"]}" dismissed.',
            "notifications": build_notifications_payload(db, settings),
        }
    )


@app.route("/api/notifications/dismiss-all", methods=["POST"])
def api_dismiss_all_notifications():
    db = get_db()
    settings = get_settings_dict(db)
    current = build_notifications_payload(db, settings)
    now_iso = datetime.now().replace(microsecond=0).isoformat()

    for item in current["items"]:
        db.execute(
            """
            INSERT OR REPLACE INTO dismissed_notifications (product_id, expiry_date, dismissed_at)
            VALUES (?, ?, ?)
            """,
            (item["product_id"], item["expiry_date"], now_iso),
        )
    db.commit()

    updated = build_notifications_payload(db, settings)
    return jsonify(
        {
            "message": "All visible reminders dismissed.",
            "notifications": updated,
        }
    )


@app.route("/api/notifications/restore", methods=["POST"])
def api_restore_notifications():
    db = get_db()
    db.execute("DELETE FROM dismissed_notifications")
    db.commit()
    settings = get_settings_dict(db)
    updated = build_notifications_payload(db, settings)
    return jsonify(
        {
            "message": "Dismissed reminders restored.",
            "notifications": updated,
        }
    )


# ---------------------------------------------------------------------------
# API Routes — Settings
# ---------------------------------------------------------------------------

@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    db = get_db()
    return jsonify({"settings": get_settings_dict(db)})


@app.route("/api/settings", methods=["PUT", "PATCH"])
def api_update_settings():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid settings payload."}), 400

    db = get_db()
    current = get_settings_dict(db)
    updates: dict[str, str] = {}
    errors: dict[str, str] = {}

    if "reminder_days" in payload:
        raw_days = payload["reminder_days"]
        if isinstance(raw_days, bool) or isinstance(raw_days, float) and not raw_days.is_integer():
            errors["reminder_days"] = "Reminder window must be a whole number."
        else:
            try:
                days = int(raw_days) if not isinstance(raw_days, str) else int(raw_days.strip())
            except (TypeError, ValueError):
                errors["reminder_days"] = "Reminder window must be a whole number."
            else:
                if not (1 <= days <= 30):
                    errors["reminder_days"] = "Reminder window must be between 1 and 30 days."
                else:
                    updates["reminder_days"] = str(days)

    for bool_key in ("notify_expired", "notify_today", "notify_soon"):
        if bool_key in payload:
            updates[bool_key] = "true" if _to_bool(payload[bool_key], current[bool_key]) else "false"

    if "default_view" in payload:
        val = str(payload["default_view"]).strip().lower()
        if val not in VALID_VIEWS:
            errors["default_view"] = "Choose either 'table' or 'grid'."
        else:
            updates["default_view"] = val

    if "default_sort" in payload:
        val = str(payload["default_sort"]).strip().lower()
        if val not in VALID_SORTS:
            errors["default_sort"] = "Invalid default sort option."
        else:
            updates["default_sort"] = val

    if "date_format" in payload:
        val = str(payload["date_format"]).strip().lower()
        if val not in VALID_DATE_FORMATS:
            errors["date_format"] = "Invalid date format option."
        else:
            updates["date_format"] = val

    if "owner_name" in payload:
        name = str(payload["owner_name"] or "").strip()
        if len(name) > 50:
            errors["owner_name"] = "Display name must be 50 characters or fewer."
        else:
            updates["owner_name"] = name

    if errors:
        return jsonify({"error": "Invalid settings values.", "errors": errors}), 400

    for key, value in updates.items():
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )
    db.commit()

    new_settings = get_settings_dict(db)
    return jsonify(
        {
            "message": "Preferences saved.",
            "settings": new_settings,
            "dashboard": build_dashboard_payload(db, new_settings),
            "notifications": build_notifications_payload(db, new_settings),
        }
    )


# ---------------------------------------------------------------------------
# API Routes — CSV Export & Optional Sample Dataset
# ---------------------------------------------------------------------------

def _sanitize_csv_cell(value: Any) -> Any:
    """Prevent CSV formula injection in spreadsheet apps like Excel/LibreOffice."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


@app.route("/api/export/csv", methods=["GET"])
def api_export_csv():
    db = get_db()
    settings = get_settings_dict(db)
    products = fetch_all_enriched_products(db, settings["reminder_days"])

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Name",
            "Category",
            "MFG Date",
            "Expiry Date",
            "Best Before",
            "Purchase Date",
            "Quantity",
            "Days Remaining",
            "Status",
            "Notes",
        ]
    )
    for item in products:
        writer.writerow(
            [
                item["id"],
                _sanitize_csv_cell(item["name"]),
                _sanitize_csv_cell(item["category"]),
                item["mfg_date"],
                item["expiry_date"],
                _sanitize_csv_cell(item["best_before"]),
                item["purchase_date"],
                _sanitize_csv_cell(item["quantity"]),
                item["days_remaining"],
                item["status_label"],
                _sanitize_csv_cell(item["notes"]),
            ]
        )

    csv_data = output.getvalue()
    filename = f"expiryeye-products-{date.today().isoformat()}.csv"
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# API Routes — Smart Expiry Scanner (OCR)
# ---------------------------------------------------------------------------

@app.route("/api/scan/status", methods=["GET"])
def api_scan_status():
    """Report whether local Tesseract OCR and preprocessing libraries are ready."""
    return jsonify(scanner.get_ocr_status())


@app.route("/api/scan", methods=["POST"])
def api_scan_product():
    """
    Accept an uploaded or camera-captured image, run OpenCV + Tesseract OCR in
    memory, and return extracted fields for human review.

    NOTE: This endpoint NEVER saves anything to the database automatically.
    Users review/edit the values and explicitly click 'Save Product' (POST /api/products).
    """
    if "image" not in request.files:
        return jsonify({"error": "No image file provided. Please upload or capture a photo."}), 400

    uploaded = request.files["image"]
    filename = uploaded.filename or ""
    if not filename:
        return jsonify({"error": "No image selected. Please choose a JPG, PNG, or WEBP file."}), 400

    file_bytes = uploaded.read()
    try:
        result = scanner.scan_product_image(file_bytes, filename)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 503
    except Exception:
        return jsonify({"error": "Unable to process this image right now. Please enter details manually."}), 500

    return jsonify(result)


@app.route("/api/sample-data", methods=["POST"])
def api_load_sample_data():
    """Insert a helpful set of demo items dated relative to today (only when requested)."""
    db = get_db()
    existing_count = db.execute("SELECT COUNT(*) AS cnt FROM products").fetchone()["cnt"]
    if existing_count > 0:
        return jsonify({"error": "Sample items can only be loaded when your product list is empty."}), 409

    today = date.today()
    now_iso = datetime.now().replace(microsecond=0).isoformat()
    sample_items = [
        ("Greek Yogurt", "Food and Beverages", -2, -16, "1 tub (500 g)", "Check seal before discarding."),
        ("Fresh Whole Milk", "Food and Beverages", 0, -7, "1 carton", "Use in smoothies or baking today."),
        ("Whole Wheat Bread", "Food and Beverages", 2, -4, "1 loaf", "Can freeze extra slices."),
        ("Vitamin C Chewables", "Medicines", 5, -90, "1 bottle", "Keep in a cool dry cabinet."),
        ("Sunscreen SPF 50", "Personal Care", 6, -180, "100 ml tube", "Travel pouch tube."),
        ("Hydrating Face Serum", "Cosmetics", 19, -60, "30 ml", "Opened last autumn."),
        ("Dishwasher Pods", "Household", 95, -20, "1 pack (42 pods)", "Stored under kitchen sink."),
        ("Organic Almond Butter", "Food and Beverages", 45, -14, "1 jar", "Refrigerate after opening."),
        ("Cough Syrup", "Medicines", -5, -365, "1 bottle", "Replace before winter season."),
        ("AA Alkaline Batteries", "Other", 420, -30, "12 pack", "Emergency flashlight drawer."),
    ]

    for name, category, exp_offset, pur_offset, qty, notes in sample_items:
        exp_date = (today + timedelta(days=exp_offset)).isoformat()
        pur_date = (today + timedelta(days=pur_offset)).isoformat()
        db.execute(
            """
            INSERT INTO products (name, category, expiry_date, purchase_date, quantity, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (name, category, exp_date, pur_date, qty, notes, now_iso, now_iso),
        )
    db.commit()

    return jsonify({"message": f"Loaded {len(sample_items)} sample products."}), 201


if __name__ == "__main__":
    # Debug mode can be toggled via FLASK_DEBUG=1 if desired
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5000, debug=debug_mode)
