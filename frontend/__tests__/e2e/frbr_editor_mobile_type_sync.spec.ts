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
import { test, expect } from "@playwright/test";
import packageJson from "../../package.json" assert { type: "json" };

test.describe("FRBR Editor Mobile Type Sync & Grouped Selector E2E", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { federation_enabled: false, version: packageJson.version },
        }),
      });
    });

    await page.route("**/api/notifications**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { notifications: [], total: 0, unread_count: 0, limit: 20, offset: 0 },
        }),
      });
    });
  });

  test("preserves Expression type, selects grouped Blu-ray on mobile, clears stale Format meta, and persists across reload", async ({
    page,
  }) => {
    await page
      .context()
      .addCookies([{ name: "iqoqo_session", value: "mock-session-admin", domain: "localhost", path: "/" }]);

    await page.route("**/api/profile**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "admin-user-id",
            email: "admin@iqoqo.local",
            display_name: "Admin User",
            roles: ["admin"],
            permissions: ["read:metadata", "write:metadata", "delete:manifestation", "delete:item"],
          },
        }),
      });
    });

    const treeState = {
      work: { id: 101, title: "Live Concert Film #1946", meta: {}, contributions: [], series_memberships: [] },
      expression: {
        id: 202,
        work_id: 101,
        content_type: "music",
        language: "en",
        kind: null,
        meta: {},
        contributions: [],
      },
      manifestation: {
        id: 1946,
        expression_id: 202,
        isbn13: null,
        upc: "012345678905",
        ean: null,
        publisher: "Sony",
        publication_date: "2024-01-15",
        format: "cd",
        format_type: "cd",
        meta: { Format: "cd", Label: "Sony" } as Record<string, string>,
        contributions: [],
      },
      items: [],
    };

    await page.route("**/api/v1/admin/frbr/tree/manifestation/1946**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: treeState }),
      });
    });

    let putPayload: Record<string, unknown> | null = null;
    await page.route("**/api/v1/admin/frbr/manifestation/1946**", async route => {
      if (route.request().method() === "PUT") {
        putPayload = route.request().postDataJSON();
        const nextFormat = String(putPayload?.format_type || putPayload?.format || "bluray");
        treeState.manifestation = {
          ...treeState.manifestation,
          format: nextFormat,
          format_type: nextFormat,
          meta: { Label: "Sony", type: nextFormat },
        };
        treeState.expression = {
          ...treeState.expression,
          content_type: nextFormat === "bluray" ? "movie" : treeState.expression.content_type,
        };
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ success: true, data: { id: 1946 } }),
        });
        return;
      }
      await route.continue();
    });

    await page.goto("/admin/content?tab=metadata&manifestationId=1946");
    await page.waitForLoadState("networkidle");

    // 1. Coherent level tabs without a duplicate Entity Level <select>
    const tablist = page.getByRole("tablist", { name: "Entity Level" });
    await expect(tablist).toBeVisible();
    await expect(page.locator('select[name="format_type"]')).toHaveValue("cd");

    // 2. Stale meta["Format"]: "cd" is stripped from Dynamic Metadata while keeping Label: Sony
    await expect(page.getByTitle("Label")).toBeVisible();
    await expect(page.getByTestId("meta-value-0")).toHaveValue("Sony");
    await expect(page.getByTitle("Format")).toHaveCount(0);
    await expect(page.getByTitle("format")).toHaveCount(0);

    // 3. Expression tab shows exact stored "music" value rather than falling back to "text"
    await page.getByRole("tab", { name: "Expression (F2)" }).click();
    await expect(page.locator('select[name="content_type"]')).toHaveValue("music");

    // 4. Switch back via FRBR tree node, choose grouped Blu-ray format, and save
    await page.getByTestId("tree-node-manifestation").click();
    const formatSelect = page.locator('select[name="format_type"]');
    await expect(formatSelect.locator('optgroup[label="Movie"]')).toHaveCount(1);
    await formatSelect.selectOption("bluray");
    await expect(formatSelect).toHaveValue("bluray");

    await page.getByRole("button", { name: /Save Manifestation/i }).click();
    await expect.poll(() => putPayload).not.toBeNull();
    expect(putPayload).toMatchObject({
      format_type: "bluray",
      format: "bluray",
    });

    // 5. Reload mobile page and confirm persisted format_type + adapted Expression content_type
    await page.reload();
    await page.waitForLoadState("networkidle");
    await expect(page.locator('select[name="format_type"]')).toHaveValue("bluray");
    await expect(page.getByTitle("Label")).toBeVisible();
    await expect(page.getByTitle("Format")).toHaveCount(0);

    await page.getByRole("tab", { name: "Expression (F2)" }).click();
    await expect(page.locator('select[name="content_type"]')).toHaveValue("movie");
  });
});
