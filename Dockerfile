# Stage 1: build the web app.
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: the API, which also serves the built web app. The same image runs the Celery
# workers and the Kafka consumers (see docker-compose.yml).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
# The trained fraud model. Without it payments are scored by the rules alone.
COPY ml/artifacts ./ml/artifacts
COPY --from=web /web/dist ./frontend/dist
# Run as an ordinary user, not root.
RUN useradd --create-home --uid 10001 paystream
USER paystream
EXPOSE 8000
# --no-access-log: PayStream logs requests itself, without query strings, so one-time
# WebSocket tickets stay out of the logs.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
