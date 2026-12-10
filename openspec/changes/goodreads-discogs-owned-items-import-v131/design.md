## Context

See `proposal.md` for motivation. Collectors coming from Goodreads or Discogs bring exports containing hundreds or thousands of rows. Ingestion must preserve raw payloads in `C160` (`RawMetadataSnapshot`), map strictly across `Work` / `Expression` / `Manifestation` / `Item` boundaries, run asynchronously via Celery (`app/core/tasks.py`) to avoid HTTP timeouts, and prevent spreadsheet formula or SSRF attacks.

## Goals / Non-Goals

**Goals:**

- Deliver safe dry-run preview + async Celery commit for Goodreads CSV and Discogs CSV/API exports.
- Record raw rows in `C160` Metadata Lake and prevent duplicate owned `Item` creation on repeated imports.

**Non-Goals:**

- Bi-directional write-back / syncing mutations back to Goodreads or Discogs servers.
- Importing other people's private collections without explicit user credentials/exports.

## Decisions

1. **Bounded Upload & Formula Neutralization (`app/core/import_service.py`):**
   - Reject uploads `> 10 MB` or `> 5,000` rows cleanly at preview (`400`/`413`).
   - Strip or escape leading formula characters (`=`, `+`, `-`, `@`, `\t`, `\r`) on string fields before persistence or echo back in preview tables.
   - Store parsed preview batches ephemerally in Redis/Valkey (short TTL e.g. `1800s`, user-scoped key `import:preview:<user_id>:<preview_id>`) so `POST /api/imports/commit` executes the exact reviewed payload without re-uploading.
2. **Discogs API Sync + Rate-Throttled Async Commit:**
   - When pulling Discogs collection via username/token, reuse encrypted `InstanceSettings` / user Discogs credentials (`is_safe_url()` + existing throttled Discogs client), never persisting plaintext credentials outside Fernet storage.
   - Run `import_external_collection_task` inside Celery with progress/heartbeat metadata, `time.sleep`/token-bucket rate limits for optional external metadata enrichment, and per-row error isolation so one bad row never rolls back already-committed valid items.
3. **FRBR Mapping & Deduplication:**
   - Record raw row dicts into `MetadataLakeService.record_snapshot(source="goodreads_csv"|"discogs_csv"|"discogs_api", ...)`.
   - `skip_owned=True` (default) checks `(owner_id, manifestation_id)` (and optionally `work_id` when matching Goodreads edition) before inserting `Item`.
   - Enforce `reject_if_federation_head_item_write()` when `import_to_wishlist` is false (`to-read` -> `UserWorkIntent` remains permitted when explicitly requested).

## Risks / Trade-offs

- **Risk:** Large Discogs collections trigger external Discogs API rate limits (60 req/min). → **Mitigation:** Prefer CSV row fields + local catalog match first; enqueue background gap-fill or rate-limit external calls (`>= 1.0s` spacing) inside the async Celery task.
- **Risk:** Preview Redis entry expires before user clicks Import. → **Mitigation:** Return clear `404`/`410` prompt asking the user to re-run preview, with zero partial writes.
