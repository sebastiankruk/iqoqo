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

test.describe("Scan Duplicate Item Confirmation (C175)", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    await page
      .context()
      .addCookies([{ name: "iqoqo_session", value: "mock-session-c175", domain: "localhost", path: "/" }]);

    await page.route("**/api/profile**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "c175-user",
            email: "c175@iqoqo.local",
            display_name: "Collector",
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

  test("prompts on 409 duplicate in single scan and creates second copy when confirmed", async ({ page }) => {
    await page.route("**/api/lookup/**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            title: "Solaris",
            isbn: "9788308001751",
            manifestation_id: 10,
            data_source: "openlibrary",
          },
        }),
      });
    });

    await page.route("**/api/scan", async route => {
      const body = route.request().postDataJSON() as { confirm_duplicate?: boolean };
      if (!body?.confirm_duplicate) {
        await route.fulfill({
          status: 409,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error: "You already own a copy of this item",
            code: 409,
            data: {
              status: "duplicate_item_confirmation_required",
              match_level: "manifestation",
              manifestation_id: 10,
              existing_items: [{ id: 55, manifestation_id: 10, title: "Solaris", physical_location: "Shelf A" }],
            },
          }),
        });
      } else {
        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: { item_id: 56, manifestation_id: 10, action: "added_to_inventory" },
          }),
        });
      }
    });

    await page.goto("/scan");
    await page.getByTestId("unified-lookup-input").fill("9788308001751");
    await page.getByTestId("unified-lookup-submit").click();

    await page.getByRole("button", { name: /Add to Shelf/i }).click();
    await expect(page.getByTestId("scan-duplicate-warning")).toBeVisible();
    await page.getByTestId("duplicate-confirm-add").click();
    await page.waitForURL("**/item/56");
  });
});
