FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

COPY api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright + Chromium headless for CAMS CAS mailback automation.
# --with-deps installs the OS packages Chromium needs (libnss3, libatk, etc.).
RUN pip install --no-cache-dir playwright \
    && playwright install chromium --with-deps \
    && rm -rf /root/.cache/ms-playwright/ffmpeg*

COPY api/ ./api/
COPY parsers/ ./parsers/
COPY sync/ ./sync/
COPY migrations/ ./migrations/
COPY scripts/ ./scripts/
COPY alembic.ini ./

# PYTHONPATH set so 'from api.x import y' resolves from /app
ENV PYTHONPATH=/app

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
