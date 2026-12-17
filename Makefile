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
.PHONY: help status start stop monitoring-start monitoring-stop monitoring-reset-auth ensure-secrets ensure-mount-perms preview-up preview-down preview-reconcile preview-verify-federation secret-scan lint lint-all lint-python lint-format lint-js lint-ts lint-css lint-markdown lint-frontend format format-python format-js test test-backend test-backend-pg test-frontend test-scripts test-scripts-bash test-scripts-python test-e2e test-e2e-federation test-e2e-db-up _test-e2e-run test-merge-integrity-pg clean db-init db-seed db-reset db-export backup-run backup-install backup-uninstall backup-check archive-run archive-install archive-uninstall archive-check db-stats init-auth build-frontend mobile-build mobile-sync mobile-icons mobile-android-apk mobile-android-aab mobile-adb-install mobile-ios-setup mobile-ios-open test-e2e-mobile generate-taxonomy pg-create-schemas retry-missing-covers fetch-covers refetch-metadata repair-authors fix-ai-covers db-stamp db-upgrade dev allegro-auth fix-physical-kinds mempalace-index mempalace-scope mempalace-status codegraph-sync codegraph-index codegraph-status ai-memory-archive memory-presync knowledge-sync knowledge-sync-full version audit-frbr etl-frbr reconcile-cross-media sync-ontology init-geonames geonames-sync lint-shell validate-nginx validate-openspec deploy-validate deploy-sync deploy-verify deploy-maintain install-wizard presync-check build-cli-package

SHELL := /bin/bash

# Detect node/npm/npx - works even when make is invoked from a non-interactive
# shell that hasn't sourced nvm (e.g. IDE terminals, CI). We find the node
# binary's directory and prepend it to PATH so that '#!/usr/bin/env node'
# shebangs in npm/npx scripts resolve correctly.
NODE     := $(shell command -v node 2>/dev/null || ls $(HOME)/.nvm/versions/node/*/bin/node 2>/dev/null | sort -V | tail -1)
NODE_DIR := $(dir $(NODE))

# Safely define NPM/NPX only if node was found, otherwise fallback to system default
ifeq ($(NODE),)
NPM = npm
NPX = npx
else
NPM = PATH="$(NODE_DIR):$$PATH" $(NODE_DIR)npm
NPX = PATH="$(NODE_DIR):$$PATH" $(NODE_DIR)npx
endif

# Dynamic mode detection from target goals (e.g. make start preview prebuilt)
MODE ?= dev
ifeq ($(filter preview,$(MAKECMDGOALS)),preview)
  MODE = preview
endif
ifeq ($(filter prod,$(MAKECMDGOALS)),prod)
  MODE = prod
endif

# Docker compose configuration for production/preview targets
COMPOSE_FILE     ?= docker-compose.prebuilt.yml
COMPOSE_PROJECT  ?= iqoqo
COMPOSE_ENV_FILE ?= .env

ifeq ($(MODE),preview)
  COMPOSE_ENV_FILE = .env.preview
  COMPOSE_PROJECT  = iqoqo-preview
  USE_DOCKER ?= true
endif
ifeq ($(MODE),prod)
  COMPOSE_PROJECT  = iqoqo
  ifneq ($(wildcard .env.prod),)
    COMPOSE_ENV_FILE = .env.prod
  else
    COMPOSE_ENV_FILE = .env
  endif
  USE_DOCKER ?= true
endif

DEPLOY_DIR       ?= /opt/pre.iqoqo
PREVIEW_DIR      ?= $(DEPLOY_DIR)
DEPLOY_ENV_FILE  ?= $(DEPLOY_DIR)/.env
PREVIEW_ENV_FILE ?= $(DEPLOY_ENV_FILE)


# When adding a Make target that writes files inside a Docker container, ensure
# the output directory is mounted as a volume in docker-compose.yml under `web`
# (and `worker` if applicable). Otherwise the files vanish on container restart.
# Currently mounted:  ./exports  ./app/static/covers  ./app/static/gallery
# If your target writes elsewhere, add the mount first.

# Python execution context: set USE_DOCKER=true to run against a running container
ifeq ($(USE_DOCKER),true)
PYTHON_CMD = ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T web env PYTHONPATH=. python
else
PYTHON_BIN ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || command -v python3 2>/dev/null || echo python)
PYTHON_CMD = ADMIN_PASSWORD=admin PYTHONPATH=. $(PYTHON_BIN)
endif

# AiOps / Terse mode flags and banner suppression
ifeq ($(IQOQO_AI_MODE),1)
RUFF_FLAGS    ?= --output-format=concise
PYLINT_FLAGS  ?= --msg-template='{path}:{line}: {msg} ({symbol})'
MYPY_FLAGS    ?= --no-error-summary
PYTEST_FLAGS  ?= -q --tb=short --no-header
VITEST_FLAGS  ?= --reporter=dot
BATS_FLAGS    ?= --formatter tap
AI_ECHO       := @:
else
RUFF_FLAGS    ?=
PYLINT_FLAGS  ?=
MYPY_FLAGS    ?=
PYTEST_FLAGS  ?=
VITEST_FLAGS  ?=
BATS_FLAGS    ?=
AI_ECHO       := @echo
endif

# Auto-detect project version from package.json or pyproject.toml without requiring host python
IQOQO_VERSION ?= $(shell (grep -m 1 '"version":' package.json 2>/dev/null | cut -d '"' -f 4) || (grep -m 1 'version = ' pyproject.toml 2>/dev/null | cut -d '"' -f 2) || echo "unknown")
PREBUILT_TAG ?= $(if $(APP_VERSION),$(APP_VERSION),$(if $(filter-out unknown,$(IQOQO_VERSION)),$(IQOQO_VERSION),latest))
IMAGE_PREFIX ?= ghcr.io/sebastiankruk/

help:
	@echo "Available targets:"
	@echo ""
	@echo "Building:"
	@echo "  build-frontend - Build Next.js production bundle"
	@echo "  mobile-build   - Build Next.js static export for Capacitor"
	@echo "  mobile-sync    - Build export and sync native Android/iOS assets"
	@echo "  mobile-android-apk - Build debug Android APK via Gradle"
	@echo "  mobile-android-aab - Build release Android AAB via Gradle"
	@echo "  mobile-adb-install - Install debug APK to connected ADB device"
	@echo "  mobile-ios-setup   - Idempotently install CocoaPods for iOS build"
	@echo "  mobile-ios-open    - Sync assets and open iOS workspace in Xcode"
	@echo "  clean          - Remove build artifacts"
	@echo ""
	@echo "Code quality:"
	@echo "  lint           - Run checks that actually gate GitHub quality CI"
	@echo "  lint-all       - Run canonical lint plus stricter local-only checks"
	@echo "  lint-python    - Run Python linters (ruff, mypy, pylint)"
	@echo "  lint-format    - Check Python code formatting (black)"
	@echo "  lint-shell     - Check shell scripts (shellcheck; needed locally, it is skipped in tests without it)"
	@echo "  lint-js        - Run legacy JavaScript linter (eslint)"
	@echo "  lint-frontend  - Run Next.js / TypeScript linter"
	@echo "  lint-css       - Run CSS linter (stylelint)"
	@echo "  lint-markdown  - Run Markdown linter"
	@echo "  lint-license   - Check copyright headers"
	@echo "  validate-yaml  - Validate YAML configuration files"
	@echo "  validate-nginx - Validate deploy/nginx.conf.example with a real nginx"
	@echo "  validate-openspec - Validate OpenSpec main specs (SCOPE=all|<capability>)"
	@echo "  format         - Format all code"
	@echo "  format-python  - Format Python code (black, isort)"
	@echo "  format-js      - Format JavaScript code (prettier)"
	@echo "  test           - Run all tests (backend and frontend)"
	@echo "  test-backend   - Run backend tests (pytest, defaults to SQLite)"
	@echo "  test-backend-pg - Run backend integration tests requiring PostgreSQL"
	@echo "  test-frontend  - Run frontend unit tests (Vitest)"
	@echo "  test-e2e       - Run Playwright against an isolated E2E-only PostgreSQL service."
	@echo "  test-e2e-mobile - Run mobile Playwright E2E suite against isolated database."
	@echo "  test-e2e-federation - Run Playwright against paired live federation preview containers."
	@echo ""
	@echo "Deployment:"
	@echo "  start          - Start development environment (DB, Flask API, Next.js frontend)"
	@echo "  stop           - Stop all development servers and containers"
	@echo "  docker-build   - Build backend, frontend, and nginx Docker images locally (TAG=...)"
	@echo "  docker-build-preview - Build all images locally tagged for preview environment"
	@echo "  validate-image-size - Check a built backend image against its size budget (IMAGE=...)"
	@echo "  validate-release - Validate release invariants (versions, CHANGELOG, image size budget)"
	@echo ""
	@echo "Database targets:"
	@echo "  db-init       - Initialize database with seed data"
	@echo "  db-seed       - Load seed data into existing database"
	@echo "  db-export     - Export database to exports/backup.json (USE_DOCKER=true for Docker)"
	@echo "  db-stats      - Show database statistics (USE_DOCKER=true for Docker)"
	@echo "  db-stamp      - Stamp database migration version to head (USE_DOCKER=true for Docker)"
	@echo "  db-upgrade    - Upgrade database schema to head (USE_DOCKER=true for Docker)"
	@echo ""
	@echo "Backup targets:"
	@echo "  backup-run       - Run cloud backup immediately (remote=<name>)"
	@echo "  backup-install   - Install daily 03:00 backup cron (remote=<name>)"
	@echo "  backup-uninstall - Remove installed backup cron job"
	@echo "  backup-check     - Verify backup health (cron, rclone, disk, freshness)"
	@echo "  archive-run      - Run cloud archive immediately (remote=<name>)"
	@echo "  archive-install  - Install monthly 04:00 cold archive cron (remote=<name>)"
	@echo "  archive-uninstall - Remove installed archive cron job"
	@echo "  archive-check    - Verify archive health (cron, rclone, disk, freshness)"
	@echo ""
	@echo "Curation:"
	@echo "  retry-missing-covers - Retry processing covers for manifestations missing covers (supports preview|prod)"
	@echo "  fetch-covers  - Fetch covers for all manifestations missing covers (supports preview|prod, force=true)"
	@echo "  refetch-metadata - Refetch missing metadata from external APIs (supports gap=all|format|publisher|genres|cover, content-type=text|music|movie|board_game|puzzle, limit=N, force=true, dry-run=true)"
	@echo "  fix-physical-kinds - Audit and fix non-canonical format values (supports ARGS=\"--interactive\" and ARGS=\"--apply --dry-run\")"
	@echo ""
	@echo "Monitoring:"
	@echo "  - OpenObserve + OTel Collector start automatically with the main stack (make start)"
	@echo "  status          - Show health status of all services (--stack preview|prod)"
	@echo ""
	@echo "Version management:"
	@echo "  bump-version  - Bump version (v=major|minor|patch) and sync files"
	@echo "  sync-version  - Sync version from pyproject.toml to package.json files"
	@echo ""
	@echo "Semantic Web:"
	@echo "  generate-taxonomy - Generate taxonomy constants from shared/taxonomy.yaml"
	@echo "  audit-frbr        - Run FRBR database integrity audit (USE_DOCKER=true for production, supports ARGS=\"--json --verbose\")"
	@echo "  etl-frbr          - Run FRBR ETL strict cleanup (USE_DOCKER=true for production, supports ARGS=\"--dry-run --verbose\")"
	@echo "  sync-ontology     - Check ontology sync with DB models (USE_DOCKER=true for production)"
	@echo "  init-geonames     - Initialize local offline GeoNames cities database (supports ARGS=\"--force\")"
	@echo "  geonames-sync     - Force redownload and sync local GeoNames database"
	@echo ""
	@echo "Knowledge Sync:"
	@echo "  knowledge-sync      - Fast memory sync: session + codegraph (<45s)"
	@echo "  knowledge-sync-full - Full memory sync: fast sync + mempalace-index"
	@echo ""
	@echo "  memory-presync      - Sync agy session transcripts to .context/ai-memory/ (jsonl->md)"

# Versioning targets
sync-version: .venv/bin/activate
	@echo "Syncing version from pyproject.toml to package.json files..."
	@.venv/bin/python scripts/sync_version.py

generate-taxonomy: .venv/bin/activate
	@echo "Generating taxonomies from YAML..."
	@.venv/bin/python scripts/generate_taxonomy.py

# Knowledge graph & MemPalace targets
mempalace-scope: .venv/bin/activate
	@.venv/bin/python .agents/skills/iqoqo-mempalace/scripts/scan_scope.py

mempalace-index: .venv/bin/activate
	$(AI_ECHO) "Mining scoped codebase and notes into MemPalace..."
	@.venv/bin/python .agents/skills/iqoqo-mempalace/scripts/run_mine.py $(if $(ARGS),$(ARGS),)

mempalace-status: .venv/bin/activate
	@.venv/bin/python .agents/skills/iqoqo-mempalace/scripts/get_status.py

# CodeGraph targets
codegraph-sync:
	@bash scripts/codegraph.sh sync

codegraph-index:
	@bash scripts/codegraph.sh index

codegraph-status:
	@bash scripts/codegraph.sh status

# ai-memory archival: dry run by default; pass ARGS=--apply to archive.
ai-memory-archive:
	@bash scripts/archive_ai_memory.sh $(ARGS)

# Session sync: converts agy JSONL transcripts to Markdown before knowledge tools mine them.
# Single-loop: scans brain dirs, filters to VERSION-matching sessions only, converts to MD.
# No external tools required — script lives in scripts/sync_agy_memory.sh.
memory-presync:
	$(AI_ECHO) "Syncing agy session transcripts → .context/ai-memory/$(IQOQO_VERSION)..."
	@bash scripts/sync_agy_memory.sh $(IQOQO_VERSION)

# Fast knowledge sync: session presync followed by fast local engines only (<45s, 0 LLM tokens).
# Safe to run automatically during interactive sessions and post-commit hooks.
knowledge-sync: memory-presync
	$(AI_ECHO) "Syncing fast knowledge engine (CodeGraph)..."
	@$(MAKE) codegraph-sync
	$(AI_ECHO) "Fast knowledge sync complete. (Full MemPalace sync available via 'make knowledge-sync-full')."

# Full knowledge sync: fast sync followed by the heavy MemPalace index (~15 min hallway walk).
# For scheduled release CI or manual off-peak execution. Strictly prohibited from automated session calls.
knowledge-sync-full: knowledge-sync
	$(AI_ECHO) "Running the heavy MemPalace knowledge engine..."
	@$(MAKE) mempalace-index
	$(AI_ECHO) "All knowledge engines fully synced."


bump-version: .venv/bin/activate
	@if [ -z "$(v)" ]; then \
		echo "Usage: make bump-version v=major|minor|patch"; \
		exit 1; \
	fi
	@echo "Bumping version ($(v))..."
	@.venv/bin/python scripts/sync_version.py --bump $(v)

.venv/bin/activate: requirements.txt
	@set -e; \
		if [ ! -d ".venv" ]; then \
			if [ "$(IQOQO_AI_MODE)" != "1" ]; then echo "🔧 Creating virtual environment..."; fi; \
			python3 -m venv .venv; \
		fi; \
		if [ "$(IQOQO_AI_MODE)" = "1" ]; then \
			if ! .venv/bin/pip install black ruff mypy isort >.venv/requirements-install.log 2>&1; then \
				.venv/bin/python -c "from pathlib import Path; print(Path('.venv/requirements-install.log').read_text(), end='')"; \
				exit 1; \
			fi; \
			if ! .venv/bin/pip install -r requirements.txt >.venv/requirements-install.log 2>&1; then \
				.venv/bin/python -c "from pathlib import Path; print(Path('.venv/requirements-install.log').read_text(), end='')"; \
				exit 1; \
			fi; \
			rm -f .venv/requirements-install.log; \
		else \
			echo "🔧 Syncing python dependencies..."; \
			.venv/bin/pip install black ruff mypy isort; \
			.venv/bin/pip install -r requirements.txt; \
		fi; \
		touch .venv/bin/activate

# Development targets
init: .venv/bin/activate
	@echo "Initializing development environment..."
	cd frontend && npm install

# Mode detection has been moved to the top of the Makefile

PREBUILT_FLAG =
ifeq ($(filter prebuilt,$(MAKECMDGOALS)),prebuilt)
  PREBUILT_FLAG = --prebuilt
endif

.PHONY: preview prod dev prebuilt clone

preview:
	@:
prod:
	@:
dev:
	@:
prebuilt:
	@:

clone:
	@if [ -z "$(src_loc)" ] || [ -z "$(src_name)" ] || [ -z "$(dst_loc)" ] || [ -z "$(dst_name)" ]; then \
		echo "Usage: make clone [src_host=<source_host>] src_loc=<source_location> src_name=<source_name> dst_loc=<destination_location> dst_name=<destination_name>"; \
		echo "Example (local): make clone src_loc=/opt/iqoqo.cc src_name=prod dst_loc=/opt/pre.iqoqo.cc dst_name=preview"; \
		echo "Example (remote): make clone src_host=user@remote-ip src_loc=/opt/iqoqo.cc src_name=prod dst_loc=/opt/pre.iqoqo.cc dst_name=preview"; \
		exit 1; \
	fi
	FORCE="$(FORCE)" ./scripts/clone.sh "$(src_loc)" "$(src_name)" "$(dst_loc)" "$(dst_name)" "$(src_host)"

ensure-secrets: ## Ensure required secrets exist in environment file (ENV_FILE defaults to COMPOSE_ENV_FILE)
	@if command -v python3 >/dev/null 2>&1 && [ -f scripts/ensure_env_secrets.py ]; then \
		python3 scripts/ensure_env_secrets.py --env-file $(if $(ENV_FILE),$(ENV_FILE),$(COMPOSE_ENV_FILE)); \
	fi

ensure-mount-perms: ## Ensure host bind-mount paths exist with container-safe permissions
	@mkdir -p app/static/covers app/static/gallery app/static/uploads/raw_covers exports data/keys
	@chmod 0755 app/static app/static/uploads 2>/dev/null || true
	@find app/static/covers app/static/gallery -type d -exec chmod 0755 {} + 2>/dev/null || true
	@find app/static/covers app/static/gallery -type f -exec chmod 0644 {} + 2>/dev/null || true
	@find app/static/uploads/raw_covers -type d -exec chmod 0750 {} + 2>/dev/null || true
	@find app/static/uploads/raw_covers -type f -exec chmod 0640 {} + 2>/dev/null || true
	@chmod 0750 exports data 2>/dev/null || true
	@if [ "$$(id -u)" -eq 0 ]; then chown -R 10001:10001 app/static/covers app/static/gallery app/static/uploads/raw_covers exports data 2>/dev/null || true; fi
	@if [ -d data/federation_keys ]; then chmod 0700 data/federation_keys 2>/dev/null || true; find data/federation_keys -type f -exec chmod 0600 {} + 2>/dev/null || true; fi
	@if [ -d data/keys ]; then if [ "$$(id -u)" -eq 0 ]; then chown -R 10001:10001 data/keys 2>/dev/null || true; chmod 0700 data/keys 2>/dev/null || true; else chmod 1777 data/keys 2>/dev/null || true; fi; chmod 0600 data/keys/*.pem 2>/dev/null || true; fi

ifeq ($(filter prebuilt,$(MAKECMDGOALS)),prebuilt)
ABS_COMPOSE_ENV_FILE = $(if $(filter /%,$(COMPOSE_ENV_FILE)),$(COMPOSE_ENV_FILE),$(CURDIR)/$(COMPOSE_ENV_FILE))
start: ensure-mount-perms
	@echo "Deploying $(COMPOSE_PROJECT) (prebuilt)..."
	@echo "Project version: $(IQOQO_VERSION)"
	@echo "Prebuilt tag: $(PREBUILT_TAG)"
	@if [ -f "$(ABS_COMPOSE_ENV_FILE)" ]; then chmod 0600 "$(ABS_COMPOSE_ENV_FILE)" 2>/dev/null || true; fi
	@docker image prune -f --filter "dangling=true"
	@if [ -n "$(IMAGE_PREFIX)" ]; then \
		IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE=$(COMPOSE_ENV_FILE) docker compose $(if $(wildcard $(ABS_COMPOSE_ENV_FILE)),--env-file $(ABS_COMPOSE_ENV_FILE),) -f docker-compose.prebuilt.yml pull; \
	fi
	@if [ "$(MODE)" = "preview" ] && [ -f "$(ABS_COMPOSE_ENV_FILE)" ]; then \
		env_dir="$$(dirname "$(ABS_COMPOSE_ENV_FILE)")"; env_base="$$(basename "$(ABS_COMPOSE_ENV_FILE)")"; \
		IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE="$(ABS_COMPOSE_ENV_FILE)" docker compose --env-file "$(ABS_COMPOSE_ENV_FILE)" -f docker-compose.prebuilt.yml run --rm --no-deps -T --user "$$(id -u):$$(id -g)" -v "$$env_dir:/tmp/envdir" --entrypoint python3 web /usr/src/app/scripts/ensure_env_secrets.py --env-file "/tmp/envdir/$$env_base" || echo "⚠️ Warning: container ensure_env_secrets.py failed for $(ABS_COMPOSE_ENV_FILE)" >&2; \
		chmod 0600 "$(ABS_COMPOSE_ENV_FILE)" 2>/dev/null || true; \
	fi
	@if [ "$(MODE)" = "preview" ] && [ -f docker-compose.monitoring.yml ]; then \
		otel_exp=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?OTEL_TRACES_EXPORTER=' "$(ABS_COMPOSE_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
		if [ "$${otel_exp:-otlp}" != "none" ]; then \
			COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) docker compose $(if $(wildcard $(ABS_COMPOSE_ENV_FILE)),--env-file "$(ABS_COMPOSE_ENV_FILE)",) -f docker-compose.monitoring.yml up -d || true; \
		fi; \
	fi
	@IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE=$(COMPOSE_ENV_FILE) docker compose $(if $(wildcard $(ABS_COMPOSE_ENV_FILE)),--env-file $(ABS_COMPOSE_ENV_FILE),) -f docker-compose.prebuilt.yml up -d
	@if [ "$(MODE)" = "preview" ] && [ -f "$(ABS_COMPOSE_ENV_FILE)" ]; then \
		src_secret="$${SRC_SECRET_KEY:-}"; \
		if [ -z "$$src_secret" ] && [ "$${SKIP_CLONE:-0}" != "1" ] && [ -n "$${SRC_LOC:-}" ]; then \
			src_env_named="$${SRC_LOC}/.env.$${SRC_NAME:-prod}"; \
			src_env_default="$${SRC_LOC}/.env"; \
			if [ -n "$${SRC_HOST:-}" ]; then \
				src_secret=$$(ssh "$${SRC_HOST}" "f='$${src_env_named}'; [ -f \"\$$f\" ] || f='$${src_env_default}'; if [ -f \"\$$f\" ]; then grep -E '^[[:space:]]*SECRET_KEY=' \"\$$f\" | tail -n1 | cut -d= -f2- | tr -d '\r'; fi" 2>/dev/null || true); \
			else \
				src_env_file="$$src_env_named"; \
				[ -f "$$src_env_file" ] || src_env_file="$$src_env_default"; \
				if [ -f "$$src_env_file" ]; then \
					src_secret=$$(grep -E '^[[:space:]]*SECRET_KEY=' "$$src_env_file" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r' || true); \
				fi; \
			fi; \
			src_secret="$${src_secret#\"}"; src_secret="$${src_secret%\"}"; \
			src_secret="$${src_secret#\'}"; src_secret="$${src_secret%\'}"; \
		fi; \
		{ printf '__IQOQO_SRC_SECRET_KEY__=%s\n' "$$src_secret"; cat "$(ABS_COMPOSE_ENV_FILE)"; } | IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE="$(ABS_COMPOSE_ENV_FILE)" docker compose --env-file "$(ABS_COMPOSE_ENV_FILE)" -f docker-compose.prebuilt.yml exec -T web env PYTHONPATH=/usr/src/app python3 /usr/src/app/scripts/reconcile_preview_settings.py --dotenv-stdin || echo "⚠️ Warning: container reconcile_preview_settings failed for $(ABS_COMPOSE_ENV_FILE)" >&2; \
		unset src_secret SRC_SECRET_KEY; \
		IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE="$(ABS_COMPOSE_ENV_FILE)" docker compose --env-file "$(ABS_COMPOSE_ENV_FILE)" -f docker-compose.prebuilt.yml up -d --force-recreate --no-deps web worker || true; \
		export MODE="preview"; \
		origin_url=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?NEXT_PUBLIC_FRONTEND_URL=' "$(ABS_COMPOSE_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
		[ -n "$$origin_url" ] || origin_url=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?BASE_URL=' "$(ABS_COMPOSE_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
		oo_rum_site=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?OPENOBSERVE_RUM_SITE=' "$(ABS_COMPOSE_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
		if [ -z "$$oo_rum_site" ] && [ -n "$$origin_url" ]; then \
			case "$$origin_url" in \
				https://*) export OPENOBSERVE_RUM_SITE="$$origin_url" ;; \
			esac; \
		elif [ -n "$$oo_rum_site" ]; then \
			export OPENOBSERVE_RUM_SITE="$$oo_rum_site"; \
		fi; \
		rum_out="$$(IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE="$(ABS_COMPOSE_ENV_FILE)" docker compose --env-file "$(ABS_COMPOSE_ENV_FILE)" -f docker-compose.prebuilt.yml exec -T web env PYTHONPATH=/usr/src/app python3 /usr/src/app/scripts/provision_rum_token.py --mgmt-host openobserve 2>/dev/null || true)"; \
		rum_token="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_CLIENT_TOKEN=//p')"; \
		rum_site="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_SITE=//p')"; \
		rum_insecure="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_INSECURE_HTTP=//p')"; \
		if [ -n "$$rum_token" ] && [ -n "$$rum_site" ]; then \
			export OPENOBSERVE_RUM_CLIENT_TOKEN="$$rum_token"; \
			export OPENOBSERVE_RUM_SITE="$$rum_site"; \
			export OPENOBSERVE_RUM_INSECURE_HTTP="$$rum_insecure"; \
			IMAGE_PREFIX="$(IMAGE_PREFIX)" COMPOSE_PROJECT_NAME=$(COMPOSE_PROJECT) APP_VERSION=$(PREBUILT_TAG) ENV_FILE="$(ABS_COMPOSE_ENV_FILE)" docker compose --env-file "$(ABS_COMPOSE_ENV_FILE)" -f docker-compose.prebuilt.yml up -d --force-recreate --no-deps frontend || true; \
		fi; \
	fi
else
start: ensure-mount-perms
	@if command -v python3 >/dev/null 2>&1 && [ -f scripts/ensure_env_secrets.py ]; then \
		python3 scripts/ensure_env_secrets.py --env-file $(if $(wildcard $(COMPOSE_ENV_FILE)),$(COMPOSE_ENV_FILE),.env); \
	fi
	@echo "Starting $(MODE) environment..."
	@./run.sh $(MODE) $(PREBUILT_FLAG) $(args)
endif

preview-up: ensure-mount-perms ## Start preview stack in DEPLOY_DIR (/opt/pre.iqoqo) using local preview images
	@if [ -d "$(DEPLOY_DIR)" ]; then \
		mkdir -p $(DEPLOY_DIR)/app/static/covers $(DEPLOY_DIR)/app/static/gallery $(DEPLOY_DIR)/app/static/uploads/raw_covers $(DEPLOY_DIR)/exports $(DEPLOY_DIR)/data/keys; \
		chmod 0755 $(DEPLOY_DIR)/app/static $(DEPLOY_DIR)/app/static/uploads 2>/dev/null || true; \
		find $(DEPLOY_DIR)/app/static/covers $(DEPLOY_DIR)/app/static/gallery -type d -exec chmod 0755 {} + 2>/dev/null || true; \
		find $(DEPLOY_DIR)/app/static/covers $(DEPLOY_DIR)/app/static/gallery -type f -exec chmod 0644 {} + 2>/dev/null || true; \
		find $(DEPLOY_DIR)/app/static/uploads/raw_covers -type d -exec chmod 0750 {} + 2>/dev/null || true; \
		find $(DEPLOY_DIR)/app/static/uploads/raw_covers -type f -exec chmod 0640 {} + 2>/dev/null || true; \
		chmod 0750 $(DEPLOY_DIR)/exports $(DEPLOY_DIR)/data 2>/dev/null || true; \
		if [ "$$(id -u)" -eq 0 ]; then chown -R 10001:10001 $(DEPLOY_DIR)/app/static/covers $(DEPLOY_DIR)/app/static/gallery $(DEPLOY_DIR)/app/static/uploads/raw_covers $(DEPLOY_DIR)/exports $(DEPLOY_DIR)/data 2>/dev/null || true; fi; \
		if [ -d "$(DEPLOY_DIR)/data/federation_keys" ]; then chmod 0700 "$(DEPLOY_DIR)/data/federation_keys" 2>/dev/null || true; find "$(DEPLOY_DIR)/data/federation_keys" -type f -exec chmod 0600 {} + 2>/dev/null || true; fi; \
		if [ -d "$(DEPLOY_DIR)/data/keys" ]; then if [ "$$(id -u)" -eq 0 ]; then chown -R 10001:10001 "$(DEPLOY_DIR)/data/keys" 2>/dev/null || true; chmod 0700 "$(DEPLOY_DIR)/data/keys" 2>/dev/null || true; else chmod 1777 "$(DEPLOY_DIR)/data/keys" 2>/dev/null || true; fi; chmod 0600 $(DEPLOY_DIR)/data/keys/*.pem 2>/dev/null || true; fi; \
	fi
	@if command -v python3 >/dev/null 2>&1 && [ -f scripts/sync_deploy_dir.py ]; then \
		python3 scripts/sync_deploy_dir.py $(CURDIR) $(DEPLOY_DIR); \
	fi
	@if command -v python3 >/dev/null 2>&1 && [ -f scripts/pre_deploy_mounts.py ]; then \
		python3 scripts/pre_deploy_mounts.py $(DEPLOY_DIR); \
	fi
	@mkdir -p $(DEPLOY_DIR)/data
	@if [ -f data/geonames_cities.db ] && [ ! -f $(DEPLOY_DIR)/data/geonames_cities.db ]; then \
		cp -f data/geonames_cities.db $(DEPLOY_DIR)/data/geonames_cities.db 2>/dev/null || true; \
	fi
	@if command -v python3 >/dev/null 2>&1 && [ -f scripts/ensure_env_secrets.py ]; then \
		python3 scripts/ensure_env_secrets.py --env-file $(DEPLOY_ENV_FILE); \
	fi
	@if [ -f $(DEPLOY_ENV_FILE) ]; then chmod 0600 $(DEPLOY_ENV_FILE) 2>/dev/null || true; fi
	@set -a; . $(DEPLOY_ENV_FILE); set +a; \
	 export MODE="$${MODE:-preview}"; \
	 origin_url="$${NEXT_PUBLIC_FRONTEND_URL:-$${BASE_URL:-}}"; \
	 if [ -z "$${OPENOBSERVE_RUM_SITE:-}" ] && [ -n "$$origin_url" ]; then \
		case "$$origin_url" in \
			https://*) export OPENOBSERVE_RUM_SITE="$$origin_url" ;; \
		esac; \
	 fi; \
	 mon_file="$(DEPLOY_DIR)/docker-compose.monitoring.yml"; \
	 [ -f "$$mon_file" ] || mon_file="docker-compose.monitoring.yml"; \
	 if [ -f "$$mon_file" ] && [ "$${OTEL_TRACES_EXPORTER:-otlp}" != "none" ]; then \
		COMPOSE_PROJECT_NAME=iqoqo-preview docker compose --project-directory $(DEPLOY_DIR) --env-file $(DEPLOY_ENV_FILE) -f "$$mon_file" up -d || true; \
	 fi; \
	 rum_out="$$(python3 scripts/provision_rum_token.py --env-file $(DEPLOY_ENV_FILE))"; \
	 rum_token="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_CLIENT_TOKEN=//p')"; \
	 rum_site="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_SITE=//p')"; \
	 rum_insecure="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_INSECURE_HTTP=//p')"; \
	 if [ -n "$$rum_token" ] && [ -n "$$rum_site" ]; then \
		export OPENOBSERVE_RUM_CLIENT_TOKEN="$$rum_token"; \
		export OPENOBSERVE_RUM_SITE="$$rum_site"; \
		export OPENOBSERVE_RUM_INSECURE_HTTP="$$rum_insecure"; \
	 else \
		export OPENOBSERVE_RUM_CLIENT_TOKEN=""; \
	 fi; \
	 fed_overlay=""; \
	 if [ -n "$(FEDERATION_PAIR)" ] && [ "$(FEDERATION_PAIR)" != "0" ]; then \
		fed_overlay="-f docker-compose.federation-preview.yml"; \
		echo "🔗 Federation Pair mode active: launching secondary peer instance stack..."; \
	 fi; \
	 COMPOSE_PROJECT_NAME=iqoqo-preview APP_VERSION=preview docker compose --project-directory $(DEPLOY_DIR) --env-file $(DEPLOY_ENV_FILE) -f docker-compose.prebuilt.yml $$fed_overlay up -d

preview-reconcile: ## Reconcile preview OpenObserve auth, cloned InstanceSettings, RUM token, and selective container env
	@set -euo pipefail; \
	 if [ ! -f "$(DEPLOY_ENV_FILE)" ]; then \
		echo "⚠️ $(DEPLOY_ENV_FILE) not found; skipping preview-reconcile."; \
		exit 0; \
	 fi; \
	 chmod 0600 "$(DEPLOY_ENV_FILE)" 2>/dev/null || true; \
	 oo_port="$${OPENOBSERVE_HOST_PORT:-5080}"; \
	 env_oo_port=$$(grep -E '^OPENOBSERVE_HOST_PORT=' "$(DEPLOY_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true); \
	 [ -n "$$env_oo_port" ] && oo_port="$$env_oo_port"; \
	 oo_auth=$$(grep -E '^OPENOBSERVE_BASIC_AUTH=' "$(DEPLOY_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true); \
	 if [ -n "$$oo_auth" ] && docker ps --format '{{.Names}}' 2>/dev/null | grep -Eq '^iqoqo-preview-openobserve$$|^openobserve$$'; then \
		oo_auth_code=$$(curl -s --max-time 3 -o /dev/null -w '%{http_code}' \
			-X POST \
			-H "Authorization: Basic $${oo_auth}" \
			-H "Content-Type: application/json" \
			-d '{"query":{"sql":"SELECT 1","size":1}}' \
			"http://127.0.0.1:$${oo_port}/api/default/_search" 2>/dev/null || echo "000"); \
		if [ "$$oo_auth_code" = "401" ] || [ "$$oo_auth_code" = "403" ]; then \
			echo "🔑 OpenObserve auth mismatch (HTTP $${oo_auth_code}); resetting OpenObserve auth state from $(DEPLOY_ENV_FILE)..."; \
			MODE=preview DEPLOY_DIR="$(DEPLOY_DIR)" $(MAKE) monitoring-reset-auth; \
		fi; \
	 fi; \
	 src_secret="$${SRC_SECRET_KEY:-}"; \
	 if [ -z "$$src_secret" ] && [ "$${SKIP_CLONE:-0}" != "1" ] && [ -n "$${SRC_LOC:-}" ]; then \
		src_env_named="$${SRC_LOC}/.env.$${SRC_NAME:-prod}"; \
		src_env_default="$${SRC_LOC}/.env"; \
		if [ -n "$${SRC_HOST:-}" ]; then \
			src_secret=$$(ssh "$${SRC_HOST}" "f='$${src_env_named}'; [ -f \"\$$f\" ] || f='$${src_env_default}'; if [ -f \"\$$f\" ]; then grep -E '^[[:space:]]*SECRET_KEY=' \"\$$f\" | tail -n1 | cut -d= -f2- | tr -d '\r'; fi" 2>/dev/null || true); \
		else \
			src_env_file="$$src_env_named"; \
			[ -f "$$src_env_file" ] || src_env_file="$$src_env_default"; \
			if [ -f "$$src_env_file" ]; then \
				src_secret=$$(grep -E '^[[:space:]]*SECRET_KEY=' "$$src_env_file" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r' || true); \
			fi; \
		fi; \
		src_secret="$${src_secret#\"}"; src_secret="$${src_secret%\"}"; \
		src_secret="$${src_secret#\'}"; src_secret="$${src_secret%\'}"; \
	 fi; \
	 eff_app_ver="$${APP_VERSION:-}"; \
	 fed_overlay=""; \
	 fed_overlay_path="$(DEPLOY_DIR)/docker-compose.federation-preview.yml"; \
	 [ -f "$$fed_overlay_path" ] || fed_overlay_path="docker-compose.federation-preview.yml"; \
	 if [ -n "$(FEDERATION_PAIR)" ] && [ "$(FEDERATION_PAIR)" != "0" ]; then \
		fed_overlay="-f $${fed_overlay_path}"; \
	 elif [ -f "$(DEPLOY_DIR)/docker-compose.federation-preview.yml" ] && [ -n "$$(docker ps -q --filter label=com.docker.compose.project=iqoqo-preview --filter label=com.docker.compose.service=peer-web 2>/dev/null || true)" ]; then \
		fed_overlay="-f $(DEPLOY_DIR)/docker-compose.federation-preview.yml"; \
	 fi; \
	 if [ -z "$$eff_app_ver" ] && [ -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" ]; then \
		web_cid=$$(COMPOSE_PROJECT_NAME=iqoqo-preview docker compose --project-directory "$(DEPLOY_DIR)" --env-file "$(DEPLOY_ENV_FILE)" -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" $$fed_overlay ps -q web 2>/dev/null | head -n1 || true); \
		if [ -n "$$web_cid" ]; then \
			web_img=$$(docker inspect --format '{{.Config.Image}}' "$$web_cid" 2>/dev/null || true); \
			img_no_digest="$${web_img%%@*}"; \
			img_leaf="$${img_no_digest##*/}"; \
			case "$$img_leaf" in \
				*:*) eff_app_ver="$${img_leaf##*:}" ;; \
			esac; \
		fi; \
	 fi; \
	 eff_app_ver="$${eff_app_ver:-$(PREBUILT_TAG)}"; \
	 if [ -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" ]; then \
		echo "🔐 Reconciling encrypted InstanceSettings & preview overrides from $(DEPLOY_ENV_FILE)..."; \
		{ printf '__IQOQO_SRC_SECRET_KEY__=%s\n' "$$src_secret"; cat "$(DEPLOY_ENV_FILE)"; } \
		| COMPOSE_PROJECT_NAME=iqoqo-preview APP_VERSION="$$eff_app_ver" docker compose --project-directory "$(DEPLOY_DIR)" --env-file "$(DEPLOY_ENV_FILE)" -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" $$fed_overlay exec -T web env PYTHONPATH=/usr/src/app python3 /usr/src/app/scripts/reconcile_preview_settings.py --dotenv-stdin; \
	 fi; \
	 unset src_secret SRC_SECRET_KEY; \
	 export MODE="$${MODE:-preview}"; \
	 origin_url=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?NEXT_PUBLIC_FRONTEND_URL=' "$(DEPLOY_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
	 [ -n "$$origin_url" ] || origin_url=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?BASE_URL=' "$(DEPLOY_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
	 oo_rum_site=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?OPENOBSERVE_RUM_SITE=' "$(DEPLOY_ENV_FILE)" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
	 if [ -z "$$oo_rum_site" ] && [ -n "$$origin_url" ]; then \
		case "$$origin_url" in \
			https://*) export OPENOBSERVE_RUM_SITE="$$origin_url" ;; \
		esac; \
	 elif [ -n "$$oo_rum_site" ]; then \
		export OPENOBSERVE_RUM_SITE="$$oo_rum_site"; \
	 fi; \
	 rum_out="$$(COMPOSE_PROJECT_NAME=iqoqo-preview APP_VERSION="$$eff_app_ver" docker compose --project-directory "$(DEPLOY_DIR)" --env-file "$(DEPLOY_ENV_FILE)" -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" $$fed_overlay exec -T web env PYTHONPATH=/usr/src/app python3 /usr/src/app/scripts/provision_rum_token.py --mgmt-host openobserve 2>/dev/null || true)"; \
	 rum_token="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_CLIENT_TOKEN=//p')"; \
	 rum_site="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_SITE=//p')"; \
	 rum_insecure="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_INSECURE_HTTP=//p')"; \
	 if [ -n "$$rum_token" ] && [ -n "$$rum_site" ]; then \
		export OPENOBSERVE_RUM_CLIENT_TOKEN="$$rum_token"; \
		export OPENOBSERVE_RUM_SITE="$$rum_site"; \
		export OPENOBSERVE_RUM_INSECURE_HTTP="$$rum_insecure"; \
	 fi; \
	 if [ -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" ]; then \
		COMPOSE_PROJECT_NAME=iqoqo-preview APP_VERSION="$$eff_app_ver" docker compose --project-directory "$(DEPLOY_DIR)" --env-file "$(DEPLOY_ENV_FILE)" -f "$(DEPLOY_DIR)/docker-compose.prebuilt.yml" $$fed_overlay up -d --force-recreate --no-deps web worker frontend; \
	 fi

preview-down: ## Stop preview stack in DEPLOY_DIR (/opt/pre.iqoqo) cleanly
	@fed_overlay=""; \
	 if [ -f $(DEPLOY_DIR)/docker-compose.federation-preview.yml ] || [ -f docker-compose.federation-preview.yml ]; then \
		fed_overlay="-f docker-compose.federation-preview.yml"; \
	 fi; \
	 COMPOSE_PROJECT_NAME=iqoqo-preview APP_VERSION=preview docker compose --project-directory $(DEPLOY_DIR) --env-file $(DEPLOY_ENV_FILE) -f docker-compose.prebuilt.yml $$fed_overlay down

preview-verify-federation: ## Run automated federation health, WebFinger, and ActivityPub verification across preview pair
	@bash scripts/verify_federation_preview.sh

version:
	@echo "Project version: $(IQOQO_VERSION)"
	@echo "Prebuilt tag: $(PREBUILT_TAG)"

stop:
	@echo "Stopping $(MODE) environment..."
	@./run.sh $(MODE) --stop

.PHONY: docker-build docker-build-preview
docker-build: ## Build backend, frontend, and nginx Docker images locally (TAG defaults to pyproject.toml version)
	@./scripts/build_docker_images.sh $(if $(TAG),--tag $(TAG),) $(if $(PREFIX),--prefix $(PREFIX),)

docker-build-preview: ## Build all images locally tagged for preview environment (preview tag)
	@./scripts/build_docker_images.sh --tag preview $(if $(PREFIX),--prefix $(PREFIX),)

# The size gate also runs automatically at the end of scripts/build_docker_images.sh,
# so this target is for checking an image that is already built -- a CI artifact, or
# an image pulled from a registry -- without paying for a rebuild. The budget and the
# measurement that justifies it live in deploy/image-size-budget.txt.
.PHONY: validate-image-size
validate-image-size: ## Check an already-built backend image against its size budget (IMAGE=...)
	@PYTHON_BIN=$${PYTHON:-$$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)}; \
	TAG=$${IMAGE:-$$($(PYTHON_BIN) scripts/extract_version.py 2>/dev/null || echo latest)}; \
	echo "Checking backend image size budget for iqoqo-backend:$${TAG}"; \
	$(PYTHON_BIN) scripts/check_image_size.py "iqoqo-backend:$${TAG}"

# Same script the release/* validate-release CI job runs, exposed locally so the
# check does not only surface on CI. Pass VERSION=... to validate a specific
# version; without it the version is taken from the branch name.
.PHONY: validate-release
validate-release: ## Validate release invariants (versions, CHANGELOG, image size budget)
	@PYTHON_BIN=$${PYTHON:-$$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)}; \
	$(PYTHON_BIN) scripts/validate_release.py $(if $(VERSION),$(VERSION),)

# monitoring-start and monitoring-stop removed — the monitoring stack is now
# always composed together with the main stack via run.sh (line 751-754).
# Use `make start <mode>` and `make stop` to manage the full lifecycle.

monitoring-reset-auth: ## Reset OpenObserve /data/db auth store from .env while preserving /data/stream telemetry
	@set -euo pipefail; \
	stack="$(MODE)"; \
	if [ "$$stack" = "preview" ]; then \
		cproject="iqoqo-preview"; \
		cfile="$(DEPLOY_DIR)/docker-compose.monitoring.yml"; \
		cenv="$(DEPLOY_ENV_FILE)"; \
		cpdir="$(DEPLOY_DIR)"; \
		pfile="$(DEPLOY_DIR)/docker-compose.prebuilt.yml"; \
	else \
		cproject="$(COMPOSE_PROJECT)"; \
		cfile="docker-compose.monitoring.yml"; \
		cenv="$(COMPOSE_ENV_FILE)"; \
		cpdir="$(CURDIR)"; \
		pfile="$(COMPOSE_FILE)"; \
	fi; \
	echo "🔄 Resetting OpenObserve authentication state for $$cproject..."; \
	if [ -f "$$cenv" ]; then \
		chmod 0600 "$$cenv" 2>/dev/null || true; \
		python3 scripts/ensure_env_secrets.py --env-file "$$cenv" --enforce-openobserve-password-policy; \
		chmod 0600 "$$cenv" 2>/dev/null || true; \
	fi; \
	docker stop "$${cproject}-openobserve" 2>/dev/null || true; \
	vol_name=$$(docker volume ls -q | grep -E "^$${cproject}_openobserve_data$$|^openobserve_data$$" | head -1 || echo ""); \
	if [ -z "$$vol_name" ]; then \
		vol_name="$${cproject}_openobserve_data"; \
	fi; \
	echo "📦 Backing up and clearing /data/db in volume $$vol_name..."; \
	docker run --rm -v "$$vol_name":/data alpine sh -c '\
		if [ -d /data/db ]; then \
			ts=$$(date +%s); \
			cp -r /data/db /data/db.bak.$$ts && rm -rf /data/db; \
			echo "Backed up /data/db to /data/db.bak.$$ts and reset database directory."; \
		else \
			echo "No existing /data/db found in volume."; \
		fi'; \
	echo "🚀 Recreating OpenObserve and OTel Collector..."; \
	docker compose --project-directory "$$cpdir" -p "$$cproject" -f "$$cfile" --env-file "$$cenv" up -d --force-recreate --no-deps openobserve otel-collector; \
	if [ -f "$$cenv" ] && [ -f "$$pfile" ] && docker ps --format '{{.Names}}' 2>/dev/null | grep -q "$${cproject}-web"; then \
		oo_auth=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?OPENOBSERVE_BASIC_AUTH=' "$$cenv" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
		if [ -n "$$oo_auth" ]; then \
			if ! printf '%s' "$$oo_auth" | docker compose --project-directory "$$cpdir" -p "$$cproject" -f "$$pfile" --env-file "$$cenv" exec -T web env PYTHONPATH=/usr/src/app python3 -c "import sys; from app import create_app; from app.db.settings import InstanceSettings; raw = sys.stdin.read().strip(); app = create_app(); app.app_context().push(); InstanceSettings.set_value('OPENOBSERVE_BASIC_AUTH', raw)" 2>/dev/null; then \
				echo "⚠️ Warning: failed to sync OPENOBSERVE_BASIC_AUTH into InstanceSettings." >&2; \
			fi; \
		fi; \
	fi; \
	echo "🔑 Re-provisioning OpenObserve RUM token..."; \
	export MODE="$$stack"; \
	origin_url=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?NEXT_PUBLIC_FRONTEND_URL=' "$$cenv" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
	[ -n "$$origin_url" ] || origin_url=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?BASE_URL=' "$$cenv" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
	oo_rum_site=$$(grep -E '^[[:space:]]*(export[[:space:]]+)?OPENOBSERVE_RUM_SITE=' "$$cenv" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" || true); \
	if [ -z "$$oo_rum_site" ] && [ -n "$$origin_url" ]; then \
		case "$$origin_url" in \
			https://*) export OPENOBSERVE_RUM_SITE="$$origin_url" ;; \
		esac; \
	elif [ -n "$$oo_rum_site" ]; then \
		export OPENOBSERVE_RUM_SITE="$$oo_rum_site"; \
	fi; \
	rum_out="$$(python3 scripts/provision_rum_token.py --env-file "$$cenv" 2>/dev/null || true)"; \
	rum_token="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_CLIENT_TOKEN=//p')"; \
	rum_site="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_SITE=//p')"; \
	rum_insecure="$$(printf '%s\n' "$$rum_out" | sed -n 's/^RUM_INSECURE_HTTP=//p')"; \
	if [ -n "$$rum_token" ] && [ -n "$$rum_site" ]; then \
		export OPENOBSERVE_RUM_CLIENT_TOKEN="$$rum_token"; \
		export OPENOBSERVE_RUM_SITE="$$rum_site"; \
		export OPENOBSERVE_RUM_INSECURE_HTTP="$$rum_insecure"; \
	fi; \
	if [ -f "$$pfile" ] && docker ps --format '{{.Names}}' 2>/dev/null | grep -q "$${cproject}-web"; then \
		eff_app_ver="$${APP_VERSION:-}"; \
		if [ -z "$$eff_app_ver" ]; then \
			web_cid=$$(docker compose --project-directory "$$cpdir" -p "$$cproject" -f "$$pfile" --env-file "$$cenv" ps -q web 2>/dev/null | head -n1 || true); \
			if [ -n "$$web_cid" ]; then \
				web_img=$$(docker inspect --format '{{.Config.Image}}' "$$web_cid" 2>/dev/null || true); \
				img_no_digest="$${web_img%%@*}"; \
				img_leaf="$${img_no_digest##*/}"; \
				case "$$img_leaf" in \
					*:*) eff_app_ver="$${img_leaf##*:}" ;; \
				esac; \
			fi; \
		fi; \
		eff_app_ver="$${eff_app_ver:-$(PREBUILT_TAG)}"; \
		APP_VERSION="$$eff_app_ver" docker compose --project-directory "$$cpdir" -p "$$cproject" -f "$$pfile" --env-file "$$cenv" up -d --force-recreate --no-deps web worker frontend; \
	fi; \
	echo "✅ OpenObserve root authentication successfully reset from $$cenv!"


STATUS_STACK = $(if $(filter preview,$(MAKECMDGOALS)),preview,$(if $(filter prod,$(MAKECMDGOALS)),prod,$(if $(filter dev,$(MAKECMDGOALS)),dev,$(if $(STACK),$(STACK),$(if $(STAGE),$(STAGE),$(MODE))))))
STATUS_PROJECT = $(if $(filter preview,$(STATUS_STACK)),iqoqo-preview,$(COMPOSE_PROJECT))
STATUS_ENV_FILE = $(if $(filter preview,$(STATUS_STACK)),$(DEPLOY_ENV_FILE),$(if $(filter prod,$(STATUS_STACK)),$(if $(wildcard .env.prod),.env.prod,.env),$(COMPOSE_ENV_FILE)))

deploy-validate: ## Validate deployment directory against contract (usage: make deploy-validate [DIR=/opt/pre.iqoqo])
	@python3 scripts/validate_deploy_dir.py $(or $(DIR),$(DEPLOY_DIR))

deploy-sync: ## Synchronize runtime files into deployment directory (usage: make deploy-sync [DIR=/opt/pre.iqoqo])
	@python3 scripts/sync_deploy_dir.py $(CURDIR) $(or $(DIR),$(DEPLOY_DIR))

deploy-verify: ## Verify deployment directory against manifest (usage: make deploy-verify [DIR=/opt/pre.iqoqo])
	@python3 scripts/sync_deploy_dir.py --verify $(or $(DIR),$(DEPLOY_DIR))

deploy-maintain: ## Inspect debris and secret snapshots in deployment directory (usage: make deploy-maintain [DIR=/opt/pre.iqoqo] [ARGS="--prune"])
	@python3 scripts/maintain_deploy_dir.py $(or $(DIR),$(DEPLOY_DIR)) $(ARGS)

install-wizard: ## Run interactive guided configuration installer and secret generator
	@python3 scripts/iqoqo_installer.py $(ARGS)

presync-check: ## Run iqopresync readiness and verification check (supports DIR=/path/to/deploy or ENV_FILE=/path/to/.env)
	@env_target="$(if $(ENV_FILE),$(ENV_FILE),$(if $(DIR),$(DIR)/.env,$(if $(filter-out /opt/pre.iqoqo,$(DEPLOY_DIR)),$(DEPLOY_DIR)/.env,.env)))"; \
	python3 scripts/iqoqo_installer.py --presync-check --env-file "$$env_target" $(ARGS)

build-cli-package: ## Build standalone iqoqo-cli wheel, sdist, zipapp (.pyz), and SHA256SUMS.txt
	@$(PYTHON_BIN) scripts/build_cli_package.py

status: ## Show health status of all iQoQo services
	@set -euo pipefail; \
		status_root="$(CURDIR)"; \
		status_stack="$(STATUS_STACK)"; \
		deploy_arg=""; \
		if [[ "$$status_stack" == "preview" ]]; then \
			deploy_arg="--deploy-dir $(DEPLOY_DIR)"; \
		fi; \
		if [[ -f "$$status_root/scripts/iqoqo-status.sh" ]]; then \
			status_code=0; \
			IQOQO_STATUS_ROOT="$$status_root" bash "$$status_root/scripts/iqoqo-status.sh" --stack "$$status_stack" $$deploy_arg $(ARGS) || status_code=$$?; \
			if [[ $$status_code -ge 2 ]]; then exit $$status_code; fi; \
			exit 0; \
		else \
			tmpdir=$$(mktemp -d); \
			tmp_container=""; \
			cleanup_status_helper() { \
				if [[ -n "$$tmp_container" ]]; then docker rm "$$tmp_container" >/dev/null 2>&1 || true; fi; \
				rm -rf "$$tmpdir"; \
			}; \
			trap cleanup_status_helper EXIT; \
			compose=(docker compose -p "$(STATUS_PROJECT)" -f "$(COMPOSE_FILE)" --env-file "$(STATUS_ENV_FILE)"); \
			status_container=$$("$${compose[@]}" ps --all -q web | head -n 1); \
			if [[ -n "$$status_container" ]]; then \
				docker cp "$$status_container:/usr/src/app/scripts/iqoqo-status.sh" "$$tmpdir/iqoqo-status.sh" >/dev/null 2>&1 || true; \
			fi; \
			if [[ ! -s "$$tmpdir/iqoqo-status.sh" ]]; then \
				status_image=$$("$${compose[@]}" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin).get("services",{}).get("web",{}).get("image", ""))'); \
				if [[ -z "$$status_image" ]]; then \
					echo "ERROR: cannot resolve the backend image needed to retrieve scripts/iqoqo-status.sh." >&2; exit 2; \
				fi; \
				tmp_container=$$(docker create "$$status_image"); \
				if ! docker cp "$$tmp_container:/usr/src/app/scripts/iqoqo-status.sh" "$$tmpdir/iqoqo-status.sh" >/dev/null; then \
					echo "ERROR: backend image $$status_image does not contain /usr/src/app/scripts/iqoqo-status.sh." >&2; exit 2; \
				fi; \
			fi; \
			status_code=0; \
			IQOQO_STATUS_ROOT="$$status_root" bash "$$tmpdir/iqoqo-status.sh" --stack "$$status_stack" $$deploy_arg || status_code=$$?; \
			if [[ $$status_code -ge 2 ]]; then exit $$status_code; fi; \
			exit 0; \
		fi

# Linting targets
lint-python: .venv/bin/activate
	$(AI_ECHO) "Running ruff..."
	.venv/bin/ruff check $(RUFF_FLAGS) app/ tests/ scripts/ cli/
	$(AI_ECHO) "Running mypy..."
	rm -rf .mypy_cache || true
	.venv/bin/mypy $(MYPY_FLAGS) app/ tests/ cli/iqoqo_cli/
	$(AI_ECHO) "Running pylint..."
	.venv/bin/pylint $(PYLINT_FLAGS) app/ scripts/ cli/iqoqo_cli/
	$(AI_ECHO) "Running pylint on tests (docstring rules relaxed)..."
	# Docstring rules are not applied to tests. A test's name is its
	# documentation -- `test_rejects_non_positive_item_id` says what the test
	# asserts -- and requiring a prose restatement would be 126 entries of
	# filler that drift out of date the moment the assertion changes. The rules
	# still apply to app/ and scripts/, where the docstring carries information
	# the signature does not.
	.venv/bin/pylint $(PYLINT_FLAGS) --disable=C0114,C0115,C0116 tests/

lint-format: .venv/bin/activate
	$(AI_ECHO) "Checking Python formatting..."
	.venv/bin/black --check app/ tests/ scripts/ cli/
	.venv/bin/isort --check-only app/ tests/ scripts/ cli/

# shellcheck is a system package, so it is absent from the Docker image and
# from most dev machines. `pytest tests/test_linting.py` skips its gate when
# it is missing, which means a shell regression can pass locally and only fail
# in CI. Run this target before pushing to catch that locally instead.
# CI installs a pinned 0.10.0 and fails the suite outright if it is missing.
lint-shell:
	@command -v shellcheck >/dev/null 2>&1 || { \
		echo "shellcheck is not installed. Install it with:"; \
		echo "  Debian/Ubuntu: sudo apt-get install shellcheck"; \
		echo "  macOS:         brew install shellcheck"; \
		echo "Without it, tests/test_linting.py SKIPS the shell gate and shell"; \
		echo "regressions will surface only in CI."; \
		exit 1; \
	}
	@status=0; \
	for f in $$(find scripts deploy -name '*.sh') $$(ls *.sh 2>/dev/null); do \
		shellcheck "$$f" || status=1; \
	done; \
	if [ $$status -ne 0 ]; then \
		echo "shellcheck reported violations (see above)."; \
		exit 1; \
	fi; \
	echo "shellcheck: all shell scripts clean."

lint-js:
	$(AI_ECHO) "Running eslint..."
	@cd frontend && $(NPM) run lint

lint-ts:
	$(AI_ECHO) "Running TypeScript type checks..."
	@cd frontend && $(NPX) tsc --noEmit

lint-frontend: lint-js lint-ts

build-frontend:
	@echo "Building Next.js production bundle..."
	@cd frontend && npm run build

# Mobile Targets (Capacitor 7 Native Android & iOS)
JAVA_HOME ?= $(shell [ -d "/usr/lib/jvm/java-21-openjdk-amd64" ] && echo "/usr/lib/jvm/java-21-openjdk-amd64" || ([ -d "$(HOME)/.jdk-21" ] && echo "$(HOME)/.jdk-21" || echo "$$JAVA_HOME"))
ANDROID_HOME ?= $(shell [ -d "$(HOME)/.android-sdk" ] && echo "$(HOME)/.android-sdk" || echo "$$ANDROID_HOME")
RUBY_GEM_BIN := $(shell ruby -e 'puts Gem.bindir(Gem.user_dir)' 2>/dev/null)
export JAVA_HOME
export ANDROID_HOME
ifneq ($(RUBY_GEM_BIN),)
export PATH := $(RUBY_GEM_BIN):$(PATH)
endif
mobile-build:
	$(AI_ECHO) "Building Next.js conditional static export for Capacitor..."
	@cd frontend && node scripts/build-capacitor.js

mobile-sync: mobile-build
	$(AI_ECHO) "Syncing Capacitor assets to native Android and iOS projects..."
	@cd frontend && $(NPX) cap sync

mobile-icons:
	$(AI_ECHO) "Generating native mobile icons and splash assets..."
	@node scripts/generate-ios-icons.js

mobile-android-apk: mobile-sync
	$(AI_ECHO) "Compiling Android debug APK..."
	@cd frontend/android && ./gradlew assembleDebug

mobile-android-aab: mobile-sync
	$(AI_ECHO) "Compiling Android release App Bundle (AAB)..."
	@cd frontend/android && ./gradlew bundleRelease

mobile-adb-install:
	$(AI_ECHO) "Installing Android debug APK via ADB..."
	@adb install -r frontend/android/app/build/outputs/apk/debug/app-debug.apk

mobile-ios-setup:
	$(AI_ECHO) "Provisioning iOS build tooling (CocoaPods)..."
	@./scripts/setup-ios-tools.sh

mobile-ios-open: mobile-sync
	$(AI_ECHO) "Opening iOS App workspace in Xcode..."
	@cd frontend && $(NPX) cap open ios

test-e2e-mobile: test-e2e-db-up
	$(AI_ECHO) "Running mobile Playwright E2E suite against isolated database..."
	@$(MAKE) --no-print-directory _test-e2e-run args='--grep "(?i)@mobile|mobile"'

lint-license:
	$(AI_ECHO) "Checking copyright headers..."
	./scripts/check_license.sh

lint-css:
	$(AI_ECHO) "Running stylelint..."
	$(NPX) stylelint --allow-empty-input "frontend/app/**/*.css" "frontend/components/**/*.css"

lint-markdown:
	$(AI_ECHO) "Running markdownlint..."
	@# Exclusions live in .markdownlint-cli2.jsonc, not here. This invocation is
	@# deliberately identical to the CI one in .github/workflows/quality.yml; when
	@# the list was duplicated in both places it silently drifted, and a
	@# hand-written subset that dropped `.caim` linted 43 AI session logs.
	$(NPX) markdownlint-cli2 "**/*.md"

validate-yaml: .venv/bin/activate
	$(AI_ECHO) "Checking YAML configuration files..."
	@.venv/bin/python scripts/validate_yaml.py

validate-nginx: .venv/bin/activate ## Validate deploy/nginx.conf.example and deploy/nginx.conf with a real nginx
	$(AI_ECHO) "Checking production nginx reference and runtime configs..."
	@.venv/bin/python scripts/validate_nginx_example.py --config deploy/nginx.conf.example
	@.venv/bin/python scripts/validate_nginx_example.py --config deploy/nginx.conf

# OpenSpec spec validation. SCOPE=... restricts it, mirroring `openspec validate
# --specs` (everything) versus `openspec validate <capability> --strict` (one).
validate-openspec: ## Validate OpenSpec main specs (SCOPE=all|<capability>)
	$(AI_ECHO) "Validating OpenSpec specs..."
	@if [ -n "$(SCOPE)" ] && [ "$(SCOPE)" != "all" ]; then \
		openspec validate "$(SCOPE)" --strict; \
	else \
		openspec validate --specs; \
	fi

secret-scan: .venv/bin/activate ## Scan repository working tree and branch commits for secrets using Gitleaks
	$(AI_ECHO) "Scanning code for secrets (Gitleaks)..."
	@.venv/bin/python scripts/run_secret_scan.py

# Compatibility baseline: executable checks that gate .github/workflows/quality.yml.
lint: .venv/bin/activate lint-frontend
	@PATH="$(NODE_DIR):$$PATH" .venv/bin/python scripts/run_lint.py

# Stricter checks that are intentionally not part of the existing CI baseline.
lint-all: .venv/bin/activate
	@PATH="$(NODE_DIR):$$PATH" .venv/bin/python scripts/run_lint.py --all

# Formatting targets
format-python: .venv/bin/activate
	@echo "Formatting Python code..."
	.venv/bin/black app/ tests/ scripts/
	.venv/bin/isort app/ tests/ scripts/

format-js:
	@echo "Formatting frontend TypeScript and CSS..."
	@cd frontend && $(NPX) prettier --write "**/*.{ts,tsx,css}" --ignore-path .gitignore

format: format-python format-js
	@echo "All code formatted!"

# Testing
test-backend: .venv/bin/activate
	$(AI_ECHO) "Running backend tests..."
	.venv/bin/pytest $(PYTEST_FLAGS) tests/

# 4 Parallel Test Streams
test-stream-domain: .venv/bin/activate
	$(AI_ECHO) "Running Stream 1 (FRBR, Ontology & Domain Core)..."
	.venv/bin/python scripts/run_tests_parallel.py --stream domain

test-stream-api: .venv/bin/activate
	$(AI_ECHO) "Running Stream 2 (API, Auth & Federation)..."
	.venv/bin/python scripts/run_tests_parallel.py --stream api

test-stream-frontend: test-frontend

test-stream-tooling: .venv/bin/activate
	$(AI_ECHO) "Running Stream 4 (Services, Tooling, Scripts & BATS)..."
	.venv/bin/python scripts/run_tests_parallel.py --stream tooling

test-parallel: .venv/bin/activate
	$(AI_ECHO) "Running 4 test streams in parallel..."
	.venv/bin/python scripts/run_tests_parallel.py

test-fast: test-parallel
test-streams: test-parallel

test-backend-pg: .venv/bin/activate
	$(AI_ECHO) "Running PostgreSQL-dependent integration tests against iqoqo_test..."
	$(AI_ECHO) "Ensuring test database exists..."
	@psql "postgresql://iqoqo:changeme_strong_password@localhost:5432/postgres" \
		-tc "SELECT 1 FROM pg_database WHERE datname='iqoqo_test'" 2>/dev/null \
		| grep -q 1 \
		&& ([ "$(IQOQO_AI_MODE)" = "1" ] || echo "iqoqo_test already exists.") \
		|| (psql "postgresql://iqoqo:changeme_strong_password@localhost:5432/postgres" \
			-c "CREATE DATABASE iqoqo_test" && ([ "$(IQOQO_AI_MODE)" = "1" ] || echo "Created iqoqo_test."))
	ENABLE_FTS_TESTS=true \
	DATABASE_URL=postgresql://iqoqo:changeme_strong_password@localhost:5432/iqoqo_test \
	$(MAKE) pg-create-schemas
	ENABLE_FTS_TESTS=true \
	DATABASE_URL=postgresql://iqoqo:changeme_strong_password@localhost:5432/iqoqo_test \
	.venv/bin/pytest $(if $(PYTEST_FLAGS),$(PYTEST_FLAGS),-v) tests/integration/db/

test-frontend: lint-ts
	$(AI_ECHO) "Running frontend unit tests (Vitest)..."
	cd frontend && $(NPM) run test $(if $(VITEST_FLAGS),-- $(VITEST_FLAGS),)

test-scripts: test-scripts-python test-scripts-bash ## Run Python and BATS script tests

test-scripts-bash:
	$(AI_ECHO) "Running BATS script tests..."
	@if [ "$(IQOQO_AI_MODE)" = "1" ]; then \
		set -o pipefail; \
		if command -v bats >/dev/null 2>&1; then \
			bats $(BATS_FLAGS) tests/bash/ | .venv/bin/python scripts/format_bats_ai.py; \
		elif [ -f node_modules/.bin/bats ]; then \
			$(NPX) bats $(BATS_FLAGS) tests/bash/ | .venv/bin/python scripts/format_bats_ai.py; \
		else \
			echo "Error: bats is not installed. Please install bats-core or run 'npm install'."; \
			exit 1; \
		fi; \
	else \
		if command -v bats >/dev/null 2>&1; then \
			bats $(BATS_FLAGS) tests/bash/; \
		elif [ -f node_modules/.bin/bats ]; then \
			$(NPX) bats $(BATS_FLAGS) tests/bash/; \
		else \
			echo "Error: bats is not installed. Please install bats-core or run 'npm install'."; \
			exit 1; \
		fi; \
	fi

test-scripts-python: .venv/bin/activate
	$(AI_ECHO) "Running Python script logic tests..."
	.venv/bin/pytest $(PYTEST_FLAGS) tests/test_scripts.py tests/test_script_utilities.py tests/scripts/

# Helper: ensure PostgreSQL schemas exist before db.create_all() runs.
# Safe to call on SQLite (psql not installed; the app creates public only).
pg-create-schemas:
	@if echo "$$DATABASE_URL" | grep -q 'postgresql'; then \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Bootstrapping PostgreSQL schemas and unaccent extension..."; \
		$(PYTHON_CMD) scripts/bootstrap_pg_schemas.py --database-url "$$DATABASE_URL"; \
	fi

# This dedicated Compose file/project has its own PostgreSQL service, port, and
# project-scoped volume. No default, preview, or production stack is referenced.
override E2E_COMPOSE := docker compose --project-name iqoqo-e2e-test -f docker-compose.e2e.yml
E2E_DATABASE_URL = postgresql://iqoqo_e2e:e2e_local_only@127.0.0.1:55432/iqoqo_e2e_test
E2E_SELECTED_DATABASE_URL = $(if $(DATABASE_URL_TEST),$(DATABASE_URL_TEST),$(E2E_DATABASE_URL))
export E2E_SELECTED_DATABASE_URL

# Preflight checks the selected URL and rendered Compose isolation before startup.
test-e2e-db-up: .venv/bin/activate
	@set -euo pipefail; \
		.venv/bin/python scripts/e2e_db_guard.py preflight --database-url "$$E2E_SELECTED_DATABASE_URL" --compose-project iqoqo-e2e-test --compose-file docker-compose.e2e.yml; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Starting only the isolated E2E PostgreSQL service..."; \
		$(E2E_COMPOSE) up -d e2e-db; \
		for i in $$(seq 1 45); do \
			if $(E2E_COMPOSE) exec -T e2e-db pg_isready -U iqoqo_e2e -d iqoqo_e2e_test >/dev/null 2>&1; then break; fi; \
			if [ "$$i" = 45 ]; then echo "ERROR: isolated E2E PostgreSQL did not become ready." >&2; exit 1; fi; \
			sleep 1; \
		done; \
		.venv/bin/python scripts/e2e_db_guard.py verify-running --database-url "$$E2E_SELECTED_DATABASE_URL" --compose-project iqoqo-e2e-test --compose-file docker-compose.e2e.yml

test-e2e: test-e2e-db-up
	@$(MAKE) --no-print-directory _test-e2e-run NO_RESET='$(NO_RESET)' args='$(args)'

test-e2e-federation: ## Orchestrate live dual-origin federation E2E suite against paired containers
	@set -euo pipefail; \
	[ "$(IQOQO_AI_MODE)" = "1" ] || echo "🚀 Orchestrating live federation pair test run..."; \
	REPO_ROOT="$$(pwd)"; \
	PREVIEW_STARTED=0; \
	PRIMARY_URL="$${PRIMARY_FRONTEND_URL:-http://localhost:8000}"; \
	PEER_URL="$${PEER_FRONTEND_URL:-http://localhost:3001}"; \
	_pair_endpoints_ready() { curl -fsS --max-time 2 "$${PRIMARY_URL}/api/health" >/dev/null 2>&1 && curl -fsS --max-time 2 "$${PEER_URL}/api/health" >/dev/null 2>&1; }; \
	if ! docker ps --format '{{.Names}}' | grep -q 'iqoqo-preview-peer-web-1' && ! _pair_endpoints_ready; then \
		if [ "$${CI:-}" != "true" ]; then \
			[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Starting paired federation preview stack..."; \
			if FEDERATION_PAIR=1 make preview-up; then \
				PREVIEW_STARTED=1; \
				trap 'if [ "$$PREVIEW_STARTED" -eq 1 ]; then make -C "$$REPO_ROOT" preview-down; fi' EXIT; \
			else \
				[ "$(IQOQO_AI_MODE)" = "1" ] || echo "⚠️ Paired preview stack could not be launched; proceeding with local fallback verification."; \
			fi; \
		fi; \
	fi; \
	if docker ps --format '{{.Names}}' | grep -q 'iqoqo-preview-peer-web-1'; then \
		bash scripts/verify_federation_preview.sh; \
		(cd frontend && FEDERATION_PAIR_LIVE=1 $(NPX) playwright test --project=chromium __tests__/e2e/federation_pair_live.spec.ts __tests__/e2e/federation_matrix_workflows.spec.ts $(args)); \
	elif _pair_endpoints_ready; then \
		(cd frontend && FEDERATION_PAIR_LIVE=1 $(NPX) playwright test --project=chromium __tests__/e2e/federation_pair_live.spec.ts __tests__/e2e/federation_matrix_workflows.spec.ts $(args)); \
	else \
		if [ "$${CI:-}" = "true" ]; then \
			echo "ERROR: Paired federation E2E targets are unreachable in CI ($${PRIMARY_URL}, $${PEER_URL}); failing closed." >&2; \
			exit 1; \
		fi; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "⚠️ Paired preview containers could not be started in this environment; verifying preflight scripts and standalone test contracts."; \
		if [ "$(IQOQO_AI_MODE)" = "1" ]; then \
			npx bats --formatter tap tests/bash/verify_federation_preview.bats | .venv/bin/python scripts/format_bats_ai.py; \
		else \
			npx bats tests/bash/verify_federation_preview.bats; \
		fi; \
		(cd frontend && $(NPX) playwright test --project=chromium __tests__/e2e/federated_friend_request.spec.ts __tests__/e2e/federation_matrix_workflows.spec.ts $(args)); \
	fi

# FRBR merge integrity against a real PostgreSQL instance.
#
# SQLite does not enforce foreign keys unless PRAGMA foreign_keys=ON and it
# accepts DDL PostgreSQL rejects, so two shipped data-loss defects were invisible
# to the default suite: the manual merge path destroyed wishlist entries and
# dropped unique contributors via a delete-orphan cascade, and the
# duplicate_candidates pair index could not be created at all on PostgreSQL.
# This target builds a throwaway database inside the same isolated E2E
# PostgreSQL service, so no default, preview, or production stack is touched.
#
# The throwaway database is dropped on the next run and on failure; nothing
# persists beyond this target.
test-merge-integrity-pg: .venv/bin/activate
	@set -euo pipefail; \
		.venv/bin/python scripts/e2e_db_guard.py preflight --database-url "$$E2E_SELECTED_DATABASE_URL" --compose-project iqoqo-e2e-test --compose-file docker-compose.e2e.yml; \
		make --no-print-directory test-e2e-db-up; \
		admin="$${E2E_SELECTED_DATABASE_URL%/*}/postgres"; \
		probe="$${E2E_SELECTED_DATABASE_URL%/*}/iqoqo_merge_integrity"; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Recreating throwaway merge-integrity database..."; \
		psql "$$admin" -v ON_ERROR_STOP=1 -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'iqoqo_merge_integrity'" >/dev/null; \
		psql "$$admin" -v ON_ERROR_STOP=1 -c 'DROP DATABASE IF EXISTS iqoqo_merge_integrity' >/dev/null; \
		psql "$$admin" -v ON_ERROR_STOP=1 -c 'CREATE DATABASE iqoqo_merge_integrity' >/dev/null; \
		trap 'psql "$$admin" -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '"'"'iqoqo_merge_integrity'"'"'" >/dev/null 2>&1 || true; psql "$$admin" -c "DROP DATABASE IF EXISTS iqoqo_merge_integrity" >/dev/null 2>&1 || true' EXIT; \
		.venv/bin/python scripts/bootstrap_pg_schemas.py --database-url "$$probe"; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Running FRBR merge integrity suite against PostgreSQL..."; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "(ENABLE_FTS_TESTS=true stops conftest forcing sqlite:///:memory:; the"; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo " app fixture then runs db.create_all() against PostgreSQL, which is the"; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo " code path that rejected the unparenthesized pair-index DDL)"; \
		ENABLE_FTS_TESTS=true DATABASE_URL="$$probe" \
			SECRET_KEY="$$(.venv/bin/python -c 'import secrets;print(secrets.token_hex(32))')" \
			.venv/bin/pytest $(if $(PYTEST_FLAGS),$(PYTEST_FLAGS),-q) tests/test_frbr_merge_coverage.py tests/test_frbr_merge_integrity.py \
				tests/test_duplicate_detection.py -p no:randomly; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Running the schema-qualified index-name regression suite..."; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "(v0_8_2_fk_index_names exists because a schema-qualified index=True makes"; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo " SQLAlchemy generate a schema-prefixed name, which autogenerate could never"; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo " converge on -- invisible to the SQLite suite, so it needs PostgreSQL too)"; \
		IQOQO_TEST_PG_ADMIN_URL="$${E2E_SELECTED_DATABASE_URL%/*}/" \
			.venv/bin/pytest $(if $(PYTEST_FLAGS),$(PYTEST_FLAGS),-q) tests/test_migration_index_names.py -p no:randomly

# Internal: verify runtime identity immediately before reset and again before
# Playwright startup. set -e makes every failed prepare step fail closed.
_test-e2e-run:
	@set -euo pipefail; \
		.venv/bin/python scripts/e2e_db_guard.py verify-running --database-url "$$E2E_SELECTED_DATABASE_URL" --compose-project iqoqo-e2e-test --compose-file docker-compose.e2e.yml; \
		if [ -z '$(NO_RESET)' ]; then \
			[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Resetting the verified dedicated E2E database..."; \
			.venv/bin/python scripts/bootstrap_pg_schemas.py --database-url "$$E2E_SELECTED_DATABASE_URL"; \
			DATABASE_URL="$$E2E_SELECTED_DATABASE_URL" ADMIN_EMAIL=ci-admin@iqoqo.cc ADMIN_PASSWORD=E2EBootstrapPassword123! PYTHONPATH=. .venv/bin/python scripts/init_db.py --seed-file data/seed_example.json --reset --force; \
			DATABASE_URL="$$E2E_SELECTED_DATABASE_URL" SECRET_KEY=test-secret-key-not-for-production ADMIN_EMAIL=ci-admin@iqoqo.cc ADMIN_PASSWORD=E2EBootstrapPassword123! PYTHONPATH=. .venv/bin/python scripts/init_auth.py; \
			DATABASE_URL="$$E2E_SELECTED_DATABASE_URL" PYTHONPATH=. .venv/bin/python tests/e2e/scripts/seed_e2e.py; \
		else [ "$(IQOQO_AI_MODE)" = "1" ] || echo "Skipping E2E database reset (NO_RESET=1); isolated target identity was still verified."; fi; \
		.venv/bin/python scripts/e2e_db_guard.py verify-running --database-url "$$E2E_SELECTED_DATABASE_URL" --compose-project iqoqo-e2e-test --compose-file docker-compose.e2e.yml; \
		IQOQO_E2E_NEXT_DIST_DIR=".next-e2e-$${UID}-$$"; export IQOQO_E2E_NEXT_DIST_DIR; \
		[ "$(IQOQO_AI_MODE)" = "1" ] || echo "Running Playwright against the verified isolated E2E database..."; \
		cd frontend; FEDERATION_ENABLED=true FEDERATION_ALLOW_LOOPBACK=true FLASK_API_URL=http://127.0.0.1:5002/api DATABASE_URL_TEST="$$E2E_SELECTED_DATABASE_URL" CI=true E2E_RESET_SECRET="$${E2E_RESET_SECRET:-e2e-reset-shared-secret}" ADMIN_EMAIL=ci-admin@iqoqo.cc ADMIN_PASSWORD=E2EBootstrapPassword123! SECRET_KEY=test-secret-key-not-for-production $(NPX) playwright test --project=chromium $(args)


test: test-backend test-frontend test-scripts-bash test-scripts-python test-e2e
	$(AI_ECHO) "All tests completed!"

# Clean
clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	find . -type d -name ".pytest_cache" -exec rm -rf {} +
	find . -type d -name ".ruff_cache" -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -exec rm -rf {} +

# Database targets
# Note: pg-create-schemas is defined above (near test-e2e) so it can be
# referenced by both test-e2e and db-reset.
db-init: .venv/bin/activate
	@echo "Initializing database with seed data..."
	.venv/bin/python scripts/init_db.py --seed-file data/seed_example.json

db-seed: .venv/bin/activate
	@echo "Loading seed data..."
	.venv/bin/python scripts/init_db.py --seed-file data/seed_example.json

db-seed-e2e: .venv/bin/activate
	@echo "Loading E2E specific seed data..."
	PYTHONPATH=. .venv/bin/python tests/e2e/scripts/seed_e2e.py

db-export: .venv/bin/activate
	@echo "Exporting database to exports/backup.json..."
	@mkdir -p exports
	@touch exports/backup.json && chmod 666 exports/backup.json 2>/dev/null || true
	@if [ -n "$$(docker compose -p $(COMPOSE_PROJECT) ps -q web 2>/dev/null)" ]; then \
		docker compose -p $(COMPOSE_PROJECT) exec -T -u root web python -c "exec(\"from app import create_app\nfrom app.core.data_manager import DataManager\napp = create_app()\nwith app.app_context():\n DataManager.export_to_file('exports/backup.json')\")"; \
		docker compose -p $(COMPOSE_PROJECT) cp web:/usr/src/app/exports/backup.json ./exports/backup.json 2>/dev/null || true; \
	else \
		env_file="$(COMPOSE_ENV_FILE)"; \
		[ -f "$$env_file" ] || env_file=".env"; \
		db_url=$$(grep -E '^DATABASE_URL=' "$$env_file" 2>/dev/null | cut -d= -f2- | tr -d '\042\047'); \
		db_port=$$(grep -E '^DB_PORT=' "$$env_file" 2>/dev/null | cut -d= -f2- | tr -d '\042\047'); \
		[ -z "$$db_port" ] && db_port="5432"; \
		local_db_url=$$(echo "$$db_url" | sed -E "s|@db(:[0-9]+)?/|@127.0.0.1:$$db_port/|"); \
		if [ -n "$$local_db_url" ] && [ "$$local_db_url" != "$$db_url" ]; then \
			DATABASE_URL="$$local_db_url" $(PYTHON_CMD) -c "exec(\"from app import create_app\nfrom app.core.data_manager import DataManager\napp = create_app()\nwith app.app_context():\n DataManager.export_to_file('exports/backup.json')\")"; \
		else \
			$(PYTHON_CMD) -c "exec(\"from app import create_app\nfrom app.core.data_manager import DataManager\napp = create_app()\nwith app.app_context():\n DataManager.export_to_file('exports/backup.json')\")"; \
		fi; \
	fi
	@chmod 644 exports/backup.json 2>/dev/null || true
	@echo "Export complete: exports/backup.json"

migrate-secrets: .venv/bin/activate ## Migrate API secrets from env file into encrypted database settings
	@echo "Migrating API secrets from .env into encrypted database settings..."
	@env_file=$$(echo "$(args)" | grep -oP '(?<=--env-file\s)[^\s]+' || echo "$(COMPOSE_ENV_FILE)"); \
	[ -f "$$env_file" ] || env_file=".env"; \
	db_url=$$(grep -E '^DATABASE_URL=' "$$env_file" 2>/dev/null | cut -d= -f2- | tr -d '\042\047'); \
	db_port=$$(grep -E '^DB_PORT=' "$$env_file" 2>/dev/null | cut -d= -f2- | tr -d '\042\047'); \
	[ -z "$$db_port" ] && db_port="5432"; \
	local_db_url=$$(echo "$$db_url" | sed -E "s|@db(:[0-9]+)?/|@127.0.0.1:$$db_port/|"); \
	if [ -n "$$local_db_url" ] && [ "$$local_db_url" != "$$db_url" ]; then \
		DATABASE_URL="$$local_db_url" .venv/bin/python scripts/migrate_env_secrets_to_db.py $(args); \
	else \
		.venv/bin/python scripts/migrate_env_secrets_to_db.py $(args); \
	fi

repair-authors: ## Repair empty or corrupted FRBR author metadata across catalog in Docker (usage: make repair-authors [preview|prod] [env=preview|prod] [dry_run=1])
	@target_env="$(if $(filter preview,$(MAKECMDGOALS)),preview,$(if $(filter prod,$(MAKECMDGOALS)),prod,$(if $(env),$(env),$(if $(ENV),$(ENV),$(if $(filter preview,$(MODE)),preview,$(if $(filter prod,$(MODE)),prod,))))))"; \
	repair_args="$(if $(filter 1,$(dry_run)$(DRY_RUN)),--dry-run,--apply) $(args)"; \
	if [ "$$target_env" = "preview" ]; then \
		echo "Repairing FRBR authors in PREVIEW Docker stack (iqoqo-preview)..."; \
		docker compose -p iqoqo-preview exec -T web python3 scripts/repair_frbr_authors.py $$repair_args; \
	elif [ "$$target_env" = "prod" ]; then \
		echo "Repairing FRBR authors in PRODUCTION Docker stack (iqoqo)..."; \
		docker compose -p iqoqo exec -T web python3 scripts/repair_frbr_authors.py $$repair_args; \
	elif [ -n "$$(docker compose -p iqoqo-preview ps -q web 2>/dev/null)" ]; then \
		echo "Detected running PREVIEW Docker stack (iqoqo-preview); repairing..."; \
		docker compose -p iqoqo-preview exec -T web python3 scripts/repair_frbr_authors.py $$repair_args; \
	elif [ -n "$$(docker compose -p iqoqo ps -q web 2>/dev/null)" ]; then \
		echo "Detected running PRODUCTION Docker stack (iqoqo); repairing (dry-run unless env=prod explicitly passed)..."; \
		docker compose -p iqoqo exec -T web python3 scripts/repair_frbr_authors.py $(if $(filter 1,$(dry_run)$(DRY_RUN)),--dry-run,--dry-run) $(args); \
	elif [ -f .venv/bin/python ]; then \
		echo "No running preview or prod Docker container detected; falling back to local Python venv..."; \
		.venv/bin/python scripts/repair_frbr_authors.py $$repair_args; \
	else \
		echo "Error: No running Docker stack (iqoqo or iqoqo-preview) found and no .venv/bin/python available." >&2; \
		exit 1; \
	fi


fix-ai-covers: ## Audit and unbind mismatched AI cover bindings (usage: make fix-ai-covers [preview|prod] [env=preview|prod] [apply=1|dry_run=1])
	@target_env="$(if $(filter preview,$(MAKECMDGOALS)),preview,$(if $(filter prod,$(MAKECMDGOALS)),prod,$(if $(env),$(env),$(if $(ENV),$(ENV),$(if $(filter preview,$(MODE)),preview,$(if $(filter prod,$(MODE)),prod,))))))"; \
	fix_args="$(if $(filter 1,$(apply)$(APPLY)),--apply,--dry-run) $(args)"; \
	tty_flag="$$([ -t 0 ] && echo "" || echo "-T")"; \
	env_flags="-e ALLOW_PROD_REPAIR=$${ALLOW_PROD_REPAIR:-0}"; \
	if [ "$$target_env" = "preview" ]; then \
		[ "$$IQOQO_AI_MODE" = "1" ] || echo "Auditing/repairing AI covers in PREVIEW Docker stack (iqoqo-preview)..."; \
		docker compose -p iqoqo-preview cp scripts/verify_ai_cover_bindings.py web:/usr/src/app/scripts/ 2>/dev/null || true; \
		docker compose -p iqoqo-preview exec $$tty_flag $$env_flags web python3 scripts/verify_ai_cover_bindings.py $$fix_args; \
	elif [ "$$target_env" = "prod" ]; then \
		[ "$$IQOQO_AI_MODE" = "1" ] || echo "Auditing/repairing AI covers in PRODUCTION Docker stack (iqoqo)..."; \
		docker compose -p iqoqo exec $$tty_flag $$env_flags web python3 scripts/verify_ai_cover_bindings.py $$fix_args; \
	elif [ -n "$$(docker compose -p iqoqo-preview ps -q web 2>/dev/null)" ]; then \
		docker compose -p iqoqo-preview cp scripts/verify_ai_cover_bindings.py web:/usr/src/app/scripts/ 2>/dev/null || true; \
		if docker compose -p iqoqo-preview exec -T web test -f scripts/verify_ai_cover_bindings.py 2>/dev/null; then \
			[ "$$IQOQO_AI_MODE" = "1" ] || echo "Detected running PREVIEW Docker stack (iqoqo-preview); running..."; \
			docker compose -p iqoqo-preview exec $$tty_flag $$env_flags web python3 scripts/verify_ai_cover_bindings.py $$fix_args; \
		elif [ -f .venv/bin/python ]; then \
			[ "$$IQOQO_AI_MODE" = "1" ] || echo "Falling back to local Python venv..."; \
			.venv/bin/python scripts/verify_ai_cover_bindings.py $$fix_args; \
		fi; \
	elif [ -n "$$(docker compose -p iqoqo ps -q web 2>/dev/null)" ]; then \
		[ "$$IQOQO_AI_MODE" = "1" ] || echo "Detected running PRODUCTION Docker stack (iqoqo); running dry-run..."; \
		docker compose -p iqoqo exec $$tty_flag $$env_flags web python3 scripts/verify_ai_cover_bindings.py --dry-run $(args); \
	elif [ -f .venv/bin/python ]; then \
		[ "$$IQOQO_AI_MODE" = "1" ] || echo "No running Docker container detected; falling back to local Python venv..."; \
		.venv/bin/python scripts/verify_ai_cover_bindings.py $$fix_args; \
	else \
		echo "Error: No running Docker stack (iqoqo or iqoqo-preview) found and no .venv/bin/python available." >&2; \
		exit 1; \
	fi



backup-run:
	@remote_target="$(remote)"; \
	if [ -z "$$remote_target" ] && [ -f .env ]; then \
		remote_target=$$(grep -E '^RCLONE_REMOTE_FAST=' .env 2>/dev/null | cut -d= -f2- | tr -d '\042\047'); \
	fi; \
	if [ -z "$$remote_target" ]; then \
		echo "Usage: make backup-run remote=<rclone_remote_name>"; \
		echo "  Example: make backup-run remote=iqoqo-backup"; \
		exit 1; \
	fi; \
	cd $(CURDIR) && bash scripts/cloud_backup.sh "$$remote_target"

backup-install: backup-run
	@bash scripts/cloud_backup_cron.sh install $(remote)

backup-uninstall:
	@bash scripts/cloud_backup_cron.sh uninstall

backup-check:
	@bash scripts/cloud_backup_check.sh $(remote)

archive-run:
	@remote_target="$(remote)"; \
	if [ -n "$$remote_target" ]; then \
		cd $(CURDIR) && bash scripts/cloud_backup.sh --archive "$$remote_target"; \
	else \
		cd $(CURDIR) && bash scripts/cloud_backup.sh --archive; \
	fi

archive-install: archive-run
	@bash scripts/cloud_backup_cron.sh archive-install $(remote)

archive-uninstall:
	@bash scripts/cloud_backup_cron.sh archive-uninstall

archive-check:
	@bash scripts/cloud_backup_check.sh --archive $(remote)

db-reset: pg-create-schemas .venv/bin/activate
	@echo "Resetting database..."
	.venv/bin/python scripts/init_db.py --seed-file data/seed_example.json --reset

db-stamp: .venv/bin/activate
	@echo "Stamping database migration version to head..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T web flask db stamp head; \
	else \
		PYTHONPATH=. .venv/bin/flask db stamp head; \
	fi

db-upgrade: .venv/bin/activate
	@echo "Upgrading database schema to head..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T web flask db upgrade; \
	else \
		PYTHONPATH=. .venv/bin/flask db upgrade; \
	fi

init-auth: .venv/bin/activate
	@echo "Initializing auth (roles, permissions, admin user)..."
	ADMIN_PASSWORD=admin PYTHONPATH=. .venv/bin/python scripts/init_auth.py

db-stats: .venv/bin/activate
	@echo "Database statistics:"
	@$(PYTHON_CMD) -c "exec(\"from app import create_app\nfrom app.core.data_manager import DataManager\napp = create_app()\nwith app.app_context():\n stats = DataManager.get_stats()\n print('  Works:', stats['works'])\n print('  Expressions:', stats['expressions'])\n print('  Manifestations:', stats['manifestations'])\n print('  Items:', stats['items'])\n print('  Total:', sum(stats.values()))\")"

sync-permissions: .venv/bin/activate
	@echo "Synchronizing permissions (Code & Database)..."
	@PYTHONPATH=. .venv/bin/python scripts/sync_permissions.py
	@PYTHONPATH=. .venv/bin/python scripts/sync_db_permissions.py
	@echo "Permissions synchronized successfully."

verify-perms: .venv/bin/activate
	@echo "Verifying permissions are synchronized"
	.venv/bin/python scripts/sync_permissions.py --verify

retry-missing-covers: .venv/bin/activate
	@echo "Retrying missing covers in $(MODE) environment..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		$(PYTHON_CMD) scripts/retry_missing_covers.py $(if $(limit),--limit $(limit),); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		if [ -f ".env.$(MODE)" ]; then \
			set -a; . ./.env.$(MODE); set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/retry_missing_covers.py $(if $(limit),--limit $(limit),); \
	fi

fetch-covers: .venv/bin/activate
	@echo "Fetching missing covers in $(MODE) environment..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		$(PYTHON_CMD) scripts/fetch_covers.py $(if $(limit),--limit $(limit),) $(if $(force),--force,); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		if [ -f ".env.$(MODE)" ]; then \
			set -a; . ./.env.$(MODE); set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/fetch_covers.py $(if $(limit),--limit $(limit),) $(if $(force),--force,); \
	fi

refetch-metadata: .venv/bin/activate
	@echo "Refetching missing metadata in $(MODE) environment..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		$(PYTHON_CMD) scripts/refetch_metadata.py $(if $(gap),--gap $(gap),) $(if $(content-type),--content-type $(content-type),) $(if $(limit),--limit $(limit),) $(if $(force),--force,) $(if $(dry-run),--dry-run,); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		if [ -f ".env.$(MODE)" ]; then \
			set -a; . ./.env.$(MODE); set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/refetch_metadata.py $(if $(gap),--gap $(gap),) $(if $(content-type),--content-type $(content-type),) $(if $(limit),--limit $(limit),) $(if $(force),--force,) $(if $(dry-run),--dry-run,); \
	fi

allegro-auth: .venv/bin/activate
	@$(PYTHON_CMD) scripts/allegro_auth.py

fix-physical-kinds: .venv/bin/activate
	@echo "Running fix-physical-kinds script in $(MODE) environment..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		$(PYTHON_CMD) scripts/fix_physical_kinds.py $(ARGS); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		if [ -f ".env.$(MODE)" ]; then \
			set -a; . ./.env.$(MODE); set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/fix_physical_kinds.py $(ARGS); \
	fi

## AI Cover Automation
generate-covers: ## Run AI cover generation batch for unwatermarked items
	$(PYTHON_CMD) scripts/generate_ai_covers.py --batch-all-unwatermarked

generate-covers-dry: ## Dry-run AI cover generation batch
	$(PYTHON_CMD) scripts/generate_ai_covers.py --batch-all-unwatermarked --dry-run

watermark-covers: ## Apply watermarks to existing AI covers without regenerating
	$(PYTHON_CMD) scripts/generate_ai_covers.py --batch-all-unwatermarked --watermark-only

## Semantic Web / Ontology
audit-frbr: ## Running FRBR integrity audit (USE_DOCKER=true for production)
	@echo "Running FRBR integrity audit..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T -e DATABASE_URL=$$(grep '^DATABASE_URL=' $(COMPOSE_ENV_FILE) | cut -d'=' -f2- | sed 's/"//g' | sed 's/@localhost:/@db:/') web env PYTHONPATH=. python scripts/audit_frbr_integrity.py $(ARGS); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/audit_frbr_integrity.py $(ARGS); \
	fi

etl-frbr: ## Running FRBR ETL strict cleanup (idempotent, USE_DOCKER=true for production)
	@echo "Running FRBR ETL strict cleanup (idempotent)..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T -e DATABASE_URL=$$(grep '^DATABASE_URL=' $(COMPOSE_ENV_FILE) | cut -d'=' -f2- | sed 's/"//g' | sed 's/@localhost:/@db:/') web env PYTHONPATH=. python scripts/etl_frbr_strict.py $(ARGS); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/etl_frbr_strict.py $(ARGS); \
	fi

reconcile-cross-media: ## Screen catalog for cross-media Work link candidates (dry-run by default; pass ARGS="--apply", USE_DOCKER=true for production)
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T -e DATABASE_URL=$$(grep '^DATABASE_URL=' $(COMPOSE_ENV_FILE) | cut -d'=' -f2- | sed 's/"//g' | sed 's/@localhost:/@db:/') web env PYTHONPATH=. python scripts/reconcile_cross_media.py $(ARGS); \
	else \
		$(PYTHON_CMD) scripts/reconcile_cross_media.py $(ARGS); \
	fi

sync-ontology: ## Strict ontology contract check (USE_DOCKER=true for production)
	@echo "Checking ontology sync with DB models..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T -e DATABASE_URL=$$(grep '^DATABASE_URL=' $(COMPOSE_ENV_FILE) | cut -d'=' -f2- | sed 's/"//g' | sed 's/@localhost:/@db:/') web env PYTHONPATH=. python scripts/sync_ontology.py --check $(ARGS); \
	else \
		if [ -f ".env" ]; then \
			set -a; . ./.env; set +a; \
		fi; \
		export DATABASE_URL=$$(echo "$$DATABASE_URL" | sed "s/@db:5432/@localhost:$${DB_PORT:-5432}/" | sed "s/@db:/@localhost:/"); \
		export REDIS_URL=$$(echo "$$REDIS_URL" | sed "s/:\/\/redis:6379/:\/\/localhost:$${REDIS_PORT:-6379}/" | sed "s/:\/\/redis/:\/\/localhost/"); \
		$(PYTHON_CMD) scripts/sync_ontology.py --check $(ARGS); \
	fi

init-geonames: ## Initialize local offline GeoNames cities database (supports GEONAMES_DB_PATH, ARGS="--force", supports preview|prod)
	@echo "Initializing local GeoNames cities database ($(MODE))..."
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		cname=$$(docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) ps -q web 2>/dev/null || docker ps -q --filter "name=$(COMPOSE_PROJECT).*web" | head -1); \
		if [ -n "$$cname" ]; then \
			docker exec -i "$$cname" python3 - $(ARGS) < scripts/init_geonames_db.py; \
		else \
			ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) run --rm -T web python3 - $(ARGS) < scripts/init_geonames_db.py; \
		fi; \
	else \
		$(PYTHON_CMD) scripts/init_geonames_db.py $(ARGS); \
		if [ -d "$(PREVIEW_DIR)/data" ] && [ -w "$(PREVIEW_DIR)/data" ]; then \
			cp -f data/geonames_cities.db "$(PREVIEW_DIR)/data/geonames_cities.db" 2>/dev/null || true; \
		fi; \
	fi

geonames-sync: ## Force re-download and sync local GeoNames database (supports preview|prod)
	@$(MAKE) init-geonames ARGS="--force" MODE="$(MODE)" USE_DOCKER="$(USE_DOCKER)"

refetch-ai-covers: ## Upgrade missing/placeholder/AI covers from authoritative providers (supports ARGS="--dry-run", preview|prod)
	@if [ "$(USE_DOCKER)" = "true" ]; then \
		ENV_FILE=$(COMPOSE_ENV_FILE) docker compose -p $(COMPOSE_PROJECT) -f $(COMPOSE_FILE) --env-file $(COMPOSE_ENV_FILE) exec -T -e DATABASE_URL=$$(grep '^DATABASE_URL=' $(COMPOSE_ENV_FILE) | cut -d'=' -f2- | sed 's/"//g' | sed 's/@localhost:/@db:/') web env PYTHONPATH=. python scripts/refetch_ai_covers.py $(ARGS); \
	else \
		$(PYTHON_CMD) scripts/refetch_ai_covers.py $(ARGS); \
	fi


