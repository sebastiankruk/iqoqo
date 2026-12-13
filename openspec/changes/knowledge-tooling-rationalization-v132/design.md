## Context

See `proposal.md`. `.context/ai-memory` is a symlink into Dropbox, untracked by git (`.gitignore:59`). Consumers: Graphify `scan_context.py` (current version only), MemPalace `run_mine.py` / `scan_scope.py` (whole `.context/ai-memory` via `convos_scopes`), `scripts/sync_agy_memory.sh` (writes only the current version), `scripts/sync_version.py` (adds old version to `.graphifyignore`).

## Decisions

1. **tar.gz per version, not per file.** One solid archive per version gives the best ratio and one Dropbox object instead of hundreds. `zstd -19` is better but adds a dependency; gzip is available everywhere. Output: `ai-memory/archive/<version>.tar.gz` (the existing `archive/` folder holds legacy notes; archives go in a `versions/` subfolder: `ai-memory/archive/versions/<version>.tar.gz`).
2. **Retention window**: current and previous version stay plain. Older versions, plus bulk unversioned folders confirmed unused (`agy` after checking its writer), get archived. Small folders (`setup`, `agents`) are left alone.
3. **Safety**: dry-run by default; `--apply` required. For each folder: create archive to a temp name, `tar -tzf` verify, compare file count, `mv` into place, and only then remove the source. Never touch a version that has been modified in the last 24 h. Abort on any failure for that folder; continue with others.
4. **Indexers**: MemPalace scope changes to the current-version folder only, so compressed versions are never visited. Old content stays in the palace until the next intentional prune and re-mine. Graphify needs no change (current version only).
5. **Graphify**: stop creating dated snapshot dirs; prune existing ones after confirming `graphify-out/graph.json` is current. Opt-in only; remove the strict rule. Re-evaluate after `v1.3.2` using query counts.
6. **CodeGraph**: add `scripts/codegraph.sh` wrapper (`.venv/bin/codegraph` then `codegraph` on PATH, clear error otherwise) and point docs, rules and Makefile at it.
7. **Trials** are recorded here only; no dependency added to the repo unless a follow-up change adopts them.

## Evaluation Record (2026-12-12)

| Candidate | Decision |
|---|---|
| Fluree | Not adopted; second datastore and sync cost. Revisit if snapshot serialisation becomes a bottleneck or time-travel/SHACL becomes a product feature. Spike with `scripts/benchmark_graph_backends.py`. |
| Archify | Trial on one diagram |
| shrink-anything | Dry-run trial on branch; exclude Flask routes, Alembic, Celery tasks, Capacitor/Android outputs |
| Hindsight | Deferred (overlaps MemPalace) |
| Decepticon | Deferred; isolated owned stack only |

## Risks / Trade-offs

- Archived history is not greppable; mitigation is `tar -xzOf` helpers documented in `docs/MEMORY.md`.
- Dropbox may re-upload the archives; do the first run at a quiet time.
- Re-mining MemPalace is slow on a 4 GB store; schedule it manually, never at session end (existing rule).
