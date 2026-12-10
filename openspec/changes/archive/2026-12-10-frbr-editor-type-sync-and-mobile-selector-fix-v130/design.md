# Design: FRBR Editor Type Sync and Mobile Selector Fix (`C179`)

## Context

Evidence from `/home/sebastiankruk/Downloads/iqoqo/screen-20261128-222749-1795901196551.mp4` (`Manifestation #1946`, *Live At Wembley Stadium*) revealed three intertwined causes for broken types and jumping selectors in the Admin FRBR editor:

1. **`ExpressionEditor` option mismatch:** `frontend/components/admin/frbr/expression-editor.tsx` hardcoded seven generic options (`text`, `image`, `audio`, `video`, `software`, `object`, `other`), omitting `music`, `movie`, `audiobook`, `board_game`, `puzzle`, and `lego` from `MEDIA_CATEGORIES` (`frontend/types/taxonomy.ts`). HTML `<select>` silently displays its first `<option>` (`text`) whenever `value` is missing from rendered options, and submits `"text"` on save.
2. **Missing `format_type` in `/api/admin/frbr/tree/manifestation/<id>` and stale `meta.Format`:** `app/api/admin.py:get_frbr_tree` serializes `isbn13`, `upc`, `ean`, `publisher`, `publication_date`, and `meta`, omitting `format_type`. `ManifestationEditor` falls back to `tree.manifestation.meta?.type || "book"`, filters only `"type"` and `"mechanics"` out of `metaFields`, and lacks a `useEffect` reset when `tree.manifestation` reloads after save—leaving stale `Format: cd` rows intact after selecting `Blu-ray`.
3. **Mobile Radix `<SelectContent>` scroll fragility & duplicate level switcher:** `frontend/components/ui/select.tsx` renders 36+ format items inside an `overflow-hidden` floating Radix portal that conflicts with touch inertia scrolling on Android/iOS, while `FrbrEditor` (`frontend/components/admin/frbr-editor.tsx`) shows both a top `Entity Level` `<Select>` and the FRBR hierarchy tree directly underneath.

## Goals / Non-Goals

- **Goals:**
  - Include `format_type` in `GET /api/admin/frbr/tree/manifestation/<int:manif_id>` and `FrbrManifestation`.
  - Clean/sync `meta["type"]`, `meta["format"]`, and `meta["Format"]` consistently when updating `format_type` / entity type on backend and filter `"format"`/`"Format"` from Dynamic Metadata inputs.
  - Drive `ExpressionEditor` type choices directly from `MEDIA_CATEGORIES` / `MEDIA_HIERARCHY` with an explicit compatibility fallback group for legacy `Expression.type` values.
  - Replace the 36-item Radix `<Select>` in `ManifestationEditor` with a styled, grouped native `<select>` (`<optgroup>`) matching `ExpressionEditor` and mobile OS wheel/sheet controls, and resync editor state on `tree` updates.
  - Streamline `FrbrEditor` navigation so there is one unambiguous entity switcher integrated cleanly with the FRBR tree.
- **Non-Goals:**
  - Writing an Alembic data backfill migrating historical `Expression.type` values (`audio` / `video`) — compatibility option group prevents data loss without destructive DDL/DML.
  - Altering global Radix `<Select>` behavior for unrelated short 2–5 option pickers across the rest of the app beyond fixing any confirmed scroll regression.

## Decisions

- **Canonical `format_type` over ad-hoc `meta` keys:**
  - *Decision:* Return `format_type: manif.format_type` directly from `get_frbr_tree`. In `ManifestationEditor`, initialize and display `tree.manifestation.format_type || metaString(meta, "format") || metaString(meta, "Format") || metaString(meta, "type") || "book"`. On `update_manifestation` / `update_frbr_entity_type` in backend (`app/core/frbr_service.py` / `app/api/admin.py`), pop legacy lowercase/capitalized `"format"` / `"Format"` when persisting canonical `format_type` (while keeping `meta["type"]` synchronized if other readers still read it).
  - *Rationale:* Prevents dual-source-of-truth contradictions like `format_type = "blu_ray"` paired with `Format: cd` in Dynamic Metadata.
- **Grouped Native `<select>` (`<optgroup>`) for `ManifestationEditor` Format Picker:**
  - *Decision:* Render `MEDIA_HIERARCHY` groups via semantic `<select>` + `<optgroup>` (plus a fallback `<option>` if an unknown legacy format exists) styled with `Tailwind` tokens (`bg-background border-input ...`) instead of Radix `<SelectContent>`.
  - *Rationale:* Native `<select>` with `<optgroup>` provides zero-flicker Android/iOS touch scrolling across 36+ formats, native search/typeahead on desktop, zero z-index/portal clipping inside modals, and matches `ExpressionEditor`.
- **`ExpressionEditor` Canonical `MEDIA_CATEGORIES` + Legacy Compatibility:**
  - *Decision:* Render all `MEDIA_CATEGORIES` entries (`Text`, `Audiobook`, `Music`, `Movie`, `Board Game`, `Puzzle`, `Lego`) using shared i18n-friendly labels, plus an `<optgroup label="Legacy">` (or explicit legacy entries rendered cleanly, or preserving unknown incoming `type` dynamically) for existing `audio`, `video`, `sound`, `image`, `software`, `object`, `other` rows.
  - *Rationale:* Stops silent `"music"` -> `"text"` corruption immediately without breaking older records imported prior to `MEDIA_CATEGORIES` standardization.
- **Resync Hooks & Single Entity Tree Switcher:**
  - *Decision:* Add `useEffect` in `ExpressionEditor` and `ManifestationEditor` keyed on `[tree.expression.id, tree.expression.type, tree.manifestation.id, tree.manifestation.format_type, tree.manifestation.meta]` (or entity JSON snapshot) so post-save reloads update form state cleanly. Remove the duplicate top `Entity Level` Radix `<Select>` in `FrbrEditor` in favor of the visual FRBR tree selector bar (keeping accessible tab/button semantics).

## Risks / Trade-offs

- **Dirty form overwrite during background refresh:** Keying `useEffect` resets carefully on saved server entity ID/payload ensures user edits are only reset when selecting a different node or when a save completes and reloads `tree`.
- **Existing tests querying Radix role `"combobox"`:** Vitest/Playwright tests targeting old Radix `<Select>` triggers in `ManifestationEditor` / `FrbrEditor` must be updated to query accessible `<select>` labels (`getByLabelText`) cleanly.

## Migration Plan

No database schema migration or Alembic revision required. Existing `meta["format"]` / `meta["Format"]` keys are pruned opportunistically on save and filtered cleanly from Dynamic Metadata in `ManifestationEditor`.
