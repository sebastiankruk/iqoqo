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
| shrink-anything | Scheduled as a pre-`v1.4.0` step (not run in `v1.3.2`); dry-run on throwaway branch; exclude Flask routes, Alembic, Celery tasks, Capacitor/Android outputs |
| Hindsight | Deferred (overlaps MemPalace) |
| Decepticon | Deferred; isolated owned stack only |

## Risks / Trade-offs

- Archived history is not greppable; mitigation is `tar -xzOf` helpers documented in `docs/MEMORY.md`.
- Dropbox may re-upload the archives; do the first run at a quiet time.
- Re-mining MemPalace is slow on a 4 GB store; schedule it manually, never at session end (existing rule).
