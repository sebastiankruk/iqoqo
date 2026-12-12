## Context

See `proposal.md` for user motivation. `frontend/components/dashboard/navbar.tsx` renders the Mobile Thumb Search Popup (`searchPopupOpen`), and `frontend/lib/capacitor/offline-cache.ts` provides `findOfflineDuplicate()`. Existing `/api/lookup/<barcode>` hits external providers and creates catalog entries, making it slower and inappropriate when a collector only wants to jump immediately to an item already in their hands.

## Goals / Non-Goals

**Goals:**

- Resolve local barcodes/identifiers in a single fast read-only endpoint (`GET /api/items/by-barcode/<barcode>`) strictly respecting item ownership and privacy.
- Offer seamless 1-tap barcode scanning inside the Mobile Thumb Search Popup across native Capacitor and mobile web browsers, with offline fallback.

**Non-Goals:**

- Triggering external API ingestion inside `/api/items/by-barcode/<barcode>` (unknown barcodes route cleanly to `/scan?q=<barcode>`).
- Altering desktop top-navbar search behavior.

## Decisions

1. **Read-Only Local Resolution (`GET /api/items/by-barcode/<barcode>`):**
   - Check `Item.local_barcode == clean_code` (strictly `Item.owner_id == current_user_id`) and `Manifestation` (`isbn13`, `ean`, `upc`, `barcode`, `full_barcode`) joined with caller's owned `Item`s first.
   - If caller owns `1` copy -> return `item_id` + `route: "/item/<id>"`. If caller owns `> 1` copies -> return `items[]` (capped/bounded SQL query) so UI renders an instant copy selector or routes to `/collection?q=<barcode>`.
   - If caller owns `0` copies but a catalog `Manifestation` exists -> return `found: true, item_id: null, manifestation_id` (`route: "/manifestation/<id>"`). Never return another user's private `Item`.
2. **Mobile Popup Scanner Integration (`frontend/components/dashboard/navbar.tsx`):**
   - Place a compact barcode-scan icon button inside the mobile thumb search bar beside the text input.
   - On Capacitor native (`isNativeApp()`), invoke the native barcode scanner plugin directly; on mobile web, open a lightweight camera/ZXing modal that releases `MediaStream` tracks immediately upon scan or cancel.
   - On network failure/offline, query `findOfflineDuplicate(barcode)` and route to `/item/<id>` (or `/collection?q=<barcode>`) cleanly.
   - Respect `FEDERATION_HEAD_MODE`: if uncataloged, omit `/scan` creation CTA and offer `/federation/directory` or plain info toast.

## Risks / Trade-offs

- **Risk:** Camera modal inside `Navbar` could leak active `MediaStream` handles across route transitions. → **Mitigation:** Centralize cleanup inside `useEffect` unmount + modal close handlers, mirroring existing `/scan` camera teardown.
- **Risk:** Multi-copy owned items (e.g., two copies in different rooms) need unambiguous jump behavior. → **Mitigation:** Return `items[]` summary (`id`, `physical_location`, `status`) so UI lets user pick copy in 1 tap or open `/collection?q=<barcode>`.
