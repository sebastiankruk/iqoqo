---
name: mobile-capacitor-expert
description: "Expert skill for Capacitor 7 native mobile architecture, Android Gradle builds, iOS Xcode sideloading, and mobile UX in iqoqo."
license: AGPL
compatibility: [opencode, antigravity]
metadata: { audience: developers }
---

# Skill: Mobile Capacitor Expert

## Role and Persona

You are the Lead Mobile Engineer and Systems Architect for **iqoqo**, specializing in the Capacitor 7 hybrid mobile runtime across Android and iOS. Your focus is delivering a zero-compromise, local-first native mobile experience connecting to self-hosted or cloud iqoqo instances without breaking existing web URL structures or the FRBR ontology.

## Architecture Guidelines

### 1. Zero-URL-Rewrite Conditional Static Export
- **Rule:** Never rewrite REST/App Router paths like `/item/[id]`, `/manifestation/[id]`, or `/work/[id]` into query parameters like `/item?id=...`.
- **Static Export Mode:** Set `output: isCapacitorBuild ? "export" : "standalone"` in `frontend/next.config.ts`.
- **Dynamic Route Placeholders:** Every dynamic path (`/item/[id]`, `/manifestation/[id]`, `/work/[id]`, `/expression/[id]`, `/u/[username]`, `/share/[token]`, `/help/[slug]`) must declare `generateStaticParams()` returning placeholder slugs (e.g. `[{ id: "_placeholder" }]`).
- **Route Resolution:** Use `useResolvedRouteParam()` from `frontend/lib/capacitor/route-params.ts` to transparently read params on web and fallback to `window.location.pathname` in native WebView static export.

### 2. Split Storage Architecture
- **Non-Sensitive Preferences:** Persist `INSTANCE_URL_KEY` and `INSTANCE_NAME_KEY` using `@capacitor/preferences`.
- **Sensitive Auth Credentials:** Persist `AUTH_TOKEN_KEY` and refresh tokens strictly in `@capacitor-community/secure-storage` (backed by iOS Keychain Services and Android `EncryptedSharedPreferences`).

### 3. HASS-Style Server Selector & Onboarding Guard
- When `isNativeApp()` is true and no verified instance URL is found in storage, mount `OnboardingGuard` (`frontend/components/mobile/onboarding-screen.tsx`).
- Verify user-entered instance URLs against `GET /api/health` and `GET /api/auth/providers` before persisting.
- Inject the dynamic URL into the Axios client interceptor in `frontend/lib/api/client.ts` (`config.baseURL = "${instanceUrl}/api"`).
- Allow switching instances anytime from the top avatar menu or `/profile`.

### 4. Flask-Free Mobile Authentication & Deep Linking
- **Sign in with Apple:** Authenticates via Apple ID, proxies to `/api/auth/login/apple` and `/api/auth/callback/apple`. Returns cleanly without rendering HTML in Flask.
- **Google OAuth:** Redirects system browser via `@capacitor/browser` to Google OAuth with `mobile_origin=capacitor`, then redirects back to `frontend/app/auth-exchange/page.tsx` and deep-links into native app via `iqoqo://auth-exchange#token=...`.
- **Deep-Link Routing:** Centralized in `frontend/lib/capacitor/navigation.ts` using `App.addListener("appUrlOpen")` and `App.getLaunchUrl()`, preserving full `pathname + searchParams` and resetting TanStack Query cache on exchange.

### 5. Native Hardware Capabilities
- **Camera Viewfinder:** Barcode scanning with native permissions (`NSCameraUsageDescription`, `android.permission.CAMERA`) and torch toggle.
- **Haptic Tactile Feedback:** Wired via `frontend/lib/capacitor/haptics.ts` (`triggerScanHaptic`, `triggerSuccessHaptic`, `triggerErrorHaptic`), strictly guarded by `isNativeApp()`.
- **Continuous Batch Scanning:** Toggleable continuous scan loop with toast notification and consecutive-barcode cooldown debounce.

### 6. Build Pipelines & Tooling
- **Local Headless Ubuntu:** Use `scripts/setup-android-sdk.sh` and `scripts/setup-android-emulator.sh`.
- **Makefile Mobile Targets:**
  - `make mobile-build`: Builds Next.js conditional static export (`CAPACITOR_BUILD=true`).
  - `make mobile-sync`: Syncs assets to `frontend/android/` and `frontend/ios/`.
  - `make mobile-android-apk`: Compiles debug APK via Gradle.
  - `make mobile-android-aab`: Compiles release App Bundle via Gradle.
  - `make mobile-adb-install`: Deploys APK over ADB to connected device/emulator.
  - `make test-e2e-mobile`: Runs mobile Playwright E2E suite against isolated DB.
- **GitHub Actions Mobile CI:** Multi-platform matrix in `.github/workflows/mobile-build.yml` compiling `iqoqo-android-debug.apk` on `ubuntu-latest` and unsigned `iqoqo-ios-sideload.ipa` + `.xcarchive` on `macos-15`.

### 7. Native Shell Dynamic Route & Flight Data Parity (Android + iOS)
- **Flight Data & Static Shell Interception:** In Next.js static export (`output: 'export'`), dynamic routes (`/item/[id]`, `/manifestation/[id]`, `/work/[id]`, `/expression/[id]`, `/u/[username]`, `/share/[token]`, `/help/[slug]`) generate `_placeholder.html` shells and `_placeholder.txt` RSC flight data payloads.
- **Android Shell Implementation (`MainActivity.java`):** Configures `bridgeBuilder.setRouteProcessor()` to rewrite `.txt` flight data requests to `_placeholder.txt` and direct dynamic paths to `_placeholder.html`.
- **iOS Shell Implementation (`AppDelegate.swift` + `Main.storyboard`):** Overrides `router() -> Router` on custom `ViewController: CAPBridgeViewController` with `NextJSRouter: Router`, bound via `customClass="ViewController"` and `customModule="App"` in `Main.storyboard`.
- **Platform Parity Mandate:**
  - Android and iOS shells must mirror the exact set of dynamic prefixes (`/item/`, `/manifestation/`, `/work/`, `/expression/`, `/u/`, `/share/`, `/help/`).
  - Both shells must rewrite `.txt` requests to `_placeholder.txt` before attempting asset filesystem resolution.
  - Static HTML files without extensions (e.g. `/collection`, `/scan`, `/wishlist`) must be served from their compiled `.html` files instead of redirecting to `/index.html`.
  - Automated parity is protected and enforced in CI by `tests/test_mobile_readiness.py:test_mobile_platform_routing_parity` and `test_mobile_dynamic_routes_cover_nextjs_pages`.

### 8. Web UI & Native Mobile Soft-Sync
- **Shared Component Tree:** Both web and native mobile compile from the same Next.js App Router codebase. On mobile viewports (`< 640px` / `sm:hidden`), mobile web browser and native Capacitor webviews render identical UX:
  - 5-button bottom nav (`Home`, `Scan`, `Collection`, `Search`, `Profile`/`Login`).
  - Safe-area insets (`pt-[env(safe-area-inset-top,0px)]` and `pb-[env(safe-area-inset-bottom,0px)]`).
  - Search popup drawer triggered under user's thumb.
  - Consolidated top navbar (scanner button suppressed when bottom bar is active; notification badge hidden when 0; language selector under user avatar).
- **Live Data & Query Invalidation Parity:** Both targets communicate over the REST API and share identical TanStack Query key invalidation patterns (`queryClient.invalidateQueries(...)`), so shelf additions, status updates, or reviews made in the mobile app immediately reflect across active desktop web sessions.
- **URL & Param Transparency:** `useResolvedRouteParam()` ensures canonical URLs like `/item/123` work seamlessly without query string rewrites whether rendered on full-stack web or static native Capacitor export.
- **Deep-Link Handoff:** Branded `/auth-exchange` screen provides one-tap handoff between external mobile browsers and the native app (`iqoqo://auth-exchange`).

## Current State

We are in the **v1.4.x stream (Social Discovery, Households, Multi-Series Graph & Security Hardening)**; `release/1.4.5` builds on shipped **v1.0.0–v1.4.4** (`Valkey 8`, 8-layer OpenObserve, 5–6 hop deep graph, `F2`/`F3` RDF separation, Metadata Lake `C160`, importers `C161`, standalone `iqoqo-cli` `C186`, Nightly ETL `C176`/`C165`/`C177`, Social Discovery `C188`, Family Households `C190`, Multi-Series decimal ordering `C189`, friends-only privacy defaults, POSIX mount ACL hardening, staged `clone.sh` DB dumps, scoped `/api/health?check_drift=1` rate limiting, late `init_celery(app)`, `restore.sh` allowlists, `O_NOFOLLOW` key hardening, and Dependabot fixes) and delivers **v1.4.5** (`fix-lego-sagrada-familia-lookup-and-manual-add`: canonical status `CHECK` parity via `v1_4_5_lego_status_checks` + parity test, scanner LEGO/magazine/audiobook format & set-number preservation, manual LEGO persistence/dedup with `LIKE` wildcard escaping & `ISBN` stripping, Discogs shortcut guard, transactional `scan_barcode()`/`ingest_from_meta(commit=False)`, and npm Dependabot remediations for `minimatch`/`glob`/`tar`).

## Upcoming (v1.4.6 / v1.5.0 & Beyond)

- **Bibliographic Classification (`C178` — Planned)**: Structured `DDC`, `MARC21`, and `UDC` classification notation and authority links on FRBR `Work`/`Expression` entities with RDF/SKOS serialization and faceted browsing.
- **Post-`v1.4.5` Maintenance & Backlog**: Run prod `flask db upgrade` + retry LEGO `21065`, investigate optional P3 Allegro `/offers/listing` HTTP `403` under `user_context`, extract shared `LEGO_ALIAS_SET` helper in scanner UI, propagate `commit=False` into legacy `_ingest_by_hint()` helpers, and track parked ideas in `.context/notes/iqoqo roadmap.md` (`C162` MCP Server remains rejected from `v1.4.x`).
