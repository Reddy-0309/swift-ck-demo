#!/bin/sh
# Follows docs/DEPLOYMENT.md from nothing, with the production images and settings, on this computer:
#
#   sh infra/deploy/try.sh
#
# The database, storage and mail are stand-ins with TLS, and the certificates come from an authority made
# here. It works in a temporary folder and removes everything at the end.
set -eu
repo=$(cd "$(dirname "$0")/../.." && pwd)
export SWIFT_RELEASE="${SWIFT_RELEASE:-trial}" TRY_PORT="${TRY_PORT:-8443}"
place=$(mktemp -d)
mkdir "$place/infra"
cp -r "$repo/infra/deploy" "$repo/infra/postgres" "$place/infra"
cd "$place/infra/deploy"
chmod 755 "$place" "$place/infra"
compose() { docker compose -p swift-trial -f compose.yml -f try/standins.yml "$@"; }
finish() {
  code=$?
  [ $code = 0 ] || compose logs --tail 40 api worker content edge web migrate || true
  compose --profile tools down -v > /dev/null 2>&1 || true
  rm -rf "$place"
  exit $code
}
trap finish EXIT
say() { echo "== $*"; }
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  WRONG: $1: expected $2, got $3"; exit 1; fi; }
random() { python3 -c 'import secrets; print(secrets.token_urlsafe(24))'; }

say "1. Images"
for image in api worker content; do
  docker image inspect "swift-$image:$SWIFT_RELEASE" > /dev/null 2>&1 ||
    docker build -q --target "$image" -t "swift-$image:$SWIFT_RELEASE" "$repo/api"
done
docker image inspect "swift-web:$SWIFT_RELEASE" > /dev/null 2>&1 ||
  docker build -q -t "swift-web:$SWIFT_RELEASE" "$repo/web"

say "2. Stand-ins for the hosting account"
mkdir trial certificates
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=Trial authority" -addext keyUsage=critical,keyCertSign \
  -keyout trial/ca.key -out trial/ca.pem 2> /dev/null
certificate() { # file, then the names
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$2" -keyout "$1.key" -out "$1.csr" 2> /dev/null
  printf 'subjectAltName=%s\nextendedKeyUsage=serverAuth\nauthorityKeyIdentifier=keyid\n' "$3" > "$1.ext"
  openssl x509 -req -in "$1.csr" -CA trial/ca.pem -CAkey trial/ca.key -CAcreateserial -days 2 -extfile "$1.ext" \
    -out "$1.pem" 2> /dev/null
  chmod 644 "$1.key"
}
certificate trial/services db.swift.test "DNS:db.swift.test,DNS:s3.swift.test,DNS:smtp.swift.test"
certificate certificates/app learn.swift.test "DNS:learn.swift.test,DNS:*.learn.swift.test"
certificate certificates/content content-swift.test "DNS:*.content-swift.test"
cat > .env <<SETTINGS
APP_HOST=learn.swift.test
PORTAL_DOMAIN=learn.swift.test
CONTENT_DOMAIN=content-swift.test
STORAGE_ORIGIN=https://s3.swift.test
SETTINGS

say "3. Settings"
for f in env/*.example; do
  sed -e 's/example-content\.com/content-swift.test/; s/learn\.example\.com/learn.swift.test/g' \
    -e 's/db\.example\.com/db.swift.test/; s/smtp\.example\.com/smtp.swift.test/; s/SMTP_PORT=587/SMTP_PORT=1025/' "$f" > "${f%.example}"
done
owner=$(random) app=$(random) worker=$(random) content=$(random) portfolio=$(random)
sed -i "s/swift_owner:PASSWORD/swift_owner:$owner/; s/swift_app:PASSWORD/swift_app:$app/
  s/swift_worker:PASSWORD/swift_worker:$worker/; s/swift_content:PASSWORD/swift_content:$content/
  s/swift_portfolio:PASSWORD/swift_portfolio:$portfolio/" env/*.env
echo "SCK_S3_ENDPOINT=https://s3.swift.test" | tee -a env/common.env >> env/content.env
if compose run --rm -T --no-deps cli check-config 2> refused.txt; then exit 1; fi
check "it refuses to start without secrets" 1 "$(grep -c 'SCK_JWT_SECRET is not set' refused.txt)"
docker run --rm "swift-api:$SWIFT_RELEASE" python -m app.cli gen-secrets | grep '^SCK_' > env/secrets.env
cat >> env/secrets.env <<SETTINGS
SCK_S3_ACCESS_KEY=trial-platform
SCK_S3_SECRET_KEY=trial-platform-secret
SCK_SMTP_USER=swift
SCK_SMTP_PASSWORD=$(random)
SETTINGS
sed -i 's/ACCESS_KEY=$/ACCESS_KEY=trial-content/; s/SECRET_KEY=$/SECRET_KEY=trial-content-secret/' env/content.env
compose run --rm -T --no-deps cli check-config

say "4. Database"
compose up -d --wait db storage storage-tls mail 2> /dev/null
compose exec -T -e SWIFT_OWNER_PASSWORD="$owner" -e SWIFT_APP_PASSWORD="$app" -e SWIFT_WORKER_PASSWORD="$worker" \
  -e SWIFT_CONTENT_PASSWORD="$content" -e SWIFT_PORTFOLIO_PASSWORD="$portfolio" db sh /roles/01-roles.sh > /dev/null
compose run --rm -T migrate 2> /dev/null

say "5. Start"
compose up -d --wait --wait-timeout 180 2> /dev/null

say "6. First people"
compose run --rm -T cli create-tenant swift "Swift Solution" 2> /dev/null
compose run --rm -T cli create-tenant acme "Acme" 2> /dev/null
compose run --rm -T cli create-admin acme first.admin "First Admin" --email first@acme.test 2> /dev/null
code=$(compose run --rm -T cli create-admin swift first.admin "First Admin" 2> /dev/null | sed -n 's/^One-time code.*: //p')

say "7. Check"
visit() { # host, path, and more for curl
  host=$1 path=$2
  shift 2
  curl -sS --noproxy '*' --cacert trial/ca.pem --resolve "$host:$TRY_PORT:127.0.0.1" "$@" "https://$host:$TRY_PORT$path"
}
status() { visit "$@" -o /dev/null -w '%{http_code}'; }
check "the app opens" 200 "$(status learn.swift.test /)"
check "a client address opens" 200 "$(status acme.learn.swift.test /)"
check "the API is ready" 200 "$(status learn.swift.test /api/health/ready)"
check "the content gateway answers on its own domain" 401 "$(status abc.content-swift.test /launch)"
check "the content gateway is not on the app's address" 1 "$(visit learn.swift.test /launch | grep -c '<div id="root">')"
check "the API description is not public" 404 "$(status learn.swift.test /api/openapi.json)"
check "metrics are not public" 0 "$(visit learn.swift.test /metrics | grep -c swift_http)"
check "sign-in needs a known origin" 403 "$(status learn.swift.test /api/auth/login -H 'Content-Type: application/json' \
  -d '{"org":"swift","login":"first.admin","password":"x"}')"
password=$(random)
check "the first administrator activates the account and must add a second factor" mfa_enrol "$(
  visit learn.swift.test /api/auth/activate -H 'Origin: https://learn.swift.test' -H 'Content-Type: application/json' \
    -d "{\"org\":\"swift\",\"login\":\"first.admin\",\"code\":\"$code\",\"password\":\"$password\"}" > /dev/null
  visit learn.swift.test /api/auth/login -H 'Origin: https://learn.swift.test' -H 'Content-Type: application/json' \
    -d "{\"org\":\"swift\",\"login\":\"first.admin\",\"password\":\"$password\"}" | sed 's/.*"step":"\([a-z_]*\)".*/\1/')"
if compose run --rm -T cli seed-demo > /dev/null 2>&1; then exit 1; fi
echo "  ok: demo data is refused"
compose run --rm -T cli audit-verify 2> /dev/null
sleep 5
check "the invitation arrived by mail" 1 "$(compose exec -T mail wget -qO- http://127.0.0.1:8025/api/v1/messages | grep -c first@acme.test)"
echo "The installation works."
