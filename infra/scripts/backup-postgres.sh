#!/usr/bin/env bash
set -Eeuo pipefail

umask 077

readonly PROJECT_DIR="/opt/edabalans"
readonly S3_ENV_FILE="/root/.config/edabalans/s3.env"
readonly BACKUP_DIR="/var/backups/edabalans"
readonly BACKUP_BUCKET="edabalans-postgres-backups-ajessi9majsb7glatojn"
readonly DATABASES=("edabalans" "nocodb_meta")

set -a
# shellcheck disable=SC1091
source "${PROJECT_DIR}/.env"
# shellcheck disable=SC1091
source "${S3_ENV_FILE}"
set +a

export AWS_ACCESS_KEY_ID="${S3_ACCESS_KEY_ID}"
export AWS_SECRET_ACCESS_KEY="${S3_SECRET_ACCESS_KEY}"
export AWS_DEFAULT_REGION="${S3_REGION}"

install -d -m 700 "${BACKUP_DIR}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
point="${EDABALANS_BACKUP_POINT:-}"
if [[ -n "$point" && ! "$point" =~ ^server-points/(daily|weekly)/[0-9]{8}T[0-9]{6}Z$ ]]; then
    echo "Invalid backup point prefix" >&2
    exit 2
fi
created_files=()

cleanup() {
    if ((${#created_files[@]} > 0)); then
        rm -f -- "${created_files[@]}"
    fi
}
trap cleanup EXIT

cd "${PROJECT_DIR}"

upload_backup() {
    local prefix="$1" backup_name="$2" file
    local -a storage_class=()
    if [[ -n "$point" ]]; then
        prefix="$point/$prefix"
        storage_class=(--storage-class STANDARD_IA)
    fi
    (
        cd "${BACKUP_DIR}"
        sha256sum "${backup_name}" > "${backup_name}.sha256"
    )
    for file in "${backup_name}" "${backup_name}.sha256"; do
        docker run --rm \
            -e AWS_ACCESS_KEY_ID \
            -e AWS_SECRET_ACCESS_KEY \
            -e AWS_DEFAULT_REGION \
            -v "${BACKUP_DIR}:/backup:ro" \
            amazon/aws-cli:latest \
            --endpoint-url "${S3_ENDPOINT}" \
            s3 cp "/backup/${file}" "s3://${BACKUP_BUCKET}/${prefix}/${file}" \
            --only-show-errors "${storage_class[@]}"
    done
    echo "Backup uploaded: s3://${BACKUP_BUCKET}/${prefix}/${backup_name}"
}

for database in "${DATABASES[@]}"; do
    backup_name="${database}-${timestamp}.dump"
    backup_path="${BACKUP_DIR}/${backup_name}"
    checksum_path="${backup_path}.sha256"
    created_files+=("${backup_path}" "${checksum_path}")

    docker compose exec -T postgres \
        pg_dump --username "${POSTGRES_USER}" --dbname "${database}" --format custom \
        > "${backup_path}"

    test -s "${backup_path}"
    upload_backup postgres "${backup_name}"
done

backend_snapshot="$(docker compose exec -T backend sh -c 'if test -f /app/backend/app/timeboard_snapshot.py; then echo yes; fi')"
if [[ "${backend_snapshot}" == yes ]]; then
    backup_name="timeboard-${timestamp}.sqlite3"
    backup_path="${BACKUP_DIR}/${backup_name}"
    created_files+=("${backup_path}" "${backup_path}.sha256")
    docker compose exec -T backend python -m app.timeboard_snapshot > "${backup_path}"
    if [[ -s "${backup_path}" ]]; then
        upload_backup postgres/timeboard "${backup_name}"
    elif [[ -n "$point" ]]; then
        echo "POINT_EMPTY timeboard"
    fi
fi

# Only derived client-share snapshots. The original diary bind remains read-only
# and is intentionally outside this backup route. The app CLI locks publishers.
backend_shares="$(docker compose exec -T backend sh -c 'if test -f /app/backend/app/client_diary_share_store.py; then echo yes; fi')"
if [[ "${backend_shares}" == yes ]]; then
    backup_name="client-diary-shares-${timestamp}.tar"
    backup_path="${BACKUP_DIR}/${backup_name}"
    created_files+=("${backup_path}" "${backup_path}.sha256")
    docker compose exec -T backend python -m app.client_diary_share_store backup > "${backup_path}"
    test -s "${backup_path}"
    upload_backup client-diary-shares "${backup_name}"
fi
