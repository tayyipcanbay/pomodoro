# Pomodoro web app: the website and the Claude connector (/mcp) in one process.
# Build: docker build -t pomodoro .     Run: see compose.yaml, or docs/self-hosting.md for a real server.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

WORKDIR /srv
RUN useradd --create-home --uid 10001 app

# Every package is pinned with its hash (requirements.txt is a lock file): a tampered download fails the build.
COPY requirements.txt .
RUN pip install --require-hashes --no-deps -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
# Code is owned by root and read-only for the app user, whatever permissions the files had on disk.
RUN chmod -R a+rX,go-w /srv

USER app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz', timeout=2)"

# Update the database schema, then serve the website (Flask) and the Claude connector (/mcp) from one process.
CMD ["sh", "-c", "python -m app.migrate && exec uvicorn --factory app.asgi:make_app --host 0.0.0.0 --port ${PORT} --workers 1 --no-server-header --timeout-graceful-shutdown 10"]
