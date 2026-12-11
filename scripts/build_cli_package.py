#!/usr/bin/env python3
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
"""Build standalone iqoqo-cli distribution artifacts (wheel, sdist, zipapp, SHA256SUMS)."""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipapp
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_DIR = REPO_ROOT / "cli"
DEFAULT_OUT_DIR = REPO_ROOT / "dist" / "cli"


def read_cli_version(cli_dir: Path) -> str:
    """Read the package version from cli/pyproject.toml."""
    pyproject_path = cli_dir / "pyproject.toml"
    with pyproject_path.open("rb") as handle:
        data = tomllib.load(handle)
    return str(data["project"]["version"])


def _build_wheel_stdlib(cli_dir: Path, out_dir: Path, version: str) -> Path:
    """Build a minimal PEP 427 pure-Python wheel using only the standard library."""
    target = out_dir / f"iqoqo_cli-{version}-py3-none-any.whl"
    dist_info = f"iqoqo_cli-{version}.dist-info"
    records: list[str] = []

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        pkg_root = cli_dir / "iqoqo_cli"
        for src in sorted(pkg_root.rglob("*")):
            if not src.is_file() or "__pycache__" in src.parts or src.suffix in {".pyc", ".pyo"}:
                continue
            arcname = f"iqoqo_cli/{src.relative_to(pkg_root).as_posix()}"
            data = src.read_bytes()
            zf.writestr(arcname, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
            records.append(f"{arcname},sha256={digest},{len(data)}")

        metadata_files = {
            f"{dist_info}/METADATA": (
                f"Metadata-Version: 2.1\n"
                f"Name: iqoqo-cli\n"
                f"Version: {version}\n"
                f"Summary: Standalone multi-instance CLI wrapper for iqoqo deployments\n"
                f"Requires-Python: >=3.11\n"
                f"License: AGPL-3.0-or-later\n"
            ),
            f"{dist_info}/WHEEL": ("Wheel-Version: 1.0\n" "Generator: iqoqo-build-cli\n" "Root-Is-Purelib: true\n" "Tag: py3-none-any\n"),
            f"{dist_info}/entry_points.txt": (
                "[console_scripts]\n"
                "iqoqo = iqoqo_cli.main:main\n"
                "iqoqo-installer = iqoqo_cli.main:installer_main\n"
                "iqopresync = iqoqo_cli.main:presync_main\n"
            ),
        }
        for arcname, text in metadata_files.items():
            data = text.encode("utf-8")
            zf.writestr(arcname, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
            records.append(f"{arcname},sha256={digest},{len(data)}")

        records.append(f"{dist_info}/RECORD,,")
        zf.writestr(f"{dist_info}/RECORD", ("\n".join(records) + "\n").encode("utf-8"))

    return target


def _build_sdist_stdlib(cli_dir: Path, out_dir: Path, version: str) -> Path:
    """Build a minimal PEP 517 source tarball using only the standard library."""
    prefix = f"iqoqo_cli-{version}"
    target = out_dir / f"{prefix}.tar.gz"
    with tarfile.open(target, "w:gz") as tf:
        pyproject = cli_dir / "pyproject.toml"
        tf.add(pyproject, arcname=f"{prefix}/pyproject.toml")

        pkg_info = (
            f"Metadata-Version: 2.1\n"
            f"Name: iqoqo-cli\n"
            f"Version: {version}\n"
            f"Summary: Standalone multi-instance CLI wrapper for iqoqo deployments\n"
        ).encode()
        info = tarfile.TarInfo(name=f"{prefix}/PKG-INFO")
        info.size = len(pkg_info)
        tf.addfile(info, io.BytesIO(pkg_info))

        pkg_root = cli_dir / "iqoqo_cli"
        for src in sorted(pkg_root.rglob("*")):
            if not src.is_file() or "__pycache__" in src.parts or src.suffix in {".pyc", ".pyo"}:
                continue
            tf.add(src, arcname=f"{prefix}/iqoqo_cli/{src.relative_to(pkg_root).as_posix()}")
    return target


def _run_build_meta(cli_dir: Path, func_name: str, out_dir: Path, version: str) -> Path:
    """Invoke setuptools.build_meta when available, or fall back to stdlib packaging."""
    if importlib.util.find_spec("setuptools") is None or importlib.util.find_spec("wheel") is None:
        if func_name == "build_wheel":
            return _build_wheel_stdlib(cli_dir, out_dir, version)
        if func_name == "build_sdist":
            return _build_sdist_stdlib(cli_dir, out_dir, version)

    code = "import sys; import setuptools.build_meta as bm; " f"print(getattr(bm, {func_name!r})(sys.argv[1]))"
    proc = subprocess.run(
        [sys.executable, "-c", code, str(out_dir)],
        cwd=str(cli_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"setuptools.build_meta.{func_name} failed:\n{proc.stdout}\n{proc.stderr}")
    filename = proc.stdout.strip().splitlines()[-1].strip()
    return out_dir / filename


def _bundle_repo_templates(repo_root: Path, pkg_dest: Path) -> None:
    """Copy compose manifests, .env.example, and runtime configs into staged iqoqo_cli/_templates/."""
    templates_dir = pkg_dest / "_templates"
    for rel_path in (
        "docker-compose.prebuilt.yml",
        "docker-compose.yml",
        "docker-compose.monitoring.yml",
        ".env.example",
        "deploy/otel-collector-local.yaml",
        "deploy/nginx.conf",
        "docs/ontology/iqoqo.ttl",
        "docs/ontology/iqoqo-shapes.ttl",
    ):
        src = repo_root / rel_path
        if src.is_file():
            dest = templates_dir / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)


def build_zipapp(cli_dir: Path, out_dir: Path, version: str) -> Path:
    """Build an executable .pyz zipapp for iqoqo-cli."""
    target = out_dir / f"iqoqo-{version}.pyz"
    with tempfile.TemporaryDirectory(prefix="iqoqo_zipapp_") as tmp_dir:
        stage_dir = Path(tmp_dir) / "stage"
        stage_dir.mkdir(parents=True, exist_ok=True)
        pkg_dest = stage_dir / "iqoqo_cli"
        shutil.copytree(
            cli_dir / "iqoqo_cli",
            pkg_dest,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        if not (pkg_dest / "_templates").exists():
            _bundle_repo_templates(cli_dir.parent, pkg_dest)
        zipapp.create_archive(
            stage_dir,
            target=target,
            interpreter="/usr/bin/env python3",
            main="iqoqo_cli.main:main",
            compressed=True,
        )
    os.chmod(target, 0o755)
    return target


def write_sha256sums(out_dir: Path, artifacts: list[Path]) -> Path:
    """Write standard sha256sum-compatible SHA256SUMS.txt for artifacts."""
    sums_path = out_dir / "SHA256SUMS.txt"
    lines: list[str] = []
    for artifact in sorted(artifacts, key=lambda p: p.name):
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        lines.append(f"{digest}  {artifact.name}")
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sums_path


def build_all(cli_dir: Path, out_dir: Path, zipapp_only: bool = False) -> list[Path]:
    """Build wheel, sdist, zipapp, and SHA256SUMS.txt into out_dir."""
    version = read_cli_version(cli_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Clean stale build artifacts in out_dir for deterministic output
    for stale in out_dir.iterdir():
        if stale.is_file():
            stale.unlink()
        elif stale.is_dir():
            shutil.rmtree(stale)

    artifacts: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="iqoqo_cli_stage_") as tmp_stage:
        staged_cli = Path(tmp_stage) / "cli"
        shutil.copytree(
            cli_dir,
            staged_cli,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "*.egg-info"),
        )
        _bundle_repo_templates(cli_dir.parent, staged_cli / "iqoqo_cli")
        if not zipapp_only:
            artifacts.append(_run_build_meta(staged_cli, "build_wheel", out_dir, version))
            artifacts.append(_run_build_meta(staged_cli, "build_sdist", out_dir, version))
        artifacts.append(build_zipapp(staged_cli, out_dir, version))

    sums_path = write_sha256sums(out_dir, artifacts)
    return [*artifacts, sums_path]


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for building iqoqo-cli release artifacts."""
    parser = argparse.ArgumentParser(description="Build iqoqo-cli wheel, sdist, executable .pyz, and SHA256SUMS.txt.")
    parser.add_argument(
        "--cli-dir",
        type=Path,
        default=CLI_DIR,
        help="Path to the cli package directory.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Output directory for built artifacts.",
    )
    parser.add_argument(
        "--zipapp-only",
        action="store_true",
        help="Build only the stdlib .pyz zipapp and SHA256SUMS.txt (no setuptools/wheel required).",
    )
    args = parser.parse_args(argv)

    outputs = build_all(args.cli_dir.resolve(), args.out_dir.resolve(), zipapp_only=args.zipapp_only)
    ai_mode = os.environ.get("IQOQO_AI_MODE") == "1"
    if ai_mode:
        print(f"Built {len(outputs)} CLI artifacts in {args.out_dir}")
    else:
        for item in outputs:
            print(f"Built: {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
