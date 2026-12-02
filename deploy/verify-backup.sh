#!/usr/bin/env bash

set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 <backup-directory> [organisation-uuid]"
    exit 1
fi

backup_dir=$(realpath "$1")

echo "Verifying archive checksums..."

(
    cd "$backup_dir"
    sha256sum -c SHA256SUMS
)

password=$(openssl rand -hex 32)

echo "Starting isolated restoration database..."

container=$(docker run -d --rm \
    --network none \
    -e POSTGRES_USER=restore_check \
    -e POSTGRES_PASSWORD="$password" \
    -e POSTGRES_DB=app_restore \
    postgres:17)

trap 'docker rm -fv "$container" > /dev/null 2>&1 || true' EXIT

for attempt in {1..30}; do
    if docker exec "$container" pg_isready \
        -h 127.0.0.1 \
        -U restore_check \
        -d app_restore > /dev/null 2>&1; then
        break
    fi

    sleep 2
done

docker exec "$container" pg_isready \
    -h 127.0.0.1 \
    -U restore_check \
    -d app_restore

docker exec "$container" \
    createdb -U restore_check identity_restore

echo "Restoring application database..."

docker exec -i "$container" pg_restore \
    -U restore_check \
    -d app_restore \
    --no-owner \
    --no-privileges \
    --single-transaction \
    < "$backup_dir/application.dump"

echo "Restoring Keycloak database..."

docker exec -i "$container" pg_restore \
    -U restore_check \
    -d identity_restore \
    --no-owner \
    --no-privileges \
    --single-transaction \
    < "$backup_dir/keycloak.dump"

echo "Checking application records..."

docker exec "$container" psql \
    -U restore_check \
    -d app_restore \
    -v ON_ERROR_STOP=1 \
    -c "SELECT COUNT(*) AS organisations FROM organisations_organisation;" \
    -c "SELECT COUNT(*) AS incidents FROM incidents_incident;" \
    -c "SELECT COUNT(*) AS deliveries FROM incidents_incidentnotificationdelivery;"

echo "Checking Keycloak realms..."

docker exec "$container" psql \
    -U restore_check \
    -d identity_restore \
    -v ON_ERROR_STOP=1 \
    -c "SELECT name FROM realm ORDER BY name;"

if [[ $# -eq 2 ]]; then
    found=$(docker exec -i "$container" psql \
        -X \
        -U restore_check \
        -d app_restore \
        -v ON_ERROR_STOP=1 \
        -v expected_id="$2" \
        -At <<'SQL'
SELECT COUNT(*)
FROM organisations_organisation
WHERE id = :'expected_id'::uuid;
SQL
    )

    if [[ "$found" != "1" ]]; then
        echo "Expected organisation was not restored."
        exit 1
    fi

    echo "Expected organisation successfully restored."
fi

echo "Backup restoration verification successful."