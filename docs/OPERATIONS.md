# 🛠️ Operations Runbook

This runbook covers day-to-day operational procedures for iqoqo, focusing on FRBR data integrity, ontology synchronization, and maintenance tasks introduced in v0.8.0.

## FRBR Integrity Audit

### `make audit-frbr`

Runs `scripts/audit_frbr_integrity.py` to check the structural integrity of the FRBR hierarchy.

### Usage

```bash
# Local development
make audit-frbr

# With JSON output and verbose logging
make audit-frbr ARGS="--json --verbose"

# Production (inside Docker container)
make audit-frbr USE_DOCKER=true

# Production with JSON output
make audit-frbr USE_DOCKER=true ARGS="--json --verbose"
```

### What It Checks

The audit script validates:

1. **Orphan Entities** — Expressions without a parent Work, Manifestations without a parent Expression, Items without a parent Manifestation.
2. **Dangling References** — Foreign key references to non-existent parent entities.
3. **ISBN Uniqueness** — Duplicate ISBN-13 values across Manifestations.
4. **Empty Works** — Works with no Expressions (dead-end hierarchy).
5. **Empty Expressions** — Expressions with no Manifestations.
6. **Column-Meta Drift** — Discrepancies between relational columns (`isbn13`, `publisher`, `format_type`) and their JSONB `meta` counterparts.

### Interpreting Output

**Standard output:**

```text
=== FRBR Integrity Audit ===
Works:           1,247
Expressions:     2,891
Manifestations:  4,562
Items:           6,789

✅ All Expressions have valid Work references
✅ All Manifestations have valid Expression references
✅ All Items have valid Manifestation references
⚠️  3 Works have no Expressions (orphan works)
⚠️  12 duplicate ISBN-13 values found
✅ Column-meta drift: 0 discrepancies
```

**JSON output (`--json`):**

```json
{
  "summary": {
    "works": 1247,
    "expressions": 2891,
    "manifestations": 4562,
    "items": 6789
  },
  "issues": [
    {
      "type": "orphan_works",
      "count": 3,
      "severity": "warning",
      "entity_ids": [42, 107, 891]
    },
    {
      "type": "duplicate_isbn",
      "count": 12,
      "severity": "warning",
      "details": [{"isbn": "9780123456789", "ids": [101, 202]}]
    }
  ],
  "status": "warnings"
}
```

### When to Run

- **After data imports:** Verify imported data maintains FRBR integrity.
- **After migrations:** Confirm schema changes didn't break relationships.
- **Scheduled (weekly):** Add to cron for ongoing monitoring.
- **Before ETL cleanup:** Establish a baseline before running destructive operations.

---

## FRBR ETL Cleanup

### `make etl-frbr`

Runs `scripts/etl_frbr_strict.py` to perform idempotent cleanup of the FRBR data hierarchy.

### Usage

```bash
# Local development — preview changes
make etl-frbr ARGS="--dry-run --verbose"

# Local development — apply changes
make etl-frbr ARGS="--verbose"

# Production (inside Docker container)
make etl-frbr USE_DOCKER=true

# Production with dry-run
make etl-frbr USE_DOCKER=true ARGS="--dry-run --verbose"
```

### Safe vs Strict Modes

The ETL system provides two cleanup scripts:

| Script                       | Mode    | Description                                                             |
| ---------------------------- | ------- | ----------------------------------------------------------------------- |
| `scripts/etl_frbr_strict.py` | Strict  | Removes orphan entities, deduplicates ISBNs, prunes empty hierarchies   |
| `scripts/etl_frbr_safe.py`   | Safe    | Non-destructive — only reports issues, never deletes                    |

> **Note:** `make etl-frbr` runs the **strict** mode. Use `scripts/etl_frbr_safe.py` directly for safe/audit-only mode.

### What Strict Mode Does

1. **Remove Orphan Works** — Deletes Works with zero Expressions (after verifying no Items reference them).
2. **Remove Orphan Expressions** — Deletes Expressions with zero Manifestations.
3. **Deduplicate ISBNs** — For duplicate ISBN-13 values, keeps the most recently updated Manifestation and NULLs out the duplicates.
4. **Prune Empty Meta** — Removes empty JSONB `meta` dictionaries (`{}`) to reduce storage.
5. **Normalize NULL Formats** — Sets consistent NULL values for missing format data.

### Safety Precautions

- **Always dry-run first:** `make etl-frbr ARGS="--dry-run --verbose"` shows what would change without modifying data.
- **Backup before applying:** Run `make db-export` before executing without `--dry-run`.
- **Idempotent:** Running the ETL multiple times produces the same result — safe to re-run.
- **Transactional:** All changes are wrapped in database transactions; failures roll back completely.

### Example Workflow

```bash
# 1. Audit first
make audit-frbr ARGS="--json"

# 2. Preview ETL changes
make etl-frbr ARGS="--dry-run --verbose"

# 3. Backup
make db-export

# 4. Apply ETL
make etl-frbr USE_DOCKER=true ARGS="--verbose"

# 5. Verify
make audit-frbr ARGS="--json"
```

---

## Ontology Synchronization

### `make sync-ontology`

Runs `scripts/sync_ontology.py` to verify that the OWL ontology (`docs/ontology/iqoqo.ttl`) and SHACL shapes (`docs/ontology/iqoqo-shapes.ttl`) are synchronized with the current database schema.

### Usage

```bash
# Check mode (CI-friendly, exits non-zero on drift)
make sync-ontology ARGS="--check"

# Verbose check
make sync-ontology ARGS="--check --verbose"

# Production
make sync-ontology USE_DOCKER=true ARGS="--check"

# Sync mode (updates ontology to match schema)
make sync-ontology
```

### What It Checks

1. **Class Coverage** — Every database model (Work, Expression, Manifestation, Item, etc.) has a corresponding OWL class.
2. **Property Coverage** — Every relational column has a corresponding OWL object or data property.
3. **SHACL Shape Alignment** — SHACL constraint shapes match database constraints (NOT NULL, UNIQUE, CHECK).
4. **Namespace Consistency** — All namespace prefixes are correctly bound and used.

### CI Integration

Use `--check` mode in CI pipelines to catch ontology drift:

```yaml
# Example GitHub Actions step
- name: Verify ontology sync
  run: make sync-ontology ARGS="--check"
```

If the check fails, the ontology needs to be updated to reflect recent schema changes.

### When to Run

- **After schema changes:** Any time you add/modify database models or columns.
- **Before releases:** Verify ontology is current.
- **CI pipeline:** Automated check on every pull request.

---

## Linked Open Data Reconciliation (`v0.8.2`–`v1.3.0`)

### What it does

`app/core/lod_linking_service.py` links catalog entities to external
authorities via background Celery ETL and manual curator actions. Automated
reconciliation queries three core authorities (**DBpedia**, **GeoNames** when
`GEONAMES_USERNAME` is set, and **WordNet**), while manual linking
(`GET`/`POST`/`DELETE /api/semantic-links`, `C166`) supports **9 authorities**
(`dbpedia`, `wikidata`, `viaf`, `musicbrainz`, `discogs`, `geonames`, `wordnet`,
`opencollections`, plus `custom_url` for `"Simple URL"` web references) across all
four FRBR tiers (`work`, `expression`, `manifestation`, `contributor`).

- **Context-Aware Disambiguation (`C172`):** `DBpediaClient.resolve_person()`
  uses contributor role, work title, and media-category context
  (`compute_person_composite_score`) with context-partitioned cache keys and
  non-creative subclass rejection (`dbo:Athlete`, `dbo:Politician`, etc.) so
  homonymous names do not mislink onto unrelated public figures.
- **Stale Task Recovery (`C172`):** Batch LOD runs record dispatch timestamps
  and per-item heartbeats in Valkey (`lod:active_task_meta:<task_id>`). When a
  queued `PENDING` or stalled `PROGRESS` task times out,
  `detect_and_expire_stale_lod_task` transitions it to `"stale_expired"`
  (`stale_reason`: `pending_timeout`, `heartbeat_timeout`, or
  `task_not_found_expired`), unblocks new scans, and exposes `"Reset / Cancel"`
  (`POST /api/v1/admin/lod/cancel`) in `/admin/lod`.

Results are stored as `SemanticLink` rows and surfaced in the
**Linked Open Data** panel on Work/Expression/Manifestation/Item detail pages and
the **LOD Reconciliation** dashboard at `/admin/lod`.

### Configuration

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `ENABLE_LOD_LINKING` | `true` | Master switch for entity linking |
| `GEONAMES_USERNAME` | unset | Enables GeoNames authority lookups |

With `ENABLE_LOD_LINKING=false`, linking is skipped entirely and existing
`SemanticLink` rows are left untouched — disabling the feature never destroys
data.

### Permissions

| Action | Permission |
| ------ | ---------- |
| View semantic links | Any authenticated user |
| Trigger relink, add or delete a link | `write:metadata` (blocked when `FEDERATION_HEAD_MODE=true`) |

Both automated relink (`POST /api/manifestations/<id>/semantic-links/relink`)
and manual link mutations (`POST /api/semantic-links`,
`DELETE /api/semantic-links/<id>`) require `write:metadata` and enforce
`http://`/`https://` + `is_safe_url()` SSRF validation.

### Operational notes

- **A relink is safe to repeat.** It is idempotent per entity — re-running
  refreshes links rather than duplicating them.
- **Rate limiting is deliberate.** A scan over a large catalog is queued work,
  not a synchronous request; expect the dashboard to report `pending` rather than
  completing instantly.
- **GeoNames silently no-ops** without a username. That is not an error; the
  other two authorities still link.

### FRBR Cross-Tier Metadata Drift Cleanup (`scripts/clean_frbr_meta_drift.py`, `C170`)

Legacy records may contain cross-tier keys inside JSONB `meta` (such as
`publisher` on `Work.meta` or `Authors`, `mechanics`, `work_kind`, `issn` on
`Manifestation.meta`). Use the idempotent keyset-paginated cleanup CLI:

```bash
# Dry-run audit (no database writes)
.venv/bin/python scripts/clean_frbr_meta_drift.py --dry-run

# Apply cleanup in bounded keyset batches (prompts for DB name in production)
.venv/bin/python scripts/clean_frbr_meta_drift.py --apply --batch-size 500
```

---

## Troubleshooting FRBR Integrity Issues

### Orphan Works (Works Without Expressions)

**Symptom:** Audit reports "N Works have no Expressions."

**Cause:** Usually caused by incomplete data imports or manual database edits.

**Resolution:**

```bash
# Option 1: Remove orphan works (if they have no useful data)
make etl-frbr ARGS="--verbose"

# Option 2: Investigate specific orphans
docker compose exec db psql -U iqoqo -c "
  SELECT w.id, w.title, w.meta->>'authors' AS authors
  FROM catalog.works w
  LEFT JOIN catalog.expressions e ON e.work_id = w.id
  WHERE e.id IS NULL;
"
```

### Duplicate ISBN-13 Values

**Symptom:** Audit reports "N duplicate ISBN-13 values found."

**Cause:** Multiple manifestations imported with the same ISBN (e.g., different printings sharing an ISBN).

**Resolution:**

```bash
# View duplicates
docker compose exec db psql -U iqoqo -c "
  SELECT isbn13, COUNT(*) AS count, array_agg(id) AS manifestation_ids
  FROM catalog.manifestations
  WHERE isbn13 IS NOT NULL
  GROUP BY isbn13
  HAVING COUNT(*) > 1
  ORDER BY count DESC;
"

# ETL strict mode will deduplicate (keeps most recent)
make etl-frbr ARGS="--dry-run --verbose"  # Preview first
make etl-frbr ARGS="--verbose"            # Apply
```

### Column-Meta Drift

**Symptom:** Audit reports "N column-meta drift discrepancies."

**Cause:** Relational columns (`isbn13`, `publisher`, `format_type`) don't match their JSONB `meta` counterparts. This can happen if data was updated through one path but not the other.

**Resolution:**

```bash
# View drift details
docker compose exec db psql -U iqoqo -c "
  SELECT id, isbn13 AS col_isbn, meta->>'isbn13' AS meta_isbn
  FROM catalog.manifestations
  WHERE isbn13 IS DISTINCT FROM meta->>'isbn13'
  LIMIT 20;
"

# The ETL process reconciles drift automatically
make etl-frbr ARGS="--verbose"
```

### SPARQL Query Timeouts

**Symptom:** SPARQL queries return HTTP 504 (Gateway Timeout).

**Cause:** Complex queries on large collections exceeding the 15-second timeout.

**Resolution:**

1. **Simplify the query:** Add `LIMIT` clauses, reduce `FILTER` complexity.
2. **Reduce graph size:** The SPARQL endpoint materializes up to 5,000 items. Large collections may produce complex graphs.
3. **Check concurrency:** If 4 queries are already running, new queries wait. Check server logs for concurrency limit rejections.

```bash
# Check server logs for SPARQL issues
docker compose logs web | grep "SPARQL"
```

### Container Mount Permission Errors (PermissionError: [Errno 13])

**Symptom:**
Application containers fail to start or logs show `PermissionError: [Errno 13] Permission denied` during cover downloads, camera uploads, or database exports:

```text
ERROR: Storage volume writability verification failed.
       Container user: appuser (UID: 10001, GID: 10001)
       The following mount paths are not writable:
         - app/static/covers
         - exports
```

**Cause:**
Backend services run as unprivileged `appuser` (UID 10001, GID 10001). When host bind mounts (`./app/static/covers`, `./app/static/gallery`, `./app/static/uploads/raw_covers`, `./app/static/feedback_screenshots`, `./exports`, `./data`, `./data/keys`, `./data/federation_keys`) are created with default host permissions (`0755` owned by UID 1000 or `root`), the container user cannot create or modify files.

**Diagnostic:**
Run `make status` to inspect active container mount permissions:

```bash
make status
# or for preview/production stacks:
make status preview
make status prod
```

Look for `Mount permissions` under the `Covers` section.

**Resolution:**

1. **Automated Fix (POSIX ACLs on Linux, root `chown` when run as root):**
   Install the `acl` package on non-root Linux hosts so least-privilege POSIX ACLs can be applied, then run the Makefile target (delegates to `scripts/ensure_mount_perms.sh`):

   ```bash
   # Debian/Ubuntu (recommended for non-root Linux hosts):
   sudo apt-get update && sudo apt-get install -y acl

   make ensure-mount-perms
   ```

   This grants `u:10001:rwx` (plus default ACLs for the host user and UID `10001`, and `m::rwx` after base `chmod`) on host-owned writable directories, leaves directories already owned by UID `10001` untouched, and preserves `data/keys` and `data/federation_keys` isolation. When `setfacl` is unavailable (e.g., macOS or minimal Linux), it warns on Linux and falls back to sticky `1777` on host-owned writable directories.

2. **Manual Host Remediation (Third-Party-Owned Directories):**
   If `make ensure-mount-perms` reports a directory owned by a third-party UID (e.g., `root` or `nobody`) that lacks write access for UID `10001`, reclaim ownership as your host user and re-run `make ensure-mount-perms` (or apply `setfacl` directly):

   ```bash
   sudo chown -R "$(id -un):$(id -gn)" app/static/feedback_screenshots
   make ensure-mount-perms

   # Or grant POSIX ACLs directly on specific host-owned paths (no chmod -R a+rwX;
   # omit -R on data/ so data/keys and data/federation_keys stay isolated at 0700/0600):
   setfacl -m u:10001:rwx,d:u:10001:rwx,d:u:"$(id -u)":rwx,m::rwx \
     app/static/covers app/static/gallery app/static/uploads/raw_covers \
     app/static/feedback_screenshots exports data
   ```

3. **Restart Containers:**
   After adjusting permissions, restart the application services:

   ```bash
   docker compose restart web worker
   ```

---

## Backup and Recovery Procedures

### Legacy external cover backfill

After deploying the backend fix to an isolated preview stack, use the
operator-invoked backfill to copy existing allowlisted legacy cover sources to
the local covers directory. The command is read-only by default. It uses the
standard image validation/optimization pipeline and SSRF-safe downloader, and
does not invoke provider fallbacks or LLM generation.

1. Verify the preview stack is using the intended **cloned preview database**
   and that its clone/backup is complete. Do not point this operation at the
   production database. Run the command from that deployed preview stack's
   compose directory/environment; the script reports the database identity
   selected by the container's active configuration.
2. Run a dry-run in the deployed preview `web` container. It prints a
   credential-free database target, candidate IDs, and aggregate counts, but
   does not change rows or download covers:

   ```bash
   docker compose -p iqoqo-preview exec web python scripts/backfill_legacy_covers.py
   ```

3. Confirm the printed target exactly matches the approved cloned preview
   database. Apply only after the dry-run is reviewed, supplying that exact
   credential-free target identity:

   ```bash
   docker compose -p iqoqo-preview exec web python scripts/backfill_legacy_covers.py \
     --apply \
     --confirm-target 'postgresql://<cloned-preview-db-host>:5432/<cloned-preview-db-name>'
   ```

   Substitute the sanitized target shown by the dry-run. This confirmation is
   only a credential-free host/database identity; never put a connection URL,
   username, password, signed cover URL, or other secret in command arguments.
   `--limit N` can cap a dry-run or a deliberately bounded apply; omit it for a
   full pass after reviewing the dry-run. Apply mode requires an explicit
   `--apply` and target confirmation. Rows already carrying a
   ready local cover are skipped, unsupported hosts are left untouched, and
   repeated runs are idempotent for completed rows. The final output reports
   candidate, eligible, skipped, processed, and failed counts without printing
   full source URLs.

---

### Pre-Maintenance Backup & Cold Archive

Always back up PostgreSQL and assets before running ETL or schema operations. Multi-tier daily sync (`make backup-run`), native S3 Glacier cold archive (`make archive-run`), key directory preservation (`data/keys/`), and `scripts/restore.sh` are documented canonically in **[BACKUPS.md](BACKUPS.md)**.

### Preview Reconciliation, Cross-Media Links & AI Cover Repair

- **`make preview-reconcile`**: Safely re-encrypts cloned preview `InstanceSettings` after production DB snapshot sync using `--dotenv-stdin`, preserves `APP_VERSION`, and resets OpenObserve RUM auth.
- **`make reconcile-cross-media`**: Reconciles cross-media `WorkRelation` candidates (`scripts/reconcile_cross_media.py`).
- **`make fix-ai-covers`**: Verifies and repairs AI cover bindings against Manifestation rows (`scripts/verify_ai_cover_bindings.py`).

---

## Routine Maintenance Checklist

### Daily

- [ ] Check application health: `curl http://localhost:8000/api/health`
- [ ] Review error logs: `docker compose logs --since=24h web | grep ERROR`
- [ ] Verify backup freshness: `make backup-check remote=<name>`

### Weekly

- [ ] Run FRBR integrity audit: `make audit-frbr USE_DOCKER=true ARGS="--json"`
- [ ] Check SPARQL endpoint: Test a simple query with authentication
- [ ] Review disk usage: `df -h` and `docker system df`

### Monthly

- [ ] Run ETL cleanup (after backup): `make etl-frbr USE_DOCKER=true`
- [ ] Verify ontology sync: `make sync-ontology USE_DOCKER=true ARGS="--check"`
- [ ] Update Python dependencies: `pip install -r requirements.txt --upgrade`
- [ ] Review and rotate logs

### Quarterly

- [ ] Full disaster recovery test: Restore from backup to a staging environment
- [ ] Review and update SHACL shapes if schema changed
- [ ] Audit user permissions and roles
- [ ] Review and update `shared/format_mappings.yaml`

---

## Federation Operations & Verification

### Paired Federation Preview Stack
To run and verify live server-to-server ActivityPub handshakes between two independent instances:

```bash
# Launch paired preview stack (Primary at port 8000, Peer at port 3001)
FEDERATION_PAIR=1 make preview-up

# Verify preflight discovery and social federation
bash scripts/verify_federation_preview.sh

# Run end-to-end dual-origin Playwright tests
make test-e2e-federation

# Tear down paired preview stack
make preview-down
```

### GeoNames Offline Database Initialization
To synchronize the local SQLite cities gazetteer (`cities15000`) for credential-free, sub-millisecond geographic resolutions:

```bash
python scripts/init_geonames_db.py
```

---

## Next.js Runtime & Proxy Architecture

### Node.js Runtime vs Deprecated Edge Runtime

In Next.js 16+, the Edge Runtime is deprecated for middleware and route execution in favor of the standard Node.js runtime.

- **Routing Proxy (`frontend/proxy.ts`):** iqoqo uses the Next.js 16 `proxy.ts` convention for page-level authentication routing and redirects. Per Next.js 16 specifications, `proxy.ts` automatically executes within the Node.js runtime, and explicit `runtime = 'nodejs'` segment declarations are disallowed by the compiler.
- **Route Handlers and Metadata:** All route handlers, API routes, and dynamic image generators execute under the Node.js runtime without deprecated `export const runtime = 'edge'` declarations.
- **Proxy Timeout:** Extended proxy timeouts (`proxyTimeout: 120_000` and `proxyClientMaxBodySize: "60mb"` in `frontend/next.config.ts`) remain active for SPARQL queries and batch uploads.
- **Build Verification:** Running `npm run build` in `frontend/` produces a clean build with zero Edge Runtime deprecation warnings.

---

## LLM & Vision Execution Telemetry Audit (`v1.1.0+`)

Because iqoqo's vision extraction (`gemini` -> `ollama` -> `tesseract`) and AI cover generation pipelines automatically fall through on missing permissions, `ALLOW_LLM=false`, or backend errors, checking `.env` configuration does not prove which engine actually ran.

Query the authoritative `inventory.llm_telemetry` table via `scripts/llm_usage_report.py`:

```bash
# Inside a local dev venv or running container (last 24 hours)
python scripts/llm_usage_report.py --hours 24

# Directly from host against a deployed Docker stack (dev, preview, or prod)
python scripts/llm_usage_report.py --docker preview --hours 24

# Filter to cover vision extraction only and show last 50 executions
python scripts/llm_usage_report.py --docker prod --operation metadata_extraction --limit 50
```

Exit codes: `0` report printed, `1` no rows in window, `2` database/container unavailable.

---

## Status Check & Environment Classification (`make status`)

`scripts/iqoqo-status.sh` classifies every variable in `.env.example` using `.env.status-classes`. By default, `make status` surfaces only `Configured` counts and `Missing (required)` warnings; pass `--all-env` / `--verbose` (or `make status ARGS=--all-env`) to expand `Defaulted`, `Optional`, `Internal`, and `Empty` lists:

- **`Missing (required)` (warning):** Core database credentials (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`), security/auth keys (`SECRET_KEY`, `JWT_SECRET_KEY`, `AUTH_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SPARQL_SERVICE_SECRET`), `REDIS_URL`, and the single canonical instance origin (`BASE_URL`) that must be configured in `.env` or `InstanceSettings`.
- **`Defaulted` (info, `--all-env` only):** Variables that have safe defaults in application code or `docker-compose.yml` (`DATABASE_URL` derived from `POSTGRES_*`, `NEXT_PUBLIC_FRONTEND_URL` and `PUBLIC_APP_URL` derived from `BASE_URL`, `APP_PORT`, `BACKUP_*`, `S3_*`, `FEDERATION_HEAD_MODE`, `OTEL_EXPORTER_OTLP_PROTOCOL`, etc.).
- **`Optional` (info, `--all-env` only):** Feature-specific integrations and OAuth providers (including optional AI cover/dedupe keys).
- **`Internal` (info, `--all-env` only):** Dev/test flags (`TESTING`, `E2E_RESET_SECRET`, `IQOQO_AI_MODE`, `ALLOW_PROD_*`) and runtime-injected tokens (`OPENOBSERVE_RUM_CLIENT_TOKEN`, probed directly from the running `frontend` container under Observability Stack).
- **Valkey Broker & Cache:** `scripts/iqoqo-status.sh` probes the `redis` container via `valkey-cli ping` and reports active Valkey 8 health.
- **OTel Collector Protocol & Export Health:** Verifies `OTEL_EXPORTER_OTLP_PROTOCOL` alignment (`http/protobuf` for `:4318`) and inspects collector logs; transient export errors during the first `OTEL_EXPORT_GRACE_SECONDS` (default `60s`) of collector startup are reported as `info`, while sustained failures or protocol mismatches after the grace window fail the check.
- **Recent 5xx errors:** `0` passes, `1–10` reports `info` (below warn threshold), and `> 10` reports a warning.

---

## 📚 Further Reading

- **[Cloudflare WAF & AI Crawl Control Rules](../deploy/cloudflare-semantic-federation-rules.md)** — Edge proxy rules for ActivityPub, Semantic Web, and AI-readable `/share/*` feeds
- **[Deployment Directory Contract](DEPLOYMENT.md)** — Source-free deployment layout, mount guards, and Cloudflare checklist
- **[Semantic Web Guide](SEMANTIC_WEB.md)** — SPARQL queries and Linked Data endpoints
- **[Architecture Guide](ARCHITECTURE.md)** — System architecture and data model
- **[Archived Upgrade Guide (v0.8.0)](archive/UPGRADE_0.8.0.md)** — Historical version migration procedures
- **[API Reference](API.md)** — Endpoint documentation
- **[iqoqo Ontology](ontology/iqoqo.ttl)** — OWL ontology file
- **[SHACL Shapes](ontology/iqoqo-shapes.ttl)** — Constraint validation shapes
