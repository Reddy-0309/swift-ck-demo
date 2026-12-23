ARG NODE_IMAGE=node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400
FROM ${NODE_IMAGE} AS build
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine@sha256:0c79d56aee561a1d81c63f00eee5fb5fe29279560cdc55e91425133104c7fbe6
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /srv/dist /usr/share/nginx/html
# API_UPSTREAM: host:port of the API. STORAGE_ORIGIN: where browsers send uploads.
ENV API_UPSTREAM=api:8000 STORAGE_ORIGIN=""
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
