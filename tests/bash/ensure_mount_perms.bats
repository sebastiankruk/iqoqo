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

  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/app/static/gallery" "${CALL_LOG}"
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/app/static/uploads/raw_covers" "${CALL_LOG}"
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/app/static/feedback_screenshots" "${CALL_LOG}"
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/exports" "${CALL_LOG}"
  grep -q "chown -P 10001:10001 ${TARGET_DIR}/data" "${CALL_LOG}"
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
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
  grep -q "setfacl -m g::--- ${TARGET_DIR}/data/keys/server.pem" "${CALL_LOG}"
  grep -q "setfacl -m u:10001:rw,m::rw ${TARGET_DIR}/data/keys/server.pem" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh skips directories already owned by UID 10001" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"

  cat > "${MOCK_BIN}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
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
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/app/static/covers"
  echo "cover" > "${TARGET_DIR}/app/static/covers/existing.jpg"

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
  cat > "${MOCK_BIN}/getfacl" <<EOF
#!/bin/sh
dir="\$2"
other="---"
case "\$dir" in
  */covers|*/gallery) other="r-x" ;;
esac
printf 'user::rwx\nuser:10001:rwx\nmask::rwx\nother::%s\ndefault:user::rwx\ndefault:user:%s:rwx\ndefault:user:10001:rwx\ndefault:mask::rwx\n' "\$other" "${real_uid}"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/getfacl"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  ! grep -q "existing.jpg" "${CALL_LOG}"
  ! grep -q "covers" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh fails closed on key dirs without setfacl on Linux" {
  mkdir -p "${TARGET_DIR}/data/keys" "${TARGET_DIR}/app/static/feedback_screenshots"
  chmod 0700 "${TARGET_DIR}/data/keys"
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
  [ "$status" -eq 1 ]
  [[ "$output" =~ "sudo apt-get install -y acl" ]]
  [[ "$output" =~ "refusing sticky 1777 fallback" ]]

  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/covers")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/feedback_screenshots")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/keys")" = "700" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/keys/server.pem")" = "600" ]
}

@test "ensure_mount_perms.sh emits explicit sudo chown remediation for nobody-owned directory" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/app/static/feedback_screenshots"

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
  [[ "$output" =~ "sudo chown -R ${real_user}:${real_group}" ]]
  [[ "$output" =~ "feedback_screenshots" ]]
}

@test "ensure_mount_perms.sh skips symlinked mount directories in non-root and root modes" {
  local real_uid real_user real_group outside_dir
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  outside_dir="${TEST_TEMP_DIR}/outside_target"
  mkdir -p "${outside_dir}" "${TARGET_DIR}/app/static" "${TARGET_DIR}/data"
  ln -s "${outside_dir}" "${TARGET_DIR}/app/static/covers"
  ln -s "${outside_dir}" "${TARGET_DIR}/data/keys"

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
  cat > "${MOCK_BIN}/chown" <<EOF
#!/bin/sh
echo "chown \$*" >> "${CALL_LOG}"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/chown"
  setup_isolated_bin

  # Non-root mode
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Skipping symlinked mount directory '${TARGET_DIR}/app/static/covers'" ]]
  [[ "$output" =~ "Skipping symlinked mount directory '${TARGET_DIR}/data/keys'" ]]
  ! grep -q "outside_target" "${CALL_LOG}"
  ! grep -q "${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  ! grep -q "${TARGET_DIR}/data/keys" "${CALL_LOG}"

  # Root mode
  : > "${CALL_LOG}"
  cat > "${MOCK_BIN}/id" <<'EOF'
#!/bin/sh
case "$1" in
  -u) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo 0 ;;
esac
EOF
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Skipping symlinked mount directory '${TARGET_DIR}/app/static/covers'" ]]
  [[ "$output" =~ "Skipping symlinked mount directory '${TARGET_DIR}/data/keys'" ]]
  ! grep -q "chown .*${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  ! grep -q "chown .*${TARGET_DIR}/data/keys" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh fails closed on key dirs when setfacl fails at runtime" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/app/static/covers" "${TARGET_DIR}/app/static/feedback_screenshots" "${TARGET_DIR}/data/sub" "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys"
  chmod 0700 "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys"
  echo "cover" > "${TARGET_DIR}/app/static/covers/a.jpg"
  echo "pem" > "${TARGET_DIR}/data/keys/server.pem"
  echo "fed" > "${TARGET_DIR}/data/federation_keys/actor.pem"
  echo "state" > "${TARGET_DIR}/data/state.json"
  chmod 0644 "${TARGET_DIR}/data/keys/server.pem" "${TARGET_DIR}/data/federation_keys/actor.pem"
  chmod 0600 "${TARGET_DIR}/app/static/covers/a.jpg"

  cat > "${MOCK_BIN}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${MOCK_BIN}/setfacl" <<'EOF'
#!/bin/sh
echo "setfacl: Operation not supported" >&2
exit 1
EOF
  cat > "${MOCK_BIN}/getfacl" <<'EOF'
#!/bin/sh
echo "user::rwx"
echo "group::r-x"
echo "other::r-x"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/getfacl"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "'setfacl' failed on" ]]
  [[ "$output" =~ "refusing sticky 1777 fallback" ]]

  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/covers")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/covers/a.jpg")" = "644" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/app/static/feedback_screenshots")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/sub")" = "1777" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/keys")" = "700" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/keys/server.pem")" = "600" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/federation_keys")" = "700" ]
  [ "$(stat -c '%a' "${TARGET_DIR}/data/federation_keys/actor.pem")" = "600" ]
}

@test "ensure_mount_perms.sh data/ pass does not clobber data/keys or data/federation_keys" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/data/sub" "${TARGET_DIR}/data/keys" "${TARGET_DIR}/data/federation_keys"
  echo "state" > "${TARGET_DIR}/data/state.json"
  echo "nested" > "${TARGET_DIR}/data/sub/item.dat"
  echo "key" > "${TARGET_DIR}/data/keys/server.pem"
  echo "fed" > "${TARGET_DIR}/data/federation_keys/actor.pem"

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
echo "user::rwx"
echo "group::r-x"
echo "other::---"
EOF
  cat > "${MOCK_BIN}/chmod" <<EOF
#!/bin/sh
echo "chmod \$*" >> "${CALL_LOG}"
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/getfacl" "${MOCK_BIN}/chmod"
  setup_isolated_bin

  # Non-root ACL path
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  grep -q "chmod 0750 ${TARGET_DIR}/data/sub" "${CALL_LOG}"
  grep -q "chmod 0640 ${TARGET_DIR}/data/state.json" "${CALL_LOG}"
  grep -q "chmod 0640 ${TARGET_DIR}/data/sub/item.dat" "${CALL_LOG}"
  grep -q "chmod 0700 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  grep -q "chmod 0600 ${TARGET_DIR}/data/keys/server.pem" "${CALL_LOG}"
  grep -q "chmod 0700 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
  grep -q "chmod 0600 ${TARGET_DIR}/data/federation_keys/actor.pem" "${CALL_LOG}"
  ! grep -q "chmod 0750 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  ! grep -q "chmod 0640 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  ! grep -q "chmod 0750 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
  ! grep -q "chmod 0640 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"

  # Root path
  : > "${CALL_LOG}"
  cat > "${MOCK_BIN}/id" <<'EOF'
#!/bin/sh
case "$1" in
  -u) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo 0 ;;
esac
EOF
  rm -f "${MOCK_BIN}/chown"
  cat > "${MOCK_BIN}/chown" <<EOF
#!/bin/sh
echo "chown \$*" >> "${CALL_LOG}"
EOF
  chmod +x "${MOCK_BIN}/chown"
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  grep -q "chown -RP 10001:10001 ${TARGET_DIR}/data/sub" "${CALL_LOG}"
  grep -q "chown -P 10001:10001 ${TARGET_DIR}/data/state.json" "${CALL_LOG}"
  grep -q "chmod 0640 ${TARGET_DIR}/data/state.json" "${CALL_LOG}"
  ! grep -q "chown -RP 10001:10001 ${TARGET_DIR}/data$" "${CALL_LOG}"
  ! grep -q "chmod 0750 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  ! grep -q "chmod 0640 ${TARGET_DIR}/data/keys" "${CALL_LOG}"
  ! grep -q "chmod 0750 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
  ! grep -q "chmod 0640 ${TARGET_DIR}/data/federation_keys" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh allows third-party-owned directory already writable by UID 10001" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/app/static/feedback_screenshots"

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
  cat > "${MOCK_BIN}/getfacl" <<'EOF'
#!/bin/sh
printf 'user::rwx\nuser:10001:rwx\nmask::rwx\nother::r-x\n'
EOF
  cat > "${MOCK_BIN}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/getfacl" "${MOCK_BIN}/uname"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
}

# --- v1.4.2 follow-up hardening -------------------------------------------

# Non-root Linux host whose directories already carry the full expected ACLs.
setup_acl_complete_host() {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${TARGET_DIR}/app/static/covers"
  echo "cover" > "${TARGET_DIR}/app/static/covers/a.jpg"

  cat > "${MOCK_BIN}/id" <<EOF2
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF2
  cat > "${MOCK_BIN}/stat" <<EOF2
#!/bin/sh
if [ "\$1" = "-c" ] && [ "\$2" = "%u" ]; then
  echo ${real_uid}
elif [ "\$1" = "-c" ] && [ "\$2" = "%a" ]; then
  echo 755
else
  /usr/bin/stat "\$@"
fi
EOF2
  cat > "${MOCK_BIN}/uname" <<'EOF2'
#!/bin/sh
echo Linux
EOF2
  cat > "${MOCK_BIN}/setfacl" <<EOF2
#!/bin/sh
echo "setfacl \$*" >> "${CALL_LOG}"
EOF2
  cat > "${MOCK_BIN}/getfacl" <<EOF2
#!/bin/sh
echo "getfacl \$*" >> "${CALL_LOG}"
printf 'user::rwx\nuser:10001:rwx\ngroup::r-x\nmask::rwx\nother::r-x\n'
printf 'default:user::rwx\ndefault:user:10001:rwx\ndefault:user:${real_uid}:rwx\ndefault:mask::rwx\ndefault:other::r-x\n'
EOF2
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname" "${MOCK_BIN}/setfacl" "${MOCK_BIN}/getfacl"
  setup_isolated_bin
}

@test "ensure_mount_perms.sh uses numeric getfacl -nc and never bare getfacl -c" {
  run grep -nE 'getfacl -c ' "${SCRIPT}"
  [ "$status" -ne 0 ]
  run grep -c 'getfacl -nc' "${SCRIPT}"
  [ "$output" -ge 2 ]
}

@test "ensure_mount_perms.sh fast-skips directories with matching numeric ACLs" {
  setup_acl_complete_host
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  grep -q "getfacl -nc ${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  ! grep -q "setfacl -m .* ${TARGET_DIR}/app/static/covers$" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh --force bypasses the ACL fast-skip and re-normalises files" {
  setup_acl_complete_host
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" --force "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  grep -q "setfacl -m .* ${TARGET_DIR}/app/static/covers$" "${CALL_LOG}"
  grep -q "setfacl -m u:10001:rw,m::rw ${TARGET_DIR}/app/static/covers/a.jpg" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh as root fails when a required directory cannot be created" {
  cat > "${MOCK_BIN}/id" <<'EOF2'
#!/bin/sh
case "$1" in
  -u) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo 0 ;;
esac
EOF2
  cat > "${MOCK_BIN}/mkdir" <<'EOF2'
#!/bin/sh
exit 0
EOF2
  cat > "${MOCK_BIN}/uname" <<'EOF2'
#!/bin/sh
echo Linux
EOF2
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/mkdir" "${MOCK_BIN}/uname"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Required mount directory" ]]
}

@test "ensure_mount_perms.sh supports --no-skip and --force after target directory" {
  setup_acl_complete_host
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" --no-skip "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  grep -q "setfacl -m u:10001:rw,m::rw ${TARGET_DIR}/app/static/covers/a.jpg" "${CALL_LOG}"

  : > "${CALL_LOG}"
  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}" --force
  [ "$status" -eq 0 ]
  grep -q "setfacl -m u:10001:rw,m::rw ${TARGET_DIR}/app/static/covers/a.jpg" "${CALL_LOG}"
}

@test "ensure_mount_perms.sh rejects unknown flags and extra positional arguments" {
  run bash "${SCRIPT}" --bogus "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Unknown option" ]]

  run bash "${SCRIPT}" -f "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Unknown option" ]]

  run bash "${SCRIPT}" --force=1 "${TARGET_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Unknown option" ]]

  run bash "${SCRIPT}" "${TARGET_DIR}" "${TEST_TEMP_DIR}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Unexpected extra argument" ]]

  run bash "${SCRIPT}" -- "${TARGET_DIR}"
  [ "$status" -eq 0 ]
}

@test "ensure_mount_perms.sh requires numeric -n flag when parsing getfacl output" {
  setup_acl_complete_host
  local real_uid
  real_uid="$(id -u)"
  cat > "${MOCK_BIN}/getfacl" <<EOF2
#!/bin/sh
echo "getfacl \$*" >> "${CALL_LOG}"
if [ "\$1" != "-nc" ]; then
  printf 'user::rwx\nuser:nobody:rwx\nmask::rwx\nother::r-x\n'
  exit 0
fi
printf 'user::rwx\nuser:10001:rwx\ngroup::r-x\nmask::rwx\nother::r-x\n'
printf 'default:user::rwx\ndefault:user:10001:rwx\ndefault:user:${real_uid}:rwx\ndefault:mask::rwx\ndefault:other::r-x\n'
EOF2
  chmod +x "${MOCK_BIN}/getfacl"

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${TARGET_DIR}"
  [ "$status" -eq 0 ]
  grep -q "getfacl -nc ${TARGET_DIR}/app/static/covers" "${CALL_LOG}"
  ! grep -q "getfacl -c " "${CALL_LOG}"
}

@test "ensure_mount_perms.sh single-quotes paths with spaces and literal quotes in chown remediation" {
  local real_uid real_user real_group spaced_root
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  spaced_root="${TEST_TEMP_DIR}/deploy's with space"
  mkdir -p "${spaced_root}/app/static/feedback_screenshots"

  cat > "${MOCK_BIN}/id" <<EOF2
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF2
  cat > "${MOCK_BIN}/stat" <<EOF2
#!/bin/sh
target="\$3"
if [ "\$1" = "-c" ] && [ "\$2" = "%u" ]; then
  if [ "\$target" = "${spaced_root}/app/static/feedback_screenshots" ]; then
    echo 65534
  else
    echo 10001
  fi
elif [ "\$1" = "-c" ] && [ "\$2" = "%a" ]; then
  echo 755
else
  /usr/bin/stat "\$@"
fi
EOF2
  cat > "${MOCK_BIN}/uname" <<'EOF2'
#!/bin/sh
echo Linux
EOF2
  chmod +x "${MOCK_BIN}/id" "${MOCK_BIN}/stat" "${MOCK_BIN}/uname"
  setup_isolated_bin

  run env PATH="${MOCK_BIN}" bash "${SCRIPT}" "${spaced_root}"
  [ "$status" -eq 1 ]
  local expected_path="${spaced_root}/app/static/feedback_screenshots"
  local expected_quoted="'${expected_path//\'/\'\\\'\'}'"
  [[ "$output" == *"sudo chown -R ${real_user}:${real_group} ${expected_quoted}"* ]]
}
