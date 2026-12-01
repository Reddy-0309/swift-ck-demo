# ---- web build
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- runtime: one image serves the API and the built web app
FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SCK_FRONTEND_DIST=/app/web/dist SCK_STORAGE_DIR=/data/storage
WORKDIR /app/api
# OCR engine for scanned sources, and ffmpeg for narration audio.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
       tesseract-ocr-kan tesseract-ocr-hin ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY api/pyproject.toml ./
COPY api/app ./app
COPY api/migrations ./migrations
COPY api/alembic.ini ./
RUN pip install --no-cache-dir . && useradd --create-home --uid 10001 sck \
    && mkdir -p /data/storage && chown -R sck /data
COPY --from=web /web/dist /app/web/dist
COPY docker/entrypoint.sh /entrypoint.sh
USER sck
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
ENTRYPOINT ["/entrypoint.sh"]
