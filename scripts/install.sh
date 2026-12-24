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
# Standalone bootstrap installer script for iQoQo.
# Downloads and invokes the iQoQo CLI wizard into a target deployment directory.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/sebastiankruk/iqoqo/main/scripts/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/sebastiankruk/iqoqo/main/scripts/install.sh | bash -s -- -d /opt/preview.iqoqo --mode preview

set -euo pipefail

validate_ref() {
  local ref="$1"
  if [[ -z "${ref}" || "${ref}" == /* || "${ref}" == */ || "${ref}" == *..* || "${ref}" == *//* || ! "${ref}" =~ ^[A-Za-z0-9._/-]+$ ]]; then
    echo "Error: Invalid branch or tag reference '${ref}'." >&2
    exit 1
  fi
}

# Accept IQOQO_BRANCH, BRANCH_OR_TAG, or default to main
BRANCH_OR_TAG="${IQOQO_BRANCH:-${BRANCH_OR_TAG:-main}}"
# Normalize if user passes refs/heads/ or full git ref
BRANCH_OR_TAG="${BRANCH_OR_TAG#refs/heads/}"
validate_ref "${BRANCH_OR_TAG}"
RAW_BASE_URL="https://raw.githubusercontent.com/sebastiankruk/iqoqo/${BRANCH_OR_TAG}"
DEFAULT_TARGET_DIR="${IQOQO_DIR:-.}"

TARGET_DIR="${DEFAULT_TARGET_DIR}"
FORWARD_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--dir)
      if [[ $# -lt 2 ]]; then
        echo "Error: $1 requires a directory argument." >&2
        exit 1
      fi
      TARGET_DIR="$2"
      shift 2
      ;;
    -b|--branch)
      if [[ $# -lt 2 ]]; then
        echo "Error: $1 requires a branch or tag argument." >&2
        exit 1
      fi
      BRANCH_OR_TAG="$2"
      BRANCH_OR_TAG="${BRANCH_OR_TAG#refs/heads/}"
      validate_ref "${BRANCH_OR_TAG}"
      RAW_BASE_URL="https://raw.githubusercontent.com/sebastiankruk/iqoqo/${BRANCH_OR_TAG}"
      shift 2
      ;;
    *)
      FORWARD_ARGS+=("$1")
      shift
      ;;
  esac
done

echo "=========================================================="
echo "          iQoQo Bootstrap Installer (${BRANCH_OR_TAG})"
echo "=========================================================="
echo "Target directory: ${TARGET_DIR}"

# 1. Host prerequisite check
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required on the host but not installed." >&2
  exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "Error: curl is required on the host but not installed." >&2
  exit 1
fi

# Remember script directory when invoked as a file (empty when piped via curl | bash)
SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
fi

# 2. Prepare target directory
if [[ ! -d "${TARGET_DIR}" ]]; then
  echo "Creating target directory: ${TARGET_DIR}..."
  mkdir -p "${TARGET_DIR}"
fi

cd "${TARGET_DIR}"

# 3. Download standalone installer script
if [[ -f "./scripts/iqoqo_installer.py" ]]; then
  INSTALLER_EXEC="./scripts/iqoqo_installer.py"
elif [[ -f "./iqoqo_installer.py" ]]; then
  INSTALLER_EXEC="./iqoqo_installer.py"
else
  echo "Fetching installer wizard from ${BRANCH_OR_TAG}..."
  # Try primary branch URL first, fall back to release/1.0.2 or main if custom branch doesn't have it
  if ! curl -fsSL "${RAW_BASE_URL}/scripts/iqoqo_installer.py" -o iqoqo_installer.py 2>/dev/null; then
    echo "Notice: Branch ${BRANCH_OR_TAG} not found on remote. Trying fallback branches..."
    FALLBACK_BRANCHES=("main")
    FOUND=0
    for FB in "${FALLBACK_BRANCHES[@]}"; do
      if curl -fsSL "https://raw.githubusercontent.com/sebastiankruk/iqoqo/${FB}/scripts/iqoqo_installer.py" -o iqoqo_installer.py 2>/dev/null; then
        echo "Found installer wizard on branch ${FB}."
        FOUND=1
        break
      fi
    done
    if [[ $FOUND -ne 1 ]]; then
      echo "Error: Failed to download scripts/iqoqo_installer.py from ${BRANCH_OR_TAG} or fallback branches." >&2
      exit 1
    fi
  fi
  chmod +x iqoqo_installer.py
  INSTALLER_EXEC="./iqoqo_installer.py"
fi

# 4. Download compose specifications if not in git checkout
if [[ ! -f "./docker-compose.yml" ]]; then
  echo "Fetching Docker Compose specifications..."
  curl -fsSL "${RAW_BASE_URL}/docker-compose.yml" -o docker-compose.yml 2>/dev/null || \
    curl -fsSL "https://raw.githubusercontent.com/sebastiankruk/iqoqo/main/docker-compose.yml" -o docker-compose.yml
fi
if [[ ! -f "./docker-compose.prebuilt.yml" ]]; then
  curl -fsSL "${RAW_BASE_URL}/docker-compose.prebuilt.yml" -o docker-compose.prebuilt.yml 2>/dev/null || \
    curl -fsSL "https://raw.githubusercontent.com/sebastiankruk/iqoqo/main/docker-compose.prebuilt.yml" -o docker-compose.prebuilt.yml
fi
if [[ ! -f "./docker-compose.monitoring.yml" ]]; then
  curl -fsSL "${RAW_BASE_URL}/docker-compose.monitoring.yml" -o docker-compose.monitoring.yml 2>/dev/null || \
    curl -fsSL "https://raw.githubusercontent.com/sebastiankruk/iqoqo/main/docker-compose.monitoring.yml" -o docker-compose.monitoring.yml
fi
mkdir -p deploy
if [[ ! -f "./deploy/nginx.conf" ]]; then
  curl -fsSL "${RAW_BASE_URL}/deploy/nginx.conf" -o deploy/nginx.conf 2>/dev/null || \
    curl -fsSL "https://raw.githubusercontent.com/sebastiankruk/iqoqo/main/deploy/nginx.conf" -o deploy/nginx.conf
fi

# Ensure bind mount directory structures and permissions without `chmod -R a+rwX`.
# Delegates to scripts/ensure_mount_perms.sh (single source of truth). For
# `curl | bash` installs the helper is fetched from the same ref as this
# installer and syntax-checked before it is executed; if that fails (offline),
# only a minimal safe fallback runs: create the mount directories and, when
# root, hand them to container UID 10001 with explicit modes (0755/0644 public,
# 0750/0640 private, 0700/0600 keys and *.pem) and symlink guards.
fetch_mount_perms_helper() {
  local tmp
  tmp="$(mktemp "${TMPDIR:-/tmp}/iqoqo_mount_perms.XXXXXX")" || return 1
  FETCHED_MOUNT_PERMS="${tmp}"
  if curl -fsSL "${RAW_BASE_URL}/scripts/ensure_mount_perms.sh" -o "${tmp}" 2>/dev/null \
      && [[ -s "${tmp}" ]] && bash -n "${tmp}" 2>/dev/null; then
    return 0
  fi
  rm -f "${tmp}"
  FETCHED_MOUNT_PERMS=""
  return 1
}

ensure_mount_perms_standalone() {
  local rel d f
  local -a public_dirs=("app/static/covers" "app/static/gallery")
  local -a private_dirs=("app/static/uploads/raw_covers" "app/static/feedback_screenshots" "exports")
  local -a key_dirs=("data/keys" "data/federation_keys")
  local -a mount_dirs=("${public_dirs[@]}" "${private_dirs[@]}" "data" "${key_dirs[@]}")
  echo "WARNING: scripts/ensure_mount_perms.sh unavailable; applying minimal mount setup." >&2
  for rel in "${mount_dirs[@]}"; do
    mkdir -p "${rel}" 2>/dev/null || true
  done
  if [[ "$(id -u)" -eq 0 ]]; then
    if [[ -d "app/static" && ! -L "app/static" ]]; then
      chmod 0755 "app/static" 2>/dev/null || true
    fi
    if [[ -d "app/static/uploads" && ! -L "app/static/uploads" ]]; then
      chown -P 10001:10001 "app/static/uploads" 2>/dev/null || true
      chmod 0750 "app/static/uploads" 2>/dev/null || true
    fi
    for rel in "${public_dirs[@]}"; do
      [[ ! -L "${rel}" && -d "${rel}" ]] || continue
      chown -RP 10001:10001 "${rel}" 2>/dev/null || true
      find "${rel}" -type d -exec chmod 0755 {} + 2>/dev/null || true
      find "${rel}" -type f -exec chmod 0644 {} + 2>/dev/null || true
    done
    for rel in "${private_dirs[@]}"; do
      [[ ! -L "${rel}" && -d "${rel}" ]] || continue
      chown -RP 10001:10001 "${rel}" 2>/dev/null || true
      find "${rel}" -type d -exec chmod 0750 {} + 2>/dev/null || true
      find "${rel}" -type f -exec chmod 0640 {} + 2>/dev/null || true
    done
    if [[ ! -L "data" && -d "data" ]]; then
      chown -P 10001:10001 "data" 2>/dev/null || true
      chmod 0750 "data" 2>/dev/null || true
      while IFS= read -r -d '' f; do
        chown -P 10001:10001 "${f}" 2>/dev/null || true
        if [[ "${f}" == *.pem ]]; then
          chmod 0600 "${f}" 2>/dev/null || true
        else
          chmod 0640 "${f}" 2>/dev/null || true
        fi
      done < <(find "data" -mindepth 1 -maxdepth 1 -type f -print0 2>/dev/null || true)
      while IFS= read -r -d '' d; do
        chown -RP 10001:10001 "${d}" 2>/dev/null || true
        find "${d}" -type d -exec chmod 0750 {} + 2>/dev/null || true
        find "${d}" -type f ! -name '*.pem' -exec chmod 0640 {} + 2>/dev/null || true
        find "${d}" -type f -name '*.pem' -exec chmod 0600 {} + 2>/dev/null || true
      done < <(find "data" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -print0 2>/dev/null || true)
    fi
    for rel in "${key_dirs[@]}"; do
      [[ ! -L "${rel}" && -d "${rel}" ]] || continue
      chown -RP 10001:10001 "${rel}" 2>/dev/null || true
      find "${rel}" -type d -exec chmod 0700 {} + 2>/dev/null || true
      find "${rel}" -type f -exec chmod 0600 {} + 2>/dev/null || true
    done
  else
    echo "         Re-run 'make ensure-mount-perms' (needs 'acl' package: sudo apt-get install -y acl) to grant container UID 10001 access." >&2
  fi
}

cleanup_fetched_mount_perms() {
  local rc=$?
  if [[ -n "${FETCHED_MOUNT_PERMS:-}" ]]; then
    rm -f "${FETCHED_MOUNT_PERMS}" 2>/dev/null || true
    FETCHED_MOUNT_PERMS=""
  fi
  return "${rc}"
}

MOUNT_PERMS_SCRIPT=""
if [[ -f "./scripts/ensure_mount_perms.sh" && ! -L "./scripts/ensure_mount_perms.sh" ]]; then
  MOUNT_PERMS_SCRIPT="./scripts/ensure_mount_perms.sh"
elif [[ -n "${SCRIPT_DIR}" && -f "${SCRIPT_DIR}/ensure_mount_perms.sh" && ! -L "${SCRIPT_DIR}/ensure_mount_perms.sh" ]]; then
  MOUNT_PERMS_SCRIPT="${SCRIPT_DIR}/ensure_mount_perms.sh"
fi

FETCHED_MOUNT_PERMS=""
trap cleanup_fetched_mount_perms EXIT
trap 'cleanup_fetched_mount_perms; exit 130' INT
trap 'cleanup_fetched_mount_perms; exit 143' TERM
if [[ -z "${MOUNT_PERMS_SCRIPT}" ]] && fetch_mount_perms_helper; then
  MOUNT_PERMS_SCRIPT="${FETCHED_MOUNT_PERMS}"
fi

if [[ -n "${MOUNT_PERMS_SCRIPT}" ]]; then
  bash "${MOUNT_PERMS_SCRIPT}" .
else
  ensure_mount_perms_standalone
fi
cleanup_fetched_mount_perms
FETCHED_MOUNT_PERMS=""

# 5. Execute installer
echo "Launching iQoQo setup wizard..."
python3 "${INSTALLER_EXEC}" "${FORWARD_ARGS[@]}"

echo ""
echo "=========================================================="
echo "          Setup Complete!"
echo "=========================================================="
echo "Next step to start your iQoQo instance:"
echo ""
echo "  ENV_FILE=.env.prod docker compose -p iqoqo -f docker-compose.prebuilt.yml --env-file .env.prod up -d"
echo ""
echo "To check logs and status:"
echo "  docker compose logs -f"
echo "  python3 ${INSTALLER_EXEC} --presync-check"
echo "=========================================================="
