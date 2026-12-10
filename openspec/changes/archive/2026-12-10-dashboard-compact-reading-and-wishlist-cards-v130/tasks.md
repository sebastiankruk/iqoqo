# Tasks: Compact Dashboard Reading List and Wishlist Cover Tiles (`C180`)

## 1. Shared Compact Dashboard Tile Component

- [x] 1.1 Extract a reusable creator-formatting helper (shared with `frontend/components/dashboard/fresh-arrivals.tsx` where appropriate) and create a shared compact tile component (`frontend/components/dashboard/compact-media-tile.tsx`) rendering cover (`w-16 sm:w-20` with `aspect-square` / `aspect-[2/3]`), cover fallback placeholder, `line-clamp-2` title, and single-line `truncate` creator caption beneath
- [x] 1.2 Ensure tile links navigate cleanly to target detail routes (`/item/<id>` for reading items; `/manifestation/<id>` with `/work/<id>` fallback for wishlist items) and omit all inline badges, notes, and action buttons

## 2. Dashboard `CurrentContext` Refactor

- [x] 2.1 Update `frontend/components/dashboard/current-context.tsx` to replace `ItemCard variant="horizontal"` and `WishlistCard variant="horizontal"` with the compact horizontal cover-tile strips while preserving section headers, item counts, view-all links, loading skeletons, and empty states
- [x] 2.2 Verify `frontend/components/collection/item-card.tsx` and `frontend/components/collection/wishlist-card.tsx` remain untouched so full interactive controls continue working on `/collection` and `/wishlist`

## 3. Verification & Testing Triangle

- [x] 3.1 Backend API verification: N/A — reuse existing `GET /api/items` and `GET /api/wishlist` payloads without schema changes; confirm no backend regressions with existing API tests
- [x] 3.2 Add Vitest unit tests covering `CurrentContext` / `CompactMediaTile` (cover + title + creator rendering, `w-16 sm:w-20` compact cover sizing, square vs `2/3` aspect handling, zero inline action buttons/badges, destination hrefs, loading/empty states)
- [x] 3.3 Add or update Playwright E2E Dashboard layout assertions on desktop (`1280x800`) and mobile (`390x844`) confirming Reading and Wishlist shelves match `FreshArrivals` style cleanly at compact cover scale
- [x] 3.4 Run `IQOQO_AI_MODE=1 make format-js`, `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make secret-scan`, and `IQOQO_AI_MODE=1 make test-parallel`
