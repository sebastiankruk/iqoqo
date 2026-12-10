# Tasks: FRBR Editor Type Sync and Mobile Selector Fix (`C179`)

## 1. Backend API Serialization & Stale Metadata Cleanup

- [x] 1.1 Update `get_frbr_tree` in `app/api/admin.py` to include `"format_type": manif.format_type` on the serialized `manifestation` payload (`Work -> Expression -> Manifestation -> Item` tree)
- [x] 1.2 Update `update_frbr_entity_type` (`app/core/frbr_service.py`) and FRBR manifestation update handlers (`app/api/admin.py`) to synchronize `format_type` and strip stale `"format"` / `"Format"` keys from `manifestation.meta` on save
- [x] 1.3 Add `pytest` coverage in `tests/test_admin_frbr.py` verifying `format_type` is returned in `get_frbr_tree`, changing a manifestation from `"cd"` (with `meta={"Format": "cd"}`) to `"blu_ray"` clears stale format metadata, and non-text Expression types (`"music"`, `"movie"`) round-trip accurately

## 2. Frontend Editors & Mobile Selector Fixes

- [x] 2.1 Add `format_type?: string | null` to `FrbrManifestation` in `frontend/lib/api/admin.ts`
- [x] 2.2 Update `frontend/components/admin/frbr/expression-editor.tsx` to build options from canonical `MEDIA_CATEGORIES` / `MEDIA_HIERARCHY` labels in `frontend/types/taxonomy.ts` plus explicit legacy fallback options (`audio`, `video`, `sound`, `image`, `software`, `object`, `other`), and resync state via `useEffect` when `tree.expression` changes
- [x] 2.3 Update `frontend/components/admin/frbr/manifestation-editor.tsx` to initialize from `format_type || meta?.format || meta?.Format || meta?.type || "book"`, exclude `"format"` (case-insensitive) from `metaFields`, resync state via `useEffect` on `tree.manifestation` changes, and replace the 36-item Radix `<Select>` with a grouped native `<select>` (`<optgroup>`) organized by `MEDIA_HIERARCHY`
- [x] 2.4 Update `frontend/components/admin/frbr-editor.tsx` to eliminate the duplicate jump-prone top `Entity Level` Radix `<Select>` in favor of the coherent tree node switcher and verify post-save tree refresh preserves selected node and updated fields
- [x] 2.5 Update i18n copy in `frontend/messages/en.json` and `frontend/messages/pl.json` (strictly sentence-case Polish) for any added category/legacy group labels

## 3. Frontend & E2E Testing Triangle

- [x] 3.1 Add Vitest unit tests in `frontend/__tests__/` (or colocated FRBR editor specs) testing `ExpressionEditor` (`music`, `movie`, and legacy `audio` preservation), `ManifestationEditor` (`format_type` precedence, stale `Format` filtering, grouped `<select>` selection, `useEffect` resync), and `FrbrEditor` navigation
- [x] 3.2 Add or update Playwright E2E coverage on mobile viewport (`390x844`) opening `/frbr`, scrolling grouped Manifestation formats cleanly to `"blu_ray"`, saving `Manifestation #1946`-style tree state, and verifying Dynamic Metadata + reloaded page reflect exact saved types
- [x] 3.3 Run `IQOQO_AI_MODE=1 make format-python`, `IQOQO_AI_MODE=1 make format-js`, `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make secret-scan`, and `IQOQO_AI_MODE=1 make test-parallel`
