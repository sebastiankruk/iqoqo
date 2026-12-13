# knowledge-tooling-hygiene Specification

## Purpose

Keep AI knowledge tooling (ai-memory transcripts, MemPalace, Graphify, CodeGraph) lean, deterministic, and proportionate to its demonstrated usefulness.

## ADDED Requirements

### Requirement: Old ai-memory Versions Are Archived Safely

Version folders under `.context/ai-memory/` older than the current and previous release SHALL be archived as per-version `tar.gz` files, and archival MUST NOT remove source data before the archive is verified.

#### Scenario: Dry run changes nothing

- **WHEN** `scripts/archive_ai_memory.sh` runs without `--apply`
- **THEN** it lists the folders it would archive with estimated sizes and modifies no files

#### Scenario: Verified archival

- **GIVEN** a version folder outside the retention window
- **WHEN** the script runs with `--apply`
- **THEN** it writes the archive, verifies it with `tar -tzf` and a matching file count, and only then removes the source folder

#### Scenario: Failure preserves data

- **WHEN** archive creation or verification fails for a folder
- **THEN** that folder MUST remain untouched, the script reports the error, and exits non-zero after processing the remaining folders

#### Scenario: Active versions are preserved

- **WHEN** the script runs
- **THEN** the current and previous version folders and any folder modified within the last 24 hours MUST NOT be archived

### Requirement: Indexers Do Not Scan Archived Memory

MemPalace conversation scope SHALL be limited to the current version folder, and Graphify SHALL continue to scan only the current version.

#### Scenario: Mining after archival

- **WHEN** `make mempalace-index` runs after old versions were archived
- **THEN** it processes only the current version folder and reports no errors for missing or compressed folders

### Requirement: Graphify Output Is Bounded

Graphify SHALL keep only the latest graph artifacts and MUST NOT create unbounded dated snapshot directories.

#### Scenario: Repeated index runs

- **WHEN** `make graphify-update` runs repeatedly on different days
- **THEN** `graphify-out/` contains a single current `graph.json` and `GRAPH_REPORT.md` and no accumulating `YYYY-MM-DD` folders

### Requirement: CodeGraph Resolves Deterministically

The CodeGraph CLI SHALL be invoked through a wrapper that prefers `.venv/bin/codegraph`, falls back to a PATH install, and fails with an actionable message otherwise.

#### Scenario: Binary missing from venv

- **WHEN** an agent runs `scripts/codegraph.sh query "<symbol>"` and `.venv/bin/codegraph` is absent but `codegraph` is on PATH
- **THEN** the PATH binary is used and the command succeeds without exit code 127

#### Scenario: Binary missing everywhere

- **WHEN** neither binary exists
- **THEN** the wrapper prints install instructions and exits non-zero
