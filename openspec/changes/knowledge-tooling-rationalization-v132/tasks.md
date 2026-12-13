## 1. ai-memory archival

- [ ] 1.1 Create `scripts/archive_ai_memory.sh` (dry-run default, `--apply`, retention of current + previous version, verify-before-delete, skip recently modified), with bash tests in `tests/` following existing script-test conventions
- [ ] 1.2 Add `make ai-memory-archive` and document in `docs/MEMORY.md` (including how to read an archive with `tar -xzOf`)
- [ ] 1.3 Determine what writes `ai-memory/agy` and decide archive vs leave
- [ ] 1.4 Extend `scripts/sync_version.py` to invoke archival for the version leaving the retention window
- [ ] 1.5 Run dry-run, review output, then `--apply` once; confirm space saved and Dropbox sync settled

## 2. MemPalace scope

- [ ] 2.1 Restrict `convos_scopes` in `.iqoqo-mempalace-scope.yaml` to the current-version folder; exclude archives
- [ ] 2.2 Document prune and re-mine procedure in `.agents/skills/iqoqo-mempalace/SKILL.md`; perform it manually when convenient

## 3. Graphify and CodeGraph

- [ ] 3.1 Stop dated snapshot dirs in the Graphify scripts, prune old `graphify-out/YYYY-MM-DD/` folders (keep latest `graph.json` and `GRAPH_REPORT.md`)
- [ ] 3.2 Make Graphify opt-in; downgrade "strictly forbidden grep" wording in `.agents/rules/iqoqo-standards.md`
- [ ] 3.3 Add `scripts/codegraph.sh` wrapper, update Makefile, rules, and skill docs to use it; investigate the December usage drop

## 4. Docs and trials

- [ ] 4.1 Add the Fluree evaluation note to the ADR in `docs/SPARQL_EXECUTION_SERVICE.md`
- [ ] 4.2 Archify trial: one diagram vs existing SVG; record result in `design.md`
- [ ] 4.3 shrink-anything dry-run on a throwaway branch; record findings (no merges without review)

## 5. Verification

- [ ] 5.1 `IQOQO_AI_MODE=1 make lint`, `make test`, `make validate-openspec`; confirm zero errors
