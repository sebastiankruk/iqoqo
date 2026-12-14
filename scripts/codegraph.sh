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
# codegraph.sh — Deterministic CodeGraph CLI wrapper.
#
# Usage: scripts/codegraph.sh <codegraph args...>
#
# Resolution order: .venv/bin/codegraph, then `codegraph` on PATH. When neither
# exists, prints install instructions and exits 1 so callers get an actionable
# message instead of exit 127 ("command not found").

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ -x "${REPO_ROOT}/.venv/bin/codegraph" ]; then
    exec "${REPO_ROOT}/.venv/bin/codegraph" "$@"
elif command -v codegraph >/dev/null 2>&1; then
    exec codegraph "$@"
fi

echo "codegraph.sh: CodeGraph CLI not found (checked .venv/bin/codegraph and PATH)." >&2
echo "  Install the CodeGraph CLI (global npm package) or place it at .venv/bin/codegraph," >&2
echo "  then run: scripts/codegraph.sh index" >&2
exit 1
