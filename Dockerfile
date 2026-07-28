# syntax=docker/dockerfile:1.6
# ─────────────────────────────────────────────────────────────────────────────
#  Ooumph BMS — API Server
#
#  Build : docker build -t ooumph-bms .
#  Run   : docker compose up
# ─────────────────────────────────────────────────────────────────────────────

FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ── System dependencies ────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        tesseract-ocr \
        libgl1 \
        libglib2.0-0 \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── Python deps (cached layer — only rebuilds when requirements.txt changes) ─
COPY requirements.txt .
RUN pip install --upgrade pip \
 && pip install -r requirements.txt

# ── Application source ─────────────────────────────────────────────────────
COPY app/      ./app/
COPY run_api.py .

# ── Persistent runtime dirs (override with volumes in docker-compose) ──────
RUN mkdir -p \
        data \
        outputs \
        chroma_db \
        logs \
        uploads/tenders \
        uploads/transcripts \
        uploads/corrigenda \
        uploads/company_profiles

# ── Non-root user ──────────────────────────────────────────────────────────
RUN addgroup --system bms && adduser --system --ingroup bms bms \
 && chown -R bms:bms /app
USER bms

EXPOSE 8000

# ── Health check ──────────────────────────────────────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# ── Start API server ───────────────────────────────────────────────────────
CMD ["uvicorn", "app.api.server:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--log-level", "info"]
