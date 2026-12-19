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

# Accept IQOQO_BRANCH, BRANCH_OR_TAG, or default to main
BRANCH_OR_TAG="${IQOQO_BRANCH:-${BRANCH_OR_TAG:-main}}"
# Normalize if user passes refs/heads/ or full git ref
BRANCH_OR_TAG="${BRANCH_OR_TAG#refs/heads/}"
RAW_BASE_URL="https://raw.githubusercontent.com/sebastiankruk/iqoqo/${BRANCH_OR_TAG}"
DEFAULT_TARGET_DIR="${IQOQO_DIR:-.}"

TARGET_DIR="${DEFAULT_TARGET_DIR}"
FORWARD_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--dir)
      TARGET_DIR="$2"
      shift 2
      ;;
    -b|--branch)
      BRANCH_OR_TAG="$2"
      BRANCH_OR_TAG="${BRANCH_OR_TAG#refs/heads/}"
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
    FALLBACK_BRANCHES=("main" "release/1.0.2")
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
# Delegates to scripts/ensure_mount_perms.sh when available; otherwise applies
# equivalent root ownership (UID 10001) or non-root POSIX ACLs (with Linux
# `acl` install hint and sticky 1777 fallback when `setfacl` is unavailable).
ensure_mount_perms_standalone() {
  local app_uid=10001
  local app_gid=10001
  local current_uid current_user current_group os_name
  local has_setfacl=false has_getfacl=false warned_no_acl=false had_error=0
  local mount_dirs=(
    "app/static/covers"
    "app/static/gallery"
    "app/static/uploads/raw_covers"
    "app/static/feedback_screenshots"
    "exports"
    "data"
    "data/keys"
    "data/federation_keys"
  )
  local rel

  current_uid="$(id -u)"
  current_user="$(id -un)"
  current_group="$(id -gn)"
  os_name="$(uname -s)"
  if command -v setfacl >/dev/null 2>&1; then
    has_setfacl=true
  fi
  if command -v getfacl >/dev/null 2>&1; then
    has_getfacl=true
  fi

  _mp_owner_uid() {
    if [[ "${os_name}" == "Linux" ]]; then
      stat -c '%u' "$1"
    else
      stat -f '%u' "$1"
    fi
  }

  _mp_octal_mode() {
    if [[ "${os_name}" == "Linux" ]]; then
      stat -c '%a' "$1"
    else
      stat -f '%Lp' "$1"
    fi
  }

  _mp_third_party_writable() {
    local dir="$1"
    local mode other_digit acl_out
    if [[ "${has_getfacl}" == true ]]; then
      acl_out="$(getfacl -c "${dir}" 2>/dev/null || true)"
      if printf '%s\n' "${acl_out}" | grep -qx "user:${app_uid}:rwx" && \
         printf '%s\n' "${acl_out}" | grep -qE "^mask::rwx"; then
        return 0
      fi
    fi
    mode="$(_mp_octal_mode "${dir}" 2>/dev/null || echo "000")"
    other_digit="${mode: -1}"
    [[ "${other_digit}" == "7" ]]
  }

  _mp_warn_no_acl_once() {
    if [[ "${os_name}" == "Linux" && "${warned_no_acl}" == false ]]; then
      echo "WARNING: 'setfacl' (acl package) is not installed on this Linux host." >&2
      echo "         Install it for least-privilege POSIX ACL mount permissions:" >&2
      echo "           sudo apt-get install -y acl" >&2
      echo "         Falling back to sticky 1777 on host-owned writable directories so container UID ${app_uid} is not locked out." >&2
      warned_no_acl=true
    fi
  }

  _mp_sticky_fallback() {
    local dir="$1"
    local cls="$2"
    local skip_nested_keys="${3:-false}"
    local d sub f

    _mp_warn_no_acl_once

    if [[ "${skip_nested_keys}" == true ]]; then
      chmod 1777 "${dir}" 2>/dev/null || true
      while IFS= read -r -d '' d; do
        chmod 1777 "${d}" 2>/dev/null || true
        while IFS= read -r -d '' sub; do
          chmod 1777 "${sub}" 2>/dev/null || true
        done < <(find "${d}" -mindepth 1 -type d -user "${current_uid}" -print0 2>/dev/null || true)
      done < <(find "${dir}" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -user "${current_uid}" -print0 2>/dev/null || true)
    else
      while IFS= read -r -d '' d; do
        chmod 1777 "${d}" 2>/dev/null || true
      done < <(find "${dir}" -type d -user "${current_uid}" -print0 2>/dev/null || true)
    fi

    if [[ "${cls}" == "key" ]]; then
      while IFS= read -r -d '' f; do
        chmod 0600 "${f}" 2>/dev/null || true
      done < <(find "${dir}" -type f -name '*.pem' -user "${current_uid}" -print0 2>/dev/null || true)
    elif [[ "${cls}" == "public" ]]; then
      while IFS= read -r -d '' f; do
        chmod 0644 "${f}" 2>/dev/null || true
      done < <(find "${dir}" -type f -user "${current_uid}" -print0 2>/dev/null || true)
    fi
  }

  _mp_apply_acl() {
    local dir="$1"
    local cls="$2"
    local dir_mode="$3"
    local file_mode="$4"
    local skip_nested_keys="${5:-false}"
    local dir_acl file_acl d sub f

    dir_acl="u:${app_uid}:rwx,d:u:${app_uid}:rwx,d:u:${current_uid}:rwx,m::rwx"
    file_acl="u:${app_uid}:rw,m::rw"

    # Base chmod MUST run before setfacl because POSIX chmod updates the ACL mask.
    if [[ "${skip_nested_keys}" == true ]]; then
      chmod "${dir_mode}" "${dir}" 2>/dev/null || true
      if ! setfacl -m "${dir_acl}" "${dir}" 2>/dev/null; then
        echo "WARNING: 'setfacl' failed on '${dir}' (filesystem may not support POSIX ACLs); applying sticky 1777 fallback." >&2
        _mp_sticky_fallback "${dir}" "${cls}" true
        return 0
      fi
      while IFS= read -r -d '' f; do
        chmod "${file_mode}" "${f}" 2>/dev/null || true
        setfacl -m "${file_acl}" "${f}" 2>/dev/null || true
      done < <(find "${dir}" -mindepth 1 -maxdepth 1 -type f -user "${current_uid}" -print0 2>/dev/null || true)
      while IFS= read -r -d '' d; do
        while IFS= read -r -d '' sub; do
          chmod "${dir_mode}" "${sub}" 2>/dev/null || true
          setfacl -m "${dir_acl}" "${sub}" 2>/dev/null || true
        done < <(find "${d}" -type d -user "${current_uid}" -print0 2>/dev/null || true)
        while IFS= read -r -d '' f; do
          chmod "${file_mode}" "${f}" 2>/dev/null || true
          setfacl -m "${file_acl}" "${f}" 2>/dev/null || true
        done < <(find "${d}" -type f -user "${current_uid}" -print0 2>/dev/null || true)
      done < <(find "${dir}" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -user "${current_uid}" -print0 2>/dev/null || true)
    else
      while IFS= read -r -d '' d; do
        chmod "${dir_mode}" "${d}" 2>/dev/null || true
      done < <(find "${dir}" -type d -user "${current_uid}" -print0 2>/dev/null || true)
      while IFS= read -r -d '' f; do
        chmod "${file_mode}" "${f}" 2>/dev/null || true
      done < <(find "${dir}" -type f -user "${current_uid}" -print0 2>/dev/null || true)

      if ! setfacl -m "${dir_acl}" "${dir}" 2>/dev/null; then
        echo "WARNING: 'setfacl' failed on '${dir}' (filesystem may not support POSIX ACLs); applying sticky 1777 fallback." >&2
        _mp_sticky_fallback "${dir}" "${cls}" false
        return 0
      fi
      while IFS= read -r -d '' d; do
        setfacl -m "${dir_acl}" "${d}" 2>/dev/null || true
      done < <(find "${dir}" -mindepth 1 -type d -user "${current_uid}" -print0 2>/dev/null || true)
      while IFS= read -r -d '' f; do
        setfacl -m "${file_acl}" "${f}" 2>/dev/null || true
      done < <(find "${dir}" -type f -user "${current_uid}" -print0 2>/dev/null || true)
    fi
  }

  _mp_root_dir() {
    local dir="$1"
    local dir_mode="$2"
    local file_mode="$3"
    local skip_nested_keys="${4:-false}"
    local d f

    if [[ -L "${dir}" ]]; then
      echo "WARNING: Skipping symlinked mount directory '${dir}'." >&2
      return 0
    fi
    if [[ ! -d "${dir}" ]]; then
      return 0
    fi
    if [[ "${skip_nested_keys}" == true ]]; then
      chown "${app_uid}:${app_gid}" "${dir}" 2>/dev/null || true
      chmod "${dir_mode}" "${dir}" 2>/dev/null || true
      while IFS= read -r -d '' f; do
        chown "${app_uid}:${app_gid}" "${f}" 2>/dev/null || true
        chmod "${file_mode}" "${f}" 2>/dev/null || true
      done < <(find "${dir}" -mindepth 1 -maxdepth 1 -type f -print0 2>/dev/null || true)
      while IFS= read -r -d '' d; do
        chown -R "${app_uid}:${app_gid}" "${d}" 2>/dev/null || true
        find "${d}" -type d -exec chmod "${dir_mode}" {} + 2>/dev/null || true
        find "${d}" -type f -exec chmod "${file_mode}" {} + 2>/dev/null || true
      done < <(find "${dir}" -mindepth 1 -maxdepth 1 -type d ! -name keys ! -name federation_keys -print0 2>/dev/null || true)
    else
      chown -R "${app_uid}:${app_gid}" "${dir}" 2>/dev/null || true
      find "${dir}" -type d -exec chmod "${dir_mode}" {} + 2>/dev/null || true
      find "${dir}" -type f -exec chmod "${file_mode}" {} + 2>/dev/null || true
    fi
  }

  _mp_nonroot_dir() {
    local dir="$1"
    local cls="$2"
    local skip_nested_keys="${3:-false}"
    local owner_uid dir_mode file_mode

    if [[ -L "${dir}" ]]; then
      echo "WARNING: Skipping symlinked mount directory '${dir}'." >&2
      return 0
    fi
    if [[ ! -d "${dir}" ]]; then
      echo "ERROR: Required mount directory '${dir}' does not exist and could not be created." >&2
      had_error=1
      return 0
    fi

    owner_uid="$(_mp_owner_uid "${dir}")"
    if [[ "${owner_uid}" == "${app_uid}" ]]; then
      return 0
    fi
    if [[ "${owner_uid}" != "${current_uid}" ]]; then
      if ! _mp_third_party_writable "${dir}"; then
        echo "ERROR: '${dir}' is owned by UID ${owner_uid} (not '${current_user}' or container UID ${app_uid}) and lacks write access for UID ${app_uid}." >&2
        echo "       Remediation: sudo chown -R ${current_user}:${current_group} \"${dir}\"" >&2
        had_error=1
      fi
      return 0
    fi

    case "${cls}" in
      public)
        dir_mode="0755"
        file_mode="0644"
        ;;
      private)
        dir_mode="0750"
        file_mode="0640"
        ;;
      key)
        dir_mode="0700"
        file_mode="0600"
        ;;
      *)
        echo "ERROR: Unknown permission class '${cls}' for '${dir}'." >&2
        had_error=1
        return 0
        ;;
    esac

    if [[ "${has_setfacl}" == true ]]; then
      _mp_apply_acl "${dir}" "${cls}" "${dir_mode}" "${file_mode}" "${skip_nested_keys}"
    else
      _mp_sticky_fallback "${dir}" "${cls}" "${skip_nested_keys}"
    fi
  }

  _mp_nonroot_parent() {
    local dir="$1"
    local mode="$2"
    local acl_spec="$3"
    local owner_uid

    if [[ -L "${dir}" || ! -d "${dir}" ]]; then
      return 0
    fi
    owner_uid="$(_mp_owner_uid "${dir}")"
    if [[ "${owner_uid}" != "${current_uid}" ]]; then
      return 0
    fi
    if [[ -n "${acl_spec}" && "${has_setfacl}" == true ]]; then
      chmod "${mode}" "${dir}" 2>/dev/null || true
      setfacl -m "${acl_spec}" "${dir}" 2>/dev/null || chmod 0755 "${dir}" 2>/dev/null || true
    else
      chmod 0755 "${dir}" 2>/dev/null || true
    fi
  }

  for rel in "${mount_dirs[@]}"; do
    mkdir -p "${rel}" 2>/dev/null || true
  done

  if [[ "${current_uid}" -eq 0 ]]; then
    if [[ -d "app/static" && ! -L "app/static" ]]; then
      chmod 0755 "app/static" 2>/dev/null || true
    fi
    if [[ -d "app/static/uploads" && ! -L "app/static/uploads" ]]; then
      chown "${app_uid}:${app_gid}" "app/static/uploads" 2>/dev/null || true
      chmod 0750 "app/static/uploads" 2>/dev/null || true
    fi
    _mp_root_dir "app/static/covers" "0755" "0644" false
    _mp_root_dir "app/static/gallery" "0755" "0644" false
    _mp_root_dir "app/static/uploads/raw_covers" "0750" "0640" false
    _mp_root_dir "app/static/feedback_screenshots" "0750" "0640" false
    _mp_root_dir "exports" "0750" "0640" false
    _mp_root_dir "data" "0750" "0640" true
    _mp_root_dir "data/keys" "0700" "0600" false
    _mp_root_dir "data/federation_keys" "0700" "0600" false
  else
    _mp_nonroot_parent "app/static" "0755" ""
    _mp_nonroot_parent "app/static/uploads" "0750" "u:${app_uid}:rx,m::rx"
    _mp_nonroot_dir "app/static/covers" "public" false
    _mp_nonroot_dir "app/static/gallery" "public" false
    _mp_nonroot_dir "app/static/uploads/raw_covers" "private" false
    _mp_nonroot_dir "app/static/feedback_screenshots" "private" false
    _mp_nonroot_dir "exports" "private" false
    _mp_nonroot_dir "data" "private" true
    _mp_nonroot_dir "data/keys" "key" false
    _mp_nonroot_dir "data/federation_keys" "key" false
  fi

  return "${had_error}"
}

MOUNT_PERMS_SCRIPT=""
if [[ -f "./scripts/ensure_mount_perms.sh" ]]; then
  MOUNT_PERMS_SCRIPT="./scripts/ensure_mount_perms.sh"
elif [[ -n "${SCRIPT_DIR}" && -f "${SCRIPT_DIR}/ensure_mount_perms.sh" ]]; then
  MOUNT_PERMS_SCRIPT="${SCRIPT_DIR}/ensure_mount_perms.sh"
fi

if [[ -n "${MOUNT_PERMS_SCRIPT}" ]]; then
  bash "${MOUNT_PERMS_SCRIPT}" .
else
  ensure_mount_perms_standalone
fi

# 5. Execute installer
echo "Launching iQoQo setup wizard..."
python3 "${INSTALLER_EXEC}" "${FORWARD_ARGS[@]}"

echo ""
echo "=========================================================="
echo "          Setup Complete!"
echo "=========================================================="
echo "Next step to start your iQoQo instance:"
echo ""
echo "  docker compose -f docker-compose.prebuilt.yml up -d"
echo ""
echo "To check logs and status:"
echo "  docker compose logs -f"
echo "  python3 ${INSTALLER_EXEC} --presync-check"
echo "=========================================================="
