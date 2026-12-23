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
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


class TestRunScripts(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).parent.parent
        self.run_sh = self.repo_root / "run.sh"
        self.temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.work_dir = Path(self.temp_dir.name)

        # Copy script to temp dir for isolated testing
        self.script_path = self.work_dir / "run.sh"
        self.script_path.write_text(self.run_sh.read_text())
        self.script_path.chmod(0o755)

        (self.work_dir / "pyproject.toml").write_text('[project]\nversion = "1.4.3"')

        # Create a mock bin directory to prevent actual execution of Docker/Flask
        self.bin_dir = self.work_dir / "bin"
        self.bin_dir.mkdir()
        for cmd in ["docker", "flask", "python3", "python", "pip", "colima", "npm", "psql", "sleep", "lsof"]:
            (self.bin_dir / cmd).write_text("#!/bin/bash\nexit 0")
            (self.bin_dir / cmd).chmod(0o755)

        # Mock .venv/bin/activate to prevent exit on source
        venv_bin = self.work_dir / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "activate").write_text("#!/bin/bash")

    def tearDown(self):
        self.temp_dir.cleanup()

    def run_script(self, args=None, env_content=None, mode_env=None):
        if env_content:
            (self.work_dir / ".env").write_text(env_content)
        if mode_env:
            mode = args[0] if args else "dev"
            (self.work_dir / f".env.{mode}").write_text(mode_env)

        env = os.environ.copy()
        # Clean environment to ensure script validation triggers
        for var in ["DATABASE_URL", "REDIS_URL", "SECRET_KEY"]:
            if var in env:
                del env[var]
        env["PATH"] = f"{self.bin_dir}:{env['PATH']}"

        cmd = ["bash", "./run.sh"]
        if args:
            cmd.extend(args)
        if "--validate-only" not in cmd:
            cmd.append("--validate-only")

        try:
            result = subprocess.run(
                cmd,
                cwd=self.work_dir,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            return result
        except subprocess.TimeoutExpired as e:
            # Python 3.14+ returns bytes for stdout/stderr on TimeoutExpired
            # even when text=True was passed to subprocess.run. Decode to str
            # so assertIn(\'string\', result.stdout) works correctly.
            if isinstance(e.stdout, bytes):
                e.stdout = e.stdout.decode("utf-8", errors="replace")
            if isinstance(e.stderr, bytes):
                e.stderr = e.stderr.decode("utf-8", errors="replace")
            return e

    def test_validation_fails_when_vars_missing(self):
        # Missing DATABASE_URL and REDIS_URL (SECRET_KEY gets auto-generated)
        result = self.run_script(env_content="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing required environment variables", result.stdout)
        self.assertIn("DATABASE_URL", result.stdout)
        self.assertIn("REDIS_URL", result.stdout)

    def test_mode_switching_and_env_loading(self):
        # Test that 'prod' mode loads .env.prod
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nSECRET_KEY=base\nAUTH_SECRET=test-secret"
        mode_env = "SECRET_KEY=prod-secret"

        result = self.run_script(args=["prod"], env_content=env_content, mode_env=mode_env)

        self.assertIn("Entering mode 'prod'", result.stdout)
        self.assertIn("Loading overrides from .env.prod", result.stdout)

    def test_alembic_version_detection_mock(self):
        # Mock docker to return version when psql is called through it
        docker_mock = self.bin_dir / "docker"
        docker_mock.write_text("""#!/bin/bash
if [[ "$*" == *"psql"* ]]; then
    echo "mock-version-123"
else
    exit 0
fi
""")
        # Mock python3 to return a specific version for the Alembic check
        python_mock = self.bin_dir / "python3"
        python_mock.write_text("""#!/bin/bash
if [[ "$*" == *"alembic.script"* ]]; then
    echo "mock-version-123"
else
    echo "0.5.0"
fi
""")

        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nSECRET_KEY=base\nAUTH_SECRET=test-secret"
        result = self.run_script(args=["prod"], env_content=env_content)

        self.assertIn("Migration state: mock-version-123", result.stdout)

    def test_alembic_mismatch_warning(self):
        # Mock docker to return version when psql is called through it
        docker_mock = self.bin_dir / "docker"
        docker_mock.write_text("""#!/bin/bash
if [[ "$*" == *"psql"* ]]; then
    echo "current-version"
else
    exit 0
fi
""")
        # Mock python3 to return a different version than psql
        python_mock = self.bin_dir / "python3"
        python_mock.write_text("""#!/bin/bash
if [[ "$*" == *"alembic.script"* ]]; then
    echo "expected-version"
else
    echo "0.5.0"
fi
""")
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nSECRET_KEY=base\nAUTH_SECRET=test-secret"
        result = self.run_script(args=["prod"], env_content=env_content)

        self.assertIn("Migration mismatch! DB: current-version → Expected: expected-version", result.stdout)

    def test_tunnel_flag(self):
        # Test that --tunnel loads .env.dev even in dev mode (normally .env.dev is optional)
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nSECRET_KEY=base"
        mode_env = "TUNNEL_VAR=activated"

        # We need to mock .env.dev because run.sh check [ "$TUNNEL" = true ] && [ -f ".env.dev" ]
        (self.work_dir / ".env.dev").write_text(mode_env)

        result = self.run_script(args=["dev", "--tunnel"], env_content=env_content)

        self.assertIn("Loading Tunnel Configuration (.env.dev)", result.stdout)

    def test_clean_flag(self):
        # Test that --clean triggers docker compose down
        docker_mock = self.bin_dir / "docker"
        docker_mock.write_text("""#!/bin/bash
if [[ "$*" == *"compose down"* ]]; then
    echo "DOCKER_DOWN_TRIGGERED"
fi
exit 0
""")
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nSECRET_KEY=base\nAUTH_SECRET=test-secret"
        result = self.run_script(args=["prod", "--clean"], env_content=env_content)

        self.assertIn("Cleaning up previous instances", result.stdout)
        self.assertIn("DOCKER_DOWN_TRIGGERED", result.stdout)

    def test_monitoring_config(self):
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nSECRET_KEY=base\nAUTH_SECRET=test-secret"

        # Scenario 1: Local OpenObserve monitoring stack is present but not running
        (self.work_dir / "docker-compose.monitoring.yml").write_text("services:\n  openobserve:\n    image: openobserve/openobserve")
        result = self.run_script(args=["prod"], env_content=env_content)
        self.assertIn("Found docker-compose.monitoring.yml, starting with OpenObserve monitoring...", result.stdout)

    def test_secret_key_auto_generation_when_missing_or_insecure(self):
        # Scenario 1: SECRET_KEY is missing entirely in prod mode
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nAUTH_SECRET=test-secret"
        result = self.run_script(args=["prod"], env_content=env_content)
        self.assertEqual(result.returncode, 0)
        self.assertIn("Generated and set new SECRET_KEY in .env", result.stdout)

        # Read the file to verify it was written
        env_prod_content = (self.work_dir / ".env").read_text()
        self.assertIn("SECRET_KEY=", env_prod_content)
        self.assertIn("SECRET_KEY_LAST_ROTATED=", env_prod_content)

        # Scenario 2: SECRET_KEY is copy-pasted example value
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nAUTH_SECRET=test-secret"
        mode_env = "SECRET_KEY=changeme_generate_strong_key_for_production"
        result2 = self.run_script(args=["prod"], env_content=env_content, mode_env=mode_env)
        self.assertEqual(result2.returncode, 0)
        self.assertIn("Generated and set new SECRET_KEY in .env.prod", result2.stdout)

        # Scenario 3: SECRET_KEY is missing entirely in dev mode (should auto-generate too)
        env_content_dev = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nAUTH_SECRET=test-secret"
        result3 = self.run_script(args=["dev"], env_content=env_content_dev)
        self.assertEqual(result3.returncode, 0)
        self.assertIn("Generated and set new SECRET_KEY in .env", result3.stdout)

    def test_secret_key_rotation_when_stale(self):
        # Set a past timestamp (e.g. 40 days ago) for rotation tracking
        import time

        past_time = int(time.time()) - (40 * 24 * 3600)
        # Ensure we have a valid key but it's stale
        valid_key = "a" * 64
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nAUTH_SECRET=test-secret"
        mode_env = f"SECRET_KEY={valid_key}\nSECRET_KEY_LAST_ROTATED={past_time}"
        result = self.run_script(args=["prod"], env_content=env_content, mode_env=mode_env)
        self.assertEqual(result.returncode, 0)
        self.assertIn("Rotating SECRET_KEY...", result.stdout)
        self.assertIn("Generated and set new SECRET_KEY in .env.prod", result.stdout)

        # Check that it updated the last rotated timestamp
        env_prod_content = (self.work_dir / ".env.prod").read_text()
        import re

        match = re.search(r"SECRET_KEY_LAST_ROTATED=\"(\d+)\"", env_prod_content)
        self.assertTrue(match)
        new_timestamp = int(match.group(1))
        self.assertGreater(new_timestamp, past_time)

    def test_secret_key_forced_rotation(self):
        # Ensure we have a valid key and a recent timestamp
        import time

        recent_time = int(time.time()) - 100
        valid_key = "a" * 64
        env_content = "DATABASE_URL=postgresql://localhost/db\nREDIS_URL=redis://localhost:6379/0\nAUTH_SECRET=test-secret"
        mode_env = f"SECRET_KEY={valid_key}\nSECRET_KEY_LAST_ROTATED={recent_time}"

        # When running with --rotate, it should rotate despite the recent timestamp
        result = self.run_script(args=["dev", "--rotate"], env_content=env_content, mode_env=mode_env)
        self.assertEqual(result.returncode, 0)
        self.assertIn("Forced rotation requested", result.stdout)
        self.assertIn("Generated and set new SECRET_KEY in .env.dev", result.stdout)

    def test_mobile_build_workflow_config(self):
        import yaml

        workflow_path = self.repo_root / ".github" / "workflows" / "mobile-build.yml"
        self.assertTrue(workflow_path.exists(), "mobile-build.yml workflow missing")

        data = yaml.safe_load(workflow_path.read_text())
        # Check triggers
        on_block = data.get("on") or data.get(True)
        push_block = on_block.get("push", {})
        self.assertIn("v1.*", push_block.get("tags", []))
        self.assertIn("release/1.*", push_block.get("branches", []))
        self.assertIn("workflow_dispatch", on_block)
        self.assertEqual(data.get("permissions"), {"contents": "read"})
        self.assertNotIn("${{ github.ref_name }}", workflow_path.read_text())

        # Check jobs
        jobs = data.get("jobs", {})
        self.assertIn("build-android", jobs)
        self.assertEqual(jobs["build-android"].get("runs-on"), "ubuntu-latest")

        self.assertNotIn("build-ios", jobs)

    def test_makefile_mobile_targets(self):
        makefile_content = (self.repo_root / "Makefile").read_text()
        required_targets = [
            "mobile-build:",
            "mobile-sync:",
            "mobile-android-apk:",
            "mobile-android-aab:",
            "mobile-adb-install:",
            "test-e2e-mobile:",
        ]
        for target in required_targets:
            self.assertIn(target, makefile_content, f"Missing Makefile target: {target}")

        phony_line = [line for line in makefile_content.splitlines() if line.startswith(".PHONY:")][0]
        for target in ["mobile-build", "mobile-sync", "mobile-android-apk", "mobile-android-aab", "mobile-adb-install", "test-e2e-mobile"]:
            self.assertIn(target, phony_line, f"Target {target} not in .PHONY")

    def test_ios_privacy_manifest(self):
        privacy_path = self.repo_root / "frontend" / "ios" / "App" / "App" / "PrivacyInfo.xcprivacy"
        self.assertTrue(privacy_path.exists(), "PrivacyInfo.xcprivacy missing")
        content = privacy_path.read_text()
        self.assertIn("<key>NSPrivacyTracking</key>", content)
        self.assertIn("<false/>", content)
        self.assertIn("NSPrivacyAccessedAPITypeUserDefaults", content)
        self.assertIn("CA92.1", content)

    def test_next_config_otel_and_rum_rewrites(self):
        next_config = (self.repo_root / "frontend" / "next.config.ts").read_text()
        self.assertIn("OPENOBSERVE_INTERNAL_URL", next_config)
        self.assertIn("OTEL_COLLECTOR_HTTP_URL", next_config)
        self.assertIn("/rum/:path*", next_config)
        self.assertIn("/v1/traces", next_config)

    def test_nginx_configs_contain_traces_proxy(self):
        for conf_rel in ["deploy/nginx.conf", "deploy/nginx.conf.example"]:
            conf_path = self.repo_root / conf_rel
            self.assertTrue(conf_path.exists(), f"{conf_rel} missing")
            content = conf_path.read_text()
            self.assertIn("upstream iqoqo_otel_collector", content, f"Missing upstream iqoqo_otel_collector in {conf_rel}")
            self.assertIn("location = /v1/traces", content, f"Missing location = /v1/traces in {conf_rel}")
            self.assertIn("location = /api/auth-exchange", content, f"Missing /api/auth-exchange in {conf_rel}")
            self.assertIn("location = /api/auth/logout", content, f"Missing /api/auth/logout in {conf_rel}")
            self.assertIn("location /api/static/covers/", content, f"Missing /api/static/covers/ in {conf_rel}")
            self.assertIn("location /api/static/gallery/", content, f"Missing /api/static/gallery/ in {conf_rel}")
            self.assertIn("server_tokens off;", content, f"Missing server_tokens off in {conf_rel}")
            self.assertIn("limit_req_status 429;", content, f"Missing limit_req_status 429 in {conf_rel}")
            self.assertIn("client_max_body_size 1m;", content, f"Missing client_max_body_size 1m in {conf_rel}")

    def test_release_and_deploy_workflows_pass_app_version_build_args(self):
        for wf_name in ("release.yml", "deploy.yml"):
            wf_text = (self.repo_root / ".github" / "workflows" / wf_name).read_text()
            self.assertIn("APP_VERSION=", wf_text, f"{wf_name} missing APP_VERSION build-arg")
            self.assertIn("NEXT_PUBLIC_APP_VERSION=", wf_text, f"{wf_name} missing NEXT_PUBLIC_APP_VERSION build-arg")

    def test_e2e_isolation_and_fail_closed_ci_gates(self):
        import yaml

        pw_cfg = (self.repo_root / "frontend" / "playwright.config.ts").read_text()
        self.assertIn("Refusing ambient DATABASE_URL", pw_cfg)
        self.assertNotIn("process.env.DATABASE_URL ?", pw_cfg)

        interceptor_spec = (self.repo_root / "frontend" / "__tests__" / "e2e" / "require_physical_item_interceptor.spec.ts").read_text()
        self.assertIn("127.0.0.1:5002", interceptor_spec)
        self.assertNotIn("localhost:5000", interceptor_spec)
        self.assertIn("process.env.CI || process.env.DATABASE_URL_TEST", interceptor_spec)

        for fed_spec_name in ("federation_pair_live.spec.ts", "federation_matrix_workflows.spec.ts"):
            fed_spec = (self.repo_root / "frontend" / "__tests__" / "e2e" / fed_spec_name).read_text()
            self.assertIn("process.env.CI || process.env.FEDERATION_PAIR_LIVE", fed_spec)

        quality = yaml.safe_load((self.repo_root / ".github" / "workflows" / "quality.yml").read_text())
        pg_run = quality["jobs"]["test-postgres-gated"]["steps"][-1]["run"]
        for expected_suite in (
            "scripts/bootstrap_pg_schemas.py",
            "tests/test_metadata_lake.py",
            "tests/test_external_imports.py",
            "tests/test_nightly_etl_and_offline_stubs.py",
            "tests/test_keyset_pagination.py",
        ):
            self.assertIn(expected_suite, pg_run)

    def test_global_network_egress_guard_blocks_external_connect(self):
        import socket

        with self.assertRaises(AssertionError) as ctx:
            socket.create_connection(("93.184.216.34", 80), timeout=1)
        self.assertIn("Unmocked external", str(ctx.exception))

    def test_makefile_monitoring_reset_auth_target(self):
        makefile = (self.repo_root / "Makefile").read_text()
        self.assertIn("monitoring-reset-auth:", makefile)
        phony_line = [line for line in makefile.splitlines() if line.startswith(".PHONY:")][0]
        self.assertIn("monitoring-reset-auth", phony_line)

    def test_status_script_observability_authenticated_checks(self):
        status_sh = (self.repo_root / "scripts" / "iqoqo-status.sh").read_text()
        self.assertIn("/api/default/_search", status_sh)
        self.assertIn("Exporting failed", status_sh)
        self.assertIn("make monitoring-reset-auth", status_sh)
        self.assertIn("OTel Protocol", status_sh)
        self.assertIn("App OTel Export", status_sh)

    def test_compose_otlp_4318_declares_http_protobuf_protocol(self):
        import re

        compose = (self.repo_root / "docker-compose.yml").read_text()
        service_blocks = re.split(r"(?m)^  (?=[a-z0-9-]+:\s*$)", compose)
        by_name = {b.split(":", 1)[0].strip(): b for b in service_blocks if ":" in b}
        for svc in ("web", "sparql-runner", "frontend", "worker"):
            block = by_name[svc]
            self.assertIn("OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318", block)
            self.assertIn("OTEL_EXPORTER_OTLP_PROTOCOL=${OTEL_EXPORTER_OTLP_PROTOCOL:-http/protobuf}", block)

    def test_prebuilt_makefile_propagates_env_file_and_compose_declares_app_version(self):
        makefile = (self.repo_root / "Makefile").read_text()
        prebuilt_block = makefile.split("ifeq ($(filter prebuilt,$(MAKECMDGOALS)),prebuilt)", 1)[1].split("\nelse\n", 1)[0]
        self.assertIn("ENV_FILE=$(COMPOSE_ENV_FILE)", prebuilt_block)
        self.assertGreaterEqual(prebuilt_block.count("ENV_FILE=$(COMPOSE_ENV_FILE)"), 2)

        import yaml

        compose_data = yaml.safe_load((self.repo_root / "docker-compose.yml").read_text())["services"]
        web_section = yaml.safe_dump(compose_data["web"])
        worker_section = yaml.safe_dump(compose_data["worker"])
        self.assertIn("APP_VERSION=${APP_VERSION:-prod}", web_section)
        self.assertIn("APP_VERSION=${APP_VERSION:-prod}", worker_section)

        status_sh = (self.repo_root / "scripts" / "iqoqo-status.sh").read_text()
        self.assertIn("INVALID_TOKEN:", status_sh)
        self.assertIn("NO_ENCRYPTED_ROWS", status_sh)

    def test_env_status_classes_covers_env_example_and_iqopretest_waits_for_readiness(self):
        example_keys = set()
        for line in (self.repo_root / ".env.example").read_text().splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                example_keys.add(s.split("=", 1)[0].strip())

        classes = {}
        for line in (self.repo_root / ".env.status-classes").read_text().splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                classes[k.strip()] = v.strip()

        self.assertEqual(example_keys - set(classes), set())
        self.assertTrue(all(v in {"required", "default", "optional", "internal"} for v in classes.values()))
        self.assertNotIn("IQOQO_SECRET_KEY", example_keys)
        self.assertEqual(classes["BASE_URL"], "required")
        self.assertEqual(classes["DATABASE_URL"], "default")
        self.assertEqual(classes["NEXT_PUBLIC_FRONTEND_URL"], "default")
        self.assertEqual(classes["PUBLIC_APP_URL"], "default")
        self.assertEqual(classes["NEXTAUTH_URL"], "internal")

        makefile = (self.repo_root / "Makefile").read_text()
        self.assertIn("presync-check:", makefile)
        presync_block = makefile.split("presync-check:", 1)[1].split("status:", 1)[0]
        self.assertIn("$(DIR)/.env", presync_block)
        self.assertIn("$(DEPLOY_DIR)/.env", presync_block)

        compose = (self.repo_root / "docker-compose.yml").read_text()
        self.assertIn("${NEXT_PUBLIC_FRONTEND_URL:-${BASE_URL:-https://iqoqo.kruk.cc}}", compose)
        self.assertIn("${DATABASE_URL:-}", compose)

        entrypoint = (self.repo_root / "deploy" / "docker-entrypoint.sh").read_text()
        self.assertIn("resolve_database_url", entrypoint)

        iqopretest = (self.repo_root / "scripts" / "iqopretest.sh").read_text()
        self.assertIn("/healthz", iqopretest)
        self.assertIn("oo_port", iqopretest)
        self.assertIn("/v1/traces", iqopretest)
        self.assertIn("otel_http_port", iqopretest)
        self.assertIn("exit 1", iqopretest)
        self.assertIn('DEPLOY_DIR="$DST_LOC" make status preview', iqopretest)
        self.assertIn("make preview-reconcile", iqopretest)
        self.assertIn('SKIP_CLONE="1"', iqopretest)
        makefile_text = (self.repo_root / "Makefile").read_text()
        self.assertIn("reconcile_preview_settings.py", makefile_text)
        self.assertIn("__IQOQO_SRC_SECRET_KEY__=", makefile_text)


if __name__ == "__main__":
    unittest.main()
