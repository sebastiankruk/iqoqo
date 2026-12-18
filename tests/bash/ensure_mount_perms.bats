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
# tests/bash/ensure_mount_perms.bats
# Tests for scripts/ensure_mount_perms.sh across root, non-root + setfacl,
# non-root without setfacl, 10001-owned skip, and third-party-owned error paths.

SCRIPT="${BATS_TEST_DIRNAME}/../../scripts/ensure_mount_perms.sh"

setup() {
  export TEST_TEMP_DIR="$(mktemp -d)"
  export TARGET_DIR="${TEST_TEMP_DIR}/deploy"
  export MOCK_BIN="${TEST_TEMP_DIR}/mock_bin"
  export CALL_LOG="${TEST_TEMP_DIR}/calls.log"
  mkdir -p "${TARGET_DIR}" "${MOCK_BIN}"
  : > "${CALL_LOG}"
}

teardown() {
  rm -rf "${TEST_TEMP_DIR}"
}

# Build an isolated bin dir containing only needed standard tools plus mocks.
setup_isolated_bin() {
  local tool tpath
  for tool in bash env dirname basename pwd mkdir find chmod chown stat grep sed tr cat printf rm uname; do
    tpath="$(command -v "$tool" || true)"
    if [ -n "$tpath" ] && [ ! -e "${MOCK_BIN}/${tool}" ]; then
      ln -sf "$tpath" "${MOCK_BIN}/${tool}"
    fi
  done
}

@test "ensure_mount_perms.sh contains no chmod a+rwX command" {
  run grep -nE '^[[:space:]]*[^#].*a\+rwX' "${SCRIPT}"
  [ "$status" -ne 0 ]
}

@test "ensure_mount_perms.sh creates all 8 mount dirs and chowns to 10001:10001 as root" {
  cat > "${MOCK_BIN}/id" <<'EOF'
#!/bin/sh
case "$1" in
  -u) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo 0 ;;
esac
EOF
  cat > "${MOCK_BIN}/chown" <<EOF
#!/bin/sh
echo "chown \$*" >> "${CALL_LOG}"
EOF
  cat > "${MOCK_BIN}/chmod" <<EOF
#!/bin/sh
echo "chmod \$*" >> "${CALL_LOG}"
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/chown" "${MOCK_BIN}/chmod" "${MOCK_BIN}/uname"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]

  for rel in app/static/covers app/static/gallery app/static/uploads/raw_covers app/static/feedback_screenshots exports data data/keys data/federation_keys; do
    [ -d "${TARGET_DIR}/${rel}" ]
  done

  grep -q "chown -R 10001:10001 ${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  grep -q "chown -R 10001:10001 ${TARGET_DIR}/app/static/gallery" "${CALL_LOG}"
  grep -q "chown -R 10001:10001 ${TARGET_DIR}/app/static/uploads/raw_covers" "${CALL_LOG}"
  grep -q "chown -R 10001:10001 ${TARGET_DIR}/app/static/feedback_screenshots" "${CALL_LOG}"
  grep -q "chown -R 10001:10001 ${TARGET_DIR}/exports" "${CALL_LOG}"
  grep -q "chown 10001:10001 ${TARGET_DIR}/data" "${CALL_LOG}"
  grep -q "chown -R 10001:10001 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  grep -q "chown -R 10001:10001 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
  grep -q "chmod 0755 ${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  grep -q "chmod 0750 ${TARGET_DIR}/app/static/feedback_screenshots" "${CALL_LOG}"
  grep -q "chmod 0700 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  grep -q "chmod 0700 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh applies base chmod BEFORE setfacl on non-root Linux host" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/app/static/covers" "${TARGET_DIR}/app/static/feedback_screenshots" "${TARGET_DIR}/data/keys"
  echo "cover" > "${TARGET_DIR}/app/static/covers/a.jpg"
  echo "key" > "${TARGET_DIR}/data/keys/server.pem"

  cat > "${MOCK_BIN}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${MOCK_BIN}/stat" <<EOF
#!/bin/sh
if [ "\$1" = "-c" ] && [ "\$2" = "%u" ]; then
  echo ${real_uid}
elif [ "\$1" = "-c" ] && [ "\$2" = "%a" ]; then
  echo 755
else
  /usr/bin/stat "\$@"
fi
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${MOCK_BIN}/setfacl" <<EOF
#!/bin/sh
echo "setfacl \$*" >> "${CALL_LOG}"
EOF
  cat > "${MOCK_BIN}/getfacl" <<'EOF'
#!/bin/sh
# Return empty/minimal ACLs so apply_acl_to_dir executes
echo "user::rwx"
echo "group::r-x"
echo "other::r-x"
EOF
  cat > "${MOCK_BIN}/chmod" <<EOF
#!/bin/sh
echo "chmod \$*" >> "${CALL_LOG}"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/getfacl" "${MOCK_BIN}/chmod"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]

  # Verify chmod ran BEFORE setfacl for covers
  chmod_line="$(grep -n "chmod 0755 ${TARGET_DIR}/app/static/covers" "${CALL_LOG}" | head -n1 | cut -d: -f1)"
  setfacl_line="$(grep -n "setfacl -m u:10001:rwx,d:u:10001:rwx,d:u:${real_uid}:rwx,m::rwx ${TARGET_DIR}/app/static/covers" "${CALL_LOG}" | head -n1 | cut -d: -f1)"
  [ -n "${chmod_line}" ]
  [ -n "${setfacl_line}" ]
  [ "${chmod_line}" -lt "${setfacl_line}" ]

  grep -q "chmod 0644 ${TARGET_DIR}/app/static/covers/a.jpg" "${CALL_LOG}"
  grep -q "setfacl -m u:10001:rw,m::rw ${TARGET_DIR}/app/static/covers/a.jpg" "${CALL_LOG}"
  grep -q "chmod 0750 ${TARGET_DIR}/app/static/feedback_screenshots" "${CALL_LOG}"
  grep -q "setfacl -m u:10001:rwx,d:u:10001:rwx,d:u:${real_uid}:rwx,m::rwx ${TARGET_DIR}/app/static/feedback_screenshots" "${CALL_LOG}"
  grep -q "chmod 0700 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  grep -q "chmod 0600 ${TARGET_DIR}/data/keys/server.pem" "${CALL_LOG}"
  grep -q "setfacl -m u:10001:rw,m::rw ${TARGET_DIR}/data/keys/server.pem" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh skips directories already owned by UID 10001" {
  cat > "${MOCK_BIN}/id" <<'EOF'
#!/bin/sh
case "$1" in
  -u) echo 1000 ;;
  -un) echo testuser ;;
  -gn) echo testgroup ;;
  *) echo 1000 ;;
esac
EOF
  cat > "${MOCK_BIN}/stat" <<'EOF'
#!/bin/sh
if [ "$1" = "-c" ] && [ "$2" = "%u" ]; then
  echo 10001
else
  /usr/bin/stat "$@"
fi
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${MOCK_BIN}/setfacl" <<EOF
#!/bin/sh
echo "setfacl \$*" >> "${CALL_LOG}"
EOF
  cat > "${MOCK_BIN}/chmod" <<EOF
#!/bin/sh
echo "chmod \$*" >> "${CALL_LOG}"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/chmod"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  [ ! -s "${CALL_LOG}" ]
}

@test "ensure_mount_perms.sh skips recursion when getfacl already matches expected ACLs" {
  mkdir -p "${TARGET_DIR}/app/static/covers"
  echo "cover" > "${TARGET_DIR}/app/static/covers/existing.jpg"

  cat > "${MOCK_BIN}/id" <<'EOF'
#!/bin/sh
case "$1" in
  -u) echo 1000 ;;
  -un) echo testuser ;;
  -gn) echo testgroup ;;
  *) echo 1000 ;;
esac
EOF
  cat > "${MOCK_BIN}/stat" <<'EOF'
#!/bin/sh
if [ "$1" = "-c" ] && [ "$2" = "%u" ]; then
  echo 1000
else
  /usr/bin/stat "$@"
fi
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${MOCK_BIN}/setfacl" <<EOF
#!/bin/sh
echo "setfacl \$*" >> "${CALL_LOG}"
EOF
  cat > "${MOCK_BIN}/getfacl" <<EOF
#!/bin/sh
dir="\$2"
other="---"
case "\$dir" in
  */covers|*/gallery) other="r-x" ;;
esac
printf 'user::rwx\nuser:10001:rwx\nmask::rwx\nother::%s\ndefault:user::rwx\ndefault:user:1000:rwx\ndefault:user:10001:rwx\ndefault:mask::rwx\n' "\$other"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/getfacl"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  ! grep -q "existing.jpg" "${CALL_LOG}"
  ! grep -q "covers" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh falls back to sticky 1777 and warns on Linux without setfacl" {
  mkdir -p "${TARGET_DIR}/data/keys" "${TARGET_DIR}/app/static/feedback_screenshots"
  echo "pemdata" > "${TARGET_DIR}/data/keys/server.pem"
  chmod 0644 "${TARGET_DIR}/data/keys/server.pem"

  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  chmod +x "${MOCK_BIN}/uname"
  setup_isolated_bin

  # Ensure id exists (non-root) in isolated PATH with NO setfacl/getfacl
  ln -sf "$(command -v id)" "${MOCK_BIN}/id"

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "sudo apt-get install -y acl" ]]
  [[ "$output" =~ "1777" ]]

  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/covers")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/feedback_screenshots")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/keys")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/keys/server.pem")" = "600" ]
}

@test "ensure_mount_perms.sh emits explicit sudo chown remediation for nobody-owned directory" {
  mkdir -p "${TARGET_DIR}/app/static/feedback_screenshots"

  cat > "${MOCK_BIN}/id" <<'EOF'
#!/bin/sh
case "$1" in
  -u) echo 1000 ;;
  -un) echo testuser ;;
  -gn) echo testgroup ;;
  *) echo 1000 ;;
esac
EOF
  cat > "${MOCK_BIN}/stat" <<EOF
#!/bin/sh
target="\$3"
if [ "\$1" = "-c" ] && [ "\$2" = "%u" ]; then
  if [ "\$target" = "${TARGET_DIR}/app/static/feedback_screenshots" ]; then
    echo 65534
  else
    echo 10001
  fi
elif [ "\$1" = "-c" ] && [ "\$2" = "%a" ]; then
  echo 755
else
  /usr/bin/stat "\$@"
fi
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "owned by UID 65534" ]]
  [[ "$output" =~ "sudo chown -R testuser:testgroup" ]]
  [[ "$output" =~ "feedback_screenshots" ]]
}
