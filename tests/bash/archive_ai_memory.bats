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

# tests/bash/archive_ai_memory.bats
# Tests for scripts/archive_ai_memory.sh and scripts/codegraph.sh.

setup() {
    SCRIPT="${BATS_TEST_DIRNAME}/../../scripts/archive_ai_memory.sh"
    MEM="$(mktemp -d)"
    for v in 1.0.0 1.1.0 1.2.0 1.3.0 1.4.0; do
        mkdir -p "${MEM}/${v}"
        printf 'transcript %s\n' "$v" > "${MEM}/${v}/a.md"
        printf 'more %s\n' "$v" > "${MEM}/${v}/b.md"
        touch -d '3 days ago' "${MEM}/${v}/a.md" "${MEM}/${v}/b.md"
    done
    mkdir -p "${MEM}/agy" "${MEM}/archive"
    printf 'x\n' > "${MEM}/agy/old.md"
    touch -d '3 days ago' "${MEM}/agy/old.md"
    printf 'loose\n' > "${MEM}/loose.md"
}

teardown() {
    rm -rf "$MEM"
}

@test "dry run lists candidates and changes nothing" {
    run bash "$SCRIPT" --memory-dir "$MEM" --current 1.3.0
    [ "$status" -eq 0 ]
    [[ "$output" == *"would archive 1.0.0"* ]]
    [[ "$output" == *"would archive agy"* ]]
    [ -d "${MEM}/1.0.0" ]
    [ ! -d "${MEM}/archive/versions" ]
}

@test "apply archives old versions and non-version folders, keeps current and previous" {
    run bash "$SCRIPT" --apply --memory-dir "$MEM" --current 1.3.0
    [ "$status" -eq 0 ]
    [ ! -d "${MEM}/1.0.0" ]
    [ ! -d "${MEM}/1.1.0" ]
    [ ! -d "${MEM}/agy" ]
    [ -f "${MEM}/archive/versions/1.0.0.tar.gz" ]
    [ -f "${MEM}/archive/versions/agy.tar.gz" ]
    [ -d "${MEM}/1.2.0" ]
    [ -d "${MEM}/1.3.0" ]
    [ -d "${MEM}/1.4.0" ]
    [ -f "${MEM}/loose.md" ]
    [ -d "${MEM}/archive" ]
    run tar -xzOf "${MEM}/archive/versions/1.0.0.tar.gz" 1.0.0/a.md
    [ "$output" = "transcript 1.0.0" ]
}

@test "recently modified folders are skipped" {
    touch "${MEM}/1.0.0/a.md"
    run bash "$SCRIPT" --apply --memory-dir "$MEM" --current 1.3.0
    [ "$status" -eq 0 ]
    [[ "$output" == *"skip    1.0.0"* ]]
    [ -d "${MEM}/1.0.0" ]
    [ ! -d "${MEM}/1.1.0" ]
    [ -f "${MEM}/archive/versions/1.1.0.tar.gz" ]
}

@test "failed archive keeps source and exits non-zero" {
    BIN="$(mktemp -d)"
    printf '#!/usr/bin/env bash\nexit 1\n' > "${BIN}/tar"
    chmod +x "${BIN}/tar"
    PATH="${BIN}:${PATH}" run bash "$SCRIPT" --apply --memory-dir "$MEM" --current 1.3.0
    [ "$status" -ne 0 ]
    [ -d "${MEM}/1.0.0" ]
    [ -d "${MEM}/agy" ]
    rm -rf "$BIN"
}

@test "codegraph wrapper fails with install hint when binary missing" {
    EMPTY="$(mktemp -d)"
    mkdir -p "${EMPTY}/scripts"
    cp "${BATS_TEST_DIRNAME}/../../scripts/codegraph.sh" "${EMPTY}/scripts/"
    PATH="/usr/bin:/bin" run bash "${EMPTY}/scripts/codegraph.sh" status
    rm -rf "$EMPTY"
    if command -v codegraph >/dev/null 2>&1 && [[ "$(command -v codegraph)" == /usr/bin/* || "$(command -v codegraph)" == /bin/* ]]; then
        skip "codegraph installed in system path"
    fi
    [ "$status" -eq 1 ]
    [[ "$output" == *"CodeGraph CLI not found"* ]]
}
