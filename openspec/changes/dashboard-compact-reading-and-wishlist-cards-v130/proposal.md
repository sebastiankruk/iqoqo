# Proposal: Compact Dashboard Reading List and Wishlist Cover Tiles (`C180`)

## Why

The Dashboard `CurrentContext` component (`frontend/components/dashboard/current-context.tsx`) renders **Currently Reading** and **Wishlist** items using bulky full horizontal cards (`ItemCard variant="horizontal"` and `WishlistCard variant="horizontal"`). Compared to the clean **Fresh Arrivals** strip (`frontend/components/dashboard/fresh-arrivals.tsx`), which presents only cover artwork, truncated title, and creator underneath, the Dashboard active shelves waste vertical and horizontal space with status badges, metadata pills, and inline action buttons that belong on `/collection` and `/wishlist`, not on the compact Overview strip.

## What Changes

- Refactor the **Currently Reading** and **Wishlist** shelves in `frontend/components/dashboard/current-context.tsx` to render minimalist vertical cover tiles (matching the layout structure of `frontend/components/dashboard/fresh-arrivals.tsx`: cover thumbnail, truncated title below, and sanitized creator caption beneath).
- **Preserve Existing Cover Dimensions:** Keep the compact Reading/Wishlist cover footprint (`w-16 sm:w-20` with `aspect-square` vs `aspect-[2/3]` format aspect ratios as currently used in `ItemCard` and `WishlistCard` horizontal mode) rather than inflating tiles to the large `FreshArrivals` (`w-36 sm:w-40`) card size.
- Extract one shared compact tile subcomponent or helper inside `frontend/components/dashboard/` so Reading and Wishlist strips share identical truncation, cover fallback, creator sanitization, and horizontal scroll styling without duplicating JSX.
- Preserve existing section headings (`Currently Reading`, `Wishlist`), counts, view-all links, loading skeletons, empty states, and item navigation targets (`/item/<id>` for reading items, `/manifestation/<id>` with `/work/<id>` fallback for wishlist entries).
- Leave the full interactive `ItemCard` and `WishlistCard` components completely intact on `/collection`, `/library`, and `/wishlist` pages.

## Capabilities

### New Capabilities

- `dashboard-compact-reading-and-wishlist-cards`: Compact cover-plus-title-plus-creator horizontal shelf tiles for Dashboard Currently Reading and Wishlist sections at current `w-16 sm:w-20` cover dimensions.

### Modified Capabilities

<!-- None -->

## Impact

- Frontend: `frontend/components/dashboard/current-context.tsx`, shared dashboard tile component (e.g. `frontend/components/dashboard/compact-media-tile.tsx`), creator formatting utility reuse (aligned with `frontend/components/dashboard/fresh-arrivals.tsx`)
- Unchanged surfaces: `frontend/components/collection/item-card.tsx` and `frontend/components/collection/wishlist-card.tsx` continue serving full metadata & action controls on `/collection` and `/wishlist`
- Tests: Vitest component tests for `CurrentContext` and compact tile rendering; Playwright dashboard desktop/mobile visual & navigation verification
