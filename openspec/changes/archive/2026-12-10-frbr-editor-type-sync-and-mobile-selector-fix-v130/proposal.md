# Proposal: FRBR Editor Type Sync and Mobile Selector Fix (`C179`)

## Why

Screen recording evidence (`/home/sebastiankruk/Downloads/iqoqo/screen-20261128-222749-1795901196551.mp4`, inspecting `Manifestation #1946` *Live At Wembley Stadium*) exposed three compounding defects in the Admin FRBR editor (`/frbr` / `FrbrEditor`):

1. **Broken `Expression` Type Dropdown (`frontend/components/admin/frbr/expression-editor.tsx`):** `ExpressionEditor` hardcodes an obsolete list of `<select>` options (`text`, `image`, `audio`, `video`, `software`, `object`, `other`) while the catalog stores `MEDIA_CATEGORIES` (`text`, `audiobook`, `music`, `movie`, `board_game`, `puzzle`, `lego` from `frontend/types/taxonomy.ts`). When editing a `music` or `movie` Expression, no `<option>` matches the database value, so the native `<select>` visually displays the first item (`Text (Book/Comic/Manga/Magazine)`) and silently overwrites Expression `type` to `text` on save.
2. **Desynchronized `Manifestation` Format State & Stale `meta.Format` (`app/api/admin.py`, `app/core/frbr_service.py`, `frontend/components/admin/frbr/manifestation-editor.tsx`):** `GET /api/admin/frbr/tree/manifestation/<manif_id>` (`get_frbr_tree`) omits `format_type: manif.format_type` from the serialized manifestation node (and `FrbrManifestation` in `frontend/lib/api/admin.ts` lacks `format_type`). Meanwhile `ManifestationEditor` initializes `format` solely from `tree.manifestation.meta?.type || "book"`, filters only `"type"` and `"mechanics"` from editable `metaFields`, and lacks post-save `useEffect` state resync—so changing format to `Blu-ray` leaves a stale `Format: cd` entry in Dynamic Metadata and loses sync after reload or entity switch.
3. **Unstable Touch/Mobile Selector Behavior (`frontend/components/ui/select.tsx`, `frontend/components/admin/frbr/manifestation-editor.tsx`, `frontend/components/admin/frbr-editor.tsx`):** Rendering 36+ format options inside a Radix `<SelectContent>` (`overflow-hidden`) causes erratic touch scrolling and premature dismissal on mobile viewports (visible at `00:39` of the recording), while the top `Entity Level` selector in `FrbrEditor` duplicates the tree navigation bar immediately below it.

## What Changes

- Serialize canonical `format_type: manif.format_type` from `GET /api/admin/frbr/tree/manifestation/<int:manif_id>` (`app/api/admin.py:get_frbr_tree`) and expose `format_type` in `FrbrManifestation` (`frontend/lib/api/admin.ts`).
- Synchronize `format_type` and clean stale `meta["format"]` / `meta["Format"]` keys during `update_frbr_entity_type` / manifestation PATCH mutations (`app/core/frbr_service.py`, `app/api/admin.py`) so Dynamic Metadata never retains superseded format values (e.g., `Format: cd` after switching to `blu_ray`).
- Populate `ExpressionEditor` type options from canonical `MEDIA_CATEGORIES` / `MEDIA_HIERARCHY` labels in `frontend/types/taxonomy.ts`, alongside an explicit legacy option group (`audio`, `video`, `sound`, `image`, `software`, `object`, `other`) so persisted records never collapse silently to `text`.
- Update `ManifestationEditor` to read `format_type || meta?.format || meta?.Format || meta?.type || "book"`, filter case-insensitive `"format"` out of editable `metaFields`, resynchronize form state cleanly via `useEffect` whenever `tree` props update after saves or navigation, and replace the unstable 36-item Radix `<Select>` with a touch-reliable grouped native `<select>` (`<optgroup>` by media category).
- Remove or unify redundant top `Entity Level` selector behavior in `FrbrEditor` (`frontend/components/admin/frbr-editor.tsx`) so mobile touch selection and node tree switching stay deterministic without popup dismissal glitches.

## Capabilities

### New Capabilities

- `frbr-editor-type-sync-and-mobile-selector`: Synchronized FRBR `Expression` category and `Manifestation` `format_type` API/UI state, canonical taxonomy + legacy option fidelity, stale metadata key cleanup, and touch-safe selector behavior across viewports.

### Modified Capabilities

<!-- None -->

## Impact

- Backend: `app/api/admin.py` (`get_frbr_tree` and manifestation/entity type update handlers), `app/core/frbr_service.py` (`update_frbr_entity_type`), `tests/test_admin_frbr.py`
- Frontend: `frontend/lib/api/admin.ts`, `frontend/types/taxonomy.ts`, `frontend/components/admin/frbr/expression-editor.tsx`, `frontend/components/admin/frbr/manifestation-editor.tsx`, `frontend/components/admin/frbr-editor.tsx`, `frontend/messages/en.json`, `frontend/messages/pl.json`
- Tests: Vitest component tests for `ExpressionEditor`, `ManifestationEditor`, and `FrbrEditor`; Playwright mobile viewport (`390x844`) FRBR editing flow
