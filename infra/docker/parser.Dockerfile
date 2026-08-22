FROM python:3.12-slim

WORKDIR /app

# ghostscript + opencv deps required by camelot
RUN apt-get update && apt-get install -y --no-install-recommends \
        ghostscript libsm6 libxext6 libxrender-dev libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY parsers/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY parsers/ ./parsers/

ENV PYTHONPATH=/app

# Drop to unprivileged user — this container processes untrusted PDF input
RUN useradd -m -u 1000 parser
USER parser

CMD ["python", "-m", "parsers.worker"]
