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
  export GH_ARGS_FILE="${TEST_TEMP_DIR}/gh_args.txt"
  mkdir -p "${MOCK_BIN}"
  printf '#!/usr/bin/env bash\nprintf "%%s\n" "$*" >> "%s"\nprintf '\''{"number":1,"state":"open","package":"glob"}\n'\''\n' "${GH_ARGS_FILE}" > "${MOCK_BIN}/gh"
  chmod +x "${MOCK_BIN}/gh"
}

teardown() {
  rm -rf "${TEST_TEMP_DIR}"
}

@test "get_alerts.sh fetches paginated open Dependabot alerts by default" {
  local work_dir="${TEST_TEMP_DIR}/work"
  mkdir -p "${work_dir}"
  local script_path="${BATS_TEST_DIRNAME}/../../.github/tools/get_alerts.sh"

  run bash -c "cd '${work_dir}' && PATH='${MOCK_BIN}':\"\$PATH\" bash '${script_path}'"
  [ "$status" -eq 0 ]
  [ -f "${work_dir}/.alerts.json" ]
  grep -q -- '--paginate' "${GH_ARGS_FILE}"
  grep -q -- 'state=open&per_page=100' "${GH_ARGS_FILE}"
  grep -q '"package":"glob"' "${work_dir}/.alerts.json"
}

@test "get_alerts.sh fetches all states when --all is passed" {
  local out_file="${TEST_TEMP_DIR}/all-alerts.json"
  local script_path="${BATS_TEST_DIRNAME}/../../.github/tools/get_alerts.sh"

  run env PATH="${MOCK_BIN}:$PATH" ALERTS_FILE="${out_file}" bash "${script_path}" --all
  [ "$status" -eq 0 ]
  [ -f "${out_file}" ]
  grep -q -- '--paginate' "${GH_ARGS_FILE}"
  grep -q -- '/repos/sebastiankruk/iqoqo/dependabot/alerts?per_page=100' "${GH_ARGS_FILE}"
  ! grep -q -- 'state=open' "${GH_ARGS_FILE}"
}

@test "get_alerts.sh prints usage on --help" {
  run bash .github/tools/get_alerts.sh --help
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Usage:" ]]
  [[ "$output" =~ "--all" ]]
}

@test "get_alerts.sh exits non-zero on unknown flag" {
  run bash .github/tools/get_alerts.sh --unknown-flag
  [ "$status" -ne 0 ]
  [[ "$output" =~ "Unknown option: --unknown-flag" ]]
}

@test ".gitignore ignores .alerts.json output file" {
  run grep -Fx '.alerts.json' .gitignore
  [ "$status" -eq 0 ]
}
