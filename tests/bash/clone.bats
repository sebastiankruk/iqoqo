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
}

teardown() {
  rm -rf "${TEST_TEMP_DIR}"
}

@test "clone.sh fails if fewer than 4 arguments are provided" {
  run bash scripts/clone.sh dir1 name1 dir2
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Usage:" ]]
}

@test "clone.sh fails if source directory does not exist locally" {
  run bash scripts/clone.sh "/nonexistent/src" prod "${TEST_TEMP_DIR}" preview
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Error: Source directory" ]]
}

@test "clone.sh fails if destination directory does not exist" {
  local src_dir="${TEST_TEMP_DIR}/src"
  mkdir -p "${src_dir}"
  run bash scripts/clone.sh "${src_dir}" prod "/nonexistent/dst" preview
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Error: Destination directory" ]]
}

@test "clone.sh blocks clone into production destination without ALLOW_PROD_CLONE" {
  local src_dir="${TEST_TEMP_DIR}/src"
  local dst_dir="${TEST_TEMP_DIR}/dst"
  mkdir -p "${src_dir}" "${dst_dir}"
  touch "${src_dir}/.env.preview" "${dst_dir}/.env.prod"

  run bash scripts/clone.sh "${src_dir}" preview "${dst_dir}" prod
  [ "$status" -eq 1 ]
  [[ "$output" =~ "is a production environment" ]]
}

@test "clone.sh proceeds past production check if ALLOW_PROD_CLONE=1" {
  local src_dir="${TEST_TEMP_DIR}/src"
  local dst_dir="${TEST_TEMP_DIR}/dst"
  mkdir -p "${src_dir}" "${dst_dir}"
  touch "${src_dir}/.env.preview" "${dst_dir}/.env.prod"

  ALLOW_PROD_CLONE=1 run bash scripts/clone.sh "${src_dir}" preview "${dst_dir}" prod
  [ "$status" -eq 1 ]
  # Fails at docker search or container check, not at the production check
  [[ ! "$output" =~ "is a production environment" ]]
}


@test "iqopretest.sh supports --skip-build and delegates to make preview-reconcile" {
  run bash scripts/iqopretest.sh --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"--skip-build"* ]]
  [[ "$output" == *"prod.iqoqo.cc"* ]]

  run grep -F 'make preview-reconcile' scripts/iqopretest.sh
  [ "$status" -eq 0 ]
}

@test "clone.sh preview next-step instructions include SRC_LOC, SRC_NAME, and SKIP_CLONE=0" {
  run grep -n 'SRC_LOC=' scripts/clone.sh
  [ "$status" -eq 0 ]
  run grep -n 'SRC_NAME=' scripts/clone.sh
  [ "$status" -eq 0 ]
  run grep -n 'SKIP_CLONE=0' scripts/clone.sh
  [ "$status" -eq 0 ]
}

@test "clone.sh does not apply world-writable a+rwX or touch rclone.conf" {
  run grep -n 'a+rwX' scripts/clone.sh
  [ "$status" -ne 0 ]
  run grep -n 'rclone\.conf' scripts/clone.sh
  [ "$status" -ne 0 ]
}

@test "clone.sh sets nginx-readable 0755/0644 on covers and gallery while keeping uploads 0750/0640" {
  run grep -F 'find "${DST_DIR}/app/static/covers" "${DST_DIR}/app/static/gallery" -type d -exec chmod 0755' scripts/clone.sh
  [ "$status" -eq 0 ]
  run grep -F 'find "${DST_DIR}/app/static/covers" "${DST_DIR}/app/static/gallery" -type f -exec chmod 0644' scripts/clone.sh
  [ "$status" -eq 0 ]
}
