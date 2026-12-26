# ExpiryEye – Smart Expiry Date Manager (Render Docker Deployment)
# Pin Debian Trixie so apt package names remain stable across rebuilds
FROM python:3.12-slim-trixie

# Prevent Python from writing .pyc files and keep logs unbuffered
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TESSERACT_CMD=/usr/bin/tesseract \
    PORT=10000

WORKDIR /app

# Install Linux Tesseract OCR (with English language data) and minimal runtime
# libraries needed by opencv-python-headless (GLib t64 + OpenMP)
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-eng \
        libglib2.0-0t64 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first for better Docker layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copy application source files
COPY app.py scanner.py ./
COPY templates ./templates
COPY static ./static

# Run Gunicorn bound to Render's PORT environment variable.
# Using 1 worker with 4 threads keeps RAM low on Render's free tier (512 MB)
# and reduces SQLite write contention; timeout 120s accommodates OCR processing.
CMD ["sh", "-c", "exec gunicorn app:app --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 120"]
