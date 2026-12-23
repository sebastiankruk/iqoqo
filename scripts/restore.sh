#!/bin/bash
# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# iQoQo Disaster Recovery Restore Script
# Usage: ./scripts/restore.sh <archive_tar_gz> [--yes]
#
# Restores:
#   1. PostgreSQL full database dump (including public, auth, social, federation schemas)
#   2. Uploaded assets (covers, gallery, raw_covers, feedback_screenshots)
#   3. Instance cryptographic keys (data/federation_keys with 0700/0600 permissions)

set -euo pipefail

log() {
    local ts
    ts=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    echo "[${ts}] $*"
}

log_err() {
    local ts
    ts=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    echo "[${ts}] $*" >&2
}

# Enforce owner-only permissions for extracted files
umask 077

ARCHIVE_PATH=""
FORCE_YES=false

for arg in "$@"; do
    case "${arg}" in
        --yes|-y)
            FORCE_YES=true
            ;;
        *)
            if [ -z "${ARCHIVE_PATH}" ]; then
                ARCHIVE_PATH="${arg}"
            fi
            ;;
    esac
done

if [ -z "${ARCHIVE_PATH}" ]; then
    log_err "❌ Usage: $0 <path_to_backup_archive.tar.gz> [--yes]"
    exit 1
fi

if [ ! -f "${ARCHIVE_PATH}" ]; then
    log_err "❌ Error: Backup archive not found: ${ARCHIVE_PATH}"
    exit 1
fi

# Load environment configuration if available
ORIG_POSTGRES_USER="${POSTGRES_USER:-}"
ORIG_POSTGRES_DB="${POSTGRES_DB:-}"
if [ -f "$(dirname "$0")/../.env" ]; then
    set -a
    # shellcheck disable=SC1091
    source "$(dirname "$0")/../.env"
    set +a
fi
if [ -n "${ORIG_POSTGRES_USER}" ]; then
    POSTGRES_USER="${ORIG_POSTGRES_USER}"
fi
if [ -n "${ORIG_POSTGRES_DB}" ]; then
    POSTGRES_DB="${ORIG_POSTGRES_DB}"
fi

EFFECTIVE_PG_USER="${POSTGRES_USER:-iqoqo}"
EFFECTIVE_PG_DB="${POSTGRES_DB:-iqoqo}"
CURRENT_ENV="${FLASK_ENV:-${APP_ENV:-development}}"

if [[ ! "${EFFECTIVE_PG_USER}" =~ ^[A-Za-z_][A-Za-z0-9_.-]*$ ]]; then
    log_err "❌ Error: Invalid POSTGRES_USER '${EFFECTIVE_PG_USER}'. Aborting restore."
    exit 1
fi

validate_tar_archive() {
    local archive_file="$1"
    local entry=""
    while IFS= read -r entry; do
        [ -z "${entry}" ] && continue
        if [[ "${entry}" == /* ]] || [[ "${entry}" == ".." ]] || [[ "${entry}" == ../* ]] || [[ "${entry}" == */../* ]] || [[ "${entry}" == */.. ]]; then
            log_err "❌ Error: Unsafe path entry '${entry}' in archive ${archive_file}. Aborting restore."
            exit 1
        fi
    done < <(tar -tzf "${archive_file}")

    local listing_line=""
    while IFS= read -r listing_line; do
        [ -z "${listing_line}" ] && continue
        case "${listing_line}" in
            l*|h*)
                log_err "❌ Error: Unsafe link entry in archive ${archive_file}: ${listing_line}. Aborting restore."
                exit 1
                ;;
        esac
    done < <(tar -tvzf "${archive_file}")
}

# Production operational guard (non-bypassable: --yes cannot skip production confirmation)
if [ "${CURRENT_ENV}" = "production" ]; then
    echo "⚠️  WARNING: Restoring backup in PRODUCTION environment will overwrite existing database and assets!"
    if [ "${FORCE_YES}" = true ]; then
        log "ℹ️  Ignoring --yes flag in production; interactive database name confirmation is mandatory."
    fi
    echo "To confirm, please type the target database name ('${EFFECTIVE_PG_DB}'): "
    CONFIRMED_DB=""
    if ! read -r CONFIRMED_DB; then
        CONFIRMED_DB=""
    fi
    if [ "${CONFIRMED_DB}" != "${EFFECTIVE_PG_DB}" ]; then
        log_err "❌ Confirmation failed. Aborting restore."
        exit 1
    fi
elif [ "${FORCE_YES}" != true ] && [ -t 0 ]; then
    read -r -p "⚠️  Proceed with restore from '${ARCHIVE_PATH}'? [y/N] " CONFIRM
    if [[ ! "${CONFIRM}" =~ ^[Yy]$ ]]; then
        log "Restore cancelled by user."
        exit 0
    fi
fi

TEMP_RESTORE_DIR=$(mktemp -d "/tmp/iqoqo_restore_XXXXXX")
cleanup() {
    rm -rf "${TEMP_RESTORE_DIR}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

log "🔍 Validating top-level archive safety: ${ARCHIVE_PATH}..."
validate_tar_archive "${ARCHIVE_PATH}"

log "📦 Extracting top-level archive: ${ARCHIVE_PATH}..."
tar -xzf "${ARCHIVE_PATH}" -C "${TEMP_RESTORE_DIR}"

# Locate the nested backup directory
UNPACKED_DIR=$(find "${TEMP_RESTORE_DIR}" -mindepth 1 -maxdepth 1 -type d -name "iqoqo_backup_*" | head -1)
if [ -z "${UNPACKED_DIR}" ] || [ ! -d "${UNPACKED_DIR}" ]; then
    UNPACKED_DIR="${TEMP_RESTORE_DIR}"
fi

# 1. Restore PostgreSQL database dump
DB_DUMP_FILE=$(find "${UNPACKED_DIR}" -maxdepth 1 -type f -name "db_dump_*.sql" | head -1)
if [ -n "${DB_DUMP_FILE}" ] && [ -s "${DB_DUMP_FILE}" ]; then
    log "🔍 Validating database dump file: $(basename "${DB_DUMP_FILE}")..."
    if ! grep -q "CREATE\|INSERT\|ALTER\|SET" "${DB_DUMP_FILE}" 2>/dev/null; then
        log_err "❌ Error: Database dump appears invalid (no SQL statements found). Aborting restore."
        exit 1
    fi

    log "📊 Resolving database container..."
    DB_CONTAINER=$(docker ps --filter "name=iqoqo-db" --filter "status=running" --format "{{.Names}}" 2>/dev/null | head -1 || true)
    if [ -n "${DB_CONTAINER}" ]; then
        log "Restoring database dump via container ${DB_CONTAINER}..."
        docker exec -i -e "PGUSER=${EFFECTIVE_PG_USER}" "${DB_CONTAINER}" sh -c 'PGHOST=/var/run/postgresql psql -v ON_ERROR_STOP=1 -U "${PGUSER}" -d postgres' < "${DB_DUMP_FILE}"
    else
        log "Restoring database dump via docker compose..."
        COMPOSE_SPEC="${COMPOSE_FILE:-docker-compose.yml}"
        docker compose -f "${COMPOSE_SPEC}" exec -T -e "PGUSER=${EFFECTIVE_PG_USER}" db sh -c 'PGHOST=/var/run/postgresql psql -v ON_ERROR_STOP=1 -U "${PGUSER}" -d postgres' < "${DB_DUMP_FILE}"
    fi
    log "✅ Database dump restored successfully."
else
    log_err "⚠️  No valid db_dump_*.sql found in archive; skipping database restore."
fi

# 2. Restore asset tarballs
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "${PROJECT_ROOT}"

while IFS= read -r -d '' asset_archive; do
    [ -z "${asset_archive}" ] && continue
    asset_base=$(basename "${asset_archive}")
    log "🔍 Validating asset archive safety: ${asset_base}..."
    validate_tar_archive "${asset_archive}"
    log "📁 Restoring asset archive: ${asset_base}..."
    tar -xzf "${asset_archive}" --no-same-owner -C "${PROJECT_ROOT}"
done < <(find "${UNPACKED_DIR}" -maxdepth 1 -type f -name "*_*.tar.gz" -print0 2>/dev/null || true)

# 3. Enforce nginx-readable public media (0755/0644), private media/data (0750/0640),
# and strict key directory permissions (0700/0600, UID 10001 or POSIX ACLs).
MOUNT_PERMS_SCRIPT="$(dirname "$0")/ensure_mount_perms.sh"
if [ -f "${MOUNT_PERMS_SCRIPT}" ] && { [ "$(id -u)" -eq 0 ] || command -v setfacl >/dev/null 2>&1; }; then
    log "🔐 Applying mount and key permissions via scripts/ensure_mount_perms.sh..."
    # --force: files extracted under `umask 077` inside directories that already
    # carry the expected ACLs must still be normalised for container UID 10001.
    bash "${MOUNT_PERMS_SCRIPT}" --force "${PROJECT_ROOT}"
    for key_rel in "data/keys" "data/federation_keys"; do
        if [ -d "${PROJECT_ROOT}/${key_rel}" ]; then
            log "✅ Federation keys restored with 0700 directory and 0600 file permissions (${key_rel}) - base mode, other::---; a POSIX ACL mask may display 0770/0660 for UID 10001."
        fi
    done
else
    if [ -d "${PROJECT_ROOT}/app/static" ] && [ ! -L "${PROJECT_ROOT}/app/static" ]; then
        chmod 0755 "${PROJECT_ROOT}/app/static" 2>/dev/null || true
    fi
    if [ -d "${PROJECT_ROOT}/app/static/uploads" ] && [ ! -L "${PROJECT_ROOT}/app/static/uploads" ]; then
        chmod 0750 "${PROJECT_ROOT}/app/static/uploads" 2>/dev/null || true
        if [ "$(id -u)" -eq 0 ]; then
            chown 10001:10001 "${PROJECT_ROOT}/app/static/uploads" 2>/dev/null || true
        fi
    fi
    for media_rel in "app/static/covers" "app/static/gallery"; do
        media_dir="${PROJECT_ROOT}/${media_rel}"
        if [ -d "${media_dir}" ] && [ ! -L "${media_dir}" ]; then
            log "🔓 Setting nginx & container readable media permissions on ${media_rel} (0755/0644)..."
            if [ "$(id -u)" -eq 0 ]; then
                chown -R 10001:10001 "${media_dir}" 2>/dev/null || true
            fi
            find "${media_dir}" -type d -exec chmod 0755 {} + 2>/dev/null || true
            find "${media_dir}" -type f -exec chmod 0644 {} + 2>/dev/null || true
        fi
    done
    raw_covers_dir="${PROJECT_ROOT}/app/static/uploads/raw_covers"
    if [ -d "${raw_covers_dir}" ] && [ ! -L "${raw_covers_dir}" ]; then
        log "🔓 Setting container-readable media permissions on app/static/uploads/raw_covers (0750/0640)..."
        if [ "$(id -u)" -eq 0 ]; then
            chown -R 10001:10001 "${raw_covers_dir}" 2>/dev/null || true
        fi
        find "${raw_covers_dir}" -type d -exec chmod 0750 {} + 2>/dev/null || true
        find "${raw_covers_dir}" -type f -exec chmod 0640 {} + 2>/dev/null || true
    fi
    feedback_dir="${PROJECT_ROOT}/app/static/feedback_screenshots"
    if [ -d "${feedback_dir}" ] && [ ! -L "${feedback_dir}" ]; then
        log "🔒 Setting container-only permissions on app/static/feedback_screenshots (0750/0640)..."
        if [ "$(id -u)" -eq 0 ]; then
            chown -R 10001:10001 "${feedback_dir}" 2>/dev/null || true
        fi
        find "${feedback_dir}" -type d -exec chmod 0750 {} + 2>/dev/null || true
        find "${feedback_dir}" -type f -exec chmod 0640 {} + 2>/dev/null || true
    fi

    exports_dir="${PROJECT_ROOT}/exports"
    if [ -d "${exports_dir}" ] && [ ! -L "${exports_dir}" ]; then
        log "🔒 Setting container-only permissions on exports (0750/0640)..."
        if [ "$(id -u)" -eq 0 ]; then
            chown -R 10001:10001 "${exports_dir}" 2>/dev/null || true
        fi
        find "${exports_dir}" -type d -exec chmod 0750 {} + 2>/dev/null || true
        find "${exports_dir}" -type f -exec chmod 0640 {} + 2>/dev/null || true
    fi

    # 4. Enforce strict permissions on restored federation keys (0700/0600, UID 10001)
    if [ -d "${PROJECT_ROOT}/data" ] && [ ! -L "${PROJECT_ROOT}/data" ]; then
        chmod 0750 "${PROJECT_ROOT}/data" 2>/dev/null || true
        if [ "$(id -u)" -eq 0 ]; then
            chown 10001:10001 "${PROJECT_ROOT}/data" 2>/dev/null || true
        fi
    fi
    for key_rel in "data/keys" "data/federation_keys"; do
        key_dir="${PROJECT_ROOT}/${key_rel}"
        if [ -d "${key_dir}" ] && [ ! -L "${key_dir}" ]; then
            log "🔒 Enforcing secure permissions on ${key_rel}..."
            if [ "$(id -u)" -eq 0 ]; then
                chown -R 10001:10001 "${key_dir}" 2>/dev/null || true
            fi
            chmod 0700 "${key_dir}"
            find "${key_dir}" -type d -exec chmod 0700 {} + 2>/dev/null || true
            find "${key_dir}" -type f -exec chmod 0600 {} + 2>/dev/null || true
            log "✅ Federation keys restored with 0700 directory and 0600 file permissions (${key_rel})."
        fi
    done
    if [ "$(id -u)" -ne 0 ] && [ "$(uname -s)" = "Linux" ]; then
        if ! command -v setfacl >/dev/null 2>&1; then
            log_err "⚠️  'setfacl' (acl package) is not installed; install it ('sudo apt-get install -y acl') and run 'make ensure-mount-perms' so container UID 10001 can access restored directories."
        elif [ ! -f "${MOUNT_PERMS_SCRIPT}" ]; then
            log_err "⚠️  'scripts/ensure_mount_perms.sh' is missing; run 'make ensure-mount-perms' to apply POSIX ACLs so container UID 10001 can access restored directories."
        fi
    fi
fi

log "🎉 Disaster recovery restore completed successfully."
