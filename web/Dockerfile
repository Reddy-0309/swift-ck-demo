ARG NODE_IMAGE=node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400
FROM ${NODE_IMAGE} AS build
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.30-alpine-slim@sha256:2192246648c6f5e77d39051cc572201eca0eb006a4bad0347eeab4768415b682
# Security fixes that are newer than the image above.
RUN apk upgrade --no-cache
COPY nginx.main.conf /etc/nginx/nginx.conf
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /srv/dist /usr/share/nginx/html
# API_UPSTREAM: host:port of the API. STORAGE_ORIGIN: where browsers send uploads.
# CONTENT_ORIGINS: the origins of uploaded packages, for example https://*.content-example.com.
ENV API_UPSTREAM=api:8000 STORAGE_ORIGIN="" CONTENT_ORIGINS=""
# The start script writes the site configuration here, so the image also works read-only.
ENV NGINX_ENVSUBST_OUTPUT_DIR=/tmp/conf.d
ENTRYPOINT ["sh", "-c", "mkdir -p /tmp/conf.d && exec /docker-entrypoint.sh \"$@\"", "--"]
CMD ["nginx", "-g", "daemon off;"]
USER nginx
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
