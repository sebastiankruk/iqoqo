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

# tests/bash/scripts_syntax.bats
# Validates syntax of all bash scripts in scripts/ directory.

@test "scripts/check_license.sh syntax check" {
  run bash -n scripts/check_license.sh
  [ "$status" -eq 0 ]
}

@test "scripts/clone.sh syntax check" {
  run bash -n scripts/clone.sh
  [ "$status" -eq 0 ]
}

@test "scripts/cloud_backup.sh syntax check" {
  run bash -n scripts/cloud_backup.sh
  [ "$status" -eq 0 ]
}

@test "scripts/cloud_backup_check.sh syntax check" {
  run bash -n scripts/cloud_backup_check.sh
  [ "$status" -eq 0 ]
}

@test "scripts/cloud_backup_cron.sh syntax check" {
  run bash -n scripts/cloud_backup_cron.sh
  [ "$status" -eq 0 ]
}

@test "scripts/import_covers.sh syntax check" {
  run bash -n scripts/import_covers.sh
  [ "$status" -eq 0 ]
}

@test "scripts/iqoqo-status.sh syntax check" {
  run bash -n scripts/iqoqo-status.sh
  [ "$status" -eq 0 ]
}

@test "scripts/setup_db.sh syntax check" {
  run bash -n scripts/setup_db.sh
  [ "$status" -eq 0 ]
}

@test "scripts/test_docker_builds.sh syntax check" {
  run bash -n scripts/test_docker_builds.sh
  [ "$status" -eq 0 ]
}

@test "scripts/sync_agy_memory.sh syntax check" {
  run bash -n scripts/sync_agy_memory.sh
  [ "$status" -eq 0 ]
}

@test "scripts/build_docker_images.sh syntax check" {
  run bash -n scripts/build_docker_images.sh
  [ "$status" -eq 0 ]
}

@test "scripts/load_test_facets.sh syntax check" {
  run bash -n scripts/load_test_facets.sh
  [ "$status" -eq 0 ]
}

@test "scripts/merge_env.sh syntax check" {
  run bash -n scripts/merge_env.sh
  [ "$status" -eq 0 ]
}

@test "scripts/iqopretest.sh syntax check" {
  run bash -n scripts/iqopretest.sh
  [ "$status" -eq 0 ]
}

@test "scripts/verify_federation_preview.sh syntax check" {
  run bash -n scripts/verify_federation_preview.sh
  [ "$status" -eq 0 ]
}

@test "deploy/wait-for-postgres.sh syntax check" {
  run bash -n deploy/wait-for-postgres.sh
  [ "$status" -eq 0 ]
}

@test "scripts/verify_cloudflare_rules.sh syntax check" {
  run bash -n scripts/verify_cloudflare_rules.sh
  [ "$status" -eq 0 ]
}

@test "scripts/setup-android-sdk.sh syntax check" {
  run bash -n scripts/setup-android-sdk.sh
  [ "$status" -eq 0 ]
}

@test "scripts/setup-android-emulator.sh syntax check" {
  run bash -n scripts/setup-android-emulator.sh
  [ "$status" -eq 0 ]
}

@test "scripts/ensure_mount_perms.sh syntax check" {
  run bash -n scripts/ensure_mount_perms.sh
  [ "$status" -eq 0 ]
}

@test "scripts/install.sh syntax check" {
  run bash -n scripts/install.sh
  [ "$status" -eq 0 ]
}

@test "scripts/restore.sh syntax check" {
  run bash -n scripts/restore.sh
  [ "$status" -eq 0 ]
}

@test "scripts/install_cli.sh syntax check" {
  run bash -n scripts/install_cli.sh
  [ "$status" -eq 0 ]
}

@test "scripts/codegraph.sh syntax check" {
  run bash -n scripts/codegraph.sh
  [ "$status" -eq 0 ]
}

@test "scripts/archive_ai_memory.sh syntax check" {
  run bash -n scripts/archive_ai_memory.sh
  [ "$status" -eq 0 ]
}

@test "scripts/setup-ios-tools.sh syntax check" {
  run bash -n scripts/setup-ios-tools.sh
  [ "$status" -eq 0 ]
}

@test "deploy/docker-entrypoint.sh syntax check" {
  run bash -n deploy/docker-entrypoint.sh
  [ "$status" -eq 0 ]
}

@test "deploy/migrate-postgres-16-to-18.sh syntax check" {
  run bash -n deploy/migrate-postgres-16-to-18.sh
  [ "$status" -eq 0 ]
}


