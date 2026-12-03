# Pomodoro web app for Google Cloud Run.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /srv
RUN useradd --create-home --uid 10001 app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
# Code is owned by root and read-only for the app user, whatever permissions the files had on disk.
RUN chmod -R a+rX,go-w /srv

USER app
EXPOSE 8080

# Update the database schema, then serve the website (Flask) and the Claude connector (/mcp) from one process.
CMD ["sh", "-c", "python -m app.migrate && exec uvicorn --factory app.asgi:make_app --host 0.0.0.0 --port ${PORT} --workers 1 --no-server-header --timeout-graceful-shutdown 10"]
