#!/usr/bin/env bats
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

setup() {
  export TEST_TEMP_DIR="$(mktemp -d)"
  export MOCK_BIN="${TEST_TEMP_DIR}/mock_bin"
  export TARGET_DIR="${TEST_TEMP_DIR}/deploy_target"
  export CURL_LOG="${TEST_TEMP_DIR}/curl.log"
  export PY_LOG="${TEST_TEMP_DIR}/py.log"
  mkdir -p "${MOCK_BIN}" "${TARGET_DIR}"
}

teardown() {
  rm -rf "${TEST_TEMP_DIR}"
}

@test "install.sh fails cleanly when python3 is missing" {
  local iso_bin="${TEST_TEMP_DIR}/no_py_bin"
  mkdir -p "${iso_bin}"
  ln -s "$(command -v bash)" "${iso_bin}/bash"
  ln -s "$(command -v mkdir)" "${iso_bin}/mkdir"
  ln -s "$(command -v chmod)" "${iso_bin}/chmod"
  ln -s "$(command -v cat)" "${iso_bin}/cat"

  local script_path="${BATS_TEST_DIRNAME}/../../scripts/install.sh"
  run env -i PATH="${iso_bin}" "${iso_bin}/bash" "${script_path}" -d "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "python3 is required" ]]
}

@test "install.sh parses -d and -b, falls back on branch miss, creates bind dirs, and forwards args" {
  cat << 'EOF' > "${MOCK_BIN}/python3"
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${PY_LOG}"
exit 0
EOF
  chmod +x "${MOCK_BIN}/python3"

  cat << 'EOF' > "${MOCK_BIN}/curl"
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${CURL_LOG}"
url=""
out=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    http*) url="$1"; shift ;;
    *) shift ;;
  esac
done
if [[ "$url" == *"/nonexistent-branch/"* && "$url" == *"iqoqo_installer.py" ]]; then
  exit 22
fi
mkdir -p "$(dirname "$out")"
printf '#!/usr/bin/env python3\n' > "$out"
exit 0
EOF
  chmod +x "${MOCK_BIN}/curl"

  local script_path="${BATS_TEST_DIRNAME}/../../scripts/install.sh"
  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" \
    bash "${script_path}" -d "${TARGET_DIR}" -b "refs/heads/nonexistent-branch" --mode preview --non-interactive

  [ "$status" -eq 0 ]
  [[ "$output" =~ "Found installer wizard on branch main." ]]
  [ -d "${TARGET_DIR}/app/static/covers" ]
  [ -d "${TARGET_DIR}/data/keys" ]
  [ -d "${TARGET_DIR}/exports" ]
  [ -f "${TARGET_DIR}/iqoqo_installer.py" ]
  [ -f "${TARGET_DIR}/deploy/nginx.conf" ]
  grep -q -- '--mode preview --non-interactive' "${PY_LOG}"
  grep -q -- 'raw.githubusercontent.com/sebastiankruk/iqoqo/main/scripts/iqoqo_installer.py' "${CURL_LOG}"
}
