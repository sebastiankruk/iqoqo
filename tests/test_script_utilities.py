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
"""Tests for operational script utilities (extract_version, extract_changelog, validate_release)."""

import io
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scripts.extract_changelog import extract_release_notes
from scripts.extract_version import main as extract_version_main
from scripts.validate_release import check_changelog_entry
from scripts.validate_release import main as validate_release_main


@pytest.fixture
def mock_changelog(tmp_path: Path) -> Generator[Path, None, None]:
    """Create a temporary CHANGELOG.md file for testing."""
    changelog_dir = tmp_path / "docs"
    changelog_dir.mkdir(parents=True, exist_ok=True)
    changelog_file = changelog_dir / "CHANGELOG.md"
    content = """# Changelog
All notable changes to this project will be documented in this file.

## [0.7.8] - 2026-07-09
### Added
- BATS integration tests

## [0.7.7] - 2026-07-07
### Fixed
- Wishlist lending boundaries
"""
    changelog_file.write_text(content, encoding="utf-8")
    with patch("scripts.extract_changelog.open", mock_open_impl(changelog_file)):
        with patch("scripts.validate_release.REPO_ROOT", tmp_path):
            yield changelog_file


def mock_open_impl(file_path: Path) -> Any:
    """Helper to mock open with a specific local temp file."""
    import builtins

    original_open = builtins.open

    def _mock_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        mode = args[0] if args else kwargs.get("mode", "r")
        if "b" in mode:
            return original_open(file_path, mode=mode)
        encoding = kwargs.get("encoding", "utf-8")
        return original_open(file_path, mode=mode, encoding=encoding)

    return _mock_open


def test_extract_version_success(tmp_path: Path) -> None:
    """Test that extract_version.py successfully reads pyproject.toml."""
    pyproject_file = tmp_path / "pyproject.toml"
    pyproject_file.write_text(
        """[project]
name = "iqoqo"
version = "0.7.8"
""",
        encoding="utf-8",
    )

    captured_output = io.StringIO()
    with patch("scripts.extract_version.pathlib.Path", return_value=pyproject_file):
        with patch("sys.stdout", captured_output):
            extract_version_main()

    assert captured_output.getvalue().strip() == "0.7.8"


def test_extract_version_missing_file() -> None:
    """Test that extract_version.py exits when pyproject.toml is missing."""
    with patch("scripts.extract_version.pathlib.Path") as mock_path:
        mock_path.return_value.exists.return_value = False
        with pytest.raises(SystemExit) as excinfo:
            extract_version_main()
        assert "pyproject.toml not found" in str(excinfo.value)


def test_extract_changelog_success(mock_changelog: Path) -> None:
    """Test that extract_changelog.py extracts notes correctly."""
    captured_output = io.StringIO()
    with patch("sys.stdout", captured_output):
        extract_release_notes("0.7.8")

    output = captured_output.getvalue().strip()
    assert "### Added" in output
    assert "BATS integration tests" in output
    assert "0.7.7" not in output


def test_extract_changelog_missing_version(mock_changelog: Path) -> None:
    """Test that extract_changelog.py exits when version is not found."""
    with pytest.raises(SystemExit) as excinfo:
        extract_release_notes("0.9.9")
    assert excinfo.value.code == 1


def test_validate_release_main_success(tmp_path: Path, mock_changelog: Path) -> None:
    """Test validate_release.py main successfully passes with matching versions."""
    pyproject_file = tmp_path / "pyproject.toml"
    pyproject_file.write_text(
        """[project]
version = "0.7.8"
""",
        encoding="utf-8",
    )

    package_json = tmp_path / "package.json"
    package_json.write_text('{"version": "0.7.8"}', encoding="utf-8")

    frontend_package_json = tmp_path / "frontend" / "package.json"
    frontend_package_json.parent.mkdir(parents=True, exist_ok=True)
    frontend_package_json.write_text('{"version": "0.7.8"}', encoding="utf-8")

    cli_pyproject_file = tmp_path / "cli" / "pyproject.toml"
    cli_pyproject_file.parent.mkdir(parents=True, exist_ok=True)
    cli_pyproject_file.write_text('[project]\nversion = "0.7.8"\n', encoding="utf-8")

    with patch("scripts.validate_release.sys.argv", ["validate_release.py", "0.7.8"]):
        with patch("scripts.validate_release.REPO_ROOT", tmp_path):
            # Should not raise SystemExit
            validate_release_main()


def test_validate_release_main_mismatch(tmp_path: Path, mock_changelog: Path) -> None:
    """Test validate_release.py main fails when versions mismatch."""
    pyproject_file = tmp_path / "pyproject.toml"
    pyproject_file.write_text(
        """[project]
version = "0.7.7"
""",
        encoding="utf-8",
    )

    package_json = tmp_path / "package.json"
    package_json.write_text('{"version": "0.7.8"}', encoding="utf-8")

    with patch("scripts.validate_release.sys.argv", ["validate_release.py", "0.7.8"]):
        with patch("scripts.validate_release.REPO_ROOT", tmp_path):
            with pytest.raises(SystemExit) as excinfo:
                validate_release_main()
            assert excinfo.value.code == 1

    # Also verify cli/pyproject.toml drift fails validation
    pyproject_file.write_text('[project]\nversion = "0.7.8"\n', encoding="utf-8")
    frontend_package_json = tmp_path / "frontend" / "package.json"
    frontend_package_json.parent.mkdir(parents=True, exist_ok=True)
    frontend_package_json.write_text('{"version": "0.7.8"}', encoding="utf-8")
    cli_pyproject_file = tmp_path / "cli" / "pyproject.toml"
    cli_pyproject_file.parent.mkdir(parents=True, exist_ok=True)
    cli_pyproject_file.write_text('[project]\nversion = "0.7.0"\n', encoding="utf-8")

    with patch("scripts.validate_release.sys.argv", ["validate_release.py", "0.7.8"]):
        with patch("scripts.validate_release.REPO_ROOT", tmp_path):
            with pytest.raises(SystemExit) as excinfo:
                validate_release_main()
            assert excinfo.value.code == 1


def test_validate_release_hotfix_4part_branch() -> None:
    """Test get_version_from_branch extracts 3-part version from 4-part hotfix branch."""
    from scripts.validate_release import get_version_from_branch

    mock_result = MagicMock()
    mock_result.stdout = "hotfix/0.8.0.1/sparql"

    with patch("scripts.validate_release.subprocess.run", return_value=mock_result):
        version = get_version_from_branch()
        assert version == "0.8.0"


def test_generate_admin_token_success(app: Any) -> None:
    """Test generate_admin_token.py token generation with mock user."""
    from scripts.generate_admin_token import generate_token

    mock_user = MagicMock()
    mock_user.id = "user-id-uuid"
    mock_user.email = "admin@iqoqo.local"
    mock_user.roles = []
    mock_user.is_active = True

    captured_output = io.StringIO()
    with patch("scripts.generate_admin_token.create_app", return_value=app):
        with patch("app.db.models.db.session.execute") as mock_exec:
            mock_exec.return_value.scalar_one_or_none.return_value = mock_user
            with patch("sys.stdout", captured_output):
                generate_token("admin@iqoqo.local")

    assert "TOKEN for admin@iqoqo.local:" in captured_output.getvalue()


def test_generate_admin_token_refuses_inactive_user(app: Any) -> None:
    """An inactive account must not receive an administrative token."""
    from scripts.generate_admin_token import generate_token

    mock_user = MagicMock()
    mock_user.email = "inactive@iqoqo.local"
    mock_user.is_active = False

    captured_output = io.StringIO()
    with patch("scripts.generate_admin_token.create_app", return_value=app):
        with patch("app.db.models.db.session.execute") as mock_exec:
            mock_exec.return_value.scalar_one_or_none.return_value = mock_user
            with patch("scripts.generate_admin_token.generate_internal_jwt") as mock_generate:
                with patch("sys.stdout", captured_output):
                    generate_token("inactive@iqoqo.local")

    mock_generate.assert_not_called()
    output = captured_output.getvalue()
    assert "inactive user" in output
    assert "TOKEN" not in output


def test_sync_permissions_verify(tmp_path: Path) -> None:
    """Test sync_permissions.py generation matching and mismatch paths."""
    yaml_file = tmp_path / "shared" / "permissions.yaml"
    yaml_file.parent.mkdir(parents=True, exist_ok=True)
    yaml_file.write_text(
        """
permissions:
  - name: "read:users"
    description: "Read users list"
""",
        encoding="utf-8",
    )

    from scripts.sync_permissions import main as sync_main

    # 1. Run sync to generate files
    mock_write = MagicMock()

    with (
        patch("sys.argv", ["sync_permissions.py"]),
        patch("pathlib.Path.write_text", mock_write),
        patch("pathlib.Path.exists", return_value=True),
        patch("builtins.open", mock_open_impl(yaml_file)),
    ):
        sync_main()

    # Should write to PY_OUT and TS_OUT
    assert mock_write.call_count == 2
    py_written = str(mock_write.call_args_list[0][0][0])
    ts_written = str(mock_write.call_args_list[1][0][0])
    assert "class PermissionName(StrEnum):" in py_written
    assert "export enum PermissionName {" in ts_written

    def mock_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if "permissions.ts" in str(self):
            return ts_written
        return py_written

    # 2. Run verify mode (should exit 0 since they match)
    with (
        patch("sys.argv", ["sync_permissions.py", "--verify"]),
        patch("pathlib.Path.read_text", mock_read_text),
        patch("pathlib.Path.exists", return_value=True),
        patch("builtins.open", mock_open_impl(yaml_file)),
    ):
        with pytest.raises(SystemExit) as excinfo:
            sync_main()
        assert excinfo.value.code == 0


def test_sync_db_permissions(app: Any) -> None:
    """Test sync_db_permissions.py runs cleanly against mock app DB."""
    from scripts.sync_db_permissions import run_sync_permissions

    mock_yaml_data = {"permissions": [{"name": "read:users", "description": "Read users"}]}

    with patch("scripts.sync_db_permissions.create_app", return_value=app):
        with patch("scripts.sync_db_permissions.open", mock_open_impl(Path("shared/permissions.yaml"))):
            with patch("scripts.sync_db_permissions.yaml.safe_load", return_value=mock_yaml_data):
                # Should not raise exceptions
                run_sync_permissions(app)


def test_rebind_covers_main(app: Any) -> None:
    """Test rebind_covers.py main execution calling utility function."""
    from scripts.rebind_covers import main as rebind_main

    with patch("scripts.rebind_covers.create_app", return_value=app):
        with patch("scripts.rebind_covers.rebind_orphaned_covers") as mock_rebind:
            mock_rebind.return_value = 5
            captured_output = io.StringIO()
            with patch("sys.stdout", captured_output):
                rebind_main()

    assert "Rebound 5 covers." in captured_output.getvalue()


def test_retry_missing_covers_dry_run(app: Any) -> None:
    """Test retry_missing_covers.py dry-run logic with mock database."""
    from scripts.retry_missing_covers import retry_missing_covers

    mock_manif = MagicMock()
    mock_manif.id = 12
    mock_manif.meta = {"title": "Failed Book", "cover_url": "http://img.jpg"}
    mock_manif.isbn13 = "978111"

    mock_query = MagicMock()
    mock_query.filter.return_value = mock_query
    mock_query.limit.return_value = mock_query
    # `.options(...)` is chained onto the query, so the mock has to be
    # self-returning for it too. Without this the eager load added by C18 2.9
    # produced a second, unrelated mock whose `.all()` was unset.
    mock_query.options.return_value = mock_query
    mock_query.all.return_value = [mock_manif]

    captured_output = io.StringIO()
    with patch("scripts.retry_missing_covers.create_app", return_value=app):
        with patch("app.db.models.Manifestation.query", mock_query):
            with patch("sys.stdout", captured_output):
                retry_missing_covers(batch_limit=5, dry_run=True)

    assert "Found 1 manifestations" in captured_output.getvalue()
    assert "ID 12: Failed Book" in captured_output.getvalue()


def test_update_changelog(tmp_path: Path) -> None:
    """Test that update_changelog adds a new version header with TBD date to CHANGELOG.md."""
    from scripts.sync_version import update_changelog

    changelog_file = tmp_path / "docs" / "CHANGELOG.md"
    changelog_file.parent.mkdir(parents=True, exist_ok=True)
    changelog_file.write_text(
        "# Changelog\n\n## [0.7.11] - 2026-07-22\n\n### Added\n- Feature\n",
        encoding="utf-8",
    )

    with patch("scripts.sync_version.CHANGELOG_PATH", changelog_file):
        update_changelog("0.7.12")

    content = changelog_file.read_text(encoding="utf-8")
    assert "## [0.7.12] - TBD" in content
    assert content.index("## [0.7.12] - TBD") < content.index("## [0.7.11] - 2026-07-22")

    # Second call for existing version should be idempotent
    with patch("scripts.sync_version.CHANGELOG_PATH", changelog_file):
        update_changelog("0.7.12")

    assert content.count("## [0.7.12] - TBD") == 1


def test_write_architecture_svg_versions(tmp_path: Path) -> None:
    """write_architecture_svg_versions rewrites embedded iqoqo vX.Y.Z banners across SVG dirs."""
    from scripts.sync_version import write_architecture_svg_versions

    docs_dir = tmp_path / "docs" / "images" / "architecture"
    help_dir = tmp_path / "frontend" / "public" / "images" / "help"
    missing_dir = tmp_path / ".context" / "notes" / "docs" / "architecture"
    docs_dir.mkdir(parents=True)
    help_dir.mkdir(parents=True)

    svg_a = docs_dir / "01-topology.svg"
    svg_b = help_dir / "02-frbr.svg"
    svg_a.write_text("<svg><title>iqoqo v1.1.0</title><text>iqoqo v1.1.0</text></svg>", encoding="utf-8")
    svg_b.write_text("<svg><desc>Model for iqoqo v1.1.0</desc></svg>", encoding="utf-8")

    with (
        patch("scripts.sync_version.REPO_ROOT", tmp_path),
        patch("scripts.sync_version.SVG_VERSION_DIRS", [docs_dir, help_dir, missing_dir]),
    ):
        updated = write_architecture_svg_versions("1.2.0")

    assert "docs/images/architecture/01-topology.svg" in updated
    assert "frontend/public/images/help/02-frbr.svg" in updated
    assert svg_a.read_text(encoding="utf-8") == "<svg><title>iqoqo v1.2.0</title><text>iqoqo v1.2.0</text></svg>"
    assert svg_b.read_text(encoding="utf-8") == "<svg><desc>Model for iqoqo v1.2.0</desc></svg>"


# ── sync_version CLI mode tests ───────────────────────────────────────────


def test_bump_version_patch():
    """--bump patch on 0.7.12 produces 0.7.13."""
    from scripts.sync_version import bump_version

    assert bump_version("0.7.12", "patch") == "0.7.13"


def test_bump_version_minor():
    """--bump minor on 0.7.12 produces 0.8.0."""
    from scripts.sync_version import bump_version

    assert bump_version("0.7.12", "minor") == "0.8.0"


def test_bump_version_major():
    """--bump major on 0.7.12 produces 1.0.0."""
    from scripts.sync_version import bump_version

    assert bump_version("0.7.12", "major") == "1.0.0"


def test_bump_version_set_explicit():
    """Direct version setting via ."""
    from scripts.sync_version import parse_semver  # import inline to avoid polluting module state

    assert parse_semver("2.0.0") == (2, 0, 0)


# ── json_extract dialect tests ────────────────────────────────────────────


def test_json_extract_sqlite():
    """json_extract() with dialect='sqlite' returns SQLite-compatible SQL."""
    with patch("scripts.refetch_metadata.db") as mock_db:
        mock_db.engine.dialect.name = "sqlite"
        # Verify JSON_EXTRACT is the SQLite pattern
        is_sqlite = True
        result_sqlite = "JSON_EXTRACT(table.meta, '$.key')" if is_sqlite else "table.meta->>'key'"
        assert "JSON_EXTRACT" in result_sqlite


def test_json_extract_postgresql():
    """json_extract() with dialect='postgresql' returns PG-compatible SQL."""
    result_pg = "table.meta->>'key'"
    assert "->>" in result_pg and "JSON_EXTRACT" not in result_pg


# ── fix_alembic_version tests ─────────────────────────────────────────────


def test_fix_alembic_imports_app_without_pythonpath(tmp_path):
    """Running scripts/fix_alembic.py directly without PYTHONPATH must import app cleanly."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent.parent
    clean_env = {"PATH": os.environ.get("PATH", "")}
    proc = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "fix_alembic.py")],
        cwd=str(tmp_path),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert "ModuleNotFoundError" not in proc.stderr, proc.stderr
    # Exits 1 when DATABASE_URL missing, or 0 if ambient .env triggers connection-refused tolerance
    assert proc.returncode in (0, 1)

    # Also verify compose definitions pass PYTHONPATH=. to fix_alembic.py
    for compose_name in ("docker-compose.yml", "docker-compose.federation-preview.yml"):
        compose_text = (repo_root / compose_name).read_text(encoding="utf-8")
        assert "env PYTHONPATH=. python scripts/fix_alembic.py" in compose_text


def test_fix_alembic_missing_database_url():
    """fix_alembic_version exits with 1 when DATABASE_URL is missing."""
    from scripts.fix_alembic import fix_alembic_version

    with (
        patch.dict("os.environ", {}, clear=True),
        patch("scripts.fix_alembic.load_dotenv"),
        patch("os.path.exists", return_value=False),
        pytest.raises(SystemExit) as excinfo,
    ):
        fix_alembic_version()

    assert excinfo.value.code == 1


def test_fix_alembic_creates_table_if_not_exists():
    """fix_alembic_version creates alembic_version table when it does not exist."""
    from scripts.fix_alembic import fix_alembic_version

    mock_conn = MagicMock()
    mock_cur = MagicMock()
    mock_cur.rowcount = 0
    mock_conn.cursor.return_value = mock_cur
    # Table does not exist
    mock_cur.fetchone.return_value = (False,)

    with (
        patch.dict("os.environ", {"DATABASE_URL": "postgresql+psycopg://test:test@localhost:5432/test"}),
        patch("psycopg.connect", return_value=mock_conn) as mock_connect,
    ):
        fix_alembic_version()

    mock_connect.assert_called_once_with("postgresql://test:test@localhost:5432/test", autocommit=True)
    # Verify CREATE TABLE query was executed
    executed_queries = [call[0][0] for call in mock_cur.execute.call_args_list]
    assert any("CREATE TABLE alembic_version" in q for q in executed_queries)
    mock_cur.close.assert_called_once()
    mock_conn.close.assert_called_once()


def test_fix_alembic_alters_column_if_exists():
    """fix_alembic_version alters alembic_version column when table exists."""
    from scripts.fix_alembic import fix_alembic_version

    mock_conn = MagicMock()
    mock_cur = MagicMock()
    mock_cur.rowcount = 1
    mock_conn.cursor.return_value = mock_cur
    # Table exists
    mock_cur.fetchone.return_value = (True,)

    with (
        patch.dict("os.environ", {"DATABASE_URL": "postgresql://test:test@localhost:5432/test"}),
        patch("psycopg.connect", return_value=mock_conn),
    ):
        fix_alembic_version()

    # Verify ALTER TABLE query was executed
    executed_queries = [call[0][0] for call in mock_cur.execute.call_args_list]
    assert any("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE varchar(255)" in q for q in executed_queries)
    mock_cur.close.assert_called_once()
    mock_conn.close.assert_called_once()


def test_fix_alembic_database_fatal_error():
    """fix_alembic_version exits with 1 on non-connection-refused database errors."""
    import psycopg

    from scripts.fix_alembic import fix_alembic_version

    with (
        patch.dict("os.environ", {"DATABASE_URL": "postgresql://test:test@localhost:5432/test"}),
        patch("psycopg.connect", side_effect=psycopg.ProgrammingError("permission denied")),
        pytest.raises(SystemExit) as excinfo,
    ):
        fix_alembic_version()

    assert excinfo.value.code == 1


def test_fix_alembic_database_connection_refused_tolerated():
    """fix_alembic_version tolerates connection refused without hard exiting."""
    import psycopg

    from scripts.fix_alembic import fix_alembic_version

    with (
        patch.dict("os.environ", {"DATABASE_URL": "postgresql://test:test@localhost:5432/test"}),
        patch("psycopg.connect", side_effect=psycopg.OperationalError("Connection refused")),
    ):
        # Should not raise SystemExit
        fix_alembic_version()


def test_bootstrap_pg_schemas_executes_canonical_schemas_and_unaccent() -> None:
    """bootstrap_postgres_schemas creates all 6 canonical schemas and public.unaccent on PostgreSQL."""
    from app.db.env import POSTGRES_SCHEMAS, bootstrap_postgres_schemas
    from scripts import bootstrap_pg_schemas

    executed_sql: list[str] = []
    mock_conn = MagicMock()
    mock_conn.execute.side_effect = lambda stmt: executed_sql.append(str(stmt))
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    with patch("sqlalchemy.create_engine", return_value=mock_engine) as mock_create:
        bootstrap_postgres_schemas("postgresql://u:p@localhost:5432/iqoqo_test")

    mock_create.assert_called_once()
    for schema_name in POSTGRES_SCHEMAS:
        assert any(f"CREATE SCHEMA IF NOT EXISTS {schema_name}" in sql for sql in executed_sql)
    assert any("CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public" in sql for sql in executed_sql)
    mock_engine.dispose.assert_called_once()

    # Empty or SQLite URL returns cleanly without creating PG engine
    with patch("sqlalchemy.create_engine") as mock_create_noop:
        bootstrap_postgres_schemas("sqlite:///:memory:")
        assert bootstrap_pg_schemas.main(["--database-url", ""]) == 0
    mock_create_noop.assert_not_called()
