# ExpiryEye – Smart Expiry Date Manager

**ExpiryEye** is a clean, full-stack expiry date tracking web application built strictly with **HTML5**, **CSS3**, **Vanilla JavaScript**, **Python Flask**, and **SQLite**.

It helps households and individuals track groceries, medicines, personal care items, cosmetics, and household products so nothing silently expires.

---

## Features

- **Dashboard**: Live counts for total, expired, expiring today, expiring soon, and safe products, plus an expiring-today alert banner, upcoming expiries list, category-wise breakdown bars, and recently added items.
- **My Products**: Switch between a crisp **table view** and **card grid view**, search across name/category/quantity/notes, filter by category and expiry status, sort by expiry date/name/recency, edit items in a modal, and delete with confirmation.
- **Add Product**: Guided form with optional MFG Date and Best Before fields, live status preview, character counter, client-side feedback, and strict server-side validation.
- **Smart Scan (OCR)**: Upload or capture a product label photo (`JPG`, `PNG`, `WEBP`, up to `8 MB`) using your camera or file picker. OpenCV preprocesses the image and Tesseract OCR extracts the product name, manufacturing date (`MFG`), expiry date (`EXP`), and `Best Before` info in memory — **never auto-saving** — so you always review/edit and explicitly click **Save Product**.
- **Dynamic Expiry Engine**: Timezone-safe calendar date calculations using Python's `datetime.date.today()` with semantic status indicators:
  - **Red** — Expired (before today)
  - **Yellow** — Expires Today (equals today)
  - **Orange** — Expiring Soon (1–7 days left by default)
  - **Green** — Safe (more than 7 days left by default)
- **Notifications**: In-app reminder center for expired, today, and upcoming items with individual dismissal, dismiss-all, and restore functionality. Dismissals reset automatically if a product's expiry date is updated.
- **Settings & Data Tools**: Customize the reminder window (1–30 days), toggle reminder types, choose default layout/sort/date format, set an optional display name, export all products to CSV, or clear all data.
- **Optional Sample Data**: Fresh installations start empty so empty states are clean and clear. A one-click **Load Sample Items** button is available on the empty dashboard if you want to explore right away.
- **Responsive Design**: Works smoothly across desktop, tablet, and mobile screens with a collapsible sidebar drawer.

---

## Technology Stack

| Technology | Purpose |
|---|---|
| HTML5 | Semantic page structure (Jinja2 template) |
| CSS3 | Modern light-mode SaaS design system with responsive layout |
| Vanilla JavaScript | Dynamic CRUD, live search/filters, modals, validation, and toasts |
| Python Flask | Web server, Jinja templates, REST API, and backend validation |
| SQLite | Persistent local relational database (`database.db`) |
| Tesseract OCR | Local OCR engine for Smart Scan text extraction |
| OpenCV (`opencv-python-headless`) | Image preprocessing (denoising, contrast, thresholding) |
| Pillow | Image format validation & EXIF orientation handling |
| Git & GitHub | Version control |

Zero external frontend frameworks, Node.js, or ORMs are used. Even icons are clean inline SVGs, so ExpiryEye works completely offline.

---

## Project Structure

```text
ExpiryEye/
├── app.py                  # Flask backend, SQLite setup, validation & REST API
├── database.db             # SQLite database (auto-created on startup)
├── requirements.txt        # Python dependencies (Flask only)
├── README.md               # Documentation & setup guide
├── templates/
│   └── index.html          # Main application UI template
└── static/
    ├── css/
    │   └── style.css       # Design system & responsive styles
    ├── js/
    │   └── script.js       # Frontend state, API calls & interactions
    └── images/
        └── logo.svg        # ExpiryEye brand icon / favicon
```

---

## Running Locally

### 1. Prerequisites
- Python 3.10 or newer (tested on Python 3.14)

### 2. Set up a virtual environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Install Tesseract OCR (required for Smart Scan)

The **Smart Scan** feature uses the local **Tesseract OCR** binary:

- **Windows (PowerShell via winget):**
  ```powershell
  winget install --id UB-Mannheim.TesseractOCR -e
  ```
- **macOS (Homebrew):**
  ```bash
  brew install tesseract
  ```
- **Ubuntu / Debian:**
  ```bash
  sudo apt-get install tesseract-ocr
  ```

ExpiryEye automatically detects Tesseract on `PATH` and standard Windows install locations (`C:\Program Files\Tesseract-OCR\tesseract.exe`), or you can set the `TESSERACT_CMD` environment variable.

### 5. Run the application
```bash
python app.py
```

Open your browser and go to: **http://127.0.0.1:5000**

The SQLite database (`database.db`) is created automatically on first run with all required tables and default preferences.

---

## REST API Overview

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/dashboard` | Summary statistics, upcoming, recent & category breakdown |
| `GET` | `/api/products` | List products (`search`, `category`, `status`, `sort` query params) |
| `GET` | `/api/products/<id>` | Fetch a single product |
| `POST` | `/api/products` | Create a new product (validated on backend) |
| `PUT` | `/api/products/<id>` | Update an existing product |
| `DELETE` | `/api/products/<id>` | Delete a product and its dismissed reminders |
| `DELETE` | `/api/products` | Clear all products (requires `{ "confirm": true }`) |
| `GET` | `/api/notifications` | Active reminders based on current date & preferences |
| `POST` | `/api/notifications/<id>/dismiss` | Dismiss a reminder for a product's current expiry date |
| `POST` | `/api/notifications/dismiss-all` | Dismiss all currently visible reminders |
| `POST` | `/api/notifications/restore` | Restore all dismissed reminders |
| `GET` | `/api/settings` | Read persistent user preferences |
| `PUT` | `/api/settings` | Update persistent user preferences |
| `GET` | `/api/export/csv` | Download all products (including MFG Date & Best Before) as CSV |
| `GET` | `/api/scan/status` | Check whether local Tesseract OCR & packages are ready |
| `POST` | `/api/scan` | Run OCR on an uploaded image (in memory; never auto-saves) |
| `POST` | `/api/sample-data` | Populate demo items when inventory is empty |

---

## Future-Ready Reminder Architecture

In-app alerts are produced by `build_notifications_payload()` in `app.py`. Because reminder generation is decoupled from product storage and expiry calculation, email digests or browser Web Push notifications can be plugged in later without altering the database schema or frontend flows.
