# Design: Compact Dashboard Reading List and Wishlist Cover Tiles (`C180`)

## Context

`frontend/components/dashboard/current-context.tsx` fetches up to 10 reading items (`useItems(1, 10, ["reading"])`) and up to 10 wishlist items (`useWishlist({ limit: 10 })`). Today it delegates rendering to `ItemCard variant="horizontal"` and `WishlistCard variant="horizontal"`, producing full horizontal list rows (`min-h-40`) filled with secondary badges, notes, and controls. Meanwhile, `frontend/components/dashboard/fresh-arrivals.tsx` achieves high scannability using cover artwork + title + creator caption underneath, though its tiles are wide (`w-36 sm:w-40`) to showcase newly cataloged works. The user explicitly requested adopting the `FreshArrivals` layout anatomy for Currently Reading and Wishlist on the Dashboard while retaining the existing `w-16 sm:w-20` compact cover footprint.

## Goals / Non-Goals

- **Goals:**
  - Replace bulky horizontal cards in `CurrentContext` with minimalist vertical cover tiles: cover thumbnail (`w-16 sm:w-20`) + title below + creator below title.
  - Share a single compact tile subcomponent between Reading and Wishlist shelves to prevent duplicated JSX or inconsistent truncation/cover-placeholder fallback logic.
  - Maintain smooth horizontal scroll strips (`flex gap-3 overflow-x-auto pb-2`) so users can scan up to 10 items cleanly on both mobile and desktop without tall vertical stacking.
- **Non-Goals:**
  - Modifying `/wishlist` (`WishlistPage`) or `/collection` (`CollectionPage`) card layouts or removing status-toggle / add-to-library actions from `WishlistCard` / `ItemCard`.
  - Adding new backend API fields (both `useItems` and `useWishlist` payloads already include title, cover URL, format/aspect cues, and creator metadata).

## Decisions

- **Dedicated Shared Compact Tile Component vs Mutating `ItemCard`/`WishlistCard`:**
  - *Decision:* Create a lightweight focused component (e.g. `frontend/components/dashboard/compact-media-tile.tsx`) reused by both Reading and Wishlist shelves inside `CurrentContext` rather than overloading `ItemCard` and `WishlistCard` with a third variant.
  - *Rationale:* Keeps Dashboard tile markup DRY across Reading and Wishlist items while guaranteeing zero accidental regressions to interactive `ItemCard` and `WishlistCard` controls on library/wishlist routes.
- **Cover Aspect Ratio & Truncation Fidelity:**
  - *Decision:* Preserve the `w-16 sm:w-20` fixed width class with format-aware `aspect-square` (music/board game/puzzle/lego) vs `aspect-[2/3]` (books/films), `line-clamp-2` on title, and single-line `truncate` on creator attribution (sharing the creator formatting/sanitization pattern used in `FreshArrivals`), plus clean cover placeholder styling when `coverUrl` is missing.
  - *Rationale:* Matches user's requirement to keep current Reading/Wishlist cover scale while displaying readable titles and creator captions neatly within narrow tile widths.

## Risks / Trade-offs

- **Narrow Title Width (`w-16 sm:w-20`):** A 64–80px wide tile leaves limited horizontal room for long titles; pairing `w-20 sm:w-24` width for the text/tile container (or `w-16 sm:w-20` cover centered or left-aligned inside a compact `w-20 sm:w-24` column — or keeping strict `w-16 sm:w-20` column with `line-clamp-2` + full `title` tooltip) balances readability while keeping covers exactly `w-16 sm:w-20`. Verify visually in Playwright at `390x844` and `1280x800` so cover height stays identical to current `w-16 sm:w-20` covers and labels never overlap.

## Migration Plan

No backend changes or database migrations required. Pure frontend component refactor behind existing Dashboard data hooks.
