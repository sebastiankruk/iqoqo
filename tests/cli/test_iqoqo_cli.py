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
"""Tests for standalone multi-instance iqoqo_cli package (C186)."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

_CLI_DIR = str(Path(__file__).resolve().parents[2] / "cli")
if _CLI_DIR not in sys.path:
    sys.path.insert(0, _CLI_DIR)

from iqoqo_cli.env_ops import ENTROPY_REQUIRED_SECRETS, parse_env_file  # noqa: E402
from iqoqo_cli.main import installer_main, main, presync_main  # noqa: E402


def _stage_templates(tmp_path: Path) -> Path:
    tpl = tmp_path / "templates"
    tpl.mkdir()
    (tpl / "docker-compose.prebuilt.yml").write_text("services:\n  db:\n    image: postgres:16\n", encoding="utf-8")
    (tpl / ".env.example").write_text("SECRET_KEY=changeme\nBASE_URL=http://localhost:3000\n", encoding="utf-8")
    return tpl


def test_cli_init_multi_instance_isolation_and_0600_secrets(tmp_path: Path, capsys) -> None:
    """iqoqo init creates isolated 0600 .env without leaking plaintext secrets to stdout."""
    tpl = _stage_templates(tmp_path)
    prod_dir = tmp_path / "prod"
    prev_dir = tmp_path / "preview"

    rc1 = main(
        [
            "init",
            "--dir",
            str(prod_dir),
            "--project",
            "iqoqo",
            "--domain",
            "library.example.com",
            "--mode",
            "standard",
            "--admin-email",
            "admin@example.com",
            "--template-dir",
            str(tpl),
            "--offline",
            "--non-interactive",
        ]
    )
    assert rc1 == 0
    captured = capsys.readouterr().out
    env_file = prod_dir / ".env"
    assert env_file.exists()
    assert stat.S_IMODE(os.stat(env_file).st_mode) == 0o600

    _, env_map = parse_env_file(env_file)
    for sec_key in ENTROPY_REQUIRED_SECRETS:
        assert len(env_map[sec_key]) >= 32
        assert env_map[sec_key] not in captured

    rc2 = installer_main(
        [
            "--dir",
            str(prev_dir),
            "--project",
            "iqoqo-preview",
            "--domain",
            "pre.example.com",
            "--mode",
            "preview",
            "--template-dir",
            str(tpl),
            "--offline",
            "--non-interactive",
        ]
    )
    assert rc2 == 0
    assert (prev_dir / ".env").exists()
    _, prev_map = parse_env_file(prev_dir / ".env")
    assert prev_map["BASE_URL"] == "https://pre.example.com"
    assert env_map["BASE_URL"] == "https://library.example.com"


def test_cli_compose_lifecycle_and_presync_ai_mode(tmp_path: Path, monkeypatch, capsys) -> None:
    """up/down/status/logs/backup scope docker compose to --dir and --project; presync honors IQOQO_AI_MODE."""
    tpl = _stage_templates(tmp_path)
    inst_dir = tmp_path / "stack"
    assert (
        main(
            [
                "init",
                "-C",
                str(inst_dir),
                "--project",
                "custom-proj",
                "--domain",
                "localhost:3000",
                "--template-dir",
                str(tpl),
                "--offline",
                "--non-interactive",
            ]
        )
        == 0
    )

    def _fake_run(*args, **kwargs):  # noqa: ANN002, ANN003
        out_fh = kwargs.get("stdout")
        if out_fh is not None and hasattr(out_fh, "write"):
            out_fh.write(b"-- sql dump\n")
        return MagicMock(returncode=0, stdout="", stderr=b"")

    with patch("iqoqo_cli.compose_ops.subprocess.run", side_effect=_fake_run) as mock_run:
        assert main(["up", "--dir", str(inst_dir), "--project", "custom-proj"]) == 0
        cmd = mock_run.call_args.args[0]
        assert cmd[:5] == ["docker", "compose", "-p", "custom-proj", "-f"]
        assert "up" in cmd and "-d" in cmd

        assert main(["down", "--dir", str(inst_dir), "--project", "custom-proj"]) == 0
        assert main(["status", "--dir", str(inst_dir), "--project", "custom-proj"]) == 0
        assert main(["logs", "--dir", str(inst_dir), "--project", "custom-proj", "--tail", "25", "web"]) == 0

        out_sql = inst_dir / "backups" / "manual.sql"
        assert main(["backup", "--dir", str(inst_dir), "--project", "custom-proj", "-o", str(out_sql)]) == 0
        assert out_sql.exists()
        assert out_sql.read_text(encoding="utf-8") == "-- sql dump\n"
        assert stat.S_IMODE(os.stat(out_sql).st_mode) == 0o600

    monkeypatch.setenv("IQOQO_AI_MODE", "1")
    with patch("iqoqo_cli.presync.shutil.which", return_value=None), patch("iqoqo_cli.presync.urllib.request.urlopen", side_effect=OSError):
        rc_p = presync_main(["--dir", str(inst_dir)])
        assert rc_p == 0
        assert "iqopresync: READY" in capsys.readouterr().out


def test_cli_production_upgrade_guard_blocks_and_allows_confirmed(tmp_path: Path) -> None:
    """upgrade aborts on missing/mismatched production domain and runs backup+pull+up+migrate+health when confirmed."""
    tpl = _stage_templates(tmp_path)
    prod_dir = tmp_path / "prod-up"
    assert (
        main(
            [
                "init",
                "--dir",
                str(prod_dir),
                "--project",
                "iqoqo-prod",
                "--domain",
                "library.example.com",
                "--mode",
                "preview",
                "--template-dir",
                str(tpl),
                "--offline",
                "--non-interactive",
            ]
        )
        == 0
    )

    # Non-interactive without --confirm-domain fails before touching docker
    with patch("iqoqo_cli.compose_ops.subprocess.run") as mock_run:
        rc_fail = main(["upgrade", "--dir", str(prod_dir), "--version", "v1.3.1", "--non-interactive"])
        assert rc_fail == 1
        mock_run.assert_not_called()

    # Confirmed upgrade runs backup, pull, up, migrate, healthcheck
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.__enter__ = MagicMock(return_value=mock_resp)
    mock_resp.__exit__ = MagicMock(return_value=False)

    def _fake_upgrade_run(*args, **kwargs):  # noqa: ANN002, ANN003
        out_fh = kwargs.get("stdout")
        if out_fh is not None and hasattr(out_fh, "write"):
            out_fh.write(b"-- dump\n")
        return MagicMock(returncode=0, stdout="", stderr=b"")

    with (
        patch("iqoqo_cli.compose_ops.subprocess.run", side_effect=_fake_upgrade_run) as mock_run,
        patch("iqoqo_cli.compose_ops.urllib.request.urlopen", return_value=mock_resp),
    ):
        rc_ok = main(
            [
                "upgrade",
                "--dir",
                str(prod_dir),
                "--project",
                "iqoqo-prod",
                "--version",
                "v1.3.1",
                "--non-interactive",
                "--yes",
                "--confirm-domain",
                "library.example.com",
            ]
        )
        assert rc_ok == 0
        assert mock_run.call_count == 4  # pg_dump + pull + up + flask db upgrade
        migrate_cmd = mock_run.call_args_list[3].args[0]
        assert migrate_cmd[-6:] == ["exec", "-T", "web", "flask", "db", "upgrade"]
        assert "backend" not in migrate_cmd

    env_text = (prod_dir / ".env").read_text(encoding="utf-8")
    assert 'APP_VERSION="1.3.1"\n' in env_text
    assert "IQOQO_VERSION" not in env_text


def test_build_cli_package_outputs_and_zipapp_smoke(tmp_path: Path) -> None:
    """build_cli_package creates wheel, sdist, executable .pyz, and valid SHA256SUMS.txt."""
    import hashlib
    import subprocess
    import sys

    from scripts.build_cli_package import CLI_DIR, build_all, read_cli_version

    version = read_cli_version(CLI_DIR)
    out_dir = tmp_path / "dist_cli"
    outputs = build_all(CLI_DIR, out_dir)
    names = {p.name for p in outputs}
    assert f"iqoqo_cli-{version}-py3-none-any.whl" in names
    assert f"iqoqo_cli-{version}.tar.gz" in names
    assert f"iqoqo-{version}.pyz" in names
    assert "SHA256SUMS.txt" in names

    sums_lines = (out_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").strip().splitlines()
    assert len(sums_lines) == 3
    for line in sums_lines:
        expected_hash, fname = line.split()
        actual_hash = hashlib.sha256((out_dir / fname).read_bytes()).hexdigest()
        assert actual_hash == expected_hash

    proc = subprocess.run(
        [sys.executable, str(out_dir / f"iqoqo-{version}.pyz"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "Multi-instance CLI wrapper" in proc.stdout

    # Built zipapp works offline in any empty --dir from outside repo root without --template-dir
    inst_dir = tmp_path / "offline-zipapp-inst"
    empty_cwd = tmp_path / "empty-cwd"
    empty_cwd.mkdir()
    init_proc = subprocess.run(
        [
            sys.executable,
            str(out_dir / f"iqoqo-{version}.pyz"),
            "init",
            "--dir",
            str(inst_dir),
            "--project",
            "test-inst",
            "--domain",
            "test.local",
            "--mode",
            "standard",
            "--offline",
            "--non-interactive",
        ],
        cwd=str(empty_cwd),
        capture_output=True,
        text=True,
        check=False,
    )
    assert init_proc.returncode == 0, init_proc.stderr
    assert (inst_dir / ".env").exists()
    assert (inst_dir / "docker-compose.prebuilt.yml").exists()
    assert (inst_dir / "docker-compose.yml").exists()
    assert (inst_dir / "docker-compose.monitoring.yml").exists()
    assert (inst_dir / "deploy" / "otel-collector-local.yaml").exists()
    assert (inst_dir / ".env.example").exists()
    assert (inst_dir / "exports").is_dir()
    assert (inst_dir / "data" / "keys").is_dir()
    assert stat.S_IMODE(os.stat(inst_dir / ".env").st_mode) == 0o600


def test_cli_backup_failure_removes_partial_file_and_version_normalization(tmp_path: Path) -> None:
    """Failed pg_dump unlinks partial backup file; normalize_app_version preserves channels and strips v-prefix."""
    import pytest
    from iqoqo_cli.compose_ops import backup_instance_db, normalize_app_version

    assert normalize_app_version("v1.3.1") == "1.3.1"
    assert normalize_app_version("V2.0.0") == "2.0.0"
    assert normalize_app_version("1.3.1") == "1.3.1"
    assert normalize_app_version("preview") == "preview"
    assert normalize_app_version("latest") == "latest"
    with pytest.raises(ValueError):
        normalize_app_version(" ")

    tpl = _stage_templates(tmp_path)
    inst_dir = tmp_path / "fail-backup"
    assert (
        main(
            [
                "init",
                "--dir",
                str(inst_dir),
                "--project",
                "fail-proj",
                "--domain",
                "test.local",
                "--mode",
                "standard",
                "--template-dir",
                str(tpl),
                "--offline",
                "--non-interactive",
            ]
        )
        == 0
    )

    out_sql = inst_dir / "backups" / "broken.sql"

    def _fail_pg_dump(*args, **kwargs):  # noqa: ANN002, ANN003
        out_fh = kwargs.get("stdout")
        if out_fh is not None and hasattr(out_fh, "write"):
            out_fh.write(b"-- partial\n")
        return MagicMock(returncode=2, stderr=b"pg_dump: connection refused")

    with patch("iqoqo_cli.compose_ops.subprocess.run", side_effect=_fail_pg_dump):
        with pytest.raises(RuntimeError, match="connection refused"):
            backup_instance_db(inst_dir, output_path=out_sql, project="fail-proj")

    assert not out_sql.exists()


def test_cli_compose_template_contract() -> None:
    """Compose helpers reference real services and APP_VERSION from docker-compose templates."""
    import yaml

    class _ComposeSafeLoader(yaml.SafeLoader):
        pass

    _ComposeSafeLoader.add_multi_constructor("!", lambda _loader, _suffix, _node: None)

    repo_root = Path(__file__).resolve().parents[2]
    prebuilt = yaml.load((repo_root / "docker-compose.prebuilt.yml").read_text(encoding="utf-8"), Loader=_ComposeSafeLoader)
    base = yaml.load((repo_root / "docker-compose.yml").read_text(encoding="utf-8"), Loader=_ComposeSafeLoader)

    prebuilt_services = prebuilt.get("services") or {}
    base_services = base.get("services") or {}

    assert "db" in base_services
    assert "web" in base_services and "web" in prebuilt_services
    for svc_name, svc_cfg in prebuilt_services.items():
        image = svc_cfg.get("image", "")
        assert "${APP_VERSION" in image, f"Expected APP_VERSION tag in prebuilt service {svc_name}: {image}"
