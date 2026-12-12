# navbar-search-width-and-profile-cleanup Specification

## Purpose

Remove the redundant desktop/tablet top-bar `Profile` pill button from `Navbar` and allocate the reclaimed horizontal header space to widen the global collection search input without truncating placeholders (`C187`).

## ADDED Requirements

### Requirement: Eliminate Redundant Top-Bar Profile Pill While Preserving Dropdown and Mobile Nav Links

`Navbar` MUST NOT render a standalone `Profile` pill button in the desktop/tablet top navigation bar, while continuing to render the `Profile` link inside the authenticated user Avatar dropdown menu and in the mobile bottom navigation bar (`sm:hidden`).

#### Scenario: Authenticated desktop/tablet user opens pages with Navbar

- **GIVEN** an authenticated user viewing any page on a `sm:` (`>=640px`) or wider viewport
- **WHEN** `Navbar` renders
- **THEN** the top header action strip MUST NOT contain a standalone `Profile` pill button beside `Collection` and `Scan` (or `Directory`)
- **AND** opening the Avatar dropdown menu MUST still expose the `Profile` menu link pointing to `/profile`
- **AND** on mobile viewports (`<640px`), the fixed bottom navigation bar MUST still expose the `Profile` tab pointing to `/profile`

### Requirement: Expanded Responsive Search Input Width Without Header Overflow

The top-bar search `<form>` and `<input>` in `Navbar` MUST utilize flexible container width across mobile, tablet, and desktop breakpoints so search placeholder text renders cleanly without unnecessary clipping or horizontal page overflow.

#### Scenario: Search placeholder fits cleanly across tablet and desktop viewports

- **GIVEN** `Navbar` rendered on tablet (`768x1024`) and desktop (`1280x800`) viewports (both standard mode and `FEDERATION_HEAD_MODE`)
- **WHEN** the user inspects the top navigation bar
- **THEN** the search `<form>` MUST expand dynamically (`min-w-0 flex-1` up to desktop cap) rather than capping at `sm:max-w-md`, must not overlap adjacent brand or action controls, and must keep the mobile thumb search popup (`C174`) fully functional on `<640px` screens
