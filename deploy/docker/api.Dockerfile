# Makenna API (FastAPI) image. Build context = repository root:
#   docker build -f deploy/docker/api.Dockerfile -t makenna-api:0.3 .
# No secrets are baked in: all settings come from the runtime environment (env file you create).
FROM python:3.14.4-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Seoul PYTHONPATH=/app/backend MAKENNA_CHROMIUM=/usr/bin/chromium
WORKDIR /app

# Headless Chromium + Korean fonts: publication PDF and the A4 one-page check (docs/05, docs/19)
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY backend/makenna ./backend/makenna
# publishing.py renders reports with the mockup CSS
COPY frontend/app/globals.css ./frontend/app/globals.css

# Non-root; /data holds the users file (rewritten on password change) and stored objects.
RUN useradd --uid 10001 --home-dir /app --shell /usr/sbin/nologin makenna \
 && mkdir -p /data/secrets /data/objects \
 && chown -R makenna:makenna /data && chmod 700 /data/secrets
USER makenna
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "makenna.api.app:create_app", "--factory", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8000"]
