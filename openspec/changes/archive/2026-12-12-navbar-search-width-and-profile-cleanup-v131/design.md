## Context

See `proposal.md` for motivation and `.context/notes/review/1.3.0/iqoqo – The Library of Everything.png` for the visual defect. In `frontend/components/dashboard/navbar.tsx`:

- Lines 233–241 render a top-bar `<Link href="/profile">` pill (`hidden ... sm:flex`) right next to the user Avatar dropdown (`lines 276–409`), which already starts with `<DropdownMenuItem asChild><Link href="/profile">...</Link></DropdownMenuItem>` at lines 301–305.
- Lines 204–215 cap the search `<form>` at `max-w-[140px] sm:max-w-md` inside a `gap-6` flex header (`line 178`), starving the search input of horizontal width even on wide viewports.
- Lines 489–498 render the mobile bottom bar `Profile` tab (`sm:hidden`), and lines 513–576 implement the mobile thumb search popup (extended by `C174`).

## Goals / Non-Goals

**Goals:**

- Remove the redundant `sm:flex` top-bar `Profile` pill (`frontend/components/dashboard/navbar.tsx`).
- Widen the top-bar search `<form>` using responsive flex sizing (`min-w-0 flex-1 max-w-none sm:max-w-xl lg:max-w-2xl`) and slightly tighter header gaps (`gap-3 sm:gap-4`) so `"Search your collection..."` / Polish translations fit cleanly without pushing right-hand buttons or overflowing.

**Non-Goals:**

- Modifying the Avatar dropdown menu structure or removing `/profile` from the mobile bottom navigation bar (`sm:hidden`).
- Changing `/collection?focus=search` mobile thumb popup behavior (`C174`).

## Decisions

1. **Responsive Search Width Sizing:**
   - **Choice:** Update `<form onSubmit={handleSearch}>` classes from `max-w-[140px] sm:max-w-md flex-1` to `min-w-0 flex-1 max-w-[200px] sm:max-w-xl lg:max-w-2xl` (paired with header container `gap-3 sm:gap-4` instead of `gap-6`) while retaining `mx-auto` or natural flex alignment.
   - **Rationale:** `min-w-0 flex-1` lets the input grow into the horizontal room freed by removing the `Profile` pill on `sm:` / `md:` / `lg:` screens while preventing flex-item blowout on narrow `360px` mobile headers alongside `iqoqo` + `NotificationCenter` + `Avatar` (or `Federation Hub` badge).

## Risks / Trade-offs

- **Risk:** Existing Playwright E2E or Vitest tests might click `nav >> text=Profile` assuming the top-bar pill exists on desktop rather than opening the Avatar menu. → **Mitigation:** Audit existing Vitest and Playwright selectors referencing `Profile` in `Navbar` during implementation and update any desktop test that relied on the redundant pill to open the `aria-label="User menu"` dropdown, while keeping explicit mobile bottom-bar `Profile` assertions intact.
