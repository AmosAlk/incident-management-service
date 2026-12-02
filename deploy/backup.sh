#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

ENV_FILE="${DEPLOY_ENV_FILE:-.env.production}"
PROJECT="${DEPLOY_PROJECT:-incident-production}"

umask 077

mkdir -p backups

destination=$(mktemp -d \
    "backups/backup-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")

trap 'rm -rf -- "$destination"' EXIT

compose=(
    docker compose
    --env-file "$ENV_FILE"
    -p "$PROJECT"
    -f compose.yaml
    -f compose.production.yaml
)

echo "Backing up application database..." >&2

"${compose[@]}" exec -T db sh -c \
    'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    > "$destination/application.dump"

echo "Backing up Keycloak database..." >&2

"${compose[@]}" exec -T keycloak-db sh -c \
    'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    > "$destination/keycloak.dump"

test -s "$destination/application.dump"
test -s "$destination/keycloak.dump"

(
    cd "$destination"
    sha256sum application.dump keycloak.dump > SHA256SUMS
)

trap - EXIT

echo "Backup completed successfully." >&2
echo "$destination"