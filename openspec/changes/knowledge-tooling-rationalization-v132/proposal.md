## Why

A pre-`v1.3.2` assessment (2026-12-12) of the AI knowledge tooling found:

- `.context/ai-memory` (symlink to `~/Dropbox/iqoqo.ai-memory`) holds **1.4 GB** of per-version session transcripts. Old versions are never read by Graphify (current version only) and are already mined into MemPalace, yet they sync through Dropbox uncompressed (measured about 5x compression: `1.0.0` 174 MB to 35 MB).
- **Graphify** is rarely queried (about 45-80 calls across about 46 sessions) but produces **2.3 GB** of daily snapshot folders (`graphify-out/YYYY-MM-DD/`, about 60 of them), while mandatory "STRICT NO-GREP FIRST" rules force its use.
- **MemPalace** is useful for "why did we decide X" (about 205 searches) but occupies **6.1 GB** (`~/.mempalace`, 4 GB `chroma.sqlite3`) because its scope covers the whole `.context/ai-memory`.
- **CodeGraph** is the most-used tool (about 2,500 calls) but about 10% of calls fail or return empty, partly exit 127 (`codegraph: command not found` / `.venv/bin/codegraph` missing), contradicting the existing deterministic-path requirement. Use collapsed in December.
- Four external tools were evaluated: Fluree (not adopted), Archify and shrink-anything (trial), Hindsight and Decepticon (deferred).

## What Changes

- **Archive old ai-memory versions**: add `scripts/archive_ai_memory.sh` (dry-run default, `--apply`) that packs each version folder older than the current and previous version into `ai-memory/archive/<version>.tar.gz`, verifies with `tar -tzf`, and only then removes the source folder. Also archive **all non-version folders** (`agy`, `antigravity`, `gemini`, `opencode`, `agents`, `setup`, `2026`) under the same safety rules; only `archive/` (the output location) is exempt, and loose files stay. Add `make ai-memory-archive`. Extend `scripts/sync_version.py` so release bumps trigger archiving of the version that falls out of the retention window.
- **Slim MemPalace scope**: restrict `.iqoqo-mempalace-scope.yaml` `convos_scopes` to the current version's folder only (archives and old versions excluded), keep `openspec/specs`, `docs`, and notes; add a documented prune and re-mine procedure.
- **Graphify removal**: Graphify only produces `graph.json` and `GRAPH_REPORT.md` (no diagrams or other consumed artifacts) and is rarely queried, so it is removed: skill `iqoqo-graphify`, its Makefile targets, `.opencode/plugins/graphify.ts`, `.graphifyignore`, the Graphify rule block and references in rules/skills/workflows/docs, and the existing `graphify-out/` snapshots. `knowledge-sync` becomes CodeGraph only. (If a diagram-style use is ever identified, it would move to `knowledge-sync-full`; none exists today.)
- **CodeGraph reliability**: resolve the binary deterministically (wrapper `scripts/codegraph.sh` preferring `.venv/bin/codegraph`, then PATH), fix docs and rules to match, and investigate the December usage drop.
- **Rules cleanup**: update `.agents/rules/iqoqo-standards.md`, the three `iqoqo-*` skills, and `docs/MEMORY.md` accordingly.
- **ADR note**: add a short "Fluree evaluated, not adopted; revisit triggers" paragraph to `docs/SPARQL_EXECUTION_SERVICE.md`.
- **Trials (non-shipping, time-boxed)**: Archify on one architecture diagram vs `docs/images/architecture/`. Record the outcome in the design doc. **shrink-anything** is not run now: it is scheduled as a mandatory pre-`v1.4.0` step (entry added to `.context/notes/plan/1.4.x-release-plan.md`), dry-run on a throwaway branch. Hindsight and Decepticon are explicitly out of scope.

## Capabilities

### New Capabilities
- `knowledge-tooling-hygiene`: retention, archival, scope, and path-resolution requirements for AI knowledge tooling (ai-memory, MemPalace, Graphify, CodeGraph).

### Modified Capabilities
- `semantic-memory-harness`: Graphify removed from path-resolution and routine-sync requirements (CodeGraph only).

## Non-Goals

- Replacing `sparql-runner` with Fluree or Fuseki.
- Adopting Hindsight (overlaps MemPalace) or Decepticon (offensive tooling; only ever against an isolated stack we own, never production or CI).
- Deleting MemPalace entirely (re-evaluate after `v1.3.2`).

## Impact

- Files: `scripts/archive_ai_memory.sh` (new), `scripts/codegraph.sh` (new), `scripts/sync_version.py`, `Makefile`, `.iqoqo-mempalace-scope.yaml`, `.agents/rules/iqoqo-standards.md` and `.agent/rules/iqoqo-standards.md`, `.agents/skills/iqoqo-{codegraph,mempalace}/SKILL.md`, `.agents/skills/code-reviewer`, `.agents/skills/planning-expert`, `.agents/workflows/*`; removed: `.agents/skills/iqoqo-graphify/`, `.graphifyignore`, `.opencode/plugins/graphify.ts`, `tests/test_iqoqo_graphify.py`, `docs/MEMORY.md`, `docs/SPARQL_EXECUTION_SERVICE.md`.
- Disk: about 1 GB Dropbox, about 2 GB `graphify-out`, several GB `~/.mempalace` after re-mine.
- Risk: archived transcripts become unreadable to MemPalace re-mining (acceptable; already indexed). Graphify removal drops `graphify query/path/explain`; CodeGraph and MemPalace cover symbol and rationale questions. Mitigated by verify-before-delete and keeping the two most recent versions plain.
