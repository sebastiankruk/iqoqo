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

@test "clone.sh delegates mount permissions to ensure_mount_perms.sh" {
  run grep -F 'ensure_mount_perms.sh' scripts/clone.sh
  [ "$status" -eq 0 ]
  run grep -F '0755' scripts/ensure_mount_perms.sh
  [ "$status" -eq 0 ]
  run grep -F '0644' scripts/ensure_mount_perms.sh
  [ "$status" -eq 0 ]
  run grep -F '0750' scripts/ensure_mount_perms.sh
  [ "$status" -eq 0 ]
  run grep -F '0640' scripts/ensure_mount_perms.sh
  [ "$status" -eq 0 ]
}

@test "clone.sh does not DROP destination DB when source pg_dump fails (e.g. too many clients)" {
  local src_dir="${TEST_TEMP_DIR}/src_dump_fail"
  local dst_dir="${TEST_TEMP_DIR}/dst_dump_fail"
  local mock_bin="${TEST_TEMP_DIR}/mock_bin"
  local call_log="${TEST_TEMP_DIR}/calls.log"
  mkdir -p "${src_dir}" "${dst_dir}" "${mock_bin}"
  : > "${call_log}"
  printf 'POSTGRES_USER=iqoqo\nPOSTGRES_DB=iqoqo\n' > "${src_dir}/.env.prod"
  printf 'POSTGRES_USER=iqoqo\nPOSTGRES_DB=iqoqo\n' > "${dst_dir}/.env.preview"

  cat > "${mock_bin}/docker" <<EOF
#!/bin/bash
echo "docker \$*" >> "${call_log}"
if [[ "\$*" == *" ps -q db"* ]]; then
  echo "mock-db-container"
  exit 0
fi
if [[ "\$*" == *"pg_isready"* ]]; then
  exit 0
fi
if [[ "\$*" == *"pg_dump"* ]]; then
  echo 'pg_dump: error: connection to server on socket "/run/postgresql/.s.PGSQL.5432" failed: FATAL:  sorry, too many clients already' >&2
  exit 1
fi
exit 0
EOF
  chmod +x "${mock_bin}/docker"

  FORCE=1 PATH="${mock_bin}:${PATH}" run bash scripts/clone.sh "${src_dir}" prod "${dst_dir}" preview
  [ "$status" -ne 0 ]
  [[ "$output" =~ "too many clients" ]]
  ! grep -q "DROP DATABASE" "${call_log}"
  ! grep -q "CREATE DATABASE" "${call_log}"
}

@test "clone.sh dumps source DB before dropping destination DB and imports from staged file" {
  local src_dir="${TEST_TEMP_DIR}/src_dump_ok"
  local dst_dir="${TEST_TEMP_DIR}/dst_dump_ok"
  local mock_bin="${TEST_TEMP_DIR}/mock_bin_ok"
  local call_log="${TEST_TEMP_DIR}/calls_ok.log"
  mkdir -p "${src_dir}" "${dst_dir}" "${mock_bin}"
  : > "${call_log}"
  printf 'POSTGRES_USER=iqoqo\nPOSTGRES_DB=iqoqo\n' > "${src_dir}/.env.prod"
  printf 'POSTGRES_USER=iqoqo\nPOSTGRES_DB=iqoqo\n' > "${dst_dir}/.env.preview"

  cat > "${mock_bin}/docker" <<EOF
#!/bin/bash
echo "docker \$*" >> "${call_log}"
if [[ "\$*" == *" ps -q db"* ]]; then
  echo "mock-db-container"
  exit 0
fi
if [[ "\$*" == *"pg_isready"* ]]; then
  exit 0
fi
if [[ "\$*" == *"pg_dump"* ]]; then
  echo "CREATE TABLE books (id int);"
  exit 0
fi
exit 0
EOF
  chmod +x "${mock_bin}/docker"

  FORCE=1 PATH="${mock_bin}:${PATH}" run bash scripts/clone.sh "${src_dir}" prod "${dst_dir}" preview
  [ "$status" -eq 0 ]
  local dump_line drop_line
  dump_line="$(grep -n "pg_dump" "${call_log}" | head -n1 | cut -d: -f1)"
  drop_line="$(grep -n "DROP DATABASE" "${call_log}" | head -n1 | cut -d: -f1)"
  [ -n "${dump_line}" ]
  [ -n "${drop_line}" ]
  [ "${dump_line}" -lt "${drop_line}" ]
}

@test "clone.sh warns when ensure_mount_perms.sh and setfacl are both missing on non-root Linux" {
  local src_dir="${TEST_TEMP_DIR}/src_noacl"
  local dst_dir="${TEST_TEMP_DIR}/dst_noacl"
  local scripts_dir="${TEST_TEMP_DIR}/clone_only_scripts"
  local mock_bin="${TEST_TEMP_DIR}/mock_bin_noacl"
  local real_uid real_user real_group tool tpath
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${src_dir}" "${dst_dir}/app/static" "${dst_dir}/exports" "${scripts_dir}" "${mock_bin}"
  cp scripts/clone.sh "${scripts_dir}/clone.sh"
  chmod +x "${scripts_dir}/clone.sh"
  printf 'POSTGRES_USER=iqoqo\nPOSTGRES_DB=iqoqo\n' > "${src_dir}/.env.prod"
  printf 'POSTGRES_USER=iqoqo\nPOSTGRES_DB=iqoqo\n' > "${dst_dir}/.env.preview"

  for tool in bash env dirname basename pwd mkdir chmod cp rm cat grep cut head tail tr sed find mktemp; do
    tpath="$(command -v "$tool" || true)"
    [ -n "$tpath" ] && ln -sf "$tpath" "${mock_bin}/${tool}"
  done
  cat > "${mock_bin}/id" <<EOF
#!/bin/bash
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${mock_bin}/uname" <<'EOF'
#!/bin/bash
echo Linux
EOF
  cat > "${mock_bin}/docker" <<'EOF'
#!/bin/bash
if [[ "$*" == *" ps -q db"* ]]; then
  echo "mock-db-container"
  exit 0
fi
if [[ "$*" == *"pg_dump"* ]]; then
  echo "CREATE TABLE books (id int);"
  exit 0
fi
exit 0
EOF
  chmod +x "${mock_bin}/id" "${mock_bin}/uname" "${mock_bin}/docker"

  run env FORCE=1 PATH="${mock_bin}" bash "${scripts_dir}/clone.sh" "${src_dir}" prod "${dst_dir}" preview
  [ "$status" -eq 0 ]
  [[ "$output" =~ "setfacl" ]]
  [[ "$output" =~ "sudo apt-get install -y acl" ]]
  [[ "$output" =~ "make ensure-mount-perms" ]]
}
