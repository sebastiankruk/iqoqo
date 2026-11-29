# Compact Dashboard Reading List and Wishlist Cover Tiles Specification

## Purpose

Streamline the Dashboard Currently Reading and Wishlist shelves into minimal cover-with-title-and-creator tiles matching the visual clarity of Fresh Arrivals while preserving the existing compact cover scale and leaving full collection/wishlist management cards intact.

## ADDED Requirements

### Requirement: Minimal Cover, Title, and Creator Tiles on Dashboard Context Shelves

`CurrentContext` MUST render **Currently Reading** and **Wishlist** entries as compact vertical cover tiles displaying only the cover thumbnail, truncated title underneath, and truncated creator attribution below the title, omitting inline action buttons, notes, and extra metadata pills from the Dashboard shelves.

#### Scenario: Dashboard renders compact Currently Reading and Wishlist tiles

- **GIVEN** an authenticated user has active `reading` items and `wishlist` entries
- **WHEN** the Dashboard loads `CurrentContext`
- **THEN** each Reading and Wishlist tile MUST display its cover image, concise truncated title, and creator attribution underneath without inline delete, status-toggle, or metadata badge clutter

### Requirement: Preserved Compact Cover Scale and Shelf Navigation

Compact Dashboard tiles MUST preserve the current compact cover size (`w-16 sm:w-20` with format-aware `aspect-[2/3]` or `aspect-square` ratio) and keep full `ItemCard` / `WishlistCard` functionality intact on dedicated library and wishlist routes.

#### Scenario: Compact tile dimensions and navigation links work accurately

- **GIVEN** Reading and Wishlist items include both standard book (`aspect-[2/3]`) and square music/board-game (`aspect-square`) covers
- **WHEN** rendered inside `CurrentContext` on desktop (`1280x800`) and mobile (`390x844`)
- **THEN** cover thumbnails MUST stay at compact `w-16 sm:w-20` scale (never expanded to `FreshArrivals` `w-36 sm:w-40` width), Reading tiles MUST link to `/item/<id>`, Wishlist tiles MUST link to `/manifestation/<id>` (or `/work/<id>` fallback), and `/collection` / `/wishlist` views MUST retain their full interactive card variants
