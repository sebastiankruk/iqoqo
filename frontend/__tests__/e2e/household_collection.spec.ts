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

test.describe("Family / Home Shared Household Collection Lifecycle (C190)", () => {
  test("creates household, previews invite without mutation, joins, browses Home scope, edits shelf & tracks independent reading", async ({
    page,
  }) => {
    await page.context().addCookies([{ name: "iqoqo_session", value: "mock-session", domain: "localhost", path: "/" }]);

    let inviteAccepted = false;
    let currentLocation = "Living Room Shelf 2";
    let bobReadingStatus = "want_to_read";
    let bobReadingMinutes = 0;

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
              id: "22222222-2222-2222-2222-222222222222",
              email: "bob@example.com",
              public_username: "bob_home",
              display_name: "Bob Home",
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

    await page.route("**/api/households/invites/home-tok-123/accept", async route => {
      inviteAccepted = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            already_member: false,
            membership: {
              id: 2,
              household_id: 1,
              user_id: "22222222-2222-2222-2222-222222222222",
              role: "member",
              auto_share_items: true,
            },
            household: {
              id: 1,
              name: "Home Nook",
              member_count: 2,
              shared_item_count: 1,
              my_role: "member",
              auto_share_items: true,
              members: [],
              invites: [],
            },
          },
        }),
      });
    });

    await page.route("**/api/households/invites/home-tok-123", async route => {
      expect(route.request().method()).toBe("GET");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            household_id: 1,
            household_name: "Home Nook",
            household_description: "Living room shelves",
            member_count: 1,
            role: "member",
            already_member: inviteAccepted,
          },
        }),
      });
    });

    await page.route("**/api/households", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: inviteAccepted
            ? [
                {
                  id: 1,
                  name: "Home Nook",
                  description: "Living room shelves",
                  member_count: 2,
                  shared_item_count: 1,
                  my_role: "member",
                  auto_share_items: true,
                  members: [
                    {
                      id: 1,
                      household_id: 1,
                      user_id: "11111111-1111-1111-1111-111111111111",
                      display_name: "Alice Home",
                      public_username: "alice_home",
                      role: "owner",
                      auto_share_items: true,
                    },
                    {
                      id: 2,
                      household_id: 1,
                      user_id: "22222222-2222-2222-2222-222222222222",
                      display_name: "Bob Home",
                      public_username: "bob_home",
                      role: "member",
                      auto_share_items: true,
                    },
                  ],
                  invites: [],
                },
              ]
            : [],
        }),
      });
    });

    await page.route("**/api/items?**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [
            {
              id: 42,
              manifestation_id: 200,
              owner_id: "11111111-1111-1111-1111-111111111111",
              is_owner: false,
              household_id: 1,
              owner_display_name: "Alice Home",
              owner_username: "alice_home",
              physical_location: currentLocation,
              title: "The Hobbit",
              authors: ["J.R.R. Tolkien"],
              status: "read",
              collection_status: "available",
              meta: {},
            },
          ],
          meta: { page: 1, limit: 20, total: 1, pages: 1 },
        }),
      });
    });

    await page.route("**/api/stats/facets**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            category_counts: { book: 1 },
            format_counts: { hardcover: 1 },
            status_counts: { read: 1 },
            collection_counts: {},
            tag_counts: {},
            location_counts: { [currentLocation]: 1 },
            genre_counts: {},
            publisher_counts: {},
          },
        }),
      });
    });

    await page.route("**/api/items/42/my-reading", async route => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { status: string };
        bobReadingStatus = body.status;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            status: bobReadingStatus,
            total_minutes: bobReadingMinutes,
            sessions_count: bobReadingMinutes > 0 ? 1 : 0,
          },
        }),
      });
    });

    await page.route("**/api/items/42/my-reading/sessions", async route => {
      const body = route.request().postDataJSON() as { duration_minutes: number };
      bobReadingMinutes += body.duration_minutes;
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            my_reading: { status: bobReadingStatus, total_minutes: bobReadingMinutes, sessions_count: 1 },
          },
        }),
      });
    });

    await page.route("**/api/items/42", async route => {
      if (route.request().method() === "PUT" || route.request().method() === "PATCH") {
        const body = route.request().postDataJSON() as { physical_location?: string | null };
        if (body.physical_location !== undefined) {
          currentLocation = body.physical_location || "";
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ success: true, data: { id: 42, physical_location: currentLocation } }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: 42,
            manifestation_id: 200,
            owner_id: "11111111-1111-1111-1111-111111111111",
            is_owner: false,
            is_household_member: true,
            household_id: 1,
            household_name: "Home Nook",
            owner_display_name: "Alice Home",
            owner_name: "Alice Home",
            physical_location: currentLocation,
            status: "read",
            collection_status: "available",
            meta: {},
            work: { id: 10, title: "The Hobbit", authors: ["J.R.R. Tolkien"], meta: {} },
            expression: { id: 20, content_type: "book", language: "en" },
            my_reading_summary: { status: bobReadingStatus, total_minutes: bobReadingMinutes, sessions_count: 0 },
          },
        }),
      });
    });

    await page.route("**/api/works/*/parts**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });
    await page.route("**/api/feedback**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });

    // 1. Non-mutating invite preview + explicit join
    await page.goto("/household/join/home-tok-123");
    await expect(page.getByText("Home Nook")).toBeVisible();
    expect(inviteAccepted).toBe(false);
    await page.getByTestId("join-household-confirm").click();
    await page.waitForURL("**/household");
    expect(inviteAccepted).toBe(true);
    await expect(page.getByTestId("household-card-1")).toBeVisible();

    // 2. Browse Home / Family collection scope
    await page.goto("/collection?scope=household");
    await expect(page.getByTestId("scope-household-tab")).toBeVisible();
    await expect(page.getByTestId("card-title").filter({ hasText: "The Hobbit" })).toBeVisible();

    // 3. Edit shelf location + log personal reading on partner's shared copy
    await page.goto("/item/42");
    await expect(page.getByTestId("household-owner-attribution")).toContainText("Alice Home");
    await page.getByTestId("household-location-edit-btn").click();
    await page.getByTestId("household-location-input").fill("Upstairs Hall Shelf");
    await page.getByTestId("household-location-save").click();
    await expect(page.getByTestId("household-location-editor")).toContainText("Upstairs Hall Shelf");

    await page.getByTestId("my-reading-status-select").selectOption("reading");
    await page.getByTestId("my-reading-log-button").click();
    await page.getByRole("button", { name: "+30m" }).click();
    await expect(page.getByTestId("personal-reading-card")).toContainText("30 min");
  });
});
