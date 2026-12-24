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
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# cloud_backup.sh has two upload backends, and the point of this file is that
# the operator's existing rclone setup keeps working unchanged while S3 is
# available as an alternative.
#
# The rclone branch is exercised with a stub binary; the S3 branch is exercised
# with a stub boto3 on PYTHONPATH. Neither touches the network.

setup() {
  export TEST_TEMP_DIR="$(mktemp -d)"
  export BACKUP_LOCK_FILE="${TEST_TEMP_DIR}/backup.lock"
  export STUB_DIR="${TEST_TEMP_DIR}/stub"
  export PATH="${TEST_TEMP_DIR}/stub-bin:${PATH}"
  mkdir -p "${TEST_TEMP_DIR}/stub-bin" "${STUB_DIR}/botocore"
  export UPLOAD_RECORD="${TEST_TEMP_DIR}/upload.json"

  # A stub `docker` that emits a plausible pg_dumpall result.
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
if [[ "$*" == *"exec"* ]] && [[ "$*" == *"pg_dumpall"* ]]; then
  echo "CREATE TABLE test;"
  exit 0
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  # A stub rclone that records how it was called, and succeeds by default.
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/rclone"
#!/bin/bash
echo "RCLONE_CALLED_WITH: $*" >> "${RCLONE_LOG}"
if [ "${RCLONE_SHOULD_FAIL:-0}" = "1" ]; then
  exit 1
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/rclone"
  export RCLONE_LOG="${TEST_TEMP_DIR}/rclone.log"
  : > "${RCLONE_LOG}"

  # Satisfy `import boto3` / `botocore`, and record the upload in place of
  # touching a bucket.
  cat << 'EOF' > "${STUB_DIR}/boto3.py"
__version__ = "stub"


def client(*_args, **_kwargs):
    raise AssertionError("cloud_backup.sh must go through S3Service, not build its own client")
EOF

  cat << 'EOF' > "${STUB_DIR}/botocore/__init__.py"
EOF

  cat << 'EOF' > "${STUB_DIR}/botocore/config.py"
class Config:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
EOF

  cat << 'EOF' > "${STUB_DIR}/botocore/exceptions.py"
class BotoCoreError(Exception):
    pass


class ClientError(Exception):
    def __init__(self, error_response, operation_name):
        super().__init__(str(error_response))
        self.response = error_response


class EndpointConnectionError(BotoCoreError):
    def __init__(self, endpoint_url=""):
        super().__init__(f"could not connect to {endpoint_url}")
EOF

  cat << 'EOF' > "${STUB_DIR}/sitecustomize.py"
import json
import os

if "UPLOAD_RECORD" in os.environ:
    from app.core import s3_service

    record = os.environ["UPLOAD_RECORD"]
    should_fail = os.environ.get("S3_SHOULD_FAIL") == "1"

    class _Client:
        def upload_file(self, local_path, bucket, key, ExtraArgs=None):  # noqa: N803
            with open(record, "w", encoding="utf-8") as handle:
                json.dump({"local_path": local_path, "bucket": bucket, "key": key, "extra": ExtraArgs}, handle)
            if should_fail:
                raise RuntimeError("simulated transport failure")

    s3_service.boto3.client = lambda *_a, **_k: _Client()
EOF

  export PYTHONPATH="${STUB_DIR}:${PYTHONPATH:-}"

  # Operator-shaped environment: an rclone remote exists, so rclone is the
  # default backend. S3 credentials are also present, to prove rclone still
  # wins by default.
  export HOME="${TEST_TEMP_DIR}/home"
  mkdir -p "${HOME}/.config/rclone"
  printf '[iqoqo-backup]\ntype = s3\n' > "${HOME}/.config/rclone/rclone.conf"
  export RCLONE_REMOTE_FAST="iqoqo-backup"

  export AWS_ACCESS_KEY_ID="AKIAEXAMPLE"
  export AWS_SECRET_ACCESS_KEY="example-secret"
  export S3_BUCKET_BACKUP="iqoqo-backup-test"
}

teardown() {
  rm -rf "${TEST_TEMP_DIR}"
  rm -rf data/keys data/federation_keys 2>/dev/null || true
  # A preserved archive is the expected outcome of the failure tests; clean it
  # so a passing run does not leave megabytes in /tmp.
  rm -f /tmp/iqoqo_backup_*.tar.gz 2>/dev/null || true
}

# ── Backend selection ───────────────────────────────────────────────────────

@test "cloud_backup.sh uses rclone by default when a remote is configured" {
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: rclone" ]]
  [[ "$output" =~ "Backup synced" ]]
  grep -qE "RCLONE_CALLED_WITH: copy .* iqoqo-backup:iqoqo_backups$" "${RCLONE_LOG}"
}

@test "cloud_backup.sh prefers rclone even when S3 is also configured" {
  # The regression this guards: an existing operator with rclone configured must
  # not have their backups silently redirected to a different destination.
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: rclone" ]]
  [ ! -f "${UPLOAD_RECORD}" ]
}

@test "cloud_backup.sh honours an explicit remote argument" {
  run bash scripts/cloud_backup.sh my-other-remote
  [ "$status" -eq 0 ]
  grep -qE "RCLONE_CALLED_WITH: copy .* my-other-remote:iqoqo_backups$" "${RCLONE_LOG}"
}

@test "cloud_backup.sh honours a remote:path argument verbatim" {
  run bash scripts/cloud_backup.sh "custom-remote:custom-bucket"
  [ "$status" -eq 0 ]
  grep -qE "RCLONE_CALLED_WITH: copy .* custom-remote:custom-bucket$" "${RCLONE_LOG}"
}

@test "cloud_backup.sh falls back to S3 when no rclone config exists" {
  rm -f "${HOME}/.config/rclone/rclone.conf"
  unset RCLONE_REMOTE_FAST

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: s3" ]]
  [[ "$output" =~ "Backup uploaded" ]]
  [ -f "${UPLOAD_RECORD}" ]
}

@test "cloud_backup.sh S3_BACKEND=s3 overrides an available rclone remote" {
  export S3_BACKEND="s3"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: s3" ]]
  [ -f "${UPLOAD_RECORD}" ]
  [ ! -s "${RCLONE_LOG}" ]
}

@test "cloud_backup.sh ignores RCLONE_REMOTE_FAST when no rclone config exists" {
  # .env.example ships RCLONE_REMOTE_FAST=iqoqo-backup. If that alone selected
  # rclone, any S3-only operator who happened to have rclone installed for an
  # unrelated reason would be hijacked onto a backend with no config.
  rm -f "${HOME}/.config/rclone/rclone.conf"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: s3" ]]
  [ -f "${UPLOAD_RECORD}" ]
}

@test "cloud_backup.sh selects rclone from the config file even with no remote named" {
  unset RCLONE_REMOTE_FAST

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: rclone" ]]
  [[ "$output" =~ "iqoqo-backup:iqoqo_backups" ]]
}

@test "cloud_backup.sh S3_BACKEND=rclone ignores S3 credentials" {
  export S3_BACKEND="rclone"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: rclone" ]]
  [ ! -f "${UPLOAD_RECORD}" ]
}

@test "cloud_backup.sh rejects an unknown S3_BACKEND" {
  export S3_BACKEND="gcs"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "S3_BACKEND must be one of: auto, rclone, s3" ]]
}

@test "cloud_backup.sh aborts with no destination configured" {
  rm -f "${HOME}/.config/rclone/rclone.conf"
  unset RCLONE_REMOTE_FAST
  unset S3_BUCKET_BACKUP

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "no backup destination is configured" ]]
}

# ── rclone backend behaviour ────────────────────────────────────────────────

@test "cloud_backup.sh uses a POSIX -- delimiter for the rclone upload" {
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  # A timestamped filename starting with a dash would otherwise parse as a flag.
  grep -q -- "--s3-no-check-bucket -- " "${RCLONE_LOG}"
}

@test "cloud_backup.sh reports rclone's target in its output" {
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "iqoqo-backup:iqoqo_backups" ]]
}

@test "cloud_backup.sh preserves the local archive when rclone fails" {
  export RCLONE_SHOULD_FAIL=1

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Archive preserved at:" ]]

  # The whole point: a failed upload must not destroy the only copy.
  preserved=$(ls /tmp/iqoqo_backup_*.tar.gz 2>/dev/null | head -1)
  [ -n "${preserved}" ]
  [ -s "${preserved}" ]
}

@test "cloud_backup.sh cleans up after a successful rclone upload" {
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  # Assert directly rather than through `ls`, which echoes the unmatched glob
  # pattern (and that pattern contains ".tar.gz").
  shopt -s nullglob
  leftovers=(/tmp/iqoqo_backup_*.tar.gz)
  [ "${#leftovers[@]}" -eq 0 ]
}

# ── S3 backend behaviour ────────────────────────────────────────────────────

@test "cloud_backup.sh uploads under backups/iqoqo_backup_<timestamp>.tar.gz" {
  export S3_BACKEND="s3"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [ -f "${UPLOAD_RECORD}" ]

  key=$(python3 -c "import json;print(json.load(open('${UPLOAD_RECORD}'))['key'])")
  bucket=$(python3 -c "import json;print(json.load(open('${UPLOAD_RECORD}'))['bucket'])")

  [[ "${key}" =~ ^backups/iqoqo_backup_[0-9]{8}_[0-9]{6}\.tar\.gz$ ]]
  [ "${bucket}" = "iqoqo-backup-test" ]
}

@test "cloud_backup.sh honours S3_KEY_PREFIX" {
  export S3_BACKEND="s3"
  export S3_KEY_PREFIX="/custom/prefix/"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [ -f "${UPLOAD_RECORD}" ]

  # Leading and trailing slashes are normalised to exactly one separator.
  key=$(python3 -c "import json;print(json.load(open('${UPLOAD_RECORD}'))['key'])")
  [[ "${key}" =~ ^custom/prefix/iqoqo_backup_[0-9]{8}_[0-9]{6}\.tar\.gz$ ]]
}

@test "cloud_backup.sh applies S3_SSE when configured" {
  export S3_BACKEND="s3"
  export S3_SSE="AES256"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "encrypted at rest with AES256" ]]
}

@test "cloud_backup.sh aborts when S3 is selected but S3_BUCKET_BACKUP is unset" {
  export S3_BACKEND="s3"
  unset S3_BUCKET_BACKUP

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "S3_BUCKET_BACKUP is not set" ]]
  [ ! -f "${UPLOAD_RECORD}" ]
}

@test "cloud_backup.sh aborts when S3 is selected but credentials are missing" {
  export S3_BACKEND="s3"
  unset AWS_SECRET_ACCESS_KEY

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "AWS_ACCESS_KEY_ID" ]]
  [ ! -f "${UPLOAD_RECORD}" ]
}

@test "cloud_backup.sh preserves the local archive when the S3 upload fails" {
  export S3_BACKEND="s3"
  export S3_SHOULD_FAIL=1

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Archive preserved at:" ]]

  preserved=$(ls /tmp/iqoqo_backup_*.tar.gz 2>/dev/null | head -1)
  [ -n "${preserved}" ]
  [ -s "${preserved}" ]
}

# ── Shared preflight, both backends ─────────────────────────────────────────

@test "cloud_backup.sh fails if the postgres dump is empty" {
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "PostgreSQL dump is empty" ]]
  # An empty dump must never be uploaded as though it were a backup.
  [ ! -f "${UPLOAD_RECORD}" ]
  [ ! -s "${RCLONE_LOG}" ]
}

@test "cloud_backup.sh fails if rclone is selected but not installed" {
  # This host has a real /usr/bin/rclone, so deleting the stub is not enough.
  # Restrict PATH to a directory of symlinks that deliberately omits rclone,
  # while keeping the tools the script genuinely needs (bash, tar, date, ...).
  local no_rclone_bin="${TEST_TEMP_DIR}/no-rclone-bin"
  mkdir -p "${no_rclone_bin}"
  for tool in bash sh date tar grep head basename dirname mkdir rm cat env sed; do
    target=$(command -v "${tool}" || true)
    [ -n "${target}" ] && ln -sf "${target}" "${no_rclone_bin}/${tool}"
  done
  cp "${TEST_TEMP_DIR}/stub-bin/docker" "${no_rclone_bin}/docker"

  run env PATH="${no_rclone_bin}" S3_BACKEND=rclone bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "${output}" =~ "rclone is not installed" ]]
  [[ "${output}" =~ "S3_BACKEND=s3" ]]
}

@test "cloud_backup.sh --archive uses S3 on S3-only hosts with archive bucket, prefix, and storage class" {
  rm -f "${HOME}/.config/rclone/rclone.conf"
  export S3_BACKEND="auto"
  export AWS_ACCESS_KEY_ID="test-archive-key"
  export AWS_SECRET_ACCESS_KEY="test-archive-secret"
  export S3_BUCKET_BACKUP="daily-bucket"
  export S3_BUCKET_ARCHIVE="cold-archive-bucket"
  export S3_ARCHIVE_PREFIX="cold/archives"
  export S3_ARCHIVE_STORAGE_CLASS="GLACIER"
  export S3_REGION_NAME="eu-central-1"

  run bash scripts/cloud_backup.sh --archive
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: s3, bucket: cold-archive-bucket, prefix: cold/archives/" ]]
  [[ "$output" =~ "storage class: GLACIER" ]]
  [ ! -s "${RCLONE_LOG}" ]
  [ -f "${UPLOAD_RECORD}" ]

  python3 -c '
import json
with open("'"${UPLOAD_RECORD}"'") as f:
    rec = json.load(f)
assert rec["bucket"] == "cold-archive-bucket", rec
assert rec["key"].startswith("cold/archives/iqoqo_backup_"), rec
assert rec["extra"]["StorageClass"] == "GLACIER", rec
'
}

@test "Makefile archive-run on S3-only host does not hijack S3_BACKEND=auto into rclone" {
  rm -f "${HOME}/.config/rclone/rclone.conf"
  local fake_proj="${TEST_TEMP_DIR}/make-proj"
  mkdir -p "${fake_proj}/scripts"
  cp Makefile "${fake_proj}/"
  cp scripts/cloud_backup.sh "${fake_proj}/scripts/"

  run make -C "${fake_proj}" --no-print-directory -n archive-run
  [ "$status" -eq 0 ]
  [[ "$output" =~ "cloud_backup.sh --archive" ]]
  [[ ! "$output" =~ "iqoqo-glacier:iqoqo-archive" ]]
}

@test "cloud_backup.sh --archive falls back to S3_BUCKET_BACKUP when S3_BUCKET_ARCHIVE is unset and aborts if both unset" {
  rm -f "${HOME}/.config/rclone/rclone.conf"
  export S3_BACKEND="s3"
  export AWS_ACCESS_KEY_ID="test-archive-key"
  export AWS_SECRET_ACCESS_KEY="test-archive-secret"
  export S3_BUCKET_BACKUP="shared-fallback-bucket"
  unset S3_BUCKET_ARCHIVE

  run bash scripts/cloud_backup.sh --archive
  [ "$status" -eq 0 ]
  [[ "$output" =~ "backend: s3, bucket: shared-fallback-bucket, prefix: archives/" ]]

  unset S3_BUCKET_BACKUP
  run bash scripts/cloud_backup.sh --archive
  [ "$status" -ne 0 ]
  [[ "$output" =~ "S3_BUCKET_ARCHIVE and S3_BUCKET_BACKUP are both unset" ]]
}

@test "cloud_backup.sh fails if rclone is selected but has no config" {
  export S3_BACKEND="rclone"
  rm -f "${HOME}/.config/rclone/rclone.conf"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "rclone config not found" ]]
  [[ "$output" =~ "rclone config" ]]
}

# ── Execution Locking & Crash Recovery ──────────────────────────────────────

@test "cloud_backup.sh acquires and releases lock on success" {
  local lock_file="${TEST_TEMP_DIR}/test_backup.lock"
  export BACKUP_LOCK_FILE="${lock_file}"
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [ -f "${lock_file}" ]
  run flock -n "${lock_file}" true
  [ "$status" -eq 0 ]
}

@test "cloud_backup.sh exits 2 on lock contention without deleting lock" {
  local lock_file="${TEST_TEMP_DIR}/test_backup.lock"
  export BACKUP_LOCK_FILE="${lock_file}"
  export BACKUP_LOCK_TIMEOUT=1

  exec 8>"${lock_file}"
  flock 8

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 2 ]
  [[ "$output" =~ "Another backup is currently running" ]]
  [ -f "${lock_file}" ]

  exec 8>&-
}

@test "cloud_backup.sh concurrent invocations: exactly one succeeds and one exits 2" {
  local lock_file="${TEST_TEMP_DIR}/test_backup.lock"
  export BACKUP_LOCK_FILE="${lock_file}"
  export BACKUP_LOCK_TIMEOUT=1

  (
    exec 8>"${lock_file}"
    flock 8
    sleep 2
    exec 8>&-
  ) &
  local bg_pid=$!
  sleep 0.2

  run bash scripts/cloud_backup.sh
  wait "${bg_pid}" || true

  [ "$status" -eq 2 ]
  [[ "$output" =~ "Another backup is currently running" ]]
}

@test "cloud_backup.sh crash recovery: SIGKILL holder releases lock automatically" {
  local lock_file="${TEST_TEMP_DIR}/test_backup.lock"
  export BACKUP_LOCK_FILE="${lock_file}"

  (
    exec 8>"${lock_file}"
    flock 8
    sleep 5
  ) &
  local bg_pid=$!
  sleep 0.2

  run flock -n "${lock_file}" true
  [ "$status" -ne 0 ]

  kill -9 "${bg_pid}" 2>/dev/null || true
  wait "${bg_pid}" 2>/dev/null || true

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Execution summary: SUCCESS" ]]
}

@test "cloud_backup.sh cleans up temporary files on SIGTERM" {
  local lock_file="${TEST_TEMP_DIR}/test_backup.lock"
  export BACKUP_LOCK_FILE="${lock_file}"

  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
if [[ "$*" == *"pg_dumpall"* ]]; then
  sleep 3
  echo "CREATE TABLE test;"
  exit 0
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  bash scripts/cloud_backup.sh &
  local backup_pid=$!
  sleep 0.5
  kill -TERM "${backup_pid}" 2>/dev/null || true
  wait "${backup_pid}" 2>/dev/null || true

  run flock -n "${lock_file}" true
  [ "$status" -eq 0 ]
}

# ── Pre-flight Checks and Retry Logic ───────────────────────────────────────

@test "cloud_backup.sh preflight fails if database container is down" {
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
exit 1
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  export BACKUP_RETRY_ATTEMPTS=1
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Database pre-flight connectivity checks failed" ]]
}

@test "cloud_backup.sh preflight fails permanently on missing role without retry" {
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
if [[ "$*" == *"SELECT 1"* ]]; then
  echo "FATAL: role \"iqoqo\" does not exist" >&2
  exit 1
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  export BACKUP_RETRY_ATTEMPTS=3
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Permanent error" ]]
  [[ "$output" =~ "attempt 1/3" ]]
  [[ ! "$output" =~ "attempt 2/3" ]]
}

@test "cloud_backup.sh preflight fails permanently on auth failure without retry" {
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
if [[ "$*" == *"SELECT 1"* ]]; then
  echo "FATAL: password authentication failed for user \"iqoqo\"" >&2
  exit 1
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  export BACKUP_RETRY_ATTEMPTS=3
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Permanent error" ]]
  [[ ! "$output" =~ "attempt 2/3" ]]
}

@test "cloud_backup.sh preflight verifies custom POSTGRES_USER role" {
  export POSTGRES_USER="custom_admin"

  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
echo "DOCKER_CMD: $*" >> "${TEST_TEMP_DIR}/docker_calls.log"
if [[ "$*" == *"pg_roles"* ]]; then
  if [[ "$*" == *"custom_admin"* ]]; then
    echo "1"
    exit 0
  else
    echo "0"
    exit 0
  fi
fi
if [[ "$*" == *"pg_dumpall"* ]]; then
  echo "CREATE TABLE test;"
  exit 0
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
  grep -q "custom_admin" "${TEST_TEMP_DIR}/docker_calls.log"
}

@test "cloud_backup.sh retries transient failures with exponential backoff schedule" {
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/sleep"
#!/bin/bash
echo "SLEEP: $1" >> "${TEST_TEMP_DIR}/sleep_calls.log"
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/sleep"

  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
if [[ "$*" == *"SELECT 1"* ]]; then
  echo "psql: error: could not connect to server: Connection refused" >&2
  exit 2
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  export BACKUP_RETRY_ATTEMPTS=3
  export BACKUP_RETRY_DELAY_BASE=1

  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "attempt 1/3" ]]
  [[ "$output" =~ "attempt 2/3" ]]
  [[ "$output" =~ "attempt 3/3" ]]
  [[ "$output" =~ "Database pre-flight connectivity checks failed after 3 attempts" ]]

  [ -f "${TEST_TEMP_DIR}/sleep_calls.log" ]
  run cat "${TEST_TEMP_DIR}/sleep_calls.log"
  [[ "$output" =~ "SLEEP: 1" ]]
  [[ "$output" =~ "SLEEP: 2" ]]
}

@test "cloud_backup.sh empty dump is not retried" {
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
if [[ "$*" == *"pg_dumpall"* ]]; then
  exit 0
fi
if [[ "$*" == *"pg_roles"* ]]; then
  echo "1"
  exit 0
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"

  export BACKUP_RETRY_ATTEMPTS=3
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]
  [[ "$output" =~ "PostgreSQL dump is empty" ]]
  [[ ! "$output" =~ "attempt 2/3" ]]
}

# ── Federation Keys Archiving & Disaster Recovery Restore ────────────────────

@test "cloud_backup.sh archives data/federation_keys when present" {
  mkdir -p data/federation_keys
  local k_hdr="-----BEGIN RSA"
  local k_ftr="-----END RSA"
  printf "%s %s\n%s\n%s %s\n" "${k_hdr}" "PRIVATE KEY-----" "MIIEowIBAAKCAQEA0stub" "${k_ftr}" "PRIVATE KEY-----" > data/federation_keys/server.pem
  chmod 0600 data/federation_keys/server.pem

  export RCLONE_SHOULD_FAIL=1
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]

  preserved=$(ls /tmp/iqoqo_backup_*.tar.gz 2>/dev/null | head -1)
  [ -n "${preserved}" ]
  [ -s "${preserved}" ]

  # Check that federation_keys archive is inside the top-level tarball
  tar -ztf "${preserved}" | grep -q "federation_keys_"

  # Extract into a temp directory and verify the key contents
  local inspect_dir="${TEST_TEMP_DIR}/inspect"
  mkdir -p "${inspect_dir}"
  tar -xzf "${preserved}" -C "${inspect_dir}"
  local nested_keys
  nested_keys=$(find "${inspect_dir}" -name "federation_keys_*.tar.gz" | head -1)
  [ -n "${nested_keys}" ]
  tar -ztf "${nested_keys}" | grep -q "data/federation_keys/server.pem"

  rm -rf data/federation_keys
}

@test "scripts/restore.sh validates archive and extracts federation keys with 0700/0600 permissions" {
  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_mock"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE test_restore;" > "${mock_backup_dir}/db_dump_20261029_120000.sql"

  local mock_keys_dir="${TEST_TEMP_DIR}/mock_keys/data/federation_keys"
  mkdir -p "${mock_keys_dir}"
  echo "MOCK_KEY" > "${mock_keys_dir}/server.pem"
  tar -czf "${mock_backup_dir}/federation_keys_20261029_120000.tar.gz" -C "${TEST_TEMP_DIR}/mock_keys" data/federation_keys

  local mock_archive="${TEST_TEMP_DIR}/mock_backup.tar.gz"
  tar -czf "${mock_archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_mock

  run bash scripts/restore.sh --yes "${mock_archive}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Disaster recovery restore completed successfully" ]]
  [[ "$output" =~ "Federation keys restored with 0700 directory and 0600 file permissions" ]]

  [ -d "data/federation_keys" ]
  [ -f "data/federation_keys/server.pem" ]

  # Check permissions: directory 0700 (or 0770 with POSIX ACL u:10001:rwx + other::---), key 0600 (or 0660 with ACL + other::---)
  local dir_perm
  dir_perm=$(stat -c '%a' data/federation_keys)
  local file_perm
  file_perm=$(stat -c '%a' data/federation_keys/server.pem)
  if command -v setfacl >/dev/null 2>&1 && [ "$(id -u)" -ne 0 ]; then
    [ "${dir_perm}" = "770" ] || [ "${dir_perm}" = "700" ]
    [ "${file_perm}" = "660" ] || [ "${file_perm}" = "600" ]
  else
    [ "${dir_perm}" = "700" ]
    [ "${file_perm}" = "600" ]
  fi

  rm -rf data/federation_keys
}

@test "cloud_backup.sh archives data/keys when present (canonical key directory)" {
  mkdir -p data/keys
  local k_hdr="-----BEGIN RSA"
  local k_ftr="-----END RSA"
  printf "%s %s\n%s\n%s %s\n" "${k_hdr}" "PRIVATE KEY-----" "MIIEowIBAAKCAQEA0stub" "${k_ftr}" "PRIVATE KEY-----" > data/keys/server.pem
  chmod 0600 data/keys/server.pem

  export RCLONE_SHOULD_FAIL=1
  run bash scripts/cloud_backup.sh
  [ "$status" -eq 1 ]

  preserved=$(ls /tmp/iqoqo_backup_*.tar.gz 2>/dev/null | head -1)
  [ -n "${preserved}" ]
  tar -ztf "${preserved}" | grep -q "keys_"

  local inspect_dir="${TEST_TEMP_DIR}/inspect_keys"
  mkdir -p "${inspect_dir}"
  tar -xzf "${preserved}" -C "${inspect_dir}"
  local nested_keys
  nested_keys=$(find "${inspect_dir}" -name "keys_*.tar.gz" | head -1)
  [ -n "${nested_keys}" ]
  tar -ztf "${nested_keys}" | grep -q "data/keys/server.pem"
  rm -rf data/keys
}

@test "scripts/restore.sh validates archive and restores canonical data/keys with 0700/0600 permissions" {
  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_mock_canon"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE test_restore;" > "${mock_backup_dir}/db_dump_20261127_120000.sql"

  local mock_keys_dir="${TEST_TEMP_DIR}/mock_canon_keys/data/keys"
  mkdir -p "${mock_keys_dir}"
  echo "MOCK_KEY" > "${mock_keys_dir}/server.pem"
  tar -czf "${mock_backup_dir}/keys_20261127_120000.tar.gz" -C "${TEST_TEMP_DIR}/mock_canon_keys" data/keys

  local mock_archive="${TEST_TEMP_DIR}/mock_canon_backup.tar.gz"
  tar -czf "${mock_archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_mock_canon

  run bash scripts/restore.sh --yes "${mock_archive}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Federation keys restored with 0700 directory and 0600 file permissions (data/keys)" ]]
  local dir_perm file_perm
  dir_perm=$(stat -c '%a' data/keys)
  file_perm=$(stat -c '%a' data/keys/server.pem)
  if command -v setfacl >/dev/null 2>&1 && [ "$(id -u)" -ne 0 ]; then
    [ "${dir_perm}" = "770" ] || [ "${dir_perm}" = "700" ]
    [ "${file_perm}" = "660" ] || [ "${file_perm}" = "600" ]
  else
    [ "${dir_perm}" = "700" ]
    [ "${file_perm}" = "600" ]
  fi
  rm -rf data/keys
}

@test "scripts/restore.sh fails with invalid or missing archive" {
  run bash scripts/restore.sh --yes "${TEST_TEMP_DIR}/nonexistent.tar.gz"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Backup archive not found" ]]
}

@test "scripts/restore.sh enforces non-bypassable FLASK_ENV=production DB-name confirmation even with --yes" {
  local proj="${TEST_TEMP_DIR}/proj_prod_guard"
  mkdir -p "${proj}/scripts"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  cp scripts/ensure_mount_perms.sh "${proj}/scripts/ensure_mount_perms.sh"

  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_prod"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE test_restore;" > "${mock_backup_dir}/db_dump_20261216_120000.sql"
  local mock_archive="${TEST_TEMP_DIR}/prod_backup.tar.gz"
  tar -czf "${mock_archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_prod

  # Wrong DB name with --yes MUST abort in production
  FLASK_ENV=production POSTGRES_DB=iqoqo_prod run bash -c 'printf "wrong_db\n" | bash "$1" --yes "$2"' _ "${proj}/scripts/restore.sh" "${mock_archive}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Confirmation failed. Aborting restore." ]]

  # Exact DB name with --yes succeeds in production
  FLASK_ENV=production POSTGRES_DB=iqoqo_prod run bash -c 'printf "iqoqo_prod\n" | bash "$1" --yes "$2"' _ "${proj}/scripts/restore.sh" "${mock_archive}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Disaster recovery restore completed successfully" ]]
}

@test "scripts/restore.sh rejects tar path traversal and runs psql with ON_ERROR_STOP and quoted PGUSER" {
  local proj="${TEST_TEMP_DIR}/proj_restore_hardening"
  mkdir -p "${proj}/scripts"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  cp scripts/ensure_mount_perms.sh "${proj}/scripts/ensure_mount_perms.sh"

  local docker_log="${TEST_TEMP_DIR}/docker_restore.log"
  cat << 'EOF' > "${TEST_TEMP_DIR}/stub-bin/docker"
#!/bin/bash
echo "DOCKER: $*" >> "${DOCKER_RESTORE_LOG}"
if [ "$1" = "ps" ]; then
  echo "iqoqo-db"
  exit 0
fi
exit 0
EOF
  chmod +x "${TEST_TEMP_DIR}/stub-bin/docker"
  export DOCKER_RESTORE_LOG="${docker_log}"

  # Build archive containing safe db dump + media with 0777 originally
  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_safe"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE t(id int);" > "${mock_backup_dir}/db_dump_20261216_120000.sql"
  mkdir -p "${TEST_TEMP_DIR}/media_src/app/static/covers" "${TEST_TEMP_DIR}/media_src/app/static/uploads/raw_covers"
  echo "img" > "${TEST_TEMP_DIR}/media_src/app/static/covers/c1.jpg"
  echo "raw" > "${TEST_TEMP_DIR}/media_src/app/static/uploads/raw_covers/r1.jpg"
  chmod 0777 "${TEST_TEMP_DIR}/media_src/app/static/covers" "${TEST_TEMP_DIR}/media_src/app/static/covers/c1.jpg"
  tar -czf "${mock_backup_dir}/covers_20261216_120000.tar.gz" -C "${TEST_TEMP_DIR}/media_src" app/static/covers app/static/uploads/raw_covers

  local safe_archive="${TEST_TEMP_DIR}/safe_restore.tar.gz"
  tar -czf "${safe_archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_safe

  POSTGRES_USER=iqoqo_admin run bash "${proj}/scripts/restore.sh" --yes "${safe_archive}"
  [ "$status" -eq 0 ]
  grep -q -- '-e PGUSER=iqoqo_admin' "${docker_log}"
  grep -q -- 'ON_ERROR_STOP=1' "${docker_log}"
  # With real POSIX ACLs on Linux, mask::rwx/rw displays as 775/664/770/660 while preserving other:: bits.
  [[ "$(stat -c '%a' "${proj}/app/static/covers")" =~ ^7[57]5$ ]]
  [[ "$(stat -c '%a' "${proj}/app/static/covers/c1.jpg")" =~ ^6[46]4$ ]]
  [[ "$(stat -c '%a' "${proj}/app/static/uploads/raw_covers")" =~ ^7[57]0$ ]]
  [[ "$(stat -c '%a' "${proj}/app/static/uploads/raw_covers/r1.jpg")" =~ ^6[46]0$ ]]

  # Verify tar path traversal via symlink or .. entry is rejected before extraction
  local evil_archive="${TEST_TEMP_DIR}/evil_traversal.tar.gz"
  python3 -c '
import io, tarfile
with tarfile.open("'"${evil_archive}"'", "w:gz") as tf:
    info = tarfile.TarInfo("../escape.txt")
    data = b"pwn"
    info.size = len(data)
    tf.addfile(info, io.BytesIO(data))
'
  run bash "${proj}/scripts/restore.sh" --yes "${evil_archive}"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Unsafe path entry" ]]
}

@test "scripts/restore.sh delegates to ensure_mount_perms.sh when present and setfacl is available" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"

  local proj="${TEST_TEMP_DIR}/proj_restore_acl"
  mkdir -p "${proj}/scripts"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  cp scripts/ensure_mount_perms.sh "${proj}/scripts/ensure_mount_perms.sh"

  local acl_bin="${TEST_TEMP_DIR}/acl_bin"
  local acl_log="${TEST_TEMP_DIR}/acl.log"
  mkdir -p "${acl_bin}"
  : > "${acl_log}"
  cat > "${acl_bin}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${acl_bin}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${acl_bin}/setfacl" <<EOF
#!/bin/sh
echo "setfacl \$*" >> "${acl_log}"
EOF
  cat > "${acl_bin}/getfacl" <<'EOF'
#!/bin/sh
echo "user::rwx"
echo "group::r-x"
echo "other::---"
EOF
  chmod +x "${acl_bin}/id" "${acl_bin}/uname" "${acl_bin}/setfacl" "${acl_bin}/getfacl"

  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_acl"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE t(id int);" > "${mock_backup_dir}/db_dump_20261218_120000.sql"
  mkdir -p "${TEST_TEMP_DIR}/acl_src/app/static/feedback_screenshots" "${TEST_TEMP_DIR}/acl_src/data/keys" "${TEST_TEMP_DIR}/acl_src/data/federation_keys"
  echo "shot" > "${TEST_TEMP_DIR}/acl_src/app/static/feedback_screenshots/s1.png"
  echo "k1" > "${TEST_TEMP_DIR}/acl_src/data/keys/server.pem"
  echo "k2" > "${TEST_TEMP_DIR}/acl_src/data/federation_keys/actor.pem"
  tar -czf "${mock_backup_dir}/assets_20261218_120000.tar.gz" -C "${TEST_TEMP_DIR}/acl_src" app/static/feedback_screenshots data/keys data/federation_keys
  local archive="${TEST_TEMP_DIR}/restore_acl.tar.gz"
  tar -czf "${archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_acl

  run env PATH="${acl_bin}:${PATH}" bash "${proj}/scripts/restore.sh" --yes "${archive}"
  [ "$status" -eq 0 ]
  [[ "$output" =~ "Applying mount and key permissions via scripts/ensure_mount_perms.sh" ]]
  [[ "$output" =~ "Federation keys restored with 0700 directory and 0600 file permissions (data/keys)" ]]
  [[ "$output" =~ "Federation keys restored with 0700 directory and 0600 file permissions (data/federation_keys)" ]]
  grep -q "feedback_screenshots" "${acl_log}"
  grep -q "data/keys/server.pem" "${acl_log}"
  grep -q "data/federation_keys/actor.pem" "${acl_log}"
}

@test "scripts/restore.sh falls back cleanly and warns when setfacl is unavailable on non-root Linux" {
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"

  local proj="${TEST_TEMP_DIR}/proj_restore_noacl"
  mkdir -p "${proj}/scripts"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  cp scripts/ensure_mount_perms.sh "${proj}/scripts/ensure_mount_perms.sh"

  local noacl_bin="${TEST_TEMP_DIR}/noacl_bin"
  mkdir -p "${noacl_bin}"
  local tool tpath
  for tool in bash sh date dirname basename find head tar gzip mktemp rm grep env cat printf tr sed pwd chmod chown stat mkdir; do
    tpath="$(command -v "${tool}" || true)"
    [ -n "${tpath}" ] && ln -sf "${tpath}" "${noacl_bin}/${tool}"
  done
  cp "${TEST_TEMP_DIR}/stub-bin/docker" "${noacl_bin}/docker"
  cat > "${noacl_bin}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${noacl_bin}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  chmod +x "${noacl_bin}/id" "${noacl_bin}/uname"

  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_noacl"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE t(id int);" > "${mock_backup_dir}/db_dump_20261218_120000.sql"
  mkdir -p "${TEST_TEMP_DIR}/noacl_src/app/static/covers" "${TEST_TEMP_DIR}/noacl_src/app/static/feedback_screenshots" "${TEST_TEMP_DIR}/noacl_src/data/keys" "${TEST_TEMP_DIR}/noacl_src/data/federation_keys"
  echo "img" > "${TEST_TEMP_DIR}/noacl_src/app/static/covers/c1.jpg"
  echo "shot" > "${TEST_TEMP_DIR}/noacl_src/app/static/feedback_screenshots/s1.png"
  echo "k1" > "${TEST_TEMP_DIR}/noacl_src/data/keys/server.pem"
  echo "k2" > "${TEST_TEMP_DIR}/noacl_src/data/federation_keys/actor.pem"
  tar -czf "${mock_backup_dir}/assets_20261218_120000.tar.gz" -C "${TEST_TEMP_DIR}/noacl_src" app/static/covers app/static/feedback_screenshots data/keys data/federation_keys
  local archive="${TEST_TEMP_DIR}/restore_noacl.tar.gz"
  tar -czf "${archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_noacl

  run env PATH="${noacl_bin}" bash "${proj}/scripts/restore.sh" --yes "${archive}"
  [ "$status" -eq 1 ]
  [[ ! "$output" =~ "Applying mount and key permissions via scripts/ensure_mount_perms.sh" ]]
  [[ "$output" =~ "sudo apt-get install -y acl" ]]
  [[ "$output" =~ "make ensure-mount-perms" ]]
  [ "$(stat -c '%a' "${proj}/app/static/covers")" = "755" ]
  [ "$(stat -c '%a' "${proj}/app/static/covers/c1.jpg")" = "644" ]
  [ "$(stat -c '%a' "${proj}/app/static/feedback_screenshots")" = "750" ]
  [ "$(stat -c '%a' "${proj}/app/static/feedback_screenshots/s1.png")" = "640" ]
  [ "$(stat -c '%a' "${proj}/data/keys")" = "700" ]
  [ "$(stat -c '%a' "${proj}/data/keys/server.pem")" = "600" ]
  [ "$(stat -c '%a' "${proj}/data/federation_keys")" = "700" ]
  [ "$(stat -c '%a' "${proj}/data/federation_keys/actor.pem")" = "600" ]
}


@test "scripts/restore.sh forces ACL normalisation on umask 077 files inside pre-ACLd dirs" {
  local proj="${TEST_TEMP_DIR}/restore_force_proj"
  local mock_bin="${TEST_TEMP_DIR}/restore_force_bin"
  local acl_log="${TEST_TEMP_DIR}/restore_force_acl.log"
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${proj}/scripts" "${mock_bin}" \
    "${proj}/app/static/covers" "${proj}/app/static/feedback_screenshots" \
    "${proj}/data/keys" "${proj}/data/federation_keys"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  cp scripts/ensure_mount_perms.sh "${proj}/scripts/ensure_mount_perms.sh"
  chmod +x "${proj}/scripts/restore.sh" "${proj}/scripts/ensure_mount_perms.sh"
  : > "${acl_log}"

  cat > "${mock_bin}/docker" <<'EOF'
#!/bin/sh
exit 0
EOF
  cat > "${mock_bin}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${mock_bin}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${mock_bin}/getfacl" <<EOF
#!/bin/sh
if [ "\$1" != "-nc" ]; then
  echo "ERROR: expected getfacl -nc" >&2
  exit 99
fi
dir="\$2"
other="---"
case "\$dir" in
  */covers|*/gallery) other="r-x" ;;
esac
printf 'user::rwx\nuser:10001:rwx\ngroup::r-x\nmask::rwx\nother::%s\ndefault:user::rwx\ndefault:user:10001:rwx\ndefault:user:${real_uid}:rwx\ndefault:mask::rwx\ndefault:other::r-x\n' "\$other"
EOF
  cat > "${mock_bin}/setfacl" <<EOF
#!/bin/sh
echo "setfacl \$*" >> "${acl_log}"
exit 0
EOF
  chmod +x "${mock_bin}/docker" "${mock_bin}/id" "${mock_bin}/uname" "${mock_bin}/getfacl" "${mock_bin}/setfacl"

  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_force"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE t(id int);" > "${mock_backup_dir}/db_dump_20261223_120000.sql"
  mkdir -p "${TEST_TEMP_DIR}/force_src/app/static/covers" "${TEST_TEMP_DIR}/force_src/app/static/feedback_screenshots"
  echo "img" > "${TEST_TEMP_DIR}/force_src/app/static/covers/c_new.jpg"
  echo "shot" > "${TEST_TEMP_DIR}/force_src/app/static/feedback_screenshots/s_new.png"
  chmod 0644 "${TEST_TEMP_DIR}/force_src/app/static/covers/c_new.jpg" "${TEST_TEMP_DIR}/force_src/app/static/feedback_screenshots/s_new.png"
  tar -czf "${mock_backup_dir}/assets_20261223_120000.tar.gz" -C "${TEST_TEMP_DIR}/force_src" app/static/covers app/static/feedback_screenshots
  local archive="${TEST_TEMP_DIR}/restore_force.tar.gz"
  tar -czf "${archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_force

  run env PATH="${mock_bin}:${PATH}" bash "${proj}/scripts/restore.sh" --yes "${archive}"
  [ "$status" -eq 0 ]
  # Without --force, pre-ACLd covers/feedback_screenshots would be skipped and restored files left 0600
  grep -q "setfacl -m u:10001:rw,m::rw ${proj}/app/static/covers/c_new.jpg" "${acl_log}"
  grep -q "setfacl -m u:10001:rw,m::rw ${proj}/app/static/feedback_screenshots/s_new.png" "${acl_log}"
  [ "$(stat -c '%a' "${proj}/app/static/covers/c_new.jpg")" = "644" ]
  [ "$(stat -c '%a' "${proj}/app/static/feedback_screenshots/s_new.png")" = "640" ]
  [[ "$output" =~ "other::---" ]]
}

@test "scripts/restore.sh fallback normalizes exports/data, skips symlinks, and fails closed when helper missing on non-root Linux" {
  local proj="${TEST_TEMP_DIR}/restore_fb_proj"
  local mock_bin="${TEST_TEMP_DIR}/restore_fb_bin"
  local outside_fb="${TEST_TEMP_DIR}/restore_outside_fb"
  local outside_keys="${TEST_TEMP_DIR}/restore_outside_keys"
  local real_uid real_user real_group
  real_uid="$(id -u)"
  real_user="$(id -un)"
  real_group="$(id -gn)"
  mkdir -p "${proj}/scripts" "${proj}/app/static" "${proj}/data" "${mock_bin}" "${outside_fb}" "${outside_keys}"
  chmod 0755 "${outside_fb}" "${outside_keys}"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  chmod +x "${proj}/scripts/restore.sh"
  # Intentionally omit ensure_mount_perms.sh AND symlink feedback_screenshots & keys to non-0700 targets
  ln -s "${outside_fb}" "${proj}/app/static/feedback_screenshots"
  ln -s "${outside_keys}" "${proj}/data/keys"

  cat > "${mock_bin}/docker" <<'EOF'
#!/bin/sh
exit 0
EOF
  cat > "${mock_bin}/id" <<EOF
#!/bin/sh
case "\$1" in
  -u) echo ${real_uid} ;;
  -un) echo ${real_user} ;;
  -gn) echo ${real_group} ;;
  *) echo ${real_uid} ;;
esac
EOF
  cat > "${mock_bin}/uname" <<'EOF'
#!/bin/sh
echo Linux
EOF
  cat > "${mock_bin}/setfacl" <<'EOF'
#!/bin/sh
exit 0
EOF
  chmod +x "${mock_bin}/docker" "${mock_bin}/id" "${mock_bin}/uname" "${mock_bin}/setfacl"

  local mock_backup_dir="${TEST_TEMP_DIR}/iqoqo_backup_fb"
  mkdir -p "${mock_backup_dir}"
  echo "CREATE TABLE t(id int);" > "${mock_backup_dir}/db_dump_20261223_120000.sql"
  mkdir -p "${TEST_TEMP_DIR}/fb_src/exports" "${TEST_TEMP_DIR}/fb_src/data/sub"
  echo "csv" > "${TEST_TEMP_DIR}/fb_src/exports/out.csv"
  echo "dat" > "${TEST_TEMP_DIR}/fb_src/data/sub/item.dat"
  echo "pem" > "${TEST_TEMP_DIR}/fb_src/data/sub/cert.pem"
  tar -czf "${mock_backup_dir}/assets_20261223_120000.tar.gz" -C "${TEST_TEMP_DIR}/fb_src" exports data
  local archive="${TEST_TEMP_DIR}/restore_fb.tar.gz"
  tar -czf "${archive}" -C "${TEST_TEMP_DIR}" iqoqo_backup_fb

  run env PATH="${mock_bin}:${PATH}" bash "${proj}/scripts/restore.sh" --yes "${archive}"
  [ "$status" -eq 1 ]
  [ "$(stat -c '%a' "${proj}/exports")" = "750" ]
  [ "$(stat -c '%a' "${proj}/exports/out.csv")" = "640" ]
  [ "$(stat -c '%a' "${proj}/data/sub/item.dat")" = "640" ]
  [ "$(stat -c '%a' "${proj}/data/sub/cert.pem")" = "600" ]
  [ "$(stat -c '%a' "${outside_fb}")" = "755" ]
  [ "$(stat -c '%a' "${outside_keys}")" = "755" ]
  [[ "$output" =~ "ensure_mount_perms.sh" ]]
  [[ ! "$output" =~ "run 'make ensure-mount-perms'" ]]
}

@test "scripts/restore.sh rejects unallowlisted asset paths and symlinked target parents" {
  local proj="${TEST_TEMP_DIR}/restore_evil_proj"
  local mock_bin="${TEST_TEMP_DIR}/restore_evil_bin"
  local outside_covers="${TEST_TEMP_DIR}/restore_outside_covers"
  mkdir -p "${proj}/scripts" "${proj}/app/static" "${mock_bin}" "${outside_covers}"
  cp scripts/restore.sh "${proj}/scripts/restore.sh"
  chmod +x "${proj}/scripts/restore.sh"
  printf '#!/bin/sh\nexit 0\n' > "${mock_bin}/docker"
  chmod +x "${mock_bin}/docker"

  # Case 1: archive tries to overwrite scripts/ensure_mount_perms.sh
  local b1="${TEST_TEMP_DIR}/iqoqo_backup_evil1"
  mkdir -p "${b1}" "${TEST_TEMP_DIR}/evil1_src/scripts"
  echo "CREATE TABLE t(id int);" > "${b1}/db_dump_20261223_120000.sql"
  echo "echo PWNED" > "${TEST_TEMP_DIR}/evil1_src/scripts/ensure_mount_perms.sh"
  tar -czf "${b1}/assets_20261223_120000.tar.gz" -C "${TEST_TEMP_DIR}/evil1_src" scripts/ensure_mount_perms.sh
  tar -czf "${TEST_TEMP_DIR}/evil1.tar.gz" -C "${TEST_TEMP_DIR}" iqoqo_backup_evil1

  run env PATH="${mock_bin}:${PATH}" bash "${proj}/scripts/restore.sh" --yes "${TEST_TEMP_DIR}/evil1.tar.gz"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "Disallowed asset path" ]]
  [ ! -f "${proj}/scripts/ensure_mount_perms.sh" ]

  # Case 2: pre-existing symlinked app/static/covers
  ln -s "${outside_covers}" "${proj}/app/static/covers"
  local b2="${TEST_TEMP_DIR}/iqoqo_backup_evil2"
  mkdir -p "${b2}" "${TEST_TEMP_DIR}/evil2_src/app/static/covers"
  echo "CREATE TABLE t(id int);" > "${b2}/db_dump_20261223_120000.sql"
  echo "img" > "${TEST_TEMP_DIR}/evil2_src/app/static/covers/x.jpg"
  tar -czf "${b2}/assets_20261223_120000.tar.gz" -C "${TEST_TEMP_DIR}/evil2_src" app/static/covers/x.jpg
  tar -czf "${TEST_TEMP_DIR}/evil2.tar.gz" -C "${TEST_TEMP_DIR}" iqoqo_backup_evil2

  run env PATH="${mock_bin}:${PATH}" bash "${proj}/scripts/restore.sh" --yes "${TEST_TEMP_DIR}/evil2.tar.gz"
  [ "$status" -eq 1 ]
  [[ "$output" =~ "symlinked path" ]]
  [ ! -f "${outside_covers}/x.jpg" ]
}
