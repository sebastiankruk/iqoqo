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

test.describe("Social Discovery Hub, Public Profile Actions & Friend Collection Filter (C188)", () => {
  test("discovers local collector on /friends, requests on /u/<username>, and filters /collection?scope=friends", async ({
    page,
  }) => {
    await page.context().addCookies([{ name: "iqoqo_session", value: "mock-session", domain: "localhost", path: "/" }]);

    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { federation_enabled: true, federation_head_mode: false } }),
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
              email: "alice@example.com",
              public_username: "alice",
              display_name: "Alice Collector",
              roles: ["user"],
              permissions: ["read:items", "write:item"],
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

    await page.route("**/api/profile/friends/search**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            items: [],
            local: [
              {
                user_id: "22222222-2222-2222-2222-222222222222",
                username: "bob_reader",
                display_name: "Bob Reader",
                visibility: "friends_only",
                visible_item_count: 3,
                relationship_status: "none",
                friendship_id: null,
                collection_url: "/u/bob_reader",
                is_federated: false,
              },
            ],
            remote: [],
            total: 1,
            limit: 20,
            offset: 0,
          },
        }),
      });
    });

    await page.route("**/api/public/directory/collectors**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { items: [], total: 0, limit: 12, offset: 0 } }),
      });
    });

    await page.route("**/api/profile/friends", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            accepted: [
              {
                friendship_id: 1,
                user_id: "33333333-3333-3333-3333-333333333333",
                username: "carol_books",
                display_name: "Carol Books",
                status: "accepted",
                is_federated: false,
                visible_item_count: 2,
                collection_url: "/u/carol_books",
              },
            ],
            incoming: [],
            outgoing: [],
          },
        }),
      });
    });

    await page.route("**/api/profile/friends/request", async route => {
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { id: 99, status: "pending" } }),
      });
    });

    // 1. Live Find Friends search on /friends
    await page.goto("/friends");
    const searchInput = page.locator("#find-friends-input");
    await expect(searchInput).toBeVisible();
    await searchInput.fill("bob");
    await expect(page.getByText("Bob Reader")).toBeVisible();

    await page.getByRole("button", { name: /Add Friend/i }).click();
    await expect(page.getByTestId("collector-card-bob_reader").getByText("Request Sent")).toBeVisible();

    // 2. Filtering /collection?scope=friends by specific accepted friend
    let requestedOwnerUsername = "";
    await page.route("**/api/stats/facets**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { category_counts: { book: 1 }, format_counts: {}, status_counts: {} },
        }),
      });
    });
    await page.route("**/api/items**", async route => {
      const url = new URL(route.request().url());
      requestedOwnerUsername = url.searchParams.get("owner_username") || "";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [
            {
              id: 501,
              manifestation_id: 901,
              owner_id: "33333333-3333-3333-3333-333333333333",
              owner_username: "carol_books",
              status: "available",
              collection_status: "available",
              title: "Carol's Dune",
              authors: ["Frank Herbert"],
              meta: {},
            },
          ],
          meta: { page: 1, pages: 1, total: 1 },
        }),
      });
    });

    await page.goto("/collection?scope=friends");
    const friendSelect = page.getByTestId("friend-owner-select");
    await expect(friendSelect).toBeVisible();
    await friendSelect.selectOption("carol_books");

    await expect.poll(() => requestedOwnerUsername).toBe("carol_books");
    await expect(page.getByTestId("card-title").filter({ hasText: "Carol's Dune" })).toBeVisible();
  });
});
