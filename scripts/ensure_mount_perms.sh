#!/usr/bin/env bash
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
# Ensure host bind-mount directories exist and grant access to container
# appuser (UID 10001, GID 10001) and nginx (read-only on covers/gallery)
# without requiring unsafe `chmod -R a+rwX`.
#
# Usage: scripts/ensure_mount_perms.sh [--force|--no-skip] [--] [target_dir]
#
#   --force, --no-skip
#            Bypass the ACL fast-skip so every file is re-normalised (used by
#            restore.sh: files extracted under `umask 077` inside directories
#            that already carry the expected top-level ACLs would otherwise be
#            left unreadable by container UID 10001).

set -euo pipefail

APP_UID=10001
APP_GID=10001

FORCE=false
END_OF_OPTS=false
TARGET_ARG=""
for arg in "$@"; do
    if [ "$END_OF_OPTS" = false ]; then
        case "$arg" in
            --)
                END_OF_OPTS=true
                continue
                ;;
            --force|--no-skip)
                FORCE=true
                continue
                ;;
            -*)
                echo "ERROR: Unknown option '$arg'. Usage: $0 [--force|--no-skip] [--] [target_dir]" >&2
                exit 1
                ;;
        esac
    fi
    if [ -n "$TARGET_ARG" ]; then
        echo "ERROR: Unexpected extra argument '$arg'. Usage: $0 [--force|--no-skip] [--] [target_dir]" >&2
        exit 1
    fi
    TARGET_ARG="$arg"
done

TARGET_DIR="${TARGET_ARG:-.}"
if [ ! -d "$TARGET_DIR" ]; then
    echo "ERROR: Target directory '$TARGET_DIR' does not exist." >&2
    exit 1
fi
TARGET_DIR="$(cd -- "$TARGET_DIR" && pwd -P)"

CURRENT_UID="$(id -u)"
CURRENT_USER="$(id -un)"
CURRENT_GROUP="$(id -gn)"
OS_NAME="$(uname -s)"

IS_LINUX=false
if [ "$OS_NAME" = "Linux" ]; then
    IS_LINUX=true
fi

HAS_SETFACL=false
if command -v setfacl >/dev/null 2>&1; then
    HAS_SETFACL=true
fi

HAS_GETFACL=false
if command -v getfacl >/dev/null 2>&1; then
    HAS_GETFACL=true
fi

HAD_ERROR=0
WARNED_NO_ACL=false

get_owner_uid() {
    local path="$1"
    if [ "$IS_LINUX" = true ]; then
        stat -c '%u' "$path"
    else
        stat -f '%u' "$path"
    fi
}

get_octal_mode() {
    local path="$1"
    if [ "$IS_LINUX" = true ]; then
        stat -c '%a' "$path"
    else
        stat -f '%Lp' "$path"
    fi
}

# Check whether container UID 10001 already has effective rwx access on a dir
# that is owned by a third-party UID (not host user and not 10001).
third_party_dir_writable_by_app() {
    local dir="$1"
    local mode other_digit acl_out
    if [ "$HAS_GETFACL" = true ]; then
        acl_out="$(getfacl -nc "$dir" 2>/dev/null || true)"
        if printf '%s\n' "$acl_out" | grep -qx "user:${APP_UID}:rwx" && \
           printf '%s\n' "$acl_out" | grep -qE "^mask::rwx"; then
            return 0
        fi
    fi
    mode="$(get_octal_mode "$dir" 2>/dev/null || echo "000")"
    other_digit="${mode: -1}"
    if [ "$other_digit" = "7" ]; then
        return 0
    fi
    return 1
}

# Fast-skip check: verify a host-owned directory already carries the expected
# POSIX ACLs for UID 10001, default ACLs for both host user and UID 10001,
# an intact rwx mask, and the expected `other` bits.
dir_has_expected_acls() {
    local dir="$1"
    local expected_other="$2"
    local acl_out
    [ "$FORCE" = false ] || return 1
    [ "$HAS_GETFACL" = true ] || return 1
    acl_out="$(getfacl -nc "$dir" 2>/dev/null || true)"
    [ -n "$acl_out" ] || return 1
    printf '%s\n' "$acl_out" | grep -qx "user:${APP_UID}:rwx" && \
        printf '%s\n' "$acl_out" | grep -qx "mask::rwx" && \
        printf '%s\n' "$acl_out" | grep -qx "other::${expected_other}" && \
        printf '%s\n' "$acl_out" | grep -qx "default:user:${APP_UID}:rwx" && \
        printf '%s\n' "$acl_out" | grep -qx "default:user:${CURRENT_UID}:rwx" && \
        printf '%s\n' "$acl_out" | grep -qx "default:mask::rwx"
}

warn_missing_acl_once() {
    if [ "$IS_LINUX" = true ] && [ "$WARNED_NO_ACL" = false ]; then
        echo "WARNING: 'setfacl' (acl package) is not installed on this Linux host." >&2
        echo "         Install it for least-privilege POSIX ACL mount permissions:" >&2
        echo "           sudo apt-get install -y acl" >&2
        echo "         Falling back to sticky 1777 on host-owned writable directories so container UID ${APP_UID} is not locked out." >&2
        WARNED_NO_ACL=true
    fi
}

apply_sticky_fallback() {
    local dir="$1"
    local cls="$2"
    local skip_nested_keys="${3:-false}"
    local d f

    if [ "$cls" = "key" ] && [ "$IS_LINUX" = true ]; then
        echo "ERROR: Sensitive key directory '$dir' requires POSIX ACLs ('setfacl') or root ownership on Linux; refusing sticky 1777 fallback." >&2
        echo "       Install 'acl' ('sudo apt-get install -y acl') or re-run as root." >&2
        HAD_ERROR=1
        while IFS= read -r -d '' f; do
            chmod 0600 "$f" 2>/dev/null || true
        done < <(find "$dir" -type f -name '*.pem' -user "$CURRENT_UID" -print0 2>/dev/null || true)
        return 0
    fi

    warn_missing_acl_once

    if [ "$skip_nested_keys" = true ]; then
        chmod 1777 "$dir" 2>/dev/null || true
        while IFS= read -r -d '' d; do
            chmod 1777 "$d" 2>/dev/null || true
        done < <(find "$dir" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -user "$CURRENT_UID" -print0 2>/dev/null || true)
        while IFS= read -r -d '' d; do
            while IFS= read -r -d '' sub; do
                chmod 1777 "$sub" 2>/dev/null || true
            done < <(find "$d" -mindepth 1 -type d -user "$CURRENT_UID" -print0 2>/dev/null || true)
        done < <(find "$dir" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -user "$CURRENT_UID" -print0 2>/dev/null || true)
    else
        while IFS= read -r -d '' d; do
            chmod 1777 "$d" 2>/dev/null || true
        done < <(find "$dir" -type d -user "$CURRENT_UID" -print0 2>/dev/null || true)
    fi

    if [ "$cls" = "key" ]; then
        while IFS= read -r -d '' f; do
            chmod 0600 "$f" 2>/dev/null || true
        done < <(find "$dir" -type f -name '*.pem' -user "$CURRENT_UID" -print0 2>/dev/null || true)
    elif [ "$cls" = "public" ]; then
        while IFS= read -r -d '' f; do
            chmod 0644 "$f" 2>/dev/null || true
        done < <(find "$dir" -type f -user "$CURRENT_UID" -print0 2>/dev/null || true)
    fi
}

apply_acl_to_dir() {
    local dir="$1"
    local dir_mode="$2"
    local file_mode="$3"
    local expected_other="$4"
    local skip_nested_keys="${5:-false}"
    local dir_acl file_acl d f

    dir_acl="u:${APP_UID}:rwx,d:u:${APP_UID}:rwx,d:u:${CURRENT_UID}:rwx,m::rwx"
    file_acl="u:${APP_UID}:rw,m::rw"

    if dir_has_expected_acls "$dir" "$expected_other"; then
        return 0
    fi

    # Base chmod MUST run before setfacl because POSIX chmod updates the ACL mask
    # to match the group permission bits (e.g. 0750 -> mask::r-x).
    if [ "$skip_nested_keys" = true ]; then
        chmod "$dir_mode" "$dir" 2>/dev/null || true
        if ! setfacl -m "$dir_acl" "$dir" 2>/dev/null; then
            echo "WARNING: 'setfacl' failed on '$dir' (filesystem may not support POSIX ACLs); applying sticky 1777 fallback." >&2
            apply_sticky_fallback "$dir" "private" true
            return 0
        fi
        while IFS= read -r -d '' f; do
            chmod "$file_mode" "$f" 2>/dev/null || true
            setfacl -m "$file_acl" "$f" 2>/dev/null || true
        done < <(find "$dir" -mindepth 1 -maxdepth 1 -type f -user "$CURRENT_UID" -print0 2>/dev/null || true)
        while IFS= read -r -d '' d; do
            while IFS= read -r -d '' sub; do
                chmod "$dir_mode" "$sub" 2>/dev/null || true
                setfacl -m "$dir_acl" "$sub" 2>/dev/null || true
            done < <(find "$d" -type d -user "$CURRENT_UID" -print0 2>/dev/null || true)
            while IFS= read -r -d '' f; do
                chmod "$file_mode" "$f" 2>/dev/null || true
                setfacl -m "$file_acl" "$f" 2>/dev/null || true
            done < <(find "$d" -type f -user "$CURRENT_UID" -print0 2>/dev/null || true)
        done < <(find "$dir" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -user "$CURRENT_UID" -print0 2>/dev/null || true)
    else
        while IFS= read -r -d '' d; do
            chmod "$dir_mode" "$d" 2>/dev/null || true
        done < <(find "$dir" -type d -user "$CURRENT_UID" -print0 2>/dev/null || true)
        while IFS= read -r -d '' f; do
            chmod "$file_mode" "$f" 2>/dev/null || true
        done < <(find "$dir" -type f -user "$CURRENT_UID" -print0 2>/dev/null || true)

        if ! setfacl -m "$dir_acl" "$dir" 2>/dev/null; then
            local fallback_cls="private"
            if [ "$expected_other" = "r-x" ]; then
                fallback_cls="public"
            elif [ "$dir_mode" = "0700" ]; then
                fallback_cls="key"
            fi
            if [ "$fallback_cls" = "key" ]; then
                echo "ERROR: 'setfacl' failed on sensitive key directory '$dir' (filesystem may not support POSIX ACLs); refusing sticky 1777 fallback." >&2
                HAD_ERROR=1
                return 0
            fi
            echo "WARNING: 'setfacl' failed on '$dir' (filesystem may not support POSIX ACLs); applying sticky 1777 fallback." >&2
            apply_sticky_fallback "$dir" "$fallback_cls" false
            return 0
        fi
        while IFS= read -r -d '' d; do
            setfacl -m "$dir_acl" "$d" 2>/dev/null || true
        done < <(find "$dir" -mindepth 1 -type d -user "$CURRENT_UID" -print0 2>/dev/null || true)
        while IFS= read -r -d '' f; do
            if [ "$file_mode" = "0600" ]; then
                # Strip pre-existing group ACL read/write before raising mask to rw.
                setfacl -m g::--- "$f" 2>/dev/null || true
            fi
            setfacl -m "$file_acl" "$f" 2>/dev/null || true
        done < <(find "$dir" -type f -user "$CURRENT_UID" -print0 2>/dev/null || true)
    fi
}

prepare_dir_root() {
    local dir="$1"
    local dir_mode="$2"
    local file_mode="$3"
    local skip_nested_keys="${4:-false}"
    local d f

    if [ -L "$dir" ]; then
        echo "WARNING: Skipping symlinked mount directory '$dir'." >&2
        return 0
    fi
    if [ ! -d "$dir" ]; then
        echo "ERROR: Required mount directory '$dir' does not exist and could not be created." >&2
        HAD_ERROR=1
        return 0
    fi

    if [ "$skip_nested_keys" = true ]; then
        chown -P "${APP_UID}:${APP_GID}" "$dir" 2>/dev/null || true
        chmod "$dir_mode" "$dir" 2>/dev/null || true
        while IFS= read -r -d '' f; do
            chown -P "${APP_UID}:${APP_GID}" "$f" 2>/dev/null || true
            chmod "$file_mode" "$f" 2>/dev/null || true
        done < <(find "$dir" -mindepth 1 -maxdepth 1 -type f -print0 2>/dev/null || true)
        while IFS= read -r -d '' d; do
            chown -RP "${APP_UID}:${APP_GID}" "$d" 2>/dev/null || true
            find "$d" -type d -exec chmod "$dir_mode" {} + 2>/dev/null || true
            find "$d" -type f -exec chmod "$file_mode" {} + 2>/dev/null || true
        done < <(find "$dir" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -print0 2>/dev/null || true)
    else
        chown -RP "${APP_UID}:${APP_GID}" "$dir" 2>/dev/null || true
        find "$dir" -type d -exec chmod "$dir_mode" {} + 2>/dev/null || true
        find "$dir" -type f -exec chmod "$file_mode" {} + 2>/dev/null || true
    fi
}

prepare_dir_nonroot() {
    local dir="$1"
    local cls="$2"
    local skip_nested_keys="${3:-false}"
    local owner_uid dir_mode file_mode expected_other

    if [ -L "$dir" ]; then
        echo "WARNING: Skipping symlinked mount directory '$dir'." >&2
        return 0
    fi
    if [ ! -d "$dir" ]; then
        echo "ERROR: Required mount directory '$dir' does not exist and could not be created." >&2
        HAD_ERROR=1
        return 0
    fi

    owner_uid="$(get_owner_uid "$dir")"
    if [ "$owner_uid" = "$APP_UID" ]; then
        # Already owned by container appuser (e.g., existing /opt/iqoqo prod tree).
        # Leave ownership and permissions untouched.
        return 0
    fi

    if [ "$owner_uid" != "$CURRENT_UID" ]; then
        if ! third_party_dir_writable_by_app "$dir"; then
            local quoted_dir
            quoted_dir="'${dir//\'/\'\\\'\'}'"
            echo "ERROR: '$dir' is owned by UID ${owner_uid} (not '${CURRENT_USER}' or container UID ${APP_UID}) and lacks write access for UID ${APP_UID}." >&2
            echo "       Remediation: sudo chown -R ${CURRENT_USER}:${CURRENT_GROUP} ${quoted_dir}" >&2
            HAD_ERROR=1
        fi
        return 0
    fi

    case "$cls" in
        public)
            dir_mode="0755"
            file_mode="0644"
            expected_other="r-x"
            ;;
        private)
            dir_mode="0750"
            file_mode="0640"
            expected_other="---"
            ;;
        key)
            dir_mode="0700"
            file_mode="0600"
            expected_other="---"
            ;;
        *)
            echo "ERROR: Unknown permission class '$cls' for '$dir'." >&2
            HAD_ERROR=1
            return 0
            ;;
    esac

    if [ "$HAS_SETFACL" = true ]; then
        apply_acl_to_dir "$dir" "$dir_mode" "$file_mode" "$expected_other" "$skip_nested_keys"
    else
        apply_sticky_fallback "$dir" "$cls" "$skip_nested_keys"
    fi
}

prepare_parent_dir_nonroot() {
    local dir="$1"
    local mode="$2"
    local acl_spec="$3"
    local owner_uid

    if [ -L "$dir" ] || [ ! -d "$dir" ]; then
        return 0
    fi
    owner_uid="$(get_owner_uid "$dir")"
    if [ "$owner_uid" != "$CURRENT_UID" ]; then
        return 0
    fi
    if [ -n "$acl_spec" ] && [ "$HAS_SETFACL" = true ]; then
        chmod "$mode" "$dir" 2>/dev/null || true
        setfacl -m "$acl_spec" "$dir" 2>/dev/null || chmod 0755 "$dir" 2>/dev/null || true
    else
        chmod 0755 "$dir" 2>/dev/null || true
    fi
}

MOUNT_DIRS=(
    "app/static/covers"
    "app/static/gallery"
    "app/static/uploads/raw_covers"
    "app/static/feedback_screenshots"
    "exports"
    "data"
    "data/keys"
    "data/federation_keys"
)

for rel in "${MOUNT_DIRS[@]}"; do
    mkdir -p "${TARGET_DIR}/${rel}" 2>/dev/null || true
done

if [ "$CURRENT_UID" -eq 0 ]; then
    if [ -d "${TARGET_DIR}/app/static" ] && [ ! -L "${TARGET_DIR}/app/static" ]; then
        chmod 0755 "${TARGET_DIR}/app/static" 2>/dev/null || true
    fi
    if [ -d "${TARGET_DIR}/app/static/uploads" ] && [ ! -L "${TARGET_DIR}/app/static/uploads" ]; then
        chown "${APP_UID}:${APP_GID}" "${TARGET_DIR}/app/static/uploads" 2>/dev/null || true
        chmod 0750 "${TARGET_DIR}/app/static/uploads" 2>/dev/null || true
    fi

    prepare_dir_root "${TARGET_DIR}/app/static/covers" "0755" "0644" false
    prepare_dir_root "${TARGET_DIR}/app/static/gallery" "0755" "0644" false
    prepare_dir_root "${TARGET_DIR}/app/static/uploads/raw_covers" "0750" "0640" false
    prepare_dir_root "${TARGET_DIR}/app/static/feedback_screenshots" "0750" "0640" false
    prepare_dir_root "${TARGET_DIR}/exports" "0750" "0640" false
    prepare_dir_root "${TARGET_DIR}/data" "0750" "0640" true
    prepare_dir_root "${TARGET_DIR}/data/keys" "0700" "0600" false
    prepare_dir_root "${TARGET_DIR}/data/federation_keys" "0700" "0600" false
else
    # Ensure parent directories allow traversal to child bind mounts
    prepare_parent_dir_nonroot "${TARGET_DIR}/app/static" "0755" ""
    prepare_parent_dir_nonroot "${TARGET_DIR}/app/static/uploads" "0750" "u:${APP_UID}:rx,m::rx"

    prepare_dir_nonroot "${TARGET_DIR}/app/static/covers" "public" false
    prepare_dir_nonroot "${TARGET_DIR}/app/static/gallery" "public" false
    prepare_dir_nonroot "${TARGET_DIR}/app/static/uploads/raw_covers" "private" false
    prepare_dir_nonroot "${TARGET_DIR}/app/static/feedback_screenshots" "private" false
    prepare_dir_nonroot "${TARGET_DIR}/exports" "private" false
    prepare_dir_nonroot "${TARGET_DIR}/data" "private" true
    prepare_dir_nonroot "${TARGET_DIR}/data/keys" "key" false
    prepare_dir_nonroot "${TARGET_DIR}/data/federation_keys" "key" false
fi

exit "$HAD_ERROR"
