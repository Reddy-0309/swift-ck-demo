# Targets: api, content, worker (production) and dev (adds synthetic data for local use).
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

FROM ${PYTHON_IMAGE} AS build
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
RUN pip install --no-cache-dir uv==0.11.32
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
RUN mv app/seed /seed

FROM ${PYTHON_IMAGE} AS base
RUN useradd --system --uid 10001 --no-create-home swift
WORKDIR /srv
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /srv/.venv ./.venv
COPY --from=build /srv/app ./app
USER 10001

FROM base AS api
COPY alembic.ini ./
COPY migrations ./migrations
# Its processes add up their metrics here.
ENV PROMETHEUS_MULTIPROC_DIR=/tmp/metrics
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health/ready', timeout=4)"]
# The app reads X-Forwarded-For itself, using SCK_TRUSTED_PROXY_HOPS, so uvicorn must not.
# Some hosts choose the port, and small ones start faster with one process.
CMD ["sh", "-c", "exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port ${PORT:-8000} \
     --workers ${WEB_CONCURRENCY:-2} --no-proxy-headers --no-server-header --no-access-log"]

FROM base AS content
EXPOSE 8001
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8001/health/live', timeout=4)"]
CMD ["uvicorn", "--factory", "app.content_main:create_app", "--host", "0.0.0.0", "--port", "8001", \
     "--no-proxy-headers", "--no-server-header", "--no-access-log"]

FROM base AS worker
USER 0
# Reads text in scanned pages, one package per language that a client may scan. ffmpeg converts videos.
RUN apt-get update \
  && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-kan tesseract-ocr-hin \
     tesseract-ocr-tam tesseract-ocr-tel ffmpeg \
  && rm -rf /var/lib/apt/lists/* \
  && install -d -o 10001 /work
# Room for the largest video and its copies. Mount a disk here.
ENV TMPDIR=/work
USER 10001
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s CMD ["python", "-m", "app.worker", "--check"]
CMD ["python", "-m", "app.worker"]

FROM api AS dev
COPY --from=build /seed ./app/seed
