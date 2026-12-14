## 1. ai-memory archival

- [x] 1.1 Create `scripts/archive_ai_memory.sh` (dry-run default, `--apply`, retention of current + previous version, archives non-version folders too, verify-before-delete, skip recently modified), with bash tests in `tests/` following existing script-test conventions
- [x] 1.2 Add `make ai-memory-archive` and document in `docs/MEMORY.md` (including how to read an archive with `tar -xzOf`)
- [x] 1.3 Confirm non-version folders (`agy`, `antigravity`, `gemini`, `opencode`, `agents`, `setup`, `2026`) are covered by the archiver
- [x] 1.4 Extend `scripts/sync_version.py` to invoke archival for the version leaving the retention window
- [x] 1.5 Run dry-run, review output, then `--apply` once; confirm space saved and Dropbox sync settled

## 2. MemPalace scope

- [x] 2.1 Restrict `convos_scopes` in `.iqoqo-mempalace-scope.yaml` to the current-version folder; exclude archives
- [x] 2.2 Document prune and re-mine procedure in `.agents/skills/iqoqo-mempalace/SKILL.md`; perform it manually when convenient

## 3. Graphify removal and CodeGraph

- [x] 3.1 Remove Graphify: skill `iqoqo-graphify`, `graphify-*` Makefile targets, `.opencode/plugins/graphify.ts`, `.graphifyignore`, `tests/test_iqoqo_graphify.py`, `update_graphifyignore` in `scripts/sync_version.py`, and delete `graphify-out/`
- [x] 3.2 Make `knowledge-sync` CodeGraph-only; remove Graphify rule block and references from `.agents/rules`, `.agent/rules`, skills, workflows, `docs/MEMORY.md`; update `semantic-memory-harness` spec
- [x] 3.3 Add `scripts/codegraph.sh` wrapper, update Makefile, rules, and skill docs to use it; investigate the December usage drop

## 4. Docs and trials

- [x] 4.1 Add the Fluree evaluation note to the ADR in `docs/SPARQL_EXECUTION_SERVICE.md`
- [x] 4.2 Archify trial: one diagram rendered; result recorded in `design.md` (browser gate blocked by host sandbox)
- [x] 4.3 Schedule shrink-anything dry-run as a pre-`v1.4.0` step in `.context/notes/plan/1.4.x-release-plan.md` (not executed in this change)

## 5. Verification

- [x] 5.1 `IQOQO_AI_MODE=1 make lint`, `make test`, `make validate-openspec`; confirm zero errors
