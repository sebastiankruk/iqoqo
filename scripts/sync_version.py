#!/usr/bin/env python3
"""Sync the project version from pyproject.toml to all package.json files.

Usage:
    python scripts/sync_version.py              # sync current version
    python scripts/sync_version.py --bump patch  # bump patch (0.4.1 -> 0.4.2)
    python scripts/sync_version.py --bump minor  # bump minor (0.4.1 -> 0.5.0)
    python scripts/sync_version.py --bump major  # bump major (0.4.1 -> 1.0.0)
    python scripts/sync_version.py --set 1.2.3   # set explicit version

This script is the single authoritative version-bump tool for iqoqo.
Downstream constants (TypeScript APP_VERSION, Python Config.VERSION, Discogs
User-Agent) are all derived at build / runtime from the files this script
touches, so you never need to edit version strings by hand.
"""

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

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths (all relative to the repo root, which is the parent of this script)
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
CLI_PYPROJECT_PATH = REPO_ROOT / "cli" / "pyproject.toml"
CLI_INIT_PATH = REPO_ROOT / "cli" / "iqoqo_cli" / "__init__.py"
PYPROJECT_PATHS: list[Path] = [
    PYPROJECT_PATH,
    CLI_PYPROJECT_PATH,
]
PACKAGE_JSON_PATHS: list[Path] = [
    REPO_ROOT / "package.json",
    REPO_ROOT / "frontend" / "package.json",
]
PACKAGE_LOCK_JSON_PATHS: list[Path] = [
    REPO_ROOT / "package-lock.json",
    REPO_ROOT / "frontend" / "package-lock.json",
]
TEST_INFRA_CONFIG_PATH = REPO_ROOT / "tests" / "test_infra_config.py"
CHANGELOG_PATH = REPO_ROOT / "docs" / "CHANGELOG.md"
ARCHIVE_AI_MEMORY_SCRIPT = REPO_ROOT / "scripts" / "archive_ai_memory.sh"
SVG_VERSION_DIRS: list[Path] = [
    REPO_ROOT / "docs" / "images" / "architecture",
    REPO_ROOT / "frontend" / "public" / "images" / "help",
    REPO_ROOT / ".context" / "notes" / "docs" / "architecture",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def read_version() -> str:
    """Return the version string from pyproject.toml."""
    with open(PYPROJECT_PATH, "rb") as fh:
        data = tomllib.load(fh)
    return str(data["project"]["version"])


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse 'MAJOR.MINOR.PATCH' into a 3-tuple of ints."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        print(f"ERROR: '{version}' is not a valid semver string (expected MAJOR.MINOR.PATCH).", file=sys.stderr)
        sys.exit(1)
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def bump_version(current: str, part: str) -> str:
    """Return a bumped version string for the given semver component."""
    major, minor, patch = parse_semver(current)
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    print(f"ERROR: Unknown bump part '{part}'. Use major, minor, or patch.", file=sys.stderr)
    sys.exit(1)


def write_pyproject_version(new_version: str, path: Path = PYPROJECT_PATH) -> None:
    """Replace the version field in a pyproject.toml file in-place."""
    text = path.read_text(encoding="utf-8")
    # Match 'version = "..."' inside [project] section only (first occurrence).
    updated, count = re.subn(
        r'(?m)^(version\s*=\s*")[^"]+(")',
        rf"\g<1>{new_version}\g<2>",
        text,
        count=1,
    )
    if count == 0:
        print(f"ERROR: Could not locate version field in {path}.", file=sys.stderr)
        sys.exit(1)
    path.write_text(updated, encoding="utf-8")
    try:
        rel_path = path.relative_to(REPO_ROOT)
    except ValueError:
        rel_path = path
    print(f"  ✓ {rel_path}")


def write_package_json_version(path: Path, new_version: str) -> None:
    """Update the 'version' field in a package.json file in-place."""
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = new_version
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  ✓ {path.relative_to(REPO_ROOT)}")


def write_package_lock_json_version(path: Path, new_version: str) -> None:
    """Update the 'version' field in a package-lock.json file in-place."""
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = new_version
    # Usually also in packages[""]
    if "packages" in data and "" in data["packages"]:
        data["packages"][""]["version"] = new_version
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  ✓ {path.relative_to(REPO_ROOT)}")


def write_test_infra_version(new_version: str) -> None:
    """Update the mock version in test_infra_config.py."""
    if not TEST_INFRA_CONFIG_PATH.exists():
        return
    text = TEST_INFRA_CONFIG_PATH.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'version = "[^"]+"',
        f'version = "{new_version}"',
        text,
    )
    if count > 0:
        TEST_INFRA_CONFIG_PATH.write_text(updated, encoding="utf-8")
        print(f"  ✓ {TEST_INFRA_CONFIG_PATH.relative_to(REPO_ROOT)}")


def write_architecture_svg_versions(new_version: str) -> list[str]:
    """Update embedded 'iqoqo vX.Y.Z' version banners inside architecture SVG diagrams."""
    updated_tracked: list[str] = []
    for svg_dir in SVG_VERSION_DIRS:
        if not svg_dir.exists():
            continue
        for svg_path in sorted(svg_dir.glob("*.svg")):
            text = svg_path.read_text(encoding="utf-8")
            updated, count = re.subn(
                r"iqoqo v\d+\.\d+\.\d+",
                f"iqoqo v{new_version}",
                text,
            )
            if count > 0 and updated != text:
                svg_path.write_text(updated, encoding="utf-8")
                try:
                    rel_str = str(svg_path.relative_to(REPO_ROOT))
                    if not rel_str.startswith(".context/"):
                        updated_tracked.append(rel_str)
                except ValueError:
                    rel_str = str(svg_path)
                print(f"  ✓ {rel_str} ({count} ref(s))")
    return updated_tracked


def update_changelog(new_version: str) -> None:
    """Ensure a version entry for new_version exists in docs/CHANGELOG.md.

    If the version header `## [{new_version}]` is not present, inserts a template
    for the version at the top of the version list.
    """
    if not CHANGELOG_PATH.exists():
        return
    text = CHANGELOG_PATH.read_text(encoding="utf-8")

    if f"## [{new_version}]" in text:
        return

    entry_template = f"## [{new_version}] - TBD\n\n" "### Added\n\n" "### Changed\n\n" "### Fixed\n\n"

    match = re.search(r"(?m)^## \[\d+\.\d+\.\d+\]", text)
    if match:
        idx = match.start()
        updated = text[:idx] + entry_template + text[idx:]
    else:
        updated = text + ("\n\n" if not text.endswith("\n") else "") + entry_template

    CHANGELOG_PATH.write_text(updated, encoding="utf-8")
    try:
        rel_path = CHANGELOG_PATH.relative_to(REPO_ROOT)
    except ValueError:
        rel_path = CHANGELOG_PATH
    print(f"  ✓ {rel_path}")


def archive_old_ai_memory(new_version: str) -> None:
    """Archive the ai-memory version that fell out of the retention window.

    Runs scripts/archive_ai_memory.sh --apply for ``new_version``. The script keeps
    the current and previous version plain, verifies archives before deleting
    sources, and skips recently modified folders. Failures are reported but never
    abort a version bump.
    """
    if not ARCHIVE_AI_MEMORY_SCRIPT.exists() or not (REPO_ROOT / ".context" / "ai-memory").is_dir():
        return
    result = subprocess.run(
        ["bash", str(ARCHIVE_AI_MEMORY_SCRIPT), "--apply", "--current", new_version],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.stdout.strip():
        print(result.stdout.rstrip())
    if result.returncode != 0:
        print(f"  ! ai-memory archival reported errors (exit {result.returncode}); source folders were kept.")
        if result.stderr.strip():
            print(result.stderr.rstrip())


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    """Entry point: parse args, compute new version, write all files."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--bump",
        choices=["major", "minor", "patch"],
        metavar="PART",
        help="Bump the given semver component (major | minor | patch).",
    )
    group.add_argument(
        "--set",
        dest="set_version",
        metavar="VERSION",
        help="Set an explicit version string (must be MAJOR.MINOR.PATCH).",
    )
    args = parser.parse_args()

    current = read_version()
    print(f"Current version: {current}")

    if args.bump:
        new_version = bump_version(current, args.bump)
    elif args.set_version:
        parse_semver(args.set_version)  # validate
        new_version = args.set_version
    else:
        # Sync mode: no change to version, just propagate pyproject.toml -> package.json files.
        new_version = current

    if new_version != current:
        print(f"New version:     {new_version}")
    print("Syncing version to:")
    for pyproject_path in PYPROJECT_PATHS:
        if pyproject_path == PYPROJECT_PATH or pyproject_path.exists():
            write_pyproject_version(new_version, pyproject_path)
    if CLI_INIT_PATH.exists():
        init_text = CLI_INIT_PATH.read_text(encoding="utf-8")
        init_updated, _ = re.subn(r'(?m)^(__version__\s*=\s*")[^"]+(")', rf"\g<1>{new_version}\g<2>", init_text, count=1)
        if init_updated != init_text:
            CLI_INIT_PATH.write_text(init_updated, encoding="utf-8")
            print(f"  ✓ {CLI_INIT_PATH.relative_to(REPO_ROOT)}")
    for pkg_path in PACKAGE_JSON_PATHS:
        write_package_json_version(pkg_path, new_version)
    for lock_path in PACKAGE_LOCK_JSON_PATHS:
        if lock_path.exists():
            write_package_lock_json_version(lock_path, new_version)
    write_test_infra_version(new_version)
    update_changelog(new_version)
    updated_svgs = write_architecture_svg_versions(new_version)

    if new_version != current:
        print("Archiving old ai-memory versions:")
        archive_old_ai_memory(new_version)

    print(f"\nDone! Version is now {new_version}.")
    if new_version != current:
        print("Remember to commit all changed files and tag the release:")
        git_add_files = [
            "pyproject.toml",
            "cli/pyproject.toml",
            "cli/iqoqo_cli/__init__.py",
            "package.json",
            "package-lock.json",
            "frontend/package.json",
            "frontend/package-lock.json",
            "tests/test_infra_config.py",
            "docs/CHANGELOG.md",
            ".iqoqo-mempalace-scope.yaml",
            *updated_svgs,
        ]
        existing_files = [f for f in git_add_files if (REPO_ROOT / f).exists()]
        print(f"  git add {' '.join(existing_files)}")
        print(f"  git commit -m 'chore: bump version to {new_version}'")
        print(f"  git tag v{new_version}")


if __name__ == "__main__":
    main()
