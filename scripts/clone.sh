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
# along with this program.  If not, see <https://www.gnu.org/licenses/>
#

set -eo pipefail

if [ "$#" -lt 4 ] || [ "$#" -gt 5 ]; then
    echo "Usage: $0 <source_location> <source_name> <destination_location> <destination_name> [source_host]"
    echo "Example (local): $0 /opt/iqoqo.cc prod /opt/pre.iqoqo.cc preview"
    echo "Example (remote): $0 /opt/iqoqo.cc prod /opt/pre.iqoqo.cc preview my-ssh-alias"
    exit 1
fi

SRC_DIR="$1"
SRC_NAME="$2"
DST_DIR="$3"
DST_NAME="$4"
SRC_HOST="${5:-}"

# Validate directories
if [ -n "$SRC_HOST" ]; then
    # shellcheck disable=SC2029
    if ! ssh "$SRC_HOST" "[ -d '$SRC_DIR' ]"; then
        echo "❌ Error: Remote source directory '$SRC_DIR' does not exist on host '$SRC_HOST'."
        exit 1
    fi
else
    if [ ! -d "$SRC_DIR" ]; then
        echo "❌ Error: Source directory '$SRC_DIR' does not exist."
        exit 1
    fi
fi

if [ ! -d "$DST_DIR" ]; then
    echo "❌ Error: Destination directory '$DST_DIR' does not exist."
    exit 1
fi

SRC_ENV="${SRC_DIR}/.env.${SRC_NAME}"
DST_ENV="${DST_DIR}/.env.${DST_NAME}"

# Fall back to single .env in isolated deployment directories
if [ -n "$SRC_HOST" ]; then
    # shellcheck disable=SC2029
    if ! ssh "$SRC_HOST" "[ -f '$SRC_ENV' ]"; then
        if ssh "$SRC_HOST" "[ -f '${SRC_DIR}/.env' ]"; then
            SRC_ENV="${SRC_DIR}/.env"
        else
            echo "❌ Error: Remote source env file '$SRC_ENV' (or '${SRC_DIR}/.env') does not exist on host '$SRC_HOST'."
            exit 1
        fi
    fi
else
    if [ ! -f "$SRC_ENV" ]; then
        if [ -f "${SRC_DIR}/.env" ]; then
            SRC_ENV="${SRC_DIR}/.env"
        else
            echo "❌ Error: Source env file '$SRC_ENV' (or '${SRC_DIR}/.env') does not exist."
            exit 1
        fi
    fi
fi

if [ ! -f "$DST_ENV" ]; then
    if [ -f "${DST_DIR}/.env" ]; then
        DST_ENV="${DST_DIR}/.env"
    else
        echo "❌ Error: Destination env file '$DST_ENV' (or '${DST_DIR}/.env') does not exist."
        exit 1
    fi
fi

# Load DB config from env files
get_env_var() {
    local file="$1"
    local var="$2"
    local default="$3"
    local val
    val=$(grep -E "^${var}=" "$file" | cut -d'=' -f2- | sed -e 's/\r$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")
    echo "${val:-$default}"
}

get_remote_env_var() {
    local host="$1"
    local file="$2"
    local var="$3"
    local default="$4"
    local val
    # shellcheck disable=SC2029
    val=$(ssh "$host" "grep -E '^${var}=' '$file'" | cut -d'=' -f2- | sed -e 's/\r$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")
    echo "${val:-$default}"
}

validate_pg_identifier() {
    local name="$1"
    local value="$2"
    if [[ ! "$value" =~ ^[a-zA-Z0-9_-]+$ ]]; then
        echo "❌ Error: Invalid identifier for $name: '$value'. Must contain only alphanumeric characters, underscores, or hyphens."
        exit 1
    fi
}

if [ -n "$SRC_HOST" ]; then
    SRC_POSTGRES_USER=$(get_remote_env_var "$SRC_HOST" "$SRC_ENV" "POSTGRES_USER" "iqoqo")
    SRC_POSTGRES_DB=$(get_remote_env_var "$SRC_HOST" "$SRC_ENV" "POSTGRES_DB" "iqoqo")
else
    SRC_POSTGRES_USER=$(get_env_var "$SRC_ENV" "POSTGRES_USER" "iqoqo")
    SRC_POSTGRES_DB=$(get_env_var "$SRC_ENV" "POSTGRES_DB" "iqoqo")
fi

DST_POSTGRES_USER=$(get_env_var "$DST_ENV" "POSTGRES_USER" "iqoqo")
DST_POSTGRES_DB=$(get_env_var "$DST_ENV" "POSTGRES_DB" "iqoqo")

validate_pg_identifier "SRC_POSTGRES_USER" "$SRC_POSTGRES_USER"
validate_pg_identifier "SRC_POSTGRES_DB" "$SRC_POSTGRES_DB"
validate_pg_identifier "DST_POSTGRES_USER" "$DST_POSTGRES_USER"
validate_pg_identifier "DST_POSTGRES_DB" "$DST_POSTGRES_DB"

# Production destination safety check
if [ "$DST_NAME" = "prod" ] || [ "$DST_NAME" = "production" ] || [ "${FLASK_ENV:-}" = "production" ] || [ "${ENVIRONMENT:-}" = "production" ]; then
    if [ "${ALLOW_PROD_CLONE:-}" != "1" ]; then
        echo "❌ Error: Destination '$DST_NAME' is a production environment. Cloning into production is blocked by default."
        echo "Set ALLOW_PROD_CLONE=1 to bypass this safeguard."
        exit 1
    fi
fi

# Determine compose project names
SRC_PROJECT="iqoqo-${SRC_NAME}"
if [ "$SRC_NAME" = "prod" ] || [ "$SRC_NAME" = "dev" ]; then
    SRC_PROJECT="iqoqo"
fi

DST_PROJECT="iqoqo-${DST_NAME}"
if [ "$DST_NAME" = "prod" ] || [ "$DST_NAME" = "dev" ]; then
    DST_PROJECT="iqoqo"
fi

# Extract filenames for docker compose commands
SRC_ENV_FILE="$(basename "$SRC_ENV")"
DST_ENV_FILE="$(basename "$DST_ENV")"

# Find source database container
if [ -n "$SRC_HOST" ]; then
    echo "🔍 Finding remote source database container on host '$SRC_HOST' for project '$SRC_PROJECT'..."
    # shellcheck disable=SC2029
    SRC_DB_CONTAINER=$(
        ssh "$SRC_HOST" "cd \"$SRC_DIR\" && export ENV_FILE=\"$SRC_ENV_FILE\" && docker compose -p \"$SRC_PROJECT\" --env-file \"$SRC_ENV_FILE\" ps -q db 2>/dev/null"
    )
else
    echo "🔍 Finding source database container for project '$SRC_PROJECT'..."
    # shellcheck disable=SC2030
    SRC_DB_CONTAINER=$(
        cd "$SRC_DIR"
        export ENV_FILE="$SRC_ENV_FILE"
        docker compose -p "$SRC_PROJECT" --env-file "$SRC_ENV_FILE" ps -q db 2>/dev/null
    )
fi

if [ -z "$SRC_DB_CONTAINER" ]; then
    if [ -n "$SRC_HOST" ]; then
        echo "❌ Error: Source database container is not running on '$SRC_HOST'. Please make sure '$SRC_NAME' environment is running on the remote host."
    else
        echo "❌ Error: Source database container is not running. Please make sure '$SRC_NAME' environment is running."
    fi
    exit 1
fi

# Start destination database container
echo "🚀 Ensuring destination database container is running for project '$DST_PROJECT'..."
# shellcheck disable=SC2030,SC2031
(
    cd "$DST_DIR"
    export ENV_FILE="$DST_ENV_FILE"
    docker compose -p "$DST_PROJECT" --env-file "$DST_ENV_FILE" up -d db
)

# Wait for destination database to be ready
echo "⏳ Waiting for destination database to be ready..."
DST_READY=false
for _ in {1..30}; do
    # shellcheck disable=SC2031
    DST_DB_CONTAINER=$(
        cd "$DST_DIR"
        export ENV_FILE="$DST_ENV_FILE"
        docker compose -p "$DST_PROJECT" --env-file "$DST_ENV_FILE" ps -q db 2>/dev/null
    )
    if [ -n "$DST_DB_CONTAINER" ]; then
        if docker exec "$DST_DB_CONTAINER" pg_isready -U "$DST_POSTGRES_USER" -d "$DST_POSTGRES_DB" &>/dev/null; then
            DST_READY=true
            break
        fi
    fi
    sleep 1
done

if [ "$DST_READY" = false ]; then
    echo "❌ Error: Destination database failed to become ready."
    exit 1
fi

# Stage source database dump BEFORE terminating/dropping the destination database
# so a source-side error (e.g. "sorry, too many clients already" or SSH failure)
# never leaves the destination database wiped empty.
DUMP_FILE="$(mktemp "${TMPDIR:-/tmp}/iqoqo_clone_XXXXXX.sql")"
DUMP_ERR_FILE="$(mktemp "${TMPDIR:-/tmp}/iqoqo_clone_err_XXXXXX.log")"
chmod 0600 "$DUMP_FILE" "$DUMP_ERR_FILE" 2>/dev/null || true
cleanup_clone_tmp() {
    rm -f "$DUMP_FILE" "$DUMP_ERR_FILE" 2>/dev/null || true
}
trap cleanup_clone_tmp EXIT INT TERM

echo "📤 Dumping source database '$SRC_POSTGRES_DB' to temporary staging file..."
DUMP_OK=false
if [ -n "$SRC_HOST" ]; then
    # shellcheck disable=SC2029
    if ssh "$SRC_HOST" "docker exec -i '$SRC_DB_CONTAINER' pg_dump -U '$SRC_POSTGRES_USER' --no-owner --no-privileges '$SRC_POSTGRES_DB'" >"$DUMP_FILE" 2>"$DUMP_ERR_FILE"; then
        DUMP_OK=true
    fi
else
    if docker exec -i "$SRC_DB_CONTAINER" pg_dump -U "$SRC_POSTGRES_USER" --no-owner --no-privileges "$SRC_POSTGRES_DB" >"$DUMP_FILE" 2>"$DUMP_ERR_FILE"; then
        DUMP_OK=true
    fi
fi

if [ "$DUMP_OK" != true ] || [ ! -s "$DUMP_FILE" ]; then
    if [ -s "$DUMP_ERR_FILE" ]; then
        cat "$DUMP_ERR_FILE" >&2
    fi
    if grep -q "too many clients" "$DUMP_ERR_FILE" 2>/dev/null; then
        echo "❌ Error: Source PostgreSQL rejected pg_dump (connection limit reached)." >&2
        echo "   Destination database '$DST_POSTGRES_DB' was NOT modified." >&2
        echo "   Hint: Inspect/free idle connections or raise max_connections on the source DB host." >&2
    else
        echo "❌ Error: Source pg_dump failed or produced an empty dump." >&2
        echo "   Destination database '$DST_POSTGRES_DB' was NOT modified." >&2
    fi
    exit 1
fi

# Interactive typed confirmation prompt
if [ "${FORCE:-}" != "1" ] && [ "${IQOQO_TEST:-}" != "1" ]; then
    echo "⚠️ WARNING: This operation will terminate connections and completely DROP the database '$DST_POSTGRES_DB' on '$DST_DB_CONTAINER'!"
    read -r -p "Type '$DST_POSTGRES_DB' to confirm drop: " confirmation
    if [ "$confirmation" != "$DST_POSTGRES_DB" ]; then
        echo "❌ Aborting: Typed confirmation did not match destination database name '$DST_POSTGRES_DB'."
        exit 1
    fi
fi

echo "🔒 Terminating existing connections to destination DB '$DST_POSTGRES_DB'..."
docker exec -i "$DST_DB_CONTAINER" psql -U "$DST_POSTGRES_USER" -d postgres -c \
  "SELECT pg_terminate_backend(pg_stat_activity.pid) FROM pg_stat_activity WHERE pg_stat_activity.datname = '$DST_POSTGRES_DB' AND pid <> pg_backend_pid();" || true

echo "🗑️ Dropping and recreating destination database '$DST_POSTGRES_DB'..."
docker exec -i "$DST_DB_CONTAINER" psql -U "$DST_POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$DST_POSTGRES_DB\";"
docker exec -i "$DST_DB_CONTAINER" psql -U "$DST_POSTGRES_USER" -d postgres -c "CREATE DATABASE \"$DST_POSTGRES_DB\";"

echo "📥 Restoring staged dump into destination database '$DST_POSTGRES_DB'..."
docker exec -i "$DST_DB_CONTAINER" psql -v ON_ERROR_STOP=1 -U "$DST_POSTGRES_USER" -d "$DST_POSTGRES_DB" <"$DUMP_FILE"

# Ensure destination database user password matches destination environment configuration
DST_POSTGRES_PASSWORD=$(get_env_var "$DST_ENV" "POSTGRES_PASSWORD" "")
if [ -n "$DST_POSTGRES_PASSWORD" ]; then
    echo "🔑 Synchronizing destination database password..."
    docker exec -i "$DST_DB_CONTAINER" psql -U "$DST_POSTGRES_USER" -d postgres -v pw="$DST_POSTGRES_PASSWORD" -c \
        "ALTER USER \"$DST_POSTGRES_USER\" WITH PASSWORD :'pw';" >/dev/null 2>&1 || true
fi

echo "✅ Database cloned successfully!"


# Sync static assets (covers and gallery)
echo "🖼️ Syncing images (covers and gallery)..."
for dir in "covers" "gallery"; do
    SRC_STATIC_DIR="${SRC_DIR}/app/static/${dir}"
    DST_STATIC_DIR="${DST_DIR}/app/static/${dir}"
    if [ -n "$SRC_HOST" ]; then
        # shellcheck disable=SC2029
        if ssh "$SRC_HOST" "[ -d '$SRC_STATIC_DIR' ]"; then
            mkdir -p "$DST_STATIC_DIR"
            echo "🔄 Syncing static/${dir} from remote host '$SRC_HOST'..."
            if command -v rsync &>/dev/null; then
                rsync -avz --delete -e ssh "${SRC_HOST}:${SRC_STATIC_DIR}/" "${DST_STATIC_DIR}/"
            else
                echo "⚠️ Warning: rsync not found, falling back to tar over ssh..."
                # shellcheck disable=SC2029
                ssh "$SRC_HOST" "tar -C '${SRC_STATIC_DIR}' -cf - ." | tar -C "$DST_STATIC_DIR" -xf -
            fi
        else
            echo "⚠️ Warning: Remote source static directory '$SRC_STATIC_DIR' does not exist on host '$SRC_HOST', skipping."
        fi
    else
        if [ -d "$SRC_STATIC_DIR" ]; then
            mkdir -p "$DST_STATIC_DIR"
            echo "🔄 Syncing static/${dir} locally..."
            if command -v rsync &>/dev/null; then
                rsync -a --delete "${SRC_STATIC_DIR}/" "${DST_STATIC_DIR}/"
            else
                cp -a "${SRC_STATIC_DIR}/." "${DST_STATIC_DIR}/"
            fi
        else
            echo "⚠️ Warning: Source static directory '$SRC_STATIC_DIR' does not exist, skipping."
        fi
    fi
done

# Ensure destination directories are accessible to non-root container user (appuser UID 10001) without world-write
echo "🔑 Ensuring container-readable permissions on static assets and exports..."
MOUNT_PERMS_SCRIPT="$(dirname "$0")/ensure_mount_perms.sh"
if [ -f "${MOUNT_PERMS_SCRIPT}" ]; then
    bash "${MOUNT_PERMS_SCRIPT}" "${DST_DIR}"
else
    echo "⚠️ Warning: ${MOUNT_PERMS_SCRIPT} not found; applying basic directory permissions." >&2
    if [ "$(id -u)" -eq 0 ]; then
        chown -R 10001:10001 "${DST_DIR}/app/static" "${DST_DIR}/exports" 2>/dev/null || true
    fi
    chmod 0755 "${DST_DIR}/app/static" 2>/dev/null || true
    if [ "$(id -u)" -ne 0 ] && [ "$(uname -s)" = "Linux" ] && ! command -v setfacl >/dev/null 2>&1; then
        echo "⚠️  'setfacl' (acl package) is not installed; run 'sudo apt-get install -y acl' and 'make ensure-mount-perms' so container UID 10001 can access cloned directories." >&2
    fi
fi

echo "🎉 Data clone complete from '$SRC_NAME' to '$DST_NAME'!"
if [ "$DST_NAME" = "preview" ]; then
    SRC_HINT="SRC_LOC=\"$SRC_DIR\" SRC_NAME=\"$SRC_NAME\" SKIP_CLONE=0"
    if [ -n "${SRC_HOST:-}" ]; then
        SRC_HINT="SRC_HOST=\"$SRC_HOST\" $SRC_HINT"
    fi
    echo "ℹ️  Next step for preview: run '$SRC_HINT make preview-reconcile DEPLOY_DIR=\"$DST_DIR\"' (or '$SRC_HINT make start preview prebuilt DEPLOY_DIR=\"$DST_DIR\"') to reconcile InstanceSettings, OpenObserve auth, and Browser RUM."
fi
