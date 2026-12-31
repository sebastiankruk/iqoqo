# Tasks: Fix LEGO Set Lookup Misclassification & Manual Add Failure (Sagrada Família 21065)

- [ ] Reproduce on dev machine: look up `Sagrada Família 21065` and bare `21065` via `/api/lookup/<query>` and `/api/scan` (with and without `format_hint="lego"`).
- [ ] Reproduce manual LEGO add on dev machine and capture exact HTTP status, error payload, and backend traceback/logs.
- [ ] Verify `REBRICKABLE_API_KEY` configuration in prod `InstanceSettings` / `.env` and check OpenObserve / Flask logs for the prod failure timestamp (`2026-12-31`).
- [ ] Fix `app/api/scanner.py` text lookup so LEGO queries (or unset `format_hint`) do not get misclassified as `book` by Google Books / Allegro (`lines 367–386`, `533–565`).
- [ ] Fix `app/api/scanner.py` `POST /api/scan` so numeric LEGO set numbers (`<= 8` digits) are not blindly hijacked as Discogs Release IDs when `format_hint` is unset (`lines 979–986`).
- [ ] Fix manual LEGO add failure identified during reproduction (`IngestService.ingest_from_meta()` / frontend form payload).
- [ ] Add backend (`pytest`) and/or frontend (`Vitest`) regression tests for `Sagrada Família 21065` lookup and manual add.
- [ ] Run local verification (`make secret-scan`, `make lint`, `make test-parallel`) before pushing and archiving this OpenSpec change.
