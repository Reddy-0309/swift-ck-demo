# Both demo hosts. Never part of a production deployment.
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
FROM ${PYTHON_IMAGE}
RUN pip install --no-cache-dir cryptography==51.0.1
RUN useradd --system --uid 10001 --no-create-home host
WORKDIR /srv
ENV PYTHONPATH=/srv/shared PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY shared ./shared
COPY bank ./bank
COPY portal ./portal
USER 10001
EXPOSE 8090
HEALTHCHECK --interval=10s --timeout=5s --start-period=5s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8090/settings', timeout=4)"]
CMD ["python", "bank/app.py"]
