# iQoQo Deployment Directory Contract & Guide

Starting in **v0.8.3**, iQoQo establishes a formal, self-contained contract for source-free deployment directories (such as `/opt/pre.iqoqo` or `/opt/iqoqo`).

---

## 1. The Deployment Directory Contract

A deployment directory is an isolated host directory that contains runtime configuration, Docker Compose specifications, and mounted data volumes. **It contains no application source code checkouts** (`app/`, `frontend/`, `tests/`, etc.).

### Contract Rules

1. **Self-Contained Runtime Files**:
   - Runtime assets executed or mounted into containers (`scripts/`, `shared/`, `deploy/nginx.conf`, and `docs/ontology/`) **MUST** exist as real files inside the deployment directory.
   - They **MUST NOT** be symlinks resolving outside the deployment directory.
   - Symlinks resolving *within* the deployment directory are permitted.

2. **Single Source of Truth for Environment Configuration**:
   - Exactly one `.env` file describes a deployment (`<DEPLOY_DIR>/.env`).
   - All tools, diagnostics (`make status`), backups, and Compose operations read this file directly. Diagnostics never fall back to an unrelated checkout's `.env`.

3. **Pre-Flight Mount Guards & Non-Root UID Invariants**:
   - Backend application services (`web`, `worker`) execute as an unprivileged user (`appuser`, UID 10001, GID 10001).
   - Writable directory-target bind mount sources (`app/static/covers/`, `app/static/gallery/`, `app/static/uploads/raw_covers/`, `app/static/feedback_screenshots/`, `data/`, `data/keys/`, `data/federation_keys/`, and `exports/`) **MUST** be writable by UID 10001 prior to container startup.
   - On Linux hosts running as non-root (e.g., UID `1000`), install the `acl` package (`sudo apt-get install -y acl`) so `scripts/ensure_mount_perms.sh` (`make ensure-mount-perms`) can grant POSIX ACLs (`u:10001:rwx`, default `d:u:10001:rwx` and `d:u:<host_uid>:rwx`, mask `m::rwx`) after base `chmod` without `chmod -R a+rwX`. Directories already owned by UID `10001` are left untouched. When `setfacl` is unavailable or fails on Linux, non-key writable directories fall back to sticky `1777`, while sensitive key directories (`data/keys`, `data/federation_keys`) **fail closed** (exit non-zero) requiring `acl` or root ownership.
   - `scripts/install.sh` validates `-b` / `IQOQO_BRANCH` refs, fetches `scripts/ensure_mount_perms.sh` from the matching branch/tag ref, and cleans up the temp script via `trap` (`EXIT`/`INT`/`TERM`), falling back to explicit root modes (`0755`/`0644`, `0750`/`0640`, `0700`/`0600`) with symlink guards when offline. `scripts/restore.sh` invokes `scripts/ensure_mount_perms.sh --force` so files extracted under `umask 077` inside pre-ACL'd directories are normalized for UID `10001`.
   - If a bind-mount directory is owned by a third-party UID (e.g., `root` or `nobody`) and lacks write access for UID `10001`, `make ensure-mount-perms` reports the exact single-quoted `sudo chown -R <user>:<group> '<dir>'` remediation command.
   - **Proxy Rate-Limit Caveat (`?check_drift=1`)**: Keep the Flask API port private (never directly exposed outside Nginx). `ProxyFix(..., x_for=1)` expects one trusted hop; behind `Cloudflare -> Nginx -> Flask`, unauthenticated drift-check requests can share a single proxy IP bucket (`30 per minute`).
   - Container entrypoint (`deploy/docker-entrypoint.sh`) enforces a pre-start writability probe across all mounted asset and data paths (`app/static/covers`, `app/static/gallery`, `app/static/uploads/raw_covers`, `app/static/feedback_screenshots`, `exports`, and `data`), failing fast with actionable `make ensure-mount-perms` / `setfacl` / `chown` remediation commands if non-root write access is denied.
   - File-target bind mount sources (`.allegro_token.json`, `deploy/nginx.conf`) **MUST** be regular files, never directories.
   - Sensitive environment files (`.env`) are tightened to `0600`.

4. **Ontology Validation**:
   - Canonical OWL and SHACL schemas (`docs/ontology/iqoqo.ttl` and `docs/ontology/iqoqo-shapes.ttl`) are mounted read-only into running service containers (`web`, `migration`), allowing operational validation scripts (`scripts/sync_ontology.py`) to run against live files.

5. **Lifecycle & Maintenance**:
   - Application data directories are strictly protected from accidental deletion.
   - Debris (unrecognized files) is reported.
   - Secret backup snapshots (`.env.bak.*`) are pruned beyond a retention threshold (default: 5) after explicit operator confirmation.

---

## 2. Directory Layout Reference

| Path | Type | Role | Lifecycle |
| ---- | ---- | ---- | --------- |
| `.env` | File (`0600`) | Instance configuration & secrets | Managed by operator / key rotation |
| `.deploy_manifest.json` | File | Manifest of synced runtime files & SHA-256 hashes | Managed by `deploy-sync` |
| `.allegro_token.json` | File (`0600`) | Allegro OAuth credentials | Created by pre-flight / managed by app |
| `docker-compose.yml` | File | Base compose specification | Synced by `deploy-sync` |
| `docker-compose.prebuilt.yml` | File | Prebuilt container images override | Synced by `deploy-sync` |
| `docker-compose.monitoring.yml` | File | OpenObserve & OTel Collector specification | Synced by `deploy-sync` |
| `scripts/` | Directory | Operational CLI scripts & migrations | Synced by `deploy-sync` |
| `shared/` | Directory | Permissions YAML, taxonomies, mappings | Synced by `deploy-sync` |
| `deploy/nginx.conf` | File | Nginx reverse proxy configuration | Synced by `deploy-sync` |
| `deploy/otel-collector-local.yaml` | File | OTel Collector dev/preview configuration | Synced by `deploy-sync` |
| `deploy/otel-collector-prod.yaml` | File | OTel Collector production configuration | Synced by `deploy-sync` |
| `docs/ontology/` | Directory | Canonical OWL ontology & SHACL shapes | Synced by `deploy-sync` |
| `data/` | Directory | SQLite DBs (e.g. GeoNames gazetteer) | **Application Data** (Preserved) |
| `data/keys/` | Directory (`0700`) | RSA actor key pairs (PEM files `0600`) | **Cryptographic Secrets** (Protected) |
| `exports/` | Directory | Data dumps & exported records | **Application Data** (Preserved) |
| `app/static/covers/` | Directory | Media cover assets | **Application Data** (Preserved) |
| `app/static/gallery/` | Directory | Gallery photos & scans | **Application Data** (Preserved) |
| `app/static/uploads/` | Directory | Uploaded attachments (`raw_covers/`) | **Application Data** (Preserved) |
| `app/static/feedback_screenshots/` | Directory | User feedback screenshots | **Application Data** (Preserved) |

---

## 3. Operational Makefile Targets

Manage deployment directories directly via `make`:

```bash
# 1. Validate layout against the contract
make deploy-validate [DIR=/opt/pre.iqoqo]

# 2. Materialise / sync runtime files and generate manifest
make deploy-sync [DIR=/opt/pre.iqoqo]

# 3. Check for drift against manifest
make deploy-verify [DIR=/opt/pre.iqoqo]

# 4. Report debris and prune .env snapshots (default: dry run report)
make deploy-maintain [DIR=/opt/pre.iqoqo]
# With pruning enabled:
make deploy-maintain [DIR=/opt/pre.iqoqo] ARGS="--prune"

# 5. Start preview environment in DEPLOY_DIR (runs sync & mount pre-flight)
make preview-up

# 6. Stop preview environment cleanly
make preview-down

# 6b. Reconcile cloned preview DB secrets & settings (preserves APP_VERSION, re-encrypts InstanceSettings, resets OpenObserve auth)
make preview-reconcile

# 7. Check health of preview stack reading DEPLOY_DIR/.env
make status preview

# 8. Ensure host mount directories exist with container-safe ACL/ownership permissions
make ensure-mount-perms
```

---

## 4. Deploy Paths & Shared Guards

![Source-Free Deployment Contract, Mount Guards, and Multi-Tier Backup Pipeline](images/architecture/12-deployment-contract-backup-dr.svg)

iQoQo supports two deployment workflows:

1. **Host Checkout Dev / Direct Path (`./run.sh dev|prod`)**:
   - Runs directly out of a developer or server repository checkout.
   - Executes pre-deploy mount preparation (`scripts/pre_deploy_mounts.py .`).
   - Tightens `.env` to `0600`.
   - Generates and verifies secrets with `scripts/ensure_env_secrets.py`.
   - Provisions OpenObserve RUM token.

2. **Source-Free Deployment Directory Path (`make preview-up` or `make deploy-sync`)**:
   - Deploys into an isolated `DEPLOY_DIR` (default: `/opt/pre.iqoqo`).
   - Copies runtime files, removing external symlinks.
   - Executes pre-deploy mount preparation (`scripts/pre_deploy_mounts.py $(DEPLOY_DIR)`).
   - Tightens `$(DEPLOY_DIR)/.env` to `0600`.
   - Generates secrets and provisions RUM token in `$(DEPLOY_DIR)/.env`.
   - Launches stack via `docker compose --project-directory $(DEPLOY_DIR)`.

Both paths share identical mount validation and secrets hardening guards.

---

## 5. Observability Gotchas (OpenObserve)

When deploying OpenObserve in `docker-compose.monitoring.yml`:

- **Password Policy**: `ZO_ROOT_USER_PASSWORD` requires minimum 8 characters with at least one uppercase letter, one lowercase letter, one digit, and one special character (e.g. `!@#$%^&*()`). Passwords violating this policy cause OpenObserve to crash-loop on initialisation.
- **Initialisation-Only**: `ZO_ROOT_USER_PASSWORD` is evaluated only during the initial volume bootstrap. Changing `OPENOBSERVE_ROOT_PASSWORD` in `.env` afterwards will not update an existing database. If resetting credentials, reset via OpenObserve UI or recreate the `openobserve_data` volume.

---

## 6. Deploying Behind Cloudflare (WAF, AI Crawl Control & Shared Links)

When placing an iqoqo instance behind Cloudflare on any domain or subdomain:

1. **Apply Semantic & Fediverse Custom WAF Rules:** In Cloudflare **Security -> Security rules (Custom rules)**, configure the `Skip` rule in `deploy/cloudflare-semantic-federation-rules.md` covering `/share/`, `/manifestation/`, `/work/`, `/expression/`, `/item/`, `/u/`, `/.well-known/`, `/federation/`, `/api/public/`, `/api/federation/`, and `/api/sparql` (matching `(http.host eq "<domain>" or ends_with(http.host, ".<domain>"))`). Skip **All Super Bot Fight Mode Rules**, **Browser Integrity Check**, and **Security Level** while keeping `All managed rules` and `All rate limiting rules` active.
2. **Unblock Google AI Fetchers in Cloudflare AI Crawl Control:** In Cloudflare **AI Crawl Control -> Settings -> AI Crawler and Agent access policies**, either toggle **Enable Bot Preference Sync** OFF (recommended so `frontend/public/robots.txt` is served unmodified) or set **Search**, **Training**, and **Agents** to `Allow (do not block)` so Cloudflare does not prepend `Google-Extended` / `GoogleOther` / `Google-CloudVertexBot` `Disallow: /` above `/robots.txt`.
3. **Keep `/api/` Private from Crawlers:** `frontend/public/robots.txt` disallows `/api/`; crawler-facing share feeds live under `/share/<token>/catalog.jsonld` and `/share/<token>/feed.xml`.
4. **Verify Live Edge Rules:** Run `bash scripts/verify_cloudflare_rules.sh https://<your-domain>` after DNS/proxy cutover.

---

## 7. Standalone Multi-Instance CLI (`iqoqo-cli`)

For managing one or multiple iqoqo deployments (`--dir` / `-C`, `--project`) without cloning or running directly inside the source repository, use the zero-dependency `iqoqo-cli` package.

### Installation Options

1. **Verified `curl | sh` Bootstrap (recommended for servers):**

   ```bash
   curl -fsSL https://github.com/sebastiankruk/iqoqo/releases/latest/download/install_cli.sh | bash
   ```

   Supports `--version <ver>`, `--prefix <dir>` (default `~/.local`), and `--dry-run`. Always verifies the `.pyz` against `SHA256SUMS.txt` before installing.

2. **Direct `.pyz` Zipapp (Python 3.11+ only, zero dependencies):**

   ```bash
   curl -fsSLO https://github.com/sebastiankruk/iqoqo/releases/latest/download/iqoqo-1.4.4.pyz
   chmod +x iqoqo-1.4.4.pyz
   ./iqoqo-1.4.4.pyz --help
   ```

3. **Via `pipx` from the Release Wheel:**

   ```bash
   pipx install https://github.com/sebastiankruk/iqoqo/releases/latest/download/iqoqo_cli-1.4.4-py3-none-any.whl
   ```

### Multi-Instance Operations

```bash
# Provision a new instance with 0600 .env secrets
iqoqo init --dir /opt/iqoqo-prod --domain library.example.org --mode standard --non-interactive

# Run iqopresync readiness check
iqoqo presync --dir /opt/iqoqo-prod

# Manage lifecycle for isolated instances
iqoqo up --dir /opt/iqoqo-prod --project iqoqo-prod
iqoqo status --dir /opt/iqoqo-prod --project iqoqo-prod
iqoqo upgrade --dir /opt/iqoqo-prod --project iqoqo-prod
iqoqo backup --dir /opt/iqoqo-prod --project iqoqo-prod
```
