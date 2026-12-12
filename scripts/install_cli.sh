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
# Bootstrap installer for the standalone iqoqo CLI zipapp (.pyz) with strict SHA-256 verification.

set -euo pipefail

REPO="${IQOQO_CLI_REPO:-sebastiankruk/iqoqo}"
VERSION="${IQOQO_CLI_VERSION:-latest}"
PREFIX="${IQOQO_CLI_PREFIX:-${HOME}/.local}"
BASE_URL="${IQOQO_CLI_BASE_URL:-}"
DRY_RUN=0

usage() {
    cat <<'EOF'
Usage: install_cli.sh [OPTIONS]

Install the standalone iqoqo CLI (.pyz) with strict SHA-256 verification.

Options:
  --version <ver>   Release version to install (e.g. 1.3.1 or latest; default: latest)
  --prefix <dir>    Installation prefix (installs to <prefix>/bin/iqoqo; default: ~/.local)
  --base-url <url>  Override release download base URL (for mirrors or testing)
  --dry-run         Print planned actions without downloading or installing
  -h, --help        Show this help message
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --version)
            [ $# -ge 2 ] || { echo "Error: --version requires an argument" >&2; exit 2; }
            VERSION="$2"
            shift 2
            ;;
        --prefix)
            [ $# -ge 2 ] || { echo "Error: --prefix requires an argument" >&2; exit 2; }
            PREFIX="$2"
            shift 2
            ;;
        --base-url)
            [ $# -ge 2 ] || { echo "Error: --base-url requires an argument" >&2; exit 2; }
            BASE_URL="$2"
            shift 2
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

VERSION="${VERSION#v}"

if [ -z "$BASE_URL" ]; then
    if [ "$VERSION" = "latest" ]; then
        BASE_URL="https://github.com/${REPO}/releases/latest/download"
    else
        BASE_URL="https://github.com/${REPO}/releases/download/v${VERSION}"
    fi
fi
BASE_URL="${BASE_URL%/}"

BIN_DIR="${PREFIX}/bin"
TARGET_BIN="${BIN_DIR}/iqoqo"
SUMS_URL="${BASE_URL}/SHA256SUMS.txt"

if [ "$DRY_RUN" -eq 1 ]; then
    if [ "$VERSION" = "latest" ]; then
        echo "[dry-run] Would fetch checksums from: ${SUMS_URL}"
        echo "[dry-run] Would resolve latest iqoqo-<version>.pyz from SHA256SUMS.txt"
    else
        echo "[dry-run] Would fetch checksums from: ${SUMS_URL}"
        echo "[dry-run] Would download: ${BASE_URL}/iqoqo-${VERSION}.pyz"
    fi
    echo "[dry-run] Would verify SHA-256 checksum against SHA256SUMS.txt"
    echo "[dry-run] Would install executable to: ${TARGET_BIN}"
    exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required to run the iqoqo CLI." >&2
    exit 1
fi

fetch_file() {
    local url="$1"
    local dest="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" -o "$dest"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "$dest" "$url"
    else
        echo "Error: curl or wget is required to download ${url}" >&2
        exit 1
    fi
}

compute_sha256() {
    local file_path="$1"
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$file_path" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$file_path" | awk '{print $1}'
    else
        python3 -c 'import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$file_path"
    fi
}

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

SUMS_FILE="${TMP_DIR}/SHA256SUMS.txt"
fetch_file "$SUMS_URL" "$SUMS_FILE"

if [ "$VERSION" = "latest" ]; then
    ARTIFACT_NAME="$(awk '/iqoqo-[^ ]+\.pyz$/ {print $2; exit}' "$SUMS_FILE")"
    if [ -z "$ARTIFACT_NAME" ]; then
        echo "Error: Could not find iqoqo-*.pyz entry in SHA256SUMS.txt" >&2
        exit 1
    fi
else
    ARTIFACT_NAME="iqoqo-${VERSION}.pyz"
fi

EXPECTED_HASH="$(awk -v name="$ARTIFACT_NAME" '$2 == name {print $1; exit}' "$SUMS_FILE")"
if [ -z "$EXPECTED_HASH" ]; then
    echo "Error: Missing SHA-256 entry for ${ARTIFACT_NAME} in SHA256SUMS.txt" >&2
    exit 1
fi

PYZ_FILE="${TMP_DIR}/${ARTIFACT_NAME}"
fetch_file "${BASE_URL}/${ARTIFACT_NAME}" "$PYZ_FILE"

ACTUAL_HASH="$(compute_sha256 "$PYZ_FILE")"
if [ "$ACTUAL_HASH" != "$EXPECTED_HASH" ]; then
    echo "Error: SHA-256 verification failed for ${ARTIFACT_NAME}!" >&2
    echo "  Expected: ${EXPECTED_HASH}" >&2
    echo "  Actual:   ${ACTUAL_HASH}" >&2
    exit 1
fi

mkdir -p "$BIN_DIR"
cp "$PYZ_FILE" "$TARGET_BIN"
chmod 0755 "$TARGET_BIN"

echo "Installed ${ARTIFACT_NAME} to ${TARGET_BIN} (SHA-256 verified)."
