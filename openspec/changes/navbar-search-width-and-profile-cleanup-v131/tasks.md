## 1. Navbar Layout Cleanup & Search Width Expansion

- [ ] 1.1 Remove the redundant desktop/tablet top-bar `Profile` pill link in `frontend/components/dashboard/navbar.tsx` while keeping the `Profile` item in the Avatar dropdown menu and the `Profile` tab in the mobile bottom navigation bar (`sm:hidden`), verifying compatibility with `C174` mobile thumb search popup
- [ ] 1.2 Expand the top-bar search `<form>` width (`min-w-0 flex-1 max-w-[200px] sm:max-w-xl lg:max-w-2xl`) and adjust header gap spacing (`gap-3 sm:gap-4`) in `frontend/components/dashboard/navbar.tsx` so search placeholders render without truncation or overflow across viewports

## 2. Tests & Verification

- [ ] 2.1 Add/update Vitest component tests (`frontend/__tests__/components/dashboard/navbar.test.tsx`, `frontend/__tests__/components/dashboard/mobile-bottom-nav.test.tsx`) asserting absence of the top-bar `Profile` pill, presence of Avatar menu + mobile bottom bar `Profile` links, and expanded search classes, and update any Playwright desktop selectors (`frontend/e2e/`) plus responsive viewport checks (`390x844`, `768x1024`, `1280x800`)
- [ ] 2.2 Run `IQOQO_AI_MODE=1 make lint`, `IQOQO_AI_MODE=1 make test-frontend`, and `IQOQO_AI_MODE=1 make secret-scan` and confirm zero errors
