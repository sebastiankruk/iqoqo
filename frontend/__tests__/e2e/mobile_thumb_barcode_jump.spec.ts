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
import { expect, test } from "@playwright/test";

test.describe("Mobile Thumb Search Barcode Jump (C174)", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    await page
      .context()
      .addCookies([{ name: "iqoqo_session", value: "mock-session-c174", domain: "localhost", path: "/" }]);

    await page.route("**/api/profile**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "mobile-c174-user",
            email: "c174@iqoqo.local",
            display_name: "Mobile Collector",
            permissions: ["read:item", "write:item"],
          },
        }),
      });
    });

    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { maintenance_mode: false, federation_head_mode: false },
        }),
      });
    });
  });

  test("jumps to owned /item/<id>, catalog /manifestation/<id>, and /scan handoff on miss", async ({ page }) => {
    await page.route("**/api/items/by-barcode/**", async route => {
      const url = route.request().url();
      if (url.includes("9780441172719")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              found: true,
              barcode: "9780441172719",
              item_id: 42,
              manifestation_id: 10,
              route: "/item/42",
              owned_count: 1,
              items: [{ id: 42, manifestation_id: 10, title: "Dune" }],
            },
          }),
        });
      } else if (url.includes("075678642128")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              found: true,
              barcode: "075678642128",
              item_id: null,
              manifestation_id: 88,
              route: "/manifestation/88",
              owned_count: 0,
              items: [],
            },
          }),
        });
      } else {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              found: false,
              barcode: "9999999999999",
              item_id: null,
              manifestation_id: null,
              route: null,
              owned_count: 0,
              items: [],
            },
          }),
        });
      }
    });

    await page.goto("/");

    // 1. Owned item jump
    await page.locator('.fixed.bottom-0 a[href="/collection?focus=search"]').click();
    await page.getByTestId("thumb-barcode-scan-button").click();
    await page.getByTestId("thumb-barcode-manual-input").fill("9780441172719");
    await page.getByTestId("thumb-barcode-manual-input").press("Enter");
    await page.waitForURL("**/item/42");

    // 2. Catalog-only manifestation jump
    await page.goto("/");
    await page.locator('.fixed.bottom-0 a[href="/collection?focus=search"]').click();
    await page.getByTestId("thumb-barcode-scan-button").click();
    await page.getByTestId("thumb-barcode-manual-input").fill("075678642128");
    await page.getByTestId("thumb-barcode-manual-input").press("Enter");
    await page.waitForURL("**/manifestation/88");

    // 3. Uncataloged miss -> /scan handoff
    await page.goto("/");
    await page.locator('.fixed.bottom-0 a[href="/collection?focus=search"]').click();
    await page.getByTestId("thumb-barcode-scan-button").click();
    await page.getByTestId("thumb-barcode-manual-input").fill("9999999999999");
    await page.getByTestId("thumb-barcode-manual-input").press("Enter");
    await expect(page.getByTestId("thumb-barcode-not-found")).toBeVisible();
    await page.getByTestId("thumb-barcode-not-found").getByRole("button").click();
    await page.waitForURL("**/scan?q=9999999999999");
  });
});
