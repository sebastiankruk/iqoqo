## Why

As confirmed by desktop/tablet inspection (`.context/notes/review/1.3.0/iqoqo – The Library of Everything.png`), `Navbar` (`frontend/components/dashboard/navbar.tsx`) renders a `Profile` pill button on `sm:` and larger screens directly next to the user Avatar dropdown menu that already contains a `Profile` link. That redundant pill crowds the top header and forces the search input (`max-w-[140px] sm:max-w-md`) to truncate its placeholder text mid-word (`C187` — target `v1.3.1`).

## What Changes

- Remove the redundant desktop/tablet top-bar `Profile` pill link (`sm:flex`) from `frontend/components/dashboard/navbar.tsx` while strictly preserving the `Profile` entry inside the Avatar `DropdownMenu` and the mobile bottom navigation bar's `Profile` tab (`sm:hidden`).
- Expand the top-bar search `<form>` width (`min-w-0 flex-1 max-w-none sm:max-w-xl lg:max-w-2xl`) and tighten top-bar horizontal flex spacing (`gap-3 sm:gap-4`) in `frontend/components/dashboard/navbar.tsx` so search placeholders render completely across tablet (`768px`) and desktop (`1280px+`) viewports without clipping or horizontal overflow, while remaining compatible with `C174`'s mobile thumb search popup.

## Capabilities

### New Capabilities

- `navbar-search-width-and-profile-cleanup`: Remove the redundant top-bar `Profile` pill button and widen the responsive top-bar search input in `Navbar` while preserving Avatar dropdown and mobile bottom navigation `Profile` routes.

### Modified Capabilities

<!-- None -->

## Impact

- Frontend: `frontend/components/dashboard/navbar.tsx`
- Tests: Vitest (`frontend/__tests__/components/dashboard/navbar.test.tsx`, `frontend/__tests__/components/dashboard/mobile-bottom-nav.test.tsx`), Playwright E2E responsive navbar viewport tests (`390x844`, `768x1024`, `1280x800`)
