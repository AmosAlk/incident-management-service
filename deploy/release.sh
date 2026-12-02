#!/usr/bin/env bash

set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 <image-reference> [--local]"
    exit 1
fi

export APP_IMAGE="$1"
MODE="${2:---pull}"

if [[ "$MODE" != "--local" && "$MODE" != "--pull" ]]; then
    echo "Invalid deployment mode: $MODE"
    exit 1
fi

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

echo "Deploying $APP_IMAGE"

echo "Validating configuration..."
"${compose[@]}" config --quiet

if [[ "$MODE" == "--local" ]]; then
    docker image inspect "$APP_IMAGE" > /dev/null
else
    echo "Pulling application image..."
    "${compose[@]}" pull api
fi

echo "Starting infrastructure..."
"${compose[@]}" up -d --wait --wait-timeout 180 \
    db rabbitmq keycloak-db keycloak jaeger

echo "Stopping existing application processes..."
"${compose[@]}" stop api worker

echo "Applying database migrations..."
"${compose[@]}" run --rm --no-deps --pull never migrate

echo "Starting API and worker..."
"${compose[@]}" up -d --no-deps --pull never \
    --wait --wait-timeout 120 api worker

echo "Starting reverse proxy..."
"${compose[@]}" up -d --no-deps \
    --wait --wait-timeout 60 caddy

echo "Verifying deployment..."
bash deploy/verify.sh

echo "Deployment successful: $APP_IMAGE"