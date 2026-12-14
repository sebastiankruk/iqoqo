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

test.describe("Admin Duplicates Bulk Review", () => {
  test("multi-selects candidates and executes bulk dismiss and bulk merge", async ({ page }) => {
    let candidates = [
      {
        id: 10,
        entity_tier: "manifestation",
        source_id: 101,
        target_id: 102,
        resolution_source: "llama",
        confidence: 0.85,
        llm_reasoning: "Same edition",
        status: "pending",
        source: { id: 101, title: "Book A", creators: ["Author"], item_count: 1 },
        target: { id: 102, title: "Book A (2)", creators: ["Author"], item_count: 0 },
      },
      {
        id: 11,
        entity_tier: "work",
        source_id: 201,
        target_id: 202,
        resolution_source: "llama",
        confidence: 0.78,
        llm_reasoning: "Same work",
        status: "pending",
        source: { id: 201, title: "Work B", creators: ["Author"], item_count: 1 },
        target: { id: 202, title: "Work B2", creators: ["Author"], item_count: 0 },
      },
    ];

    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    await page
      .context()
      .addCookies([{ name: "iqoqo_session", value: "mock-session-dup", domain: "localhost", path: "/" }]);

    await page.route("**/api/profile**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "admin-1",
            email: "admin@iqoqo.local",
            display_name: "Admin User",
            roles: ["admin"],
            permissions: ["write:metadata", "read:metadata"],
          },
        }),
      });
    });

    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { maintenance_mode: false } }),
      });
    });

    await page.route("**/api/v1/admin/duplicates**", async route => {
      const url = route.request().url();
      if (url.endsWith("/bulk-dismiss") && route.request().method() === "POST") {
        const body = route.request().postDataJSON() as { candidate_ids: number[] };
        candidates = candidates.filter(c => !body.candidate_ids.includes(c.id));
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              dismissed: body.candidate_ids.length,
              succeeded_count: body.candidate_ids.length,
              failed: 0,
              failed_count: 0,
              errors: [],
            },
          }),
        });
        return;
      }
      if (url.endsWith("/bulk-merge") && route.request().method() === "POST") {
        const body = route.request().postDataJSON() as { items: Array<{ candidate_id: number }> };
        const ids = body.items.map(i => i.candidate_id);
        candidates = candidates.filter(c => !ids.includes(c.id));
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: { merged: ids.length, succeeded_count: ids.length, failed: 0, failed_count: 0, errors: [] },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: candidates,
          meta: { total: candidates.length, page: 1, limit: 10 },
        }),
      });
    });

    await page.goto("/admin/duplicates");
    await expect(page.getByTestId("select-duplicate-10")).toBeVisible();

    await page.getByTestId("select-duplicate-10").click();
    await expect(page.getByTestId("bulk-duplicate-toolbar")).toBeVisible();
    await page.getByTestId("bulk-merge-btn").click();
    await page.getByTestId("confirm-bulk-duplicate-action").click();

    await expect(page.getByTestId("select-duplicate-10")).toHaveCount(0);
    await expect(page.getByTestId("select-all-visible-duplicates")).toBeVisible();

    await page.getByTestId("select-all-visible-duplicates").click();
    await page.getByTestId("bulk-dismiss-btn").click();
    await page.getByTestId("confirm-bulk-duplicate-action").click();

    await expect(page.getByTestId("duplicate-total")).toContainText("0 candidates");
  });
});
