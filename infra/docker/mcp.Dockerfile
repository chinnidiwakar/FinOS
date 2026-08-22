FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

COPY api/mcp/requirements-server.txt ./requirements-server.txt
COPY api/mcp/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements-server.txt

# Needs the full api/ package — unlike Phase 0's stdio server, this process
# imports api.repos.persons/api.repos.mcp_oauth/api.core.database directly
# (same Postgres as the main api container), so it can't use parser.Dockerfile's
# narrow copy-just-the-worker-package pattern.
COPY api/ ./api/

ENV PYTHONPATH=/app

CMD ["python", "-m", "api.mcp.http_server"]
