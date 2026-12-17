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
"""Fail-closed configuration tests for the Docker Compose database password."""

import base64
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose CLI is unavailable")
def test_compose_rejects_missing_postgres_password() -> None:
    """Compose configuration must fail without an explicitly supplied DB password."""
    env = {"PATH": os.environ.get("PATH", ""), "ENV_FILE": "/dev/null"}
    result = subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "-f", str(REPO_ROOT / "docker-compose.yml"), "config", "--quiet"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose CLI is unavailable")
def test_compose_accepts_explicit_postgres_password_without_echoing_it() -> None:
    """Compose validates explicit credentials without printing resolved secrets."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "ENV_FILE": "/dev/null",
        "POSTGRES_PASSWORD": "compose-test-password-only",
    }
    result = subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "-f", str(REPO_ROOT / "docker-compose.yml"), "config", "--quiet"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, "Compose rejected an explicitly supplied database password"
    assert "compose-test-password-only" not in result.stdout + result.stderr


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose CLI is unavailable")
def test_monitoring_compose_rejects_missing_openobserve_credentials() -> None:
    """Monitoring Compose configuration must fail without explicitly supplied OpenObserve credentials."""
    env = {"PATH": os.environ.get("PATH", ""), "ENV_FILE": "/dev/null"}
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "-f",
            str(REPO_ROOT / "docker-compose.monitoring.yml"),
            "config",
            "--quiet",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "OPENOBSERVE_ROOT_PASSWORD" in result.stderr or "OPENOBSERVE_BASIC_AUTH" in result.stderr


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose CLI is unavailable")
def test_monitoring_compose_accepts_valid_credentials() -> None:
    """Monitoring Compose validates when OpenObserve credentials are provided."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "ENV_FILE": "/dev/null",
        "OPENOBSERVE_ROOT_PASSWORD": "valid-secret-password-123",
        "OPENOBSERVE_BASIC_AUTH": base64.b64encode(b"test-monitor-user:test-secret-password-123").decode("utf-8"),
    }
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "-f",
            str(REPO_ROOT / "docker-compose.monitoring.yml"),
            "config",
            "--quiet",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0


def test_ensure_env_secrets_provisions_missing_keys(tmp_path: Path) -> None:
    """ensure_env_secrets_in_env_file should auto-generate all required secrets into an empty or partial env file."""
    from scripts.ensure_env_secrets import ensure_secrets_in_env_file, is_openobserve_password_strong

    env_file = tmp_path / ".env.test_sample"
    env_file.write_text("SOME_EXISTING_KEY=hello\n", encoding="utf-8")

    result = ensure_secrets_in_env_file(env_file)

    assert result["SOME_EXISTING_KEY"] == "hello"
    assert "SECRET_KEY" in result and len(result["SECRET_KEY"]) >= 32
    assert "JWT_SECRET_KEY" in result and len(result["JWT_SECRET_KEY"]) >= 32
    assert "AUTH_SECRET" in result and len(result["AUTH_SECRET"]) >= 24
    assert "OPENOBSERVE_ROOT_USER" in result
    assert "OPENOBSERVE_ROOT_PASSWORD" in result and is_openobserve_password_strong(result["OPENOBSERVE_ROOT_PASSWORD"])
    assert "OPENOBSERVE_BASIC_AUTH" in result and len(result["OPENOBSERVE_BASIC_AUTH"]) >= 16

    content = env_file.read_text(encoding="utf-8")
    assert "SECRET_KEY=" in content
    assert "OPENOBSERVE_ROOT_PASSWORD=" in content
    assert "OPENOBSERVE_BASIC_AUTH=" in content


def test_ensure_env_secrets_regenerates_weak_openobserve_password_on_reset(tmp_path: Path) -> None:
    """The auth-reset path rotates weak passwords so a fresh OO db can boot."""
    import base64

    from scripts.ensure_env_secrets import ensure_secrets_in_env_file, is_openobserve_password_strong

    weak_password = "abcdefghijklmnopqrstuvwxyz0123456789"  # no uppercase / special
    env_file = tmp_path / ".env.weak_oo_password"
    env_file.write_text(
        f"OPENOBSERVE_ROOT_USER=admin@iqoqo.local\nOPENOBSERVE_ROOT_PASSWORD={weak_password}\n",
        encoding="utf-8",
    )

    resolved = ensure_secrets_in_env_file(env_file, enforce_openobserve_password_policy=True)

    new_password = resolved["OPENOBSERVE_ROOT_PASSWORD"]
    assert is_openobserve_password_strong(weak_password) is False
    assert new_password != weak_password
    assert is_openobserve_password_strong(new_password) is True
    expected_auth = base64.b64encode(f"admin@iqoqo.local:{new_password}".encode()).decode()
    assert resolved["OPENOBSERVE_BASIC_AUTH"] == expected_auth


def test_ensure_env_secrets_preserves_existing_openobserve_password(tmp_path: Path) -> None:
    """Routine starts do not rotate a weak-but-working root credential."""
    from scripts.ensure_env_secrets import ensure_secrets_in_env_file

    existing_password = "abcdefghijklmnopqrstuvwxyz0123456789"  # weak, but valid in existing volume
    env_file = tmp_path / ".env.existing_oo_password"
    env_file.write_text(f"OPENOBSERVE_ROOT_PASSWORD={existing_password}\n", encoding="utf-8")

    resolved = ensure_secrets_in_env_file(env_file)

    assert resolved["OPENOBSERVE_ROOT_PASSWORD"] == existing_password


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose CLI is unavailable")
def test_prebuilt_compose_keeps_ghcr_prefix_when_image_prefix_empty() -> None:
    """An empty IMAGE_PREFIX= in .env must not strip ghcr.io/sebastiankruk/ in docker-compose.prebuilt.yml."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "ENV_FILE": "/dev/null",
        "IMAGE_PREFIX": "",
        "POSTGRES_PASSWORD": "compose-test-password-only",
        "OPENOBSERVE_ROOT_PASSWORD": "Valid!Password123",
        "OPENOBSERVE_BASIC_AUTH": base64.b64encode(b"admin@iqoqo.local:Valid!Password123").decode("utf-8"),
    }
    result = subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "-f", str(REPO_ROOT / "docker-compose.prebuilt.yml"), "config"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "ghcr.io/sebastiankruk/iqoqo-backend:" in result.stdout


def test_sparql_runner_and_frontend_compose_isolation():
    """sparql-runner and frontend omit .env file, and sparql-runner only shares sparql_isolated with web."""
    import yaml

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    networks = compose["networks"]

    assert networks["sparql_isolated"]["internal"] is True
    assert "env_file" not in services["sparql-runner"]
    assert "env_file" not in services["frontend"]
    assert services["sparql-runner"]["networks"] == ["sparql_isolated"]
    assert set(services["web"]["networks"]) == {"default", "sparql_isolated"}
    for svc_name in ("db", "redis", "worker", "celery-beat"):
        assert "sparql_isolated" not in services[svc_name].get("networks", [])

    dockerfile_sparql = (REPO_ROOT / "deploy" / "Dockerfile.sparql").read_text(encoding="utf-8")
    assert '--workers", "1"' in dockerfile_sparql
    assert "pip wheel --no-cache-dir --wheel-dir /wheels -c requirements.txt" in dockerfile_sparql
    assert "opentelemetry-api" in dockerfile_sparql


def test_dockerfile_sparql_constraints_strip_extras(tmp_path: Path) -> None:
    """Constraints passed via -c requirements.txt in Dockerfile.sparql must strip [extras] for pip 26.3+."""
    dockerfile_sparql = (REPO_ROOT / "deploy" / "Dockerfile.sparql").read_text(encoding="utf-8")
    sed_invocations = re.findall(r"\bsed\s+([^\n]+?\brequirements\.txt)\b", dockerfile_sparql)
    assert len(sed_invocations) == 2, "Expected sed transforms on requirements.txt in both stages of deploy/Dockerfile.sparql"

    src_requirements = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    for sed_args in sed_invocations:
        req_copy = tmp_path / "requirements.txt"
        req_copy.write_text(src_requirements, encoding="utf-8")
        tokens = ["sed"] + shlex.split(sed_args)
        res = subprocess.run(tokens, cwd=tmp_path, capture_output=True, text=True, check=False)
        assert res.returncode == 0, res.stderr

        lines = [
            line.strip() for line in req_copy.read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")
        ]
        extras_lines = [line for line in lines if "[" in line or "]" in line]
        assert not extras_lines, f"pip -c rejects constraints with extras: {extras_lines}"
        assert any(line.startswith("rdflib==") for line in lines)


def test_valkey_uses_volatile_lru_eviction():
    """Valkey eviction policy preserves non-TTL Celery broker keys using volatile-lru."""
    import yaml

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    redis_cmd = compose["services"]["redis"]["command"]
    assert "volatile-lru" in redis_cmd
    assert "allkeys-lru" not in redis_cmd


def test_celery_worker_uses_prefork_and_time_limits():
    """Workers enforce prefork pool and task time limits in compose and prebuilt overrides."""
    import yaml

    class _ComposeLoader(yaml.SafeLoader):
        pass

    _ComposeLoader.add_constructor("!reset", lambda _loader, _node: None)
    _ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    worker_cmd = compose["services"]["worker"]["command"]
    assert "CELERY_POOL:-prefork" in worker_cmd
    assert "CELERY_POOL:-threads" not in worker_cmd
    assert "--time-limit=600" in worker_cmd
    assert "--soft-time-limit=540" in worker_cmd

    prebuilt = yaml.load((REPO_ROOT / "docker-compose.prebuilt.yml").read_text(encoding="utf-8"), Loader=_ComposeLoader)
    prebuilt_cmd = prebuilt["services"]["worker"]["command"]
    assert "CELERY_POOL:-prefork" in prebuilt_cmd
    assert "CELERY_POOL:-threads" not in prebuilt_cmd
    assert "--time-limit=600" in prebuilt_cmd
    assert "--soft-time-limit=540" in prebuilt_cmd


def test_compose_hardening_healthchecks_scripts_ro_and_node22() -> None:
    """Services drop capabilities, enforce healthchecks, mount scripts :ro, and align Node 22."""
    import yaml

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]

    for svc_name in ("nginx", "migration", "web", "sparql-runner", "frontend", "db", "redis", "worker", "celery-beat"):
        svc = services[svc_name]
        assert "ALL" in svc.get("cap_drop", []), f"{svc_name} missing cap_drop: [ALL]"
        assert "no-new-privileges:true" in svc.get("security_opt", []), f"{svc_name} missing no-new-privileges"

    for svc_name in ("nginx", "web", "sparql-runner", "frontend", "db", "redis", "worker", "celery-beat"):
        assert "healthcheck" in services[svc_name], f"{svc_name} missing healthcheck"

    for svc_name in ("migration", "web"):
        script_mounts = [v for v in services[svc_name].get("volumes", []) if "./scripts:/usr/src/app/scripts" in v]
        assert script_mounts == ["./scripts:/usr/src/app/scripts:ro"], f"{svc_name} scripts mount must be :ro"

    monitoring = yaml.safe_load((REPO_ROOT / "docker-compose.monitoring.yml").read_text(encoding="utf-8"))["services"]
    for svc_name in ("openobserve", "otel-collector"):
        assert "ALL" in monitoring[svc_name].get("cap_drop", [])
        assert "no-new-privileges:true" in monitoring[svc_name].get("security_opt", [])
    collector_vols = monitoring["otel-collector"].get("volumes", [])
    assert any("${OTEL_COLLECTOR_CONFIG:-./deploy/otel-collector-local.yaml}" in v for v in collector_vols)

    dockerfile_prod = (REPO_ROOT / "frontend" / "Dockerfile.prod").read_text(encoding="utf-8")
    assert "FROM node:22-alpine" in dockerfile_prod
    assert "node:26-alpine" not in dockerfile_prod
