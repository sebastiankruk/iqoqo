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

test.describe("External Collection Import Wizard (C161)", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    await page
      .context()
      .addCookies([{ name: "iqoqo_session", value: "mock-session-c161", domain: "localhost", path: "/" }]);

    await page.route("**/api/profile**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "c161-user",
            email: "c161@iqoqo.local",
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

  test("uploads CSV, previews dry-run counts, and commits async import", async ({ page }) => {
    await page.route("**/api/imports/preview", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            preview_id: "e2e-prev-161",
            source: "goodreads_csv",
            counts: {
              total: 2,
              matched_existing: 0,
              will_create_new: 1,
              duplicate_already_owned: 1,
              unresolvable: 0,
            },
            rows: [
              {
                row_index: 1,
                title: "Dune",
                authors: ["Frank Herbert"],
                identifier: "9780441172719",
                classification: "duplicate_already_owned",
              },
              {
                row_index: 2,
                title: "Hyperion",
                authors: ["Dan Simmons"],
                identifier: "9780553283686",
                classification: "will_create_new",
              },
            ],
          },
        }),
      });
    });

    await page.route("**/api/imports/commit", async route => {
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { task_id: "e2e-task-161", preview_id: "e2e-prev-161", status: "pending" },
        }),
      });
    });

    await page.route("**/api/imports/tasks/e2e-task-161", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            task_id: "e2e-task-161",
            state: "SUCCESS",
            status: "completed",
            created_items: 1,
            created_wishlist: 0,
            skipped_owned: 1,
          },
        }),
      });
    });

    await page.goto("/import");
    await page.getByTestId("import-csv-input").setInputFiles({
      name: "goodreads.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("Book Id,Title\n1,Dune\n2,Hyperion\n"),
    });
    await page.getByTestId("import-preview-button").click();
    await expect(page.getByTestId("import-preview-summary")).toBeVisible();

    await page.getByTestId("import-commit-button").click();
    await expect(page.getByTestId("import-progress-card")).toBeVisible();
    await expect(page.getByRole("link", { name: /View Collection/i })).toBeVisible();
  });
});
