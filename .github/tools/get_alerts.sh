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

set -euo pipefail

FETCH_ALL=0
ALERTS_OUTPUT="${ALERTS_FILE:-.alerts.json}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)
      FETCH_ALL=1
      shift
      ;;
    -h|--help)
      echo "Usage: $(basename "$0") [--all]"
      echo "  --all    Fetch all Dependabot alerts instead of open alerts only."
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      echo "Usage: $(basename "$0") [--all]" >&2
      exit 1
      ;;
  esac
done

if [[ "${FETCH_ALL}" -eq 1 ]]; then
  QUERY="per_page=100"
else
  QUERY="state=open&per_page=100"
fi

gh api --paginate "/repos/sebastiankruk/iqoqo/dependabot/alerts?${QUERY}" \
  --jq '.[] | {
    number:                   .number,
    state:                    .state,
    severity:                 .security_advisory.severity,
    summary:                  .security_advisory.summary,
    package:                  .dependency.package.name,
    ecosystem:                .dependency.package.ecosystem,
    vulnerable_version_range: .security_vulnerability.vulnerable_version_range,
    patched_versions:         .security_vulnerability.first_patched_version.identifier,
    manifest_path:            .dependency.manifest_path
  }' \
  > "${ALERTS_OUTPUT}" 2>&1
