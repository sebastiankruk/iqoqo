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

import { expect, test } from "@playwright/test";

test.describe("Multi-Series Navigation & Curator Reordering (C189)", () => {
  test("navigates dual-series Prev/Next links and reorders decimal positions on Series Shelf", async ({ page }) => {
    await page.context().addCookies([{ name: "iqoqo_session", value: "mock-session", domain: "localhost", path: "/" }]);

    let w10Seq = 1.5;
    let w10Label: string | null = "Interlude 1.5";

    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { federation_enabled: false, federation_head_mode: false } }),
      });
    });

    await page.route(
      url => url.pathname === "/api/profile/" || url.pathname === "/api/profile",
      async route => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              id: "11111111-1111-1111-1111-111111111111",
              email: "curator@example.com",
              public_username: "curator",
              roles: ["contributor"],
              permissions: ["read:items", "write:metadata"],
            },
          }),
        });
      }
    );

    await page.route("**/api/notifications**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { items: [], unread_count: 0 } }),
      });
    });

    await page.route("**/api/wishlist**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });

    await page.route("**/api/semantic/links**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });

    await page.route("**/api/works/10", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: 10,
            title: "The Well of Ascension",
            authors: ["Brandon Sanderson"],
            expressions: [],
            series_memberships: [
              {
                id: 1,
                series_work_id: 100,
                title: "Mistborn Era 1",
                sequence: 2,
                sequence_order: 2,
                previous_work: { id: 9, title: "The Final Empire" },
                next_work: { id: 11, title: "The Hero of Ages" },
              },
              {
                id: 2,
                series_work_id: 200,
                title: "The Cosmere",
                sequence: 1,
                sequence_order: w10Seq,
                volume_label: w10Label,
                previous_work: { id: 8, title: "Elantris" },
                next_work: { id: 12, title: "Warbreaker" },
              },
            ],
          },
        }),
      });
    });

    await page.route("**/api/works/11", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: 11,
            title: "The Hero of Ages",
            authors: ["Brandon Sanderson"],
            expressions: [],
            series_memberships: [
              {
                id: 3,
                series_work_id: 100,
                title: "Mistborn Era 1",
                sequence: 3,
                sequence_order: 3,
                previous_work: { id: 10, title: "The Well of Ascension" },
                next_work: null,
              },
            ],
          },
        }),
      });
    });

    await page.route("**/api/works/100", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: 100,
            title: "Mistborn Era 1",
            authors: ["Brandon Sanderson"],
            work_kind: "series",
            expressions: [],
            series_memberships: [],
          },
        }),
      });
    });

    await page.route("**/api/works/100/series-entries**", async route => {
      if (route.request().method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              series: { id: 100, title: "Mistborn Era 1", work_kind: "series" },
              summary: { total_entries: 2, owned_count: 1, read_count: 1, wishlist_count: 0 },
              pagination: { total: 2, limit: 24, offset: 0, has_more: false },
              entries: [
                {
                  id: 1,
                  work_id: 10,
                  series_work_id: 100,
                  title: "The Well of Ascension",
                  authors: ["Brandon Sanderson"],
                  sequence: 1,
                  sequence_order: w10Seq,
                  volume_label: w10Label,
                  source: "manual",
                  user_owns: true,
                  work_reading_status: "read",
                  in_wishlist: false,
                },
                {
                  id: 2,
                  work_id: 11,
                  series_work_id: 100,
                  title: "The Hero of Ages",
                  authors: ["Brandon Sanderson"],
                  sequence: 3,
                  sequence_order: 3,
                  volume_label: null,
                  source: "wikidata",
                  user_owns: false,
                  work_reading_status: null,
                  in_wishlist: false,
                },
              ],
            },
          }),
        });
        return;
      }
      await route.continue();
    });

    await page.route("**/api/works/100/series-entries/reorder", async route => {
      const body = route.request().postDataJSON() as {
        entries: Array<{ work_id: number; sequence_order: number; volume_label: string | null }>;
      };
      const first = body.entries.find(e => e.work_id === 10);
      if (first) {
        w10Seq = first.sequence_order;
        w10Label = first.volume_label;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });

    // 1. Open member Work 10 showing dual series nav bars and navigate Next -> Work 11
    await page.goto("/work/10");
    await expect(page.getByTestId("series-nav-row-100")).toBeVisible();
    await expect(page.getByTestId("series-nav-row-200")).toBeVisible();

    await page.getByTestId("series-next-link-100").click();
    await expect(page).toHaveURL(/\/work\/11/);
    await expect(page.getByRole("heading", { name: "The Hero of Ages" })).toBeVisible();

    // 2. Visit series container /work/100 and reorder entry #10 to 2.5
    await page.goto("/work/100");
    await expect(page.getByTestId("series-shelf-section")).toBeVisible();
    await page.getByTestId("series-curate-order-btn").click();
    await page.getByLabel("sequence-10").fill("2.5");
    await page.getByLabel("volume-label-10").fill("Part 2.5");
    await page.getByTestId("series-save-order-btn").click();

    await expect(page.getByTestId("series-shelf-entry-10").getByText("Part 2.5")).toBeVisible();
  });
});
