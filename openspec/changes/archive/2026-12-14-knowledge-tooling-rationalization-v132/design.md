## Context

See `proposal.md`. `.context/ai-memory` is a symlink into Dropbox, untracked by git (`.gitignore:59`). Consumers: Graphify `scan_context.py` (current version only), MemPalace `run_mine.py` / `scan_scope.py` (whole `.context/ai-memory` via `convos_scopes`), `scripts/sync_agy_memory.sh` (writes only the current version), `scripts/sync_version.py` (adds old version to `.graphifyignore`).

## Decisions

1. **tar.gz per version, not per file.** One solid archive per version gives the best ratio and one Dropbox object instead of hundreds. `zstd -19` is better but adds a dependency; gzip is available everywhere. Output: `ai-memory/archive/<version>.tar.gz` (the existing `archive/` folder holds legacy notes; archives go in a `versions/` subfolder: `ai-memory/archive/versions/<version>.tar.gz`).
2. **Retention window**: current and previous version stay plain (anything newer than current also stays). Older versions **and every non-version folder** (`agy`, `antigravity`, `gemini`, `opencode`, `agents`, `setup`, `2026`) are archived as `archive/versions/<name>.tar.gz`; `archive/` itself is exempt. The 24 h mtime guard protects folders with active writers. Loose files are untouched. A re-run for a name that already has an archive merges nothing: it writes `<name>-<timestamp>.tar.gz` instead of overwriting.
3. **Safety**: dry-run by default; `--apply` required. For each folder: create archive to a temp name, `tar -tzf` verify, compare file count, `mv` into place, and only then remove the source. Never touch a version that has been modified in the last 24 h. Abort on any failure for that folder; continue with others.
4. **Indexers**: MemPalace scope changes to the current-version folder only, so compressed versions are never visited. Old content stays in the palace until the next intentional prune and re-mine.
5. **Graphify: remove.** It emits only `graph.json` + `GRAPH_REPORT.md`; there is no diagram/HTML output consumed elsewhere (no `knowledge-sync-full` home is needed). Usage is rare (about 45-80 calls) while it costs 2.3 GB and a mandatory-rule burden. Delete skill, scripts, tests, Makefile targets (`graphify-*`), opencode plugin, `.graphifyignore`, rule block, `graphify-out/`; keep `graphify-out` in `.gitignore`/`.dockerignore` for one release as harmless. `knowledge-sync` runs CodeGraph only; `scripts/sync_version.py` drops `update_graphifyignore`.
6. **CodeGraph**: add `scripts/codegraph.sh` wrapper (`.venv/bin/codegraph` then `codegraph` on PATH, clear error otherwise) and point docs, rules and Makefile at it.
7. **Trials** are recorded here only; no dependency added to the repo unless a follow-up change adopts them.

## Evaluation Record (2026-12-12)

| Candidate | Decision |
|---|---|
| Fluree | Not adopted; second datastore and sync cost. Revisit if snapshot serialisation becomes a bottleneck or time-travel/SHACL becomes a product feature. Spike with `scripts/benchmark_graph_backends.py`. |
| Archify | Trial run 2026-12-14 (installed project-local in `.agents/skills/archify`): condensed container topology (11 components) rendered to a 946 KB standalone HTML; schema/validate/deliver gates passed. The real-browser gate could not run: Chromium has no usable sandbox on this host (AppArmor userns restriction) and the sandbox opt-out was deliberately not used. Verdict: promising for interactive diagrams, but it duplicates the 12 hand-tuned SVGs in `docs/images/architecture/` and each output is about 1 MB; no adoption without a follow-up change. Re-run the browser gate on a host/CI with a working sandbox. |
| shrink-anything | Dry-run executed `2026-12-15` on `chore/pre-140-shrink-dryrun` (see `## shrink-anything Dry-Run Findings (2026-12-15)` below); no cuts applied yet pending review. |
| Hindsight | Deferred (overlaps MemPalace) |
| Decepticon | Deferred; isolated owned stack only |

## Risks / Trade-offs

- Archived history is not greppable; mitigation is `tar -xzOf` helpers documented in `docs/MEMORY.md`.
- Dropbox may re-upload the archives; do the first run at a quiet time.
- Re-mining MemPalace is slow on a 4 GB store; schedule it manually, never at session end (existing rule).

## shrink-anything Dry-Run Findings (2026-12-15)

- **Branch & Tooling:** `chore/pre-140-shrink-dryrun`, `shrink-anything v0.5.5` (`scan --app --all --json`), `ruff check app/ scripts/ --select F401,F841` (0 issues). `knip v6.56.0` crashed on this host (`exit 132`, `Illegal instruction`).
- **Exclusions applied:** `app/api/**`, `migrations/**`, `app/core/tasks.py`, `app/core/federation_tasks.py`, `app/core/celery_app.py`, `app/core/scheduler.py`, `frontend/android/**`, `frontend/ios/**`, `frontend/out/**`, `frontend/.next/**`.
- **Corpus scanned:** 1,196 files (594 TS, 563 Python, 31 Shell, 4 JS, 3 Java, 1 Swift), 320,891 lines (225,631 code lines), 165 dependencies, 93 assets (48.3 MB).
- **Summary:** 23 safe code candidates (447 lines), 10 safe unused npm dependencies, 13 risky code/dep candidates (125 lines + 1 dep), 11 code duplicate groups (182 lines reclaimable), 8 asset duplicate groups (174.9 KB).

### Safe Code Candidates (Top & Verified via CodeGraph `callers`)
- `_stream_jsonld_legacy` (`app/core/export_service.py:226`, 137L) — 0 callers in CodeGraph
- `useInfiniteCollection` (`frontend/lib/api/infinite-hooks.ts:40`, 42L) — 0 callers in CodeGraph
- `apply_corner_watermark_bytes` (`app/utils/llm_covers.py:507`, 40L) — 0 callers in CodeGraph
- `email_verification_failed` (`app/core/account_mail.py:95`, 31L) — 0 callers in CodeGraph
- Other safe code candidates (19 items, 197L total): `fetchWithAuth` (`frontend/lib/api/server-client.ts:26`, 25L), `useDeleteRoadmap` (`frontend/lib/api/hooks/roadmap.ts:107`, 21L), `followRemoteActor` / `lookupRemoteActor` (`frontend/lib/api/federation.ts:222,206`, 30L), `IsbnDbAttribution` (`frontend/components/ui/bibliographic-attribution.tsx:110`, 16L), `useIsbnLookup` / `useIsbnSearch` (`frontend/lib/api/hooks/catalog.ts:814,974`, 28L), `showSplashScreen` (`frontend/lib/capacitor/splash.ts:39`, 16L), `useBoardgameMechanics` (`frontend/lib/api/boardgame.ts:37`, 14L), `useFederationKeyFingerprint` (`frontend/lib/api/hooks/federation.ts:93`, 10L), `_outerjoin_items` / `_apply_joins` (`app/core/data_manager.py:1502,1497`, 14L), `useWishlistItem` (`frontend/lib/api/wishlist.ts:97`, 9L), `_lookup_biblioteka_narodowa` (`app/utils/isbn.py:703`, 4L), `clear_registered_secrets` (`app/core/log_redaction.py:117`, 3L), `compute_bytes_digest` / `MAX_RESULT_BYTES` (`app/services/sparql/protocol.py:124,32`, 4L), `LOAN_REQUEST_STATUSES` (`app/db/lending.py:43`, 2L), `DEFAULT_CONNECT_TIMEOUT` (`scripts/provision_rum_token.py:66`, 1L).

### Safe Unused Dependencies (10)
- `frontend/package.json`: `@hookform/resolvers`, `react-hook-form`, `@opentelemetry/api`, `@opentelemetry/api-logs`, `@opentelemetry/sdk-logs`, `@opentelemetry/sdk-metrics`, `@radix-ui/react-label`, `@radix-ui/react-separator`, `@radix-ui/react-tabs`.
- `package.json` (root): `markdown-it`.

### Needs Review / Likely False Positives (13)
- React ErrorBoundary lifecycle methods (`getDerivedStateFromError`, `componentDidCatch` in `frontend/components/scanner/error-boundary.tsx`), urllib3 pool overrides (`_new_conn`, `get_connection` in `app/utils/http_client.py`), `isAllowedHost` (`frontend/app/api/auth-exchange/route.ts`), `testcontainers` (`requirements.txt`, used by PG integration tests), `FrbrImpactPreview` (`frontend/types/frbr.ts`), and public service methods (`batch_ingest_manifestations`, `upload_bytes`, `object_exists`, `is_outstanding`, `add_other_issue`, `remaining_seconds`).

### Duplicates (11 code groups, 8 asset groups)
- **Code:** `normalizeAuthors` (4 copies, 10L each across `expression-detail-client`, `item-header`, `manifestation-detail-client`, `work-detail-client`), `InputField` (2 copies, 23L in `item-editor.tsx` & `work-editor.tsx`), `isbn10_to_isbn13` / `normalize_to_isbn13` (`scripts/etl/reconcile.py` & `scripts/etl_frbr_strict.py`), `getFormatIcon`, `SharedCollectionItem`/`SharedCollectionData`, `getCookieHeader`, `find_mempalace`, `try_add_node`, `getFormatLabel`.
- **Assets:** 7 architecture SVGs mirrored between `docs/images/architecture/` and `frontend/public/images/help/` (expected for `/help` static serving), plus `icon.svg` in 3 frontend paths (`app/`, `assets/`, `icons/`).
