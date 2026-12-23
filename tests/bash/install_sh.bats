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
  export ENSURE_PERMS_SRC="${BATS_TEST_DIRNAME}/../../scripts/ensure_mount_perms.sh"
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

setup_common_mocks() {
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
if [[ "$url" == *"/scripts/ensure_mount_perms.sh" ]]; then
  if [[ -n "${ENSURE_PERMS_SRC:-}" && -f "${ENSURE_PERMS_SRC}" ]]; then
    cp "${ENSURE_PERMS_SRC}" "$out"
    exit 0
  fi
  exit 22
fi
printf '#!/usr/bin/env python3\n' > "$out"
exit 0
EOF
  chmod +x "${MOCK_BIN}/curl"
}

seed_target_manifests() {
  mkdir -p "${TARGET_DIR}/deploy"
  : > "${TARGET_DIR}/docker-compose.yml"
  : > "${TARGET_DIR}/docker-compose.prebuilt.yml"
  : > "${TARGET_DIR}/docker-compose.monitoring.yml"
  : > "${TARGET_DIR}/deploy/nginx.conf"
  printf '#!/usr/bin/env python3\n' > "${TARGET_DIR}/iqoqo_installer.py"
  chmod +x "${TARGET_DIR}/iqoqo_installer.py"
}

get_octal_mode() {
  local path="$1"
  if [[ "$(uname -s)" == "Linux" ]]; then
    stat -c '%a' "$path"
  else
    stat -f '%Lp' "$path"
  fi
}

@test "install.sh contains no unsafe chmod a+rwX" {
  local script_path="${BATS_TEST_DIRNAME}/../../scripts/install.sh"
  run grep -nE '^[^#]*chmod.*a\+rwX' "${script_path}"
  [ "$status" -ne 0 ]
}

@test "install.sh parses -d and -b, falls back on branch miss, creates bind dirs, and forwards args" {
  setup_common_mocks

  local script_path="${BATS_TEST_DIRNAME}/../../scripts/install.sh"
  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" \
    bash "${script_path}" -d "${TARGET_DIR}" -b "refs/heads/nonexistent-branch" --mode preview --non-interactive

  [ "$status" -eq 0 ]
  [[ "$output" =~ "Found installer wizard on branch main." ]]
  [ -d "${TARGET_DIR}/app/static/covers" ]
  [ -d "${TARGET_DIR}/app/static/gallery" ]
  [ -d "${TARGET_DIR}/app/static/uploads/raw_covers" ]
  [ -d "${TARGET_DIR}/app/static/feedback_screenshots" ]
  [ -d "${TARGET_DIR}/data/keys" ]
  [ -d "${TARGET_DIR}/data/federation_keys" ]
  [ -d "${TARGET_DIR}/exports" ]
  [ -f "${TARGET_DIR}/iqoqo_installer.py" ]
  [ -f "${TARGET_DIR}/deploy/nginx.conf" ]
  grep -q -- '--mode preview --non-interactive' "${PY_LOG}"
  grep -q -- 'raw.githubusercontent.com/sebastiankruk/iqoqo/main/scripts/iqoqo_installer.py' "${CURL_LOG}"
}

@test "install.sh delegates to ./scripts/ensure_mount_perms.sh inside target dir" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  local perms_log="${TEST_TEMP_DIR}/perms.log"
  mkdir -p "${standalone_dir}" "${TARGET_DIR}/scripts"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  cat << 'EOF' > "${TARGET_DIR}/scripts/ensure_mount_perms.sh"
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${PERMS_LOG}"
exit 0
EOF
  chmod +x "${TARGET_DIR}/scripts/ensure_mount_perms.sh"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" PERMS_LOG="${perms_log}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive

  [ "$status" -eq 0 ]
  [ -f "${perms_log}" ]
  grep -qx '\.' "${perms_log}"
}

@test "install.sh delegates to sibling ensure_mount_perms.sh next to install.sh" {
  setup_common_mocks
  seed_target_manifests

  local checkout_dir="${TEST_TEMP_DIR}/checkout_scripts"
  local perms_log="${TEST_TEMP_DIR}/perms.log"
  mkdir -p "${checkout_dir}"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${checkout_dir}/install.sh"
  cat << 'EOF' > "${checkout_dir}/ensure_mount_perms.sh"
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${PERMS_LOG}"
exit 0
EOF
  chmod +x "${checkout_dir}/ensure_mount_perms.sh"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" PERMS_LOG="${perms_log}" \
    bash "${checkout_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive

  [ "$status" -eq 0 ]
  [ -f "${perms_log}" ]
  grep -qx '\.' "${perms_log}"
}

@test "install.sh standalone applies POSIX ACLs after base chmod on all mount dirs" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  local acl_log="${TEST_TEMP_DIR}/setfacl.log"
  local current_uid
  current_uid="$(id -u)"
  mkdir -p "${standalone_dir}" "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys" "${TARGET_DIR}/app/static/covers" "${TARGET_DIR}/app/static/feedback_screenshots"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  printf 'pem' > "${TARGET_DIR}/data/keys/private.pem"
  printf 'fed' > "${TARGET_DIR}/data/federation_keys/actor.pem"
  printf 'img' > "${TARGET_DIR}/app/static/covers/book.jpg"
  printf 'shot' > "${TARGET_DIR}/app/static/feedback_screenshots/s1.png"

  cat << 'EOF' > "${MOCK_BIN}/setfacl"
#!/usr/bin/env bash
target="${@: -1}"
mode="$(stat -c '%a' "$target" 2>/dev/null || stat -f '%Lp' "$target" 2>/dev/null || echo '???')"
printf '%s | mode=%s\n' "$*" "$mode" >> "${ACL_LOG}"
exit 0
EOF
  chmod +x "${MOCK_BIN}/setfacl"

  # Pipe via stdin to also mimic `curl ... | bash -s --`
  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" ACL_LOG="${acl_log}" ENSURE_PERMS_SRC="${BATS_TEST_DIRNAME}/../../scripts/ensure_mount_perms.sh" \
    bash -s -- -d "${TARGET_DIR}" --non-interactive < "${standalone_dir}/install.sh"

  [ "$status" -eq 0 ]
  [ -d "${TARGET_DIR}/app/static/feedback_screenshots" ]
  [ -d "${TARGET_DIR}/data/keys" ]
  [ -d "${TARGET_DIR}/data/federation_keys" ]

  local expected_dir_acl="u:10001:rwx,d:u:10001:rwx,d:u:${current_uid}:rwx,m::rwx"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/app/static/covers | mode=755" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/app/static/gallery | mode=755" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/app/static/uploads/raw_covers | mode=750" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/app/static/feedback_screenshots | mode=750" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/exports | mode=750" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/data | mode=750" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/data/keys | mode=700" "${acl_log}"
  grep -qF -- "-m ${expected_dir_acl} ${TARGET_DIR}/data/federation_keys | mode=700" "${acl_log}"
  grep -qF -- "-m u:10001:rw,m::rw ${TARGET_DIR}/data/keys/private.pem | mode=600" "${acl_log}"
  grep -qF -- "-m u:10001:rw,m::rw ${TARGET_DIR}/data/federation_keys/actor.pem | mode=600" "${acl_log}"
  grep -qF -- "-m u:10001:rw,m::rw ${TARGET_DIR}/app/static/covers/book.jpg | mode=644" "${acl_log}"
  grep -qF -- "-m u:10001:rw,m::rw ${TARGET_DIR}/app/static/feedback_screenshots/s1.png | mode=640" "${acl_log}"
}

@test "install.sh standalone warns and fails closed on key dirs when setfacl is missing on Linux" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  local no_acl_bin="${TEST_TEMP_DIR}/no_acl_bin"
  mkdir -p "${standalone_dir}" "${no_acl_bin}" \
    "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys" \
    "${TARGET_DIR}/app/static/covers" "${TARGET_DIR}/app/static/feedback_screenshots"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  chmod 0700 "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys"
  printf 'pem' > "${TARGET_DIR}/data/keys/private.pem"
  printf 'img' > "${TARGET_DIR}/app/static/covers/book.jpg"

  local cmd
  for cmd in bash mkdir chmod chown find stat id dirname grep cat printf mktemp cp rm sed tr basename; do
    ln -s "$(command -v "$cmd")" "${no_acl_bin}/${cmd}"
  done
  ln -s "${MOCK_BIN}/python3" "${no_acl_bin}/python3"
  ln -s "${MOCK_BIN}/curl" "${no_acl_bin}/curl"
  cat << 'EOF' > "${no_acl_bin}/uname"
#!/usr/bin/env bash
echo "Linux"
EOF
  chmod +x "${no_acl_bin}/uname"

  run env -i PATH="${no_acl_bin}" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" ENSURE_PERMS_SRC="${ENSURE_PERMS_SRC}" \
    "${no_acl_bin}/bash" "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive

  [ "$status" -eq 1 ]
  [[ "$output" =~ "sudo apt-get install -y acl" ]]
  [[ "$output" =~ "refusing sticky 1777 fallback" ]]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/covers")" = "1777" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/feedback_screenshots")" = "1777" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/federation_keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys/private.pem")" = "600" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/covers/book.jpg")" = "644" ]
}

@test "install.sh standalone fails closed on key dirs when setfacl fails at runtime" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  mkdir -p "${standalone_dir}" "${TARGET_DIR}/data/keys" "${TARGET_DIR}/app/static/feedback_screenshots"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  chmod 0700 "${TARGET_DIR}/data/keys"
  printf 'pem' > "${TARGET_DIR}/data/keys/private.pem"

  cat << 'EOF' > "${MOCK_BIN}/setfacl"
#!/usr/bin/env bash
exit 1
EOF
  chmod +x "${MOCK_BIN}/setfacl"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive

  [ "$status" -eq 1 ]
  [[ "$output" =~ "applying sticky 1777 fallback" ]]
  [[ "$output" =~ "refusing sticky 1777 fallback" ]]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/feedback_screenshots")" = "1777" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys/private.pem")" = "600" ]
}

@test "install.sh standalone chowns mount dirs to 10001 when running as root" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  local chown_log="${TEST_TEMP_DIR}/chown.log"
  mkdir -p "${standalone_dir}" "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys" "${TARGET_DIR}/app/static/feedback_screenshots"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  printf 'pem' > "${TARGET_DIR}/data/keys/private.pem"
  printf 'fed' > "${TARGET_DIR}/data/federation_keys/actor.pem"

  cat << 'EOF' > "${MOCK_BIN}/id"
#!/usr/bin/env bash
case "${1:-}" in
  -u) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo 0 ;;
esac
EOF
  chmod +x "${MOCK_BIN}/id"

  cat << 'EOF' > "${MOCK_BIN}/chown"
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${CHOWN_LOG}"
exit 0
EOF
  chmod +x "${MOCK_BIN}/chown"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" CHOWN_LOG="${chown_log}" ENSURE_PERMS_SRC="${BATS_TEST_DIRNAME}/../../scripts/ensure_mount_perms.sh" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive

  [ "$status" -eq 0 ]
  grep -qx "10001:10001 ${TARGET_DIR}/app/static/uploads" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/app/static/covers" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/app/static/gallery" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/app/static/uploads/raw_covers" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/app/static/feedback_screenshots" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/exports" "${chown_log}"
  grep -qx "\\-P 10001:10001 ${TARGET_DIR}/data" "${chown_log}"
  ! grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/data" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/data/keys" "${chown_log}"
  grep -qx "\\-RP 10001:10001 ${TARGET_DIR}/data/federation_keys" "${chown_log}"
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys/private.pem")" = "600" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/federation_keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/federation_keys/actor.pem")" = "600" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/feedback_screenshots")" = "750" ]
}

@test "install.sh fetches ensure_mount_perms.sh from the matching ref instead of embedding it" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  mkdir -p "${standalone_dir}"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" -b "release/1.4.2" --non-interactive
  [ "$status" -eq 0 ]
  grep -q 'sebastiankruk/iqoqo/release/1.4.2/scripts/ensure_mount_perms.sh' "${CURL_LOG}"
  [ -d "${TARGET_DIR}/data/federation_keys" ]
}

@test "install.sh rejects a fetched helper that fails bash -n and uses the minimal fallback" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  local bad_helper="${TEST_TEMP_DIR}/bad_helper.sh"
  mkdir -p "${standalone_dir}"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  printf 'if then fi (((\n' > "${bad_helper}"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" ENSURE_PERMS_SRC="${bad_helper}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive
  [ "$status" -eq 0 ]
  [[ "$output" =~ "minimal mount setup" ]]
  [ -d "${TARGET_DIR}/data/keys" ]
  [ -d "${TARGET_DIR}/app/static/feedback_screenshots" ]
}

@test "install.sh no longer embeds a duplicate ACL helper" {
  run grep -c 'setfacl' "${BATS_TEST_DIRNAME}/../../scripts/install.sh"
  [ "$output" -le 2 ]
}

@test "install.sh falls back cleanly when curl fails (exit 22) or returns an empty helper" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone"
  mkdir -p "${standalone_dir}"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"

  # Case 1: curl returns exit 22 (offline)
  cat << 'EOF' > "${MOCK_BIN}/curl"
#!/usr/bin/env bash
exit 22
EOF
  chmod +x "${MOCK_BIN}/curl"

  run env PATH="${MOCK_BIN}:$PATH" PY_LOG="${PY_LOG}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive
  [ "$status" -eq 0 ]
  [[ "$output" =~ "minimal mount setup" ]]

  # Case 2: curl succeeds with an empty file
  local iso_tmp="${TEST_TEMP_DIR}/empty_tmp"
  mkdir -p "${iso_tmp}"
  cat << 'EOF' > "${MOCK_BIN}/curl"
#!/usr/bin/env bash
out=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    *) shift ;;
  esac
done
: > "$out"
exit 0
EOF
  chmod +x "${MOCK_BIN}/curl"

  run env TMPDIR="${iso_tmp}" PATH="${MOCK_BIN}:$PATH" PY_LOG="${PY_LOG}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive
  [ "$status" -eq 0 ]
  [[ "$output" =~ "minimal mount setup" ]]
  run find "${iso_tmp}" -name 'iqoqo_mount_perms.*'
  [ -z "$output" ]
}

@test "install.sh root offline fallback restores explicit modes, guards symlinks, and protects keys" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone_root"
  local outside_dir="${TEST_TEMP_DIR}/outside_root"
  local outside_data="${TEST_TEMP_DIR}/outside_data"
  local chown_log="${TEST_TEMP_DIR}/root_fb_chown.log"
  mkdir -p "${standalone_dir}" "${outside_dir}" "${outside_data}" \
    "${TARGET_DIR}/app/static/gallery" \
    "${TARGET_DIR}/app/static/uploads/raw_covers" \
    "${TARGET_DIR}/app/static/feedback_screenshots" \
    "${TARGET_DIR}/exports" \
    "${TARGET_DIR}/data/sub" \
    "${TARGET_DIR}/data/keys" \
    "${TARGET_DIR}/data/federation_keys"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  ln -s "${outside_dir}" "${TARGET_DIR}/app/static/covers"
  ln -s "${outside_data}" "${TARGET_DIR}/data/linked_sub"
  chmod 0700 "${outside_dir}"
  chmod 0755 "${outside_data}"
  printf 'img' > "${TARGET_DIR}/app/static/gallery/g.jpg"
  printf 'shot' > "${TARGET_DIR}/app/static/feedback_screenshots/s.png"
  printf 'csv' > "${TARGET_DIR}/exports/e.csv"
  printf 'state' > "${TARGET_DIR}/data/state.json"
  printf 'stray' > "${TARGET_DIR}/data/stray.pem"
  printf 'nested' > "${TARGET_DIR}/data/sub/n.dat"
  printf 'nested_pem' > "${TARGET_DIR}/data/sub/n.pem"
  printf 'pem' > "${TARGET_DIR}/data/keys/server.pem"
  printf 'fed' > "${TARGET_DIR}/data/federation_keys/actor.pem"
  chmod 0666 "${TARGET_DIR}/app/static/gallery/g.jpg" \
    "${TARGET_DIR}/app/static/feedback_screenshots/s.png" \
    "${TARGET_DIR}/exports/e.csv" \
    "${TARGET_DIR}/data/state.json" \
    "${TARGET_DIR}/data/stray.pem" \
    "${TARGET_DIR}/data/sub/n.dat" \
    "${TARGET_DIR}/data/sub/n.pem" \
    "${TARGET_DIR}/data/keys/server.pem" \
    "${TARGET_DIR}/data/federation_keys/actor.pem"

  cat << 'EOF' > "${MOCK_BIN}/curl"
#!/usr/bin/env bash
exit 22
EOF
  cat << 'EOF' > "${MOCK_BIN}/id"
#!/usr/bin/env bash
case "${1:-}" in
  -u) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo 0 ;;
esac
EOF
  cat << 'EOF' > "${MOCK_BIN}/chown"
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${CHOWN_LOG}"
exit 0
EOF
  chmod +x "${MOCK_BIN}/curl" "${MOCK_BIN}/id" "${MOCK_BIN}/chown"

  run env PATH="${MOCK_BIN}:$PATH" PY_LOG="${PY_LOG}" CHOWN_LOG="${chown_log}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive
  [ "$status" -eq 0 ]
  [[ "$output" =~ "minimal mount setup" ]]
  [ -s "${chown_log}" ]
  grep -q -- "-RP 10001:10001 data/keys" "${chown_log}"
  ! grep -q "app/static/covers" "${chown_log}"
  ! grep -q "linked_sub" "${chown_log}"
  [ "$(get_octal_mode "${outside_dir}")" = "700" ]
  [ "$(get_octal_mode "${outside_data}")" = "755" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static")" = "755" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/uploads")" = "750" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/uploads/raw_covers")" = "750" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/gallery")" = "755" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/gallery/g.jpg")" = "644" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/feedback_screenshots")" = "750" ]
  [ "$(get_octal_mode "${TARGET_DIR}/app/static/feedback_screenshots/s.png")" = "640" ]
  [ "$(get_octal_mode "${TARGET_DIR}/exports")" = "750" ]
  [ "$(get_octal_mode "${TARGET_DIR}/exports/e.csv")" = "640" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data")" = "750" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/state.json")" = "640" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/stray.pem")" = "600" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/sub/n.dat")" = "640" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/sub/n.pem")" = "600" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/keys/server.pem")" = "600" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/federation_keys")" = "700" ]
  [ "$(get_octal_mode "${TARGET_DIR}/data/federation_keys/actor.pem")" = "600" ]
}

@test "install.sh removes fetched helper temp file on helper failure and SIGTERM via trap" {
  setup_common_mocks
  seed_target_manifests

  local standalone_dir="${TEST_TEMP_DIR}/standalone_trap"
  local failing_helper="${TEST_TEMP_DIR}/failing_helper.sh"
  local iso_tmp="${TEST_TEMP_DIR}/iso_tmp"
  mkdir -p "${standalone_dir}" "${iso_tmp}"
  cp "${BATS_TEST_DIRNAME}/../../scripts/install.sh" "${standalone_dir}/install.sh"
  printf '#!/usr/bin/env bash\nexit 42\n' > "${failing_helper}"

  run env TMPDIR="${iso_tmp}" PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" ENSURE_PERMS_SRC="${failing_helper}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive
  [ "$status" -eq 42 ]
  run find "${iso_tmp}" -name 'iqoqo_mount_perms.*'
  [ "$status" -eq 0 ]
  [ -z "$output" ]

  # SIGTERM during helper execution cleans up temp file and exits 143
  local sig_helper="${TEST_TEMP_DIR}/sig_helper.sh"
  printf '#!/usr/bin/env bash\nkill -TERM "$PPID"\nsleep 2\n' > "${sig_helper}"
  run env TMPDIR="${iso_tmp}" PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" PY_LOG="${PY_LOG}" ENSURE_PERMS_SRC="${sig_helper}" \
    bash "${standalone_dir}/install.sh" -d "${TARGET_DIR}" --non-interactive
  [ "$status" -eq 143 ]
  run find "${iso_tmp}" -name 'iqoqo_mount_perms.*'
  [ -z "$output" ]
}

@test "install.sh rejects invalid branch/tag references and missing flag values" {
  setup_common_mocks
  local script_path="${BATS_TEST_DIRNAME}/../../scripts/install.sh"

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" bash "${script_path}" -d "${TARGET_DIR}" -b "../evil/repo"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Invalid branch or tag" ]]
  [ ! -s "${CURL_LOG}" ]

  run env PATH="${MOCK_BIN}:$PATH" CURL_LOG="${CURL_LOG}" IQOQO_BRANCH="a//b" bash "${script_path}" -d "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Invalid branch or tag" ]]

  run env PATH="${MOCK_BIN}:$PATH" bash "${script_path}" -b
  [ "$status" -eq 1 ]
  [[ "$output" =~ "requires a branch or tag argument" ]]
}
