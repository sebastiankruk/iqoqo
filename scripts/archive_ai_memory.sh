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
# archive_ai_memory.sh — Pack old ai-memory folders into verified tar.gz files.
#
# Usage: scripts/archive_ai_memory.sh [--apply] [--current VERSION]
#                                     [--memory-dir DIR] [--min-age-hours N]
#   --apply           Actually archive (default is a dry run that changes nothing)
#   --current V       Current version (default: version in package.json)
#   --memory-dir DIR  ai-memory root (default: <repo>/.context/ai-memory)
#   --min-age-hours N Skip folders modified within N hours (default: 24)
#
# Retention: the current version and the highest version below it stay plain,
# as does any version newer than current. Every other sub-folder (older
# versions AND non-version folders such as agy/gemini/opencode) is archived to
# <memory-dir>/archive/versions/<name>.tar.gz. The `archive/` folder itself and
# loose files are never touched.
#
# Safety: archive to a temp name, verify with `tar -tzf` and a matching file
# count, move into place, and only then remove the source. A failure leaves the
# source untouched; remaining folders are still processed and the script exits
# non-zero at the end.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APPLY=0
CURRENT=""
MEMORY_DIR="${REPO_ROOT}/.context/ai-memory"
MIN_AGE_HOURS=24

while [ $# -gt 0 ]; do
    case "$1" in
        --apply) APPLY=1 ;;
        --current) CURRENT="${2:?--current needs a value}"; shift ;;
        --memory-dir) MEMORY_DIR="${2:?--memory-dir needs a value}"; shift ;;
        --min-age-hours) MIN_AGE_HOURS="${2:?--min-age-hours needs a value}"; shift ;;
        -h|--help) sed -n '17,37p' "$0"; exit 0 ;;
        *) echo "archive_ai_memory: unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done

if [ -z "$CURRENT" ]; then
    CURRENT="$(sed -n 's/^[[:space:]]*"version":[[:space:]]*"\([^"]*\)".*/\1/p' "${REPO_ROOT}/package.json" | head -n1)"
fi
if ! [[ "$CURRENT" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "archive_ai_memory: cannot determine current version (got '${CURRENT}')" >&2
    exit 2
fi
if [ ! -d "$MEMORY_DIR" ]; then
    echo "archive_ai_memory: memory dir not found: $MEMORY_DIR" >&2
    exit 2
fi

is_version() { [[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; }
# version_lt A B -> success when A < B
version_lt() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n1)" = "$1" ]; }

# Find the previous version: highest version folder strictly below current.
PREVIOUS=""
for d in "$MEMORY_DIR"/*/; do
    [ -d "$d" ] || continue
    name="$(basename "$d")"
    is_version "$name" || continue
    if version_lt "$name" "$CURRENT"; then
        if [ -z "$PREVIOUS" ] || version_lt "$PREVIOUS" "$name"; then
            PREVIOUS="$name"
        fi
    fi
done

DEST_DIR="${MEMORY_DIR}/archive/versions"
FAILED=0
CANDIDATES=0
NOW="$(date +%s)"

for d in "$MEMORY_DIR"/*/; do
    [ -d "$d" ] || continue
    name="$(basename "$d")"
    [ "$name" = "archive" ] && continue
    if is_version "$name"; then
        [ "$name" = "$CURRENT" ] && continue
        [ "$name" = "$PREVIOUS" ] && continue
        if version_lt "$CURRENT" "$name"; then continue; fi
    fi

    # Skip folders with recent writes (any file or the folder itself).
    newest="$(find "$d" -type f -printf '%T@\n' 2>/dev/null | sort -n | tail -n1)"
    newest="${newest%%.*}"
    [ -z "$newest" ] && newest="$(stat -c %Y "$d")"
    age_hours=$(( (NOW - newest) / 3600 ))
    if [ "$age_hours" -lt "$MIN_AGE_HOURS" ]; then
        echo "skip    ${name} (modified ${age_hours}h ago, < ${MIN_AGE_HOURS}h)"
        continue
    fi

    CANDIDATES=$((CANDIDATES + 1))
    size="$(du -sh "$d" | cut -f1)"
    if [ "$APPLY" -ne 1 ]; then
        echo "would archive ${name} (${size}) -> archive/versions/${name}.tar.gz"
        continue
    fi

    mkdir -p "$DEST_DIR"
    target="${DEST_DIR}/${name}.tar.gz"
    if [ -e "$target" ]; then
        target="${DEST_DIR}/${name}-$(date +%Y%m%d%H%M%S).tar.gz"
    fi
    tmp="${target}.tmp.$$"

    src_count="$(find "$d" -type f | wc -l | tr -d ' ')"
    if ! tar -czf "$tmp" -C "$MEMORY_DIR" "$name"; then
        echo "FAILED  ${name}: tar create failed" >&2
        rm -f "$tmp"; FAILED=1; continue
    fi
    if ! tar -tzf "$tmp" >/dev/null; then
        echo "FAILED  ${name}: archive verification failed" >&2
        rm -f "$tmp"; FAILED=1; continue
    fi
    arc_count="$(tar -tzf "$tmp" | grep -vc '/$' || true)"
    if [ "$arc_count" != "$src_count" ]; then
        echo "FAILED  ${name}: file count mismatch (source ${src_count}, archive ${arc_count})" >&2
        rm -f "$tmp"; FAILED=1; continue
    fi
    if ! mv "$tmp" "$target"; then
        echo "FAILED  ${name}: could not move archive into place" >&2
        rm -f "$tmp"; FAILED=1; continue
    fi
    rm -rf "$d"
    echo "archived ${name} (${size}, ${src_count} files) -> ${target#"$MEMORY_DIR"/}"
done

if [ "$APPLY" -ne 1 ]; then
    echo "dry run: ${CANDIDATES} folder(s) eligible (current=${CURRENT}, previous=${PREVIOUS:-none}). Re-run with --apply."
fi
exit "$FAILED"
