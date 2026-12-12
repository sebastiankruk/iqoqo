## Context

See `proposal.md` for motivation. `_scan_to_library()` in `app/api/scanner.py:805-897` immediately creates an `Item` for `policy="inventory"` scans. `frontend/app/scan/page.tsx:217-280` automatically fires `POST /api/scan` in batch mode on every decoded barcode without warning when the user already owns a copy.

## Goals / Non-Goals

**Goals:**

- Catch unintended duplicate personal `Item` (`F5`) acquisitions in real time during both single and continuous batch scanning while keeping explicit multi-copy ownership effortless.
- Keep `policy="wishlist"` and `policy="catalog"` workflows unchanged (wishlist already deduplicates `UserWorkIntent`).

**Non-Goals:**

- Merging shared catalog FRBR records (`Work`/`Expression`/`Manifestation`), which belongs to `C177` (`v1.3.2`).
- Preventing users from intentionally owning multiple physical copies (e.g., home + office copy).

## Decisions

1. **Backend Duplicate Guard (`app/api/scanner.py`):**
   - Add `confirm_duplicate: bool = False` to `ScanBarcodeSchema`.
   - Inside `_scan_to_library()`, if `not payload.confirm_duplicate`:
     - Query `Item` where `Item.owner_id == user_id`, `Item.collection_status != "wish_list"`, and `Item.manifestation_id == manifestation.id` (exact match: `match_level="manifestation"`).
     - If none found and `manifestation.expression` / `work_id` exists, query `Item` owned by `user_id` joined through `Manifestation -> Expression` matching `work_id` (sibling edition match: `match_level="work"`).
     - If any match exists, roll back/skip insertion and return HTTP `409` with `status: "duplicate_item_confirmation_required"`, `match_level`, `manifestation_id`, and up to `10` `existing_items` (`id`, `manifestation_id`, `title`, `format`, `physical_location`, `status`, `collection_status`).
2. **Frontend Single & Batch Confirmation Flows (`frontend/app/scan/page.tsx`, `success-card.tsx`):**
   - Update `SuccessCard` and `/scan` single-scan handler to detect either `meta.already_in_collection` preview warning or HTTP `409 duplicate_item_confirmation_required`, presenting `"Open existing item"` (`/item/<id>`) alongside `"Add another copy"` (`confirm_duplicate: true`).
   - In continuous batch mode (`isBatchMode`), intercept HTTP `409 duplicate_item_confirmation_required`, invoke `triggerErrorHaptic()`, add the barcode to an inline pending-confirmation banner/card (`Skip` / `Open existing` / `Add copy anyway`), and never mark the barcode as silently added.

## Risks / Trade-offs

- **Risk:** Work-level warning when intentionally collecting a different edition (e.g., Vinyl vs CD of the same Work) could feel noisy if unclear. → **Mitigation:** Surface `match_level` (`"Same edition"` vs `"Different edition of same Work"`) and existing format/location in the 1-tap prompt so adding a second edition is one click.
- **Risk:** Batch scanner re-scans the same barcode held in frame while confirmation is open. → **Mitigation:** Keep existing `isCooldownActive(canonicalId)` / `inFlightBarcodesRef` suppression active until user clicks `"Skip"` or `"Add copy anyway"`.
