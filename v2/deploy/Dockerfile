FROM node:22-bookworm-slim AS frontend
WORKDIR /frontend
COPY v2/frontend/package*.json ./
RUN npm ci
COPY v2/frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FREELISTEN_MODE=web FREELISTEN_DATA_DIR=/data FREELISTEN_FRONTEND_DIR=/app/frontend
RUN groupadd --gid 10001 freelisten && useradd --uid 10001 --gid freelisten --no-create-home freelisten \
    && mkdir /data && chown freelisten:freelisten /data
WORKDIR /app
COPY v2/backend/requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY v2/backend/freelisten ./freelisten
COPY --from=frontend /frontend/dist ./frontend
USER freelisten
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/v1/health',timeout=3)"
CMD ["python", "-m", "freelisten", "--mode", "web", "--host", "0.0.0.0", "--port", "8765"]
