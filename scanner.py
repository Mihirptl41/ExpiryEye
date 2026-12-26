"""
ExpiryEye – Smart Expiry Scanner (OCR & Label Date Parser)

Uses Pillow (format verification & EXIF orientation), OpenCV (image
preprocessing), and Tesseract OCR (text extraction + word confidence)
to detect product names, manufacturing dates (MFG), expiry dates (EXP),
and Best Before information from uploaded or camera-captured images.

Images are processed strictly in memory and never saved to disk.
"""

from __future__ import annotations

import calendar
import io
import os
import re
import shutil
from datetime import date, timedelta
from typing import Any

# Optional OCR imports — kept graceful so the core ExpiryEye app continues
# working even if OCR libraries or the Tesseract binary are not installed yet.
try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]

try:
    from PIL import Image, ImageOps, UnidentifiedImageError
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    UnidentifiedImageError = Exception  # type: ignore[assignment,misc]

try:
    import pytesseract
    from pytesseract import Output as TessOutput
except ImportError:  # pragma: no cover
    pytesseract = None  # type: ignore[assignment]
    TessOutput = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------

MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_IMAGE_PIXELS = 40_000_000      # 40 MP decompression-bomb guard
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}

COMMON_TESSERACT_PATHS = [
    "/usr/bin/tesseract",
    "/usr/local/bin/tesseract",
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Programs\Tesseract-OCR\tesseract.exe"),
]

MONTH_MAP: dict[str, int] = {
    "JAN": 1, "JANUARY": 1,
    "FEB": 2, "FEBRUARY": 2,
    "MAR": 3, "MARCH": 3,
    "APR": 4, "APRIL": 4,
    "MAY": 5,
    "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7,
    "AUG": 8, "AUGUST": 8,
    "SEP": 9, "SEPT": 9, "SEPTEMBER": 9,
    "OCT": 10, "OCTOBER": 10,
    "NOV": 11, "NOVEMBER": 11,
    "DEC": 12, "DECEMBER": 12,
}

MONTH_NAME_PATTERN = (
    r"(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|"
    r"JUL(?:Y)?|AUG(?:UST)?|SEPT?|SEPTEMBER|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"
)

# Label keyword patterns (ordered carefully so EXP/BB/MFG never collide)
EXP_KEYWORD_RE = re.compile(
    r"\b(?:EXP(?:IRY|IRES|IRE|IRATION)?\.?|USE\s*BY|USE\s*BEFORE|"
    r"VALID\s*(?:UNTIL|UPTO|UP\s*TO|THRU|THROUGH)|DO\s*NOT\s*USE\s*AFTER|DOE)\b",
    re.IGNORECASE,
)

BB_KEYWORD_RE = re.compile(
    r"\b(?:BEST\s*BEFORE|BEST\s*BY|B\.?\s*B\.?\s*D\.?|B\.?\s*B\.?)\b",
    re.IGNORECASE,
)

MFG_KEYWORD_RE = re.compile(
    r"\b(?:MFG\.?|MFD\.?|M\.?\s*F\.?\s*G\.?|M\.?\s*F\.?\s*D\.?|"
    r"PKD\.?|PACKED(?:\s*ON)?|PACK(?:ING)?\s*DATE|"
    r"MANF\.?|MANUFACTUR(?:ED|ING)(?:\s*DATE)?|DATE\s*OF\s*MFG|PROD(?:UCTION)?|DOM)\b",
    re.IGNORECASE,
)

RELATIVE_BB_RE = re.compile(
    r"(?:BEST\s*BEFORE|USE\s*(?:WITHIN|BY)|VALID\s*(?:FOR|UP\s*TO))\s+"
    r"(?:WITHIN\s+)?(\d{1,3})\s*(DAYS?|MONTHS?|MOS?|YEARS?|YRS?)"
    r"(?:\s*(?:FROM|OF|AFTER)\s*(?:DATE\s*OF\s*)?(?:MFG|MFD|PKD|PACKAGING|MANUFACTURING|MANUFACTURE|PACKING|PRODUCTION))?",
    re.IGNORECASE,
)

# Date regexes (capture exact spans so multiple dates on one line can be labeled separately)
DATE_PATTERNS = [
    # YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD
    ("ymd", re.compile(r"\b(\d{4})[\/\-\.](\d{1,2})[\/\-\.](\d{1,2})\b")),
    # DD MMM YYYY / DD-MMM-YY / DD MMMM YYYY
    ("dmy_text", re.compile(rf"\b(\d{{1,2}})[\s\/\-\.\,]*({MONTH_NAME_PATTERN})[\s\/\-\.\,]*(\d{{2,4}})\b", re.IGNORECASE)),
    # MMM DD, YYYY / MMM DD YYYY
    ("mdy_text", re.compile(rf"\b({MONTH_NAME_PATTERN})[\s\/\-\.\,]+(\d{{1,2}})[\s\,\-\.]+(\d{{4}})\b", re.IGNORECASE)),
    # DD/MM/YYYY / DD-MM-YYYY / DD.MM.YY (also covers MM/DD if ambiguous)
    ("dmy_num", re.compile(r"\b(\d{1,2})[\/\-\.\s](\d{1,2})[\/\-\.](\d{2,4})\b")),
    # MMM YYYY / MMM-YY / MMMM YYYY
    ("my_text", re.compile(rf"\b({MONTH_NAME_PATTERN})[\s\/\-\.\,]+(\d{{2,4}})\b", re.IGNORECASE)),
    # MM/YYYY / MM-YYYY / MM/YY
    ("my_num", re.compile(r"\b(\d{1,2})[\/\-\.](\d{2,4})\b")),
]

# Lines unlikely to be a product name
NON_NAME_LINE_RE = re.compile(
    r"(?:MFG|MFD|PKD|EXP|BEST\s*BEFORE|USE\s*BY|BATCH|B\.?\s*NO|LOT|MRP|PRICE|"
    r"RS\.?|INR|USD|NET\s*W|WT\.?|VOL\.?|FSSAI|LIC\.?|ISO|WWW\.|\.COM|@|"
    r"PHONE|TEL|CALL|EMAIL|CUSTOMER\s*CARE|ADDRESS|INGREDIENTS|DIRECTIONS|"
    r"STORAGE|STORE\s*IN|KEEP\s*IN|WARNING|CAUTION|CONTAINS|MADE\s*IN|"
    r"QTY|QUANTITY|SERVINGS|CALORIES|NUTRITION|BARCODE|SKU|EAN)",
    re.IGNORECASE,
)

CATEGORY_KEYWORDS = {
    "Medicines": [
        "tablet", "tablets", "capsule", "capsules", "syrup", "paracetamol",
        "ibuprofen", "aspirin", "vitamin", "antibiotic", "ointment", "drops",
        "inhaler", "antacid", "cough", "pain relief", "medicine", "mg", "rx",
    ],
    "Food and Beverages": [
        "milk", "yogurt", "curd", "cheese", "butter", "bread", "juice", "tea",
        "coffee", "biscuit", "cookies", "cereal", "oats", "pasta", "noodles",
        "sauce", "ketchup", "jam", "honey", "oil", "rice", "flour", "chocolate",
        "chips", "snack", "water", "soda", "drink", "almond", "protein", "organic",
    ],
    "Personal Care": [
        "shampoo", "conditioner", "soap", "body wash", "toothpaste", "toothbrush",
        "deodorant", "sunscreen", "spf", "sanitizer", "lotion", "handwash", "razor",
    ],
    "Cosmetics": [
        "serum", "lipstick", "mascara", "foundation", "concealer", "eyeliner",
        "moisturizer", "toner", "cleanser", "compact", "blush", "makeup", "perfume",
    ],
    "Household": [
        "detergent", "dishwash", "dishwasher", "bleach", "disinfectant", "cleaner",
        "fabric", "floor", "toilet", "sponge", "trash", "insect", "repellent",
    ],
}


# ---------------------------------------------------------------------------
# Tesseract Discovery & Health Status
# ---------------------------------------------------------------------------

def configure_tesseract() -> str | None:
    """Locate the Tesseract executable and configure pytesseract if found."""
    if pytesseract is None:
        return None

    candidates: list[str] = []
    env_cmd = os.environ.get("TESSERACT_CMD", "").strip()
    if env_cmd:
        candidates.append(env_cmd)

    path_cmd = shutil.which("tesseract")
    if path_cmd:
        candidates.append(path_cmd)

    candidates.extend(p for p in COMMON_TESSERACT_PATHS if p)

    for cmd in candidates:
        if cmd and os.path.isfile(cmd):
            pytesseract.pytesseract.tesseract_cmd = cmd
            return cmd

    return None


def get_ocr_status() -> dict[str, Any]:
    """Return whether Python OCR dependencies and Tesseract binary are ready."""
    missing_py = []
    if pytesseract is None:
        missing_py.append("pytesseract")
    if cv2 is None:
        missing_py.append("opencv-python-headless")
    if Image is None:
        missing_py.append("Pillow")
    if np is None:
        missing_py.append("numpy")

    if missing_py:
        return {
            "available": False,
            "version": None,
            "tesseract_cmd": None,
            "message": f"Missing Python packages: {', '.join(missing_py)}. Run: pip install -r requirements.txt",
        }

    cmd = configure_tesseract()
    if not cmd:
        return {
            "available": False,
            "version": None,
            "tesseract_cmd": None,
            "message": (
                "Tesseract OCR executable was not found. Install Tesseract OCR "
                "or set the TESSERACT_CMD environment variable."
            ),
        }

    try:
        version_str = str(pytesseract.get_tesseract_version()).splitlines()[0].strip()
    except Exception as exc:  # pragma: no cover
        return {
            "available": False,
            "version": None,
            "tesseract_cmd": cmd,
            "message": f"Tesseract OCR could not be executed: {exc}",
        }

    return {
        "available": True,
        "version": version_str,
        "tesseract_cmd": cmd,
        "message": f"Tesseract OCR {version_str} is ready.",
    }


# ---------------------------------------------------------------------------
# Image Validation & OpenCV Preprocessing
# ---------------------------------------------------------------------------

def load_and_validate_image(file_bytes: bytes, filename: str) -> Any:
    """
    Validate uploaded bytes strictly and return an EXIF-corrected RGB numpy array.
    Raises ValueError with a user-friendly message on invalid images.
    """
    if Image is None or np is None:
        raise RuntimeError("Image processing packages (Pillow/numpy) are not installed.")

    ext = os.path.splitext((filename or "").lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type. Please upload a JPG, PNG, or WEBP image.")

    if not file_bytes:
        raise ValueError("The uploaded image file is empty.")

    if len(file_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Image is too large. Maximum allowed size is 8 MB.")

    # Verify image integrity & true format (rejects renamed non-image files)
    try:
        with Image.open(io.BytesIO(file_bytes)) as probe:
            probe.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ValueError("The uploaded file is corrupted or not a valid image.")

    # Re-open for pixel checks and EXIF transposition
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            if img.format not in ALLOWED_PIL_FORMATS:
                raise ValueError("Unsupported image format. Please upload a JPG, PNG, or WEBP image.")
            width, height = img.size
            if width < 20 or height < 20:
                raise ValueError("Image resolution is too small to read text.")
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError("Image resolution is too large. Please upload a smaller photo.")
            fixed = ImageOps.exif_transpose(img).convert("RGB")
            return np.array(fixed)
    except ValueError:
        raise
    except Exception:
        raise ValueError("Could not decode the uploaded image. Please try another photo.")


def _resize_for_ocr(gray: Any) -> Any:
    """Keep images in an ideal resolution range for Tesseract accuracy and speed."""
    h, w = gray.shape[:2]
    max_dim = max(h, w)
    if max_dim < 1200:
        scale = min(2.5, 1400.0 / max_dim)
        return cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if max_dim > 2400:
        scale = 2200.0 / max_dim
        return cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return gray


def build_preprocessed_variants(img_rgb: Any) -> list[tuple[str, Any]]:
    """
    Create focused OpenCV preprocessing variants for typical packaging labels:
    1. CLAHE contrast-enhanced denoised grayscale (good for normal printed labels)
    2. Adaptive Gaussian threshold (good for shadows & glossy wrappers)
    3. Otsu threshold + light dilation (fallback for faint dot-matrix prints)
    """
    gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
    gray = _resize_for_ocr(gray)
    denoised = cv2.bilateralFilter(gray, 7, 50, 50)

    # Variant 1: CLAHE contrast enhancement
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Variant 2: Adaptive thresholding
    blurred = cv2.GaussianBlur(denoised, (5, 5), 0)
    adaptive = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        11,
    )

    # Variant 3: Otsu binarization (sharp dark text / dot matrix fallback)
    _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    return [
        ("contrast", enhanced),
        ("adaptive", adaptive),
        ("otsu", otsu),
    ]


def _run_tesseract(image: Any, psm: int = 6) -> tuple[str, float]:
    """Run Tesseract OCR and return (reconstructed_text, mean_word_confidence)."""
    config = f"--oem 3 --psm {psm}"
    data = pytesseract.image_to_data(image, output_type=TessOutput.DICT, config=config, timeout=20)

    lines_map: dict[tuple[int, int, int], list[str]] = {}
    confidences: list[float] = []

    count = len(data.get("text", []))
    for i in range(count):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf >= 0:
            confidences.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines_map.setdefault(key, []).append(word)

    lines = [" ".join(words) for words in lines_map.values() if words]
    raw_text = "\n".join(lines).strip()
    mean_conf = round(sum(confidences) / len(confidences), 1) if confidences else 0.0
    return raw_text, mean_conf


# ---------------------------------------------------------------------------
# Date Parsing & Context Disambiguation
# ---------------------------------------------------------------------------

def _normalize_year(year_str: str) -> int | None:
    try:
        yr = int(year_str)
    except ValueError:
        return None
    if len(year_str) == 2:
        yr = 2000 + yr if yr <= 69 else 1900 + yr
    max_year = date.today().year + 25
    if 1990 <= yr <= max_year:
        return yr
    return None


def _last_day_of_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _add_months(src: date, months: int) -> date:
    total = (src.month - 1) + months
    year = src.year + total // 12
    month = (total % 12) + 1
    day = min(src.day, _last_day_of_month(year, month))
    return date(year, month, day)


def _normalize_ocr_digits_in_line(line: str) -> str:
    """Fix obvious OCR lookalikes strictly adjacent to digits/separators."""
    # e.g., "01/O5/2027" -> "01/05/2027"
    def fix_token(match: re.Match[str]) -> str:
        tok = match.group(0)
        if re.search(r"[\/\-\.]", tok) and re.search(r"\d", tok):
            return tok.replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
        return tok

    return re.sub(r"\b[0-9OoIl]{1,4}[\/\-\.][0-9OoIl]{1,2}(?:[\/\-\.][0-9OoIl]{2,4})?\b", fix_token, line)


def _extract_dates_from_line(line: str) -> list[dict[str, Any]]:
    """Extract all valid calendar dates from a single line with spans & precision."""
    cleaned = _normalize_ocr_digits_in_line(line)
    found: list[dict[str, Any]] = []
    occupied_spans: list[tuple[int, int]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in occupied_spans)

    for kind, pattern in DATE_PATTERNS:
        for match in pattern.finditer(cleaned):
            start, end = match.span()
            if overlaps(start, end):
                continue

            # Guard against matching inside longer digit codes (like batch numbers/barcodes)
            if start > 0 and cleaned[start - 1].isdigit():
                continue
            if end < len(cleaned) and cleaned[end].isdigit():
                continue

            raw_match = match.group(0).strip()
            parsed_date: date | None = None
            precision = "day"
            ambiguous = False

            try:
                if kind == "ymd":
                    year = _normalize_year(match.group(1))
                    month = int(match.group(2))
                    day = int(match.group(3))
                    if year and 1 <= month <= 12:
                        parsed_date = date(year, month, day)

                elif kind == "dmy_text":
                    day = int(match.group(1))
                    month = MONTH_MAP.get(match.group(2).upper())
                    year = _normalize_year(match.group(3))
                    if year and month:
                        parsed_date = date(year, month, day)

                elif kind == "mdy_text":
                    month = MONTH_MAP.get(match.group(1).upper())
                    day = int(match.group(2))
                    year = _normalize_year(match.group(3))
                    if year and month:
                        parsed_date = date(year, month, day)

                elif kind == "dmy_num":
                    a, b = int(match.group(1)), int(match.group(2))
                    year = _normalize_year(match.group(3))
                    if not year:
                        continue
                    if 1 <= a <= 31 and 1 <= b <= 12:
                        parsed_date = date(year, b, a)
                        if a <= 12 and b <= 12 and a != b:
                            ambiguous = True
                    elif 1 <= a <= 12 and 13 <= b <= 31:
                        # Clearly MM/DD/YYYY
                        parsed_date = date(year, a, b)
                    else:
                        continue

                elif kind == "my_text":
                    month = MONTH_MAP.get(match.group(1).upper())
                    year = _normalize_year(match.group(2))
                    if year and month:
                        parsed_date = date(year, month, _last_day_of_month(year, month))
                        precision = "month"

                elif kind == "my_num":
                    # Avoid matching small ratios like "1/2" or "20/25"
                    month = int(match.group(1))
                    year_raw = match.group(2)
                    if len(year_raw) == 2 and month < 1:
                        continue
                    if len(year_raw) == 2:
                        yr_num = int(year_raw)
                        # Require realistic packaging years (2015–2040) for bare MM/YY
                        if not (15 <= yr_num <= 40):
                            continue
                    year = _normalize_year(year_raw)
                    if year and 1 <= month <= 12:
                        parsed_date = date(year, month, _last_day_of_month(year, month))
                        precision = "month"
            except ValueError:
                parsed_date = None

            if parsed_date is not None:
                occupied_spans.append((start, end))
                found.append(
                    {
                        "iso": parsed_date.isoformat(),
                        "raw": raw_match,
                        "precision": precision,
                        "ambiguous": ambiguous,
                        "start": start,
                        "end": end,
                        "line": line.strip(),
                    }
                )

    found.sort(key=lambda item: item["start"])
    return found


def _classify_label_before_pos(line: str, pos: int) -> str | None:
    """Inspect text immediately preceding a date on the same line for MFG/EXP/BB keywords."""
    prefix = line[:pos]
    hits: list[tuple[int, str]] = []

    for m in MFG_KEYWORD_RE.finditer(prefix):
        hits.append((m.end(), "mfg"))
    for m in EXP_KEYWORD_RE.finditer(prefix):
        hits.append((m.end(), "exp"))
    for m in BB_KEYWORD_RE.finditer(prefix):
        hits.append((m.end(), "best_before"))

    if not hits:
        return None

    hits.sort(key=lambda h: h[0])
    # Pick the keyword closest to the date
    return hits[-1][1]


def _classify_line_keyword(line: str) -> str | None:
    """Determine if a line carries a standalone MFG, EXP, or Best Before keyword."""
    if MFG_KEYWORD_RE.search(line) and not (EXP_KEYWORD_RE.search(line) or BB_KEYWORD_RE.search(line)):
        return "mfg"
    if EXP_KEYWORD_RE.search(line) and not MFG_KEYWORD_RE.search(line):
        return "exp"
    if BB_KEYWORD_RE.search(line) and not MFG_KEYWORD_RE.search(line):
        return "best_before"
    return None


def _suggest_category(raw_text: str) -> str:
    """Return a gentle category suggestion based on keywords, or empty string."""
    lower = raw_text.lower()
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(kw)}\b", lower) for kw in keywords):
            return category
    return ""


def _extract_product_name(lines: list[str]) -> str:
    """Pick the best likely product name from upper OCR lines, skipping label metadata."""
    candidates: list[tuple[float, str]] = []

    for idx, line in enumerate(lines[:10]):
        cleaned = re.sub(r"\s+", " ", line).strip(" |-_:;.,/\\")
        if len(cleaned) < 3 or len(cleaned) > 65:
            continue
        if NON_NAME_LINE_RE.search(cleaned):
            continue
        # Skip lines containing parsed dates
        if _extract_dates_from_line(cleaned):
            continue

        letters = sum(1 for ch in cleaned if ch.isalpha())
        digits = sum(1 for ch in cleaned if ch.isdigit())
        if letters < 3 or (digits / max(len(cleaned), 1)) > 0.25:
            continue
        if (letters / max(len(cleaned.replace(" ", "")), 1)) < 0.6:
            continue

        # Score favors earlier lines and clean alphabetic strings of reasonable length
        position_bonus = max(0, 10 - idx) * 1.5
        length_bonus = 6 if 5 <= len(cleaned) <= 38 else 2
        candidates.append((position_bonus + length_bonus + (letters * 0.05), cleaned))

    if not candidates:
        return ""
    candidates.sort(key=lambda c: c[0], reverse=True)
    return candidates[0][1]


def parse_label_text(raw_text: str, mean_confidence: float = 0.0) -> dict[str, Any]:
    """
    Parse OCR text into structured product fields, warnings, and candidates.

    Safety guarantees:
    - Never assigns an MFG-labeled date as expiry_date.
    - Never invents missing dates.
    - Explicitly flags ambiguous dates (e.g., 04/07/2027) and month-only dates.
    - Explicitly flags expiry_date < mfg_date conflicts.
    """
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    warnings: list[str] = []

    mfg_candidates: list[dict[str, Any]] = []
    exp_candidates: list[dict[str, Any]] = []
    bb_date_candidates: list[dict[str, Any]] = []
    unlabeled_candidates: list[dict[str, Any]] = []
    all_candidates: list[dict[str, Any]] = []
    seen_iso_role: set[tuple[str, str]] = set()

    # Check for relative Best Before phrases (e.g., "Best before 12 months from packaging")
    best_before_phrase = ""
    relative_bb_info: tuple[int, str] | None = None
    for line in lines:
        rel_match = RELATIVE_BB_RE.search(line)
        if rel_match and not best_before_phrase:
            amount = int(rel_match.group(1))
            unit = rel_match.group(2).lower()
            best_before_phrase = re.sub(r"\s+", " ", rel_match.group(0)).strip()
            relative_bb_info = (amount, unit)
            break

    # Extract & classify dates line by line
    for idx, line in enumerate(lines):
        dates_in_line = _extract_dates_from_line(line)
        if not dates_in_line:
            continue

        for d in dates_in_line:
            role = _classify_label_before_pos(line, d["start"])

            # If no keyword precedes the date on this line, check the line above (common stacked layout)
            if role is None and idx > 0:
                prev_line = lines[idx - 1]
                if not _extract_dates_from_line(prev_line):
                    role = _classify_line_keyword(prev_line)

            # Still unlabeled? Check trailing keyword after date only if sole date on line
            if role is None and len(dates_in_line) == 1:
                suffix = line[d["end"]:]
                if EXP_KEYWORD_RE.search(suffix):
                    role = "exp"
                elif BB_KEYWORD_RE.search(suffix):
                    role = "best_before"
                elif MFG_KEYWORD_RE.search(suffix):
                    role = "mfg"

            entry = {
                "iso": d["iso"],
                "raw": d["raw"],
                "precision": d["precision"],
                "ambiguous": d["ambiguous"],
                "role": role or "unknown",
                "line": line,
            }

            key = (entry["iso"], entry["role"])
            if key not in seen_iso_role:
                seen_iso_role.add(key)
                all_candidates.append(entry)

            if role == "mfg":
                mfg_candidates.append(entry)
            elif role == "exp":
                exp_candidates.append(entry)
            elif role == "best_before":
                bb_date_candidates.append(entry)
            else:
                unlabeled_candidates.append(entry)

    # Select MFG date (do not invent if missing)
    mfg_selected = mfg_candidates[0] if mfg_candidates else None
    if len({c["iso"] for c in mfg_candidates}) > 1:
        warnings.append("Multiple manufacturing dates were detected. Please verify MFG Date.")

    # Select Expiry date — strictly NEVER from MFG candidates
    expiry_selected: dict[str, Any] | None = None
    expiry_source = "none"
    derived_from_relative = False

    if exp_candidates:
        expiry_selected = exp_candidates[0]
        expiry_source = "exp"
        if len({c["iso"] for c in exp_candidates}) > 1:
            warnings.append("Multiple expiry dates were detected. Please choose the correct one below.")
    elif bb_date_candidates:
        expiry_selected = bb_date_candidates[0]
        expiry_source = "best_before"
        if not best_before_phrase:
            best_before_phrase = f"Best before {expiry_selected['raw']}"
        warnings.append(
            f"Expiry date was populated from a 'Best Before' label ({expiry_selected['raw']}). Please verify."
        )
    elif relative_bb_info and mfg_selected:
        amount, unit = relative_bb_info
        try:
            mfg_dt = date.fromisoformat(mfg_selected["iso"])
            if unit.startswith("day"):
                est = mfg_dt + timedelta(days=amount)
            elif unit.startswith("year") or unit.startswith("yr"):
                est = _add_months(mfg_dt, amount * 12)
            else:
                est = _add_months(mfg_dt, amount)
            expiry_selected = {
                "iso": est.isoformat(),
                "raw": f"Estimated from {best_before_phrase}",
                "precision": mfg_selected["precision"],
                "ambiguous": True,
                "role": "estimated",
            }
            expiry_source = "calculated_best_before"
            derived_from_relative = True
            warnings.append(
                f"Estimated expiry date from MFG ({mfg_selected['iso']}) + '{best_before_phrase}'. Please verify carefully before saving."
            )
        except ValueError:
            pass

    # If a month-only MFG date was used, adjust MFG iso cleanly to 1st of month so date inputs are valid
    mfg_iso = None
    if mfg_selected:
        if mfg_selected["precision"] == "month":
            dt = date.fromisoformat(mfg_selected["iso"])
            mfg_iso = date(dt.year, dt.month, 1).isoformat()
            warnings.append(
                f"MFG date '{mfg_selected['raw']}' shows month/year only — set to the 1st of the month. Please adjust if needed."
            )
        else:
            mfg_iso = mfg_selected["iso"]
        if mfg_selected["ambiguous"]:
            warnings.append(
                f"MFG date '{mfg_selected['raw']}' is ambiguous (DD/MM vs MM/DD). Please verify."
            )

    expiry_iso = expiry_selected["iso"] if expiry_selected else None

    if expiry_selected:
        if expiry_selected["precision"] == "month":
            warnings.append(
                f"Expiry date '{expiry_selected['raw']}' shows month/year only — set to the last day of that month. Please confirm the exact date."
            )
        if expiry_selected["ambiguous"] and not derived_from_relative:
            warnings.append(
                f"Expiry date '{expiry_selected['raw']}' is ambiguous (DD/MM vs MM/DD). Please verify before saving."
            )
    else:
        if unlabeled_candidates:
            warnings.append(
                "No clearly labeled Expiry Date (EXP / Best Before) was found. "
                "Detected unlabeled date(s) are shown below — click one or enter the expiry date manually."
            )
        elif best_before_phrase:
            warnings.append(
                f"Detected '{best_before_phrase}', but no manufacturing or expiry date was found. Please enter the expiry date manually."
            )
        else:
            warnings.append("No expiry date was detected in this image. Please enter it manually.")

    # Cross-validate MFG vs Expiry ordering
    date_conflict = False
    if mfg_iso and expiry_iso:
        try:
            if date.fromisoformat(expiry_iso) < date.fromisoformat(mfg_iso):
                date_conflict = True
                warnings.append(
                    "Detected expiry date is earlier than the manufacturing date. "
                    "Please check both dates carefully before saving."
                )
        except ValueError:
            pass

    # Confidence grading
    if not expiry_iso:
        confidence = "none"
    elif date_conflict or derived_from_relative or expiry_selected.get("ambiguous") or expiry_selected.get("precision") == "month" or mean_confidence < 60:
        confidence = "low"
    elif expiry_source == "exp" and mean_confidence >= 75:
        confidence = "high"
    else:
        confidence = "medium"

    if mean_confidence > 0 and mean_confidence < 55:
        warnings.append(
            "OCR text confidence is low (blurry, angled, or low-contrast image). Double-check every field."
        )

    # Deduplicate warnings while preserving order
    unique_warnings = list(dict.fromkeys(warnings))

    product_name = _extract_product_name(lines)
    suggested_category = _suggest_category(raw_text)

    # Deduplicate candidate list by (iso, role) and cap length
    candidate_list = []
    seen_pairs = set()
    for c in all_candidates:
        pair = (c["iso"], c["role"])
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            candidate_list.append(
                {
                    "iso": c["iso"],
                    "raw": c["raw"],
                    "role": c["role"],
                    "precision": c["precision"],
                    "ambiguous": c["ambiguous"],
                }
            )

    return {
        "product_name": product_name,
        "suggested_category": suggested_category,
        "mfg_date": mfg_iso,
        "expiry_date": expiry_iso,
        "expiry_source": expiry_source,
        "best_before": best_before_phrase,
        "confidence": confidence,
        "ocr_confidence": mean_confidence,
        "warnings": unique_warnings,
        "candidate_dates": candidate_list[:12],
        "raw_text": raw_text,
    }


# ---------------------------------------------------------------------------
# End-to-End Scanner Entrypoint
# ---------------------------------------------------------------------------

def _score_scan_result(parsed: dict[str, Any]) -> tuple[int, int, int, float]:
    """Rank preprocessing passes so the most informative extraction wins."""
    has_exp = 1 if parsed.get("expiry_date") and parsed.get("expiry_source") in {"exp", "best_before"} else 0
    has_mfg = 1 if parsed.get("mfg_date") else 0
    num_dates = len(parsed.get("candidate_dates", []))
    conf = float(parsed.get("ocr_confidence", 0.0))
    return (has_exp, has_mfg, num_dates, conf)


def scan_product_image(file_bytes: bytes, filename: str) -> dict[str, Any]:
    """
    Validate an uploaded image, preprocess with OpenCV, run Tesseract OCR,
    and return structured date/name extraction results.
    """
    status = get_ocr_status()
    if not status["available"]:
        raise RuntimeError(status["message"])

    img_rgb = load_and_validate_image(file_bytes, filename)
    variants = build_preprocessed_variants(img_rgb)

    best_parsed: dict[str, Any] | None = None
    best_score = (-1, -1, -1, -1.0)
    best_variant = "contrast"

    for variant_name, processed in variants:
        try:
            raw_text, mean_conf = _run_tesseract(processed, psm=6)
        except Exception as exc:
            if variant_name == "contrast":
                raise RuntimeError(f"OCR processing failed: {exc}")
            continue

        # Fallback to sparse-text mode when standard block mode returns almost nothing
        if len(raw_text.strip()) < 10:
            try:
                sparse_text, sparse_conf = _run_tesseract(processed, psm=11)
                if len(sparse_text.strip()) > len(raw_text.strip()):
                    raw_text, mean_conf = sparse_text, sparse_conf
            except Exception:
                pass

        parsed = parse_label_text(raw_text, mean_conf)
        score = _score_scan_result(parsed)

        if score > best_score:
            best_score = score
            best_parsed = parsed
            best_variant = variant_name

        # Short-circuit early when we already have a confident EXP extraction
        if parsed["confidence"] == "high" and parsed["expiry_date"] and (parsed["mfg_date"] or len(parsed["candidate_dates"]) >= 1):
            break

    if best_parsed is None:
        return parse_label_text("", 0.0) | {"preprocess_used": best_variant}

    best_parsed["preprocess_used"] = best_variant
    return best_parsed
