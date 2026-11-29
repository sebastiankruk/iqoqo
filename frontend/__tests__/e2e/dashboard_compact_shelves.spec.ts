// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>
//
import { test, expect, type APIRequestContext } from "@playwright/test";

const flaskApiUrl = process.env.FLASK_API_URL || "http://127.0.0.1:5000/api";

interface CreatedEntities {
  itemId: number;
  workId: number;
  expressionId: number;
  manifestationId: number;
}

/** Seed a manual FRBR catalog item and return its created item and hierarchy IDs. */
async function createManualCatalogItem(
  request: APIRequestContext,
  authHeaders: Record<string, string>,
  title: string,
  author: string,
  format: string
): Promise<CreatedEntities> {
  const createRes = await request.post(`${flaskApiUrl}/items/manual`, {
    headers: authHeaders,
    data: { Title: title, Authors: [author], Format: format },
  });
  expect(createRes.ok()).toBeTruthy();
  const created = (await createRes.json()) as { data: { item_id: number } };
  const itemId = created.data.item_id;

  const detailRes = await request.get(`${flaskApiUrl}/items/${itemId}`, { headers: authHeaders });
  expect(detailRes.ok()).toBeTruthy();
  const detailJson = (await detailRes.json()) as {
    data: {
      work?: { id: number };
      expression?: { id: number };
      manifestation_id: number;
    };
  };

  return {
    itemId,
    workId: detailJson.data.work!.id,
    expressionId: detailJson.data.expression!.id,
    manifestationId: detailJson.data.manifestation_id,
  };
}

test.describe("Dashboard Compact Reading & Wishlist Shelves E2E (C180)", () => {
  test("renders minimalist compact cover tiles on desktop and mobile while keeping /wishlist cards interactive", async ({
    page,
    request,
  }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    const loginRes = await request.post(`${flaskApiUrl}/auth/login`, {
      data: { email: "e2e-admin@iqoqo.local", password: "E2ETestPassword123!" },
    });
    expect(loginRes.ok()).toBeTruthy();
    const { token } = (await loginRes.json()) as { token: string };
    const authHeaders = { Authorization: `Bearer ${token}` };

    const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

    // 1. Create active reading Book (aspect 2/3) and active reading Vinyl (aspect-square)
    const book = await createManualCatalogItem(
      request,
      authHeaders,
      `C180 Reading Book ${suffix}`,
      "Ursula K. Le Guin",
      "text"
    );
    const patchBookRes = await request.patch(`${flaskApiUrl}/items/${book.itemId}`, {
      headers: authHeaders,
      data: { status: "reading" },
    });
    expect(patchBookRes.ok()).toBeTruthy();

    const vinyl = await createManualCatalogItem(
      request,
      authHeaders,
      `C180 Reading Vinyl ${suffix}`,
      "Miles Davis",
      "vinyl"
    );
    const patchVinylRes = await request.patch(`${flaskApiUrl}/items/${vinyl.itemId}`, {
      headers: authHeaders,
      data: { status: "reading" },
    });
    expect(patchVinylRes.ok()).toBeTruthy();

    // 2. Create a non-owned catalog book and add it to the wishlist
    const wishCatalog = await createManualCatalogItem(
      request,
      authHeaders,
      `C180 Wishlist Book ${suffix}`,
      "Octavia E. Butler",
      "text"
    );
    const delDummyRes = await request.delete(`${flaskApiUrl}/items/${wishCatalog.itemId}`, { headers: authHeaders });
    expect(delDummyRes.ok()).toBeTruthy();

    const wishRes = await request.post(`${flaskApiUrl}/wishlist`, {
      headers: authHeaders,
      data: {
        work_id: wishCatalog.workId,
        expression_id: wishCatalog.expressionId,
        manifestation_id: wishCatalog.manifestationId,
        status: "want_to_read",
      },
    });
    expect(wishRes.status()).toBe(201);
    const wishJson = (await wishRes.json()) as { data: { id: number } };
    const wishlistId = wishJson.data.id;

    // 3. Exchange admin session into browser
    const exchangeRes = await page.request.post("/api/auth-exchange", { data: { token } });
    expect(exchangeRes.ok()).toBeTruthy();

    // 4. Desktop (1280x800) assertions: w-20 (80px), book portrait, vinyl square, zero inline buttons
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    await page.waitForLoadState("networkidle");

    const readingStrip = page.getByTestId("dashboard-reading-strip");
    const wishlistStrip = page.getByTestId("dashboard-wishlist-strip");
    await expect(readingStrip).toBeVisible();
    await expect(wishlistStrip).toBeVisible();

    await expect(readingStrip.locator("button")).toHaveCount(0);
    await expect(wishlistStrip.locator("button")).toHaveCount(0);

    const bookTile = page.getByTestId(`reading-tile-${book.itemId}`);
    const vinylTile = page.getByTestId(`reading-tile-${vinyl.itemId}`);
    const wishlistTile = page.getByTestId(`wishlist-tile-${wishlistId}`);

    await expect(bookTile).toHaveAttribute("href", `/item/${book.itemId}`);
    await expect(vinylTile).toHaveAttribute("href", `/item/${vinyl.itemId}`);
    await expect(wishlistTile).toHaveAttribute("href", `/manifestation/${wishCatalog.manifestationId}`);

    await expect(bookTile).toContainText("Ursula K. Le Guin");
    await expect(vinylTile).toContainText("Miles Davis");
    await expect(wishlistTile).toContainText("Octavia E. Butler");

    const bookBoxDesktop = await bookTile.getByTestId("compact-media-tile-cover").boundingBox();
    const vinylBoxDesktop = await vinylTile.getByTestId("compact-media-tile-cover").boundingBox();
    const wishBoxDesktop = await wishlistTile.getByTestId("compact-media-tile-cover").boundingBox();
    expect(bookBoxDesktop).not.toBeNull();
    expect(vinylBoxDesktop).not.toBeNull();
    expect(wishBoxDesktop).not.toBeNull();
    expect(bookBoxDesktop!.width).toBeGreaterThanOrEqual(72);
    expect(bookBoxDesktop!.width).toBeLessThanOrEqual(88);
    expect(bookBoxDesktop!.height).toBeGreaterThan(bookBoxDesktop!.width);
    expect(vinylBoxDesktop!.width).toBeGreaterThanOrEqual(72);
    expect(vinylBoxDesktop!.width).toBeLessThanOrEqual(88);
    expect(Math.abs(vinylBoxDesktop!.height - vinylBoxDesktop!.width)).toBeLessThanOrEqual(2);
    expect(wishBoxDesktop!.width).toBeGreaterThanOrEqual(72);
    expect(wishBoxDesktop!.width).toBeLessThanOrEqual(88);

    // 5. Mobile (390x844) assertions: w-16 (64px)
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await page.waitForLoadState("networkidle");

    const bookBoxMobile = await bookTile.getByTestId("compact-media-tile-cover").boundingBox();
    const vinylBoxMobile = await vinylTile.getByTestId("compact-media-tile-cover").boundingBox();
    expect(bookBoxMobile).not.toBeNull();
    expect(vinylBoxMobile).not.toBeNull();
    expect(bookBoxMobile!.width).toBeGreaterThanOrEqual(56);
    expect(bookBoxMobile!.width).toBeLessThanOrEqual(72);
    expect(bookBoxMobile!.height).toBeGreaterThan(bookBoxMobile!.width);
    expect(vinylBoxMobile!.width).toBeGreaterThanOrEqual(56);
    expect(vinylBoxMobile!.width).toBeLessThanOrEqual(72);
    expect(Math.abs(vinylBoxMobile!.height - vinylBoxMobile!.width)).toBeLessThanOrEqual(2);

    // 6. Verify /wishlist preserves full interactive WishlistCard controls
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/wishlist");
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("heading", { name: `C180 Wishlist Book ${suffix}` })).toBeVisible();
    await expect(page.getByRole("button", { name: /Remove from wishlist/i }).first()).toBeVisible();
  });
});
