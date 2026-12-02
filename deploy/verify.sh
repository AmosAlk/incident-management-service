#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

ENV_FILE="${DEPLOY_ENV_FILE:-.env.production}"
PROJECT="${DEPLOY_PROJECT:-incident-production}"

compose=(
    docker compose
    --env-file "$ENV_FILE"
    -p "$PROJECT"
    -f compose.yaml
    -f compose.production.yaml
)

API_HOST=$(
    "${compose[@]}" config --format json |
        python3 -c '
import json
import sys
config = json.load(sys.stdin)
print(config["services"]["caddy"]["environment"]["API_HOST"])
'
)

AUTH_HOST=$(
    "${compose[@]}" config --format json |
        python3 -c '
import json
import sys
config = json.load(sys.stdin)
print(config["services"]["caddy"]["environment"]["AUTH_HOST"])
'
)

TEMP_DIR=$(mktemp -d)
trap 'rm -rf "$TEMP_DIR"' EXIT

curl_options=(
    --fail
    --silent
    --show-error
    --retry 20
    --retry-all-errors
    --retry-delay 2
    --retry-max-time 120
    --max-time 5
)

if [[ "$API_HOST" == *.localhost ]]; then
    echo "Obtaining local TLS certificate authority..."

    for attempt in {1..20}; do
        if "${compose[@]}" cp \
            caddy:/data/caddy/pki/authorities/local/root.crt \
            "$TEMP_DIR/root.crt"; then
            break
        fi

        sleep 2
    done

    test -s "$TEMP_DIR/root.crt"

    curl_options+=(
        --cacert "$TEMP_DIR/root.crt"
        --resolve "$API_HOST:443:127.0.0.1"
        --resolve "$AUTH_HOST:443:127.0.0.1"
    )
fi

echo "Checking application liveness..."
curl "${curl_options[@]}" \
    "https://$API_HOST/api/health/"
echo

echo "Checking database readiness..."
curl "${curl_options[@]}" \
    "https://$API_HOST/api/ready/"
echo

echo "Checking identity provider..."
curl "${curl_options[@]}" \
    "https://$AUTH_HOST/realms/master/.well-known/openid-configuration" \
    > /dev/null

echo "Checking Celery worker..."

for attempt in {1..12}; do
    if "${compose[@]}" exec -T worker \
        celery -A config inspect ping --timeout=5; then
        echo "All deployment checks passed."
        exit 0
    fi

    sleep 5
done

echo "Celery worker did not respond."
exit 1