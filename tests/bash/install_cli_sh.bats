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
    TEST_TMPDIR="$(mktemp -d)"
    DIST_DIR="${TEST_TMPDIR}/dist"
    PREFIX_DIR="${TEST_TMPDIR}/prefix"
    CLI_VERSION="$(python3 -c 'import tomllib; print(tomllib.load(open("cli/pyproject.toml", "rb"))["project"]["version"])')"
    mkdir -p "$DIST_DIR" "$PREFIX_DIR"
    python3 scripts/build_cli_package.py --out-dir "$DIST_DIR" --zipapp-only
}

teardown() {
    rm -rf "$TEST_TMPDIR"
}

@test "install_cli.sh --dry-run prints planned actions without creating files" {
    run bash scripts/install_cli.sh \
        --version "${CLI_VERSION}" \
        --prefix "$PREFIX_DIR" \
        --dry-run

    [ "$status" -eq 0 ]
    [[ "$output" == *"[dry-run]"* ]]
    [[ "$output" == *"iqoqo-${CLI_VERSION}.pyz"* ]]
    [[ "$output" == *"${PREFIX_DIR}/bin/iqoqo"* ]]
    [ ! -e "${PREFIX_DIR}/bin/iqoqo" ]
}

@test "install_cli.sh installs verified .pyz into --prefix/bin/iqoqo" {
    run bash scripts/install_cli.sh \
        --version "${CLI_VERSION}" \
        --prefix "$PREFIX_DIR" \
        --base-url "file://${DIST_DIR}"

    [ "$status" -eq 0 ]
    [ -x "${PREFIX_DIR}/bin/iqoqo" ]

    run "${PREFIX_DIR}/bin/iqoqo" --help
    [ "$status" -eq 0 ]
    [[ "$output" == *"Multi-instance CLI wrapper"* ]]
}

@test "install_cli.sh rejects tampered .pyz when SHA-256 mismatches" {
    printf '\n# tampered\n' >> "${DIST_DIR}/iqoqo-${CLI_VERSION}.pyz"

    run bash scripts/install_cli.sh \
        --version "${CLI_VERSION}" \
        --prefix "$PREFIX_DIR" \
        --base-url "file://${DIST_DIR}"

    [ "$status" -ne 0 ]
    [[ "$output" == *"SHA-256 verification failed"* ]]
    [ ! -e "${PREFIX_DIR}/bin/iqoqo" ]
}
