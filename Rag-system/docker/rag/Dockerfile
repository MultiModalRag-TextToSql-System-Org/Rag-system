FROM ghcr.io/astral-sh/uv:0.6.14-python3.11-bookworm

WORKDIR /app

# ---------- Python / UV environment ----------
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_HTTP_TIMEOUT=900 \
    UV_HTTP_RETRIES=10 \
    UV_CONCURRENT_DOWNLOADS=1 \
    UV_CONCURRENT_BUILDS=1

# ---------- System dependencies ----------
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    pkg-config \
    libjpeg-dev \
    gcc \
    python3-dev \
    libxml2-dev \
    libxslt1-dev \
    libffi-dev \
    curl \
    libpq-dev \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# ---------- Python dependencies ----------
COPY src/requirements.txt .

RUN uv pip install --system -r requirements.txt

# ---------- Application code ----------
COPY src/ .

# ---------- Alembic ----------
RUN mkdir -p /app/models/db_schemes/ragsystem/

COPY src/models/db_schemes/ragsystem/alembic.ini.example \
    /app/models/db_schemes/ragsystem/alembic.ini

# ---------- Entrypoint ----------
COPY docker/rag/entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]

CMD ["gunicorn", "main:app", \
     "--worker-class", "uvicorn.workers.UvicornWorker", \
     "--workers", "2", \
     "--bind", "0.0.0.0:8000", \
     "--timeout", "3600", \
     "--graceful-timeout", "30", \
     "--access-logfile", "-"]