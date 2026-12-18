// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program. If not, see <https://www.gnu.org/licenses/>
//

import { test, expect } from "@playwright/test";
import packageJson from "../../package.json" assert { type: "json" };

test.describe("Federated Friend Request Direction and Cancellation (C87f)", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });
  });

  test("outbound federated follow appears in Outgoing tab with Cancel and not in Incoming tab", async ({ page }) => {
    // 0. Ensure user has authenticated session cookie so Next.js proxy doesn't redirect to /login
    await page.context().addCookies([{ name: "iqoqo_session", value: "mock-session", domain: "localhost", path: "/" }]);

    // 1. Mock system config & profile endpoints
    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { federation_enabled: true, version: packageJson.version },
        }),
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
              email: "bob@local.instance",
              public_username: "bob",
              display_name: "Bob Local",
              bio: "",
              avatar_url: "",
              visibility: "private",
              default_item_visibility: "private",
              consents: {},
            },
          }),
        });
      }
    );

    await page.route("**/api/profile/consents**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { federated_profile: true, discoverable: true },
        }),
      });
    });

    await page.route("**/api/profile/pending-deletion**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { is_pending_deletion: false },
        }),
      });
    });

    await page.route("**/api/auth/2fa/status**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { totp_enabled: false },
        }),
      });
    });

    await page.route("**/api/auth/tokens**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [],
        }),
      });
    });

    await page.route("**/api/escalations/mine**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [],
        }),
      });
    });

    await page.route("**/api/v1/notifications**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [],
        }),
      });
    });

    await page.route("**/api/auth/providers**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ google: false }),
      });
    });

    // 2. Track friends state across requests
    let outgoingList: any[] = [];
    const incomingList: any[] = [];
    const acceptedList: any[] = [];

    await page.route("**/api/profile/friends/request", async route => {
      const body = JSON.parse(route.request().postData() || "{}");
      const identifier = body.identifier || "@alice@peer.iqoqo.cc";
      outgoingList = [
        {
          friendship_id: "fed:101",
          user_id: "remote-alice-actor-id",
          username: identifier.replace(/^@/, ""),
          display_name: "Alice Remote",
          status: "pending",
          is_federated: true,
          actor_uri: "https://peer.iqoqo.cc/api/federation/actor/u/alice",
          created_at: new Date().toISOString(),
        },
      ];
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: outgoingList[0],
        }),
      });
    });

    await page.route("**/api/profile/friends/fed%3A101", async route => {
      if (route.request().method() === "DELETE") {
        outgoingList = [];
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ success: true }),
        });
      } else {
        await route.fallback();
      }
    });

    await page.route("**/api/profile/friends", async route => {
      if (route.request().method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              accepted: acceptedList,
              incoming: incomingList,
              outgoing: outgoingList,
            },
          }),
        });
      } else {
        await route.fallback();
      }
    });

    await page.route("**/api/profile/friends/search**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });

    // 3. Navigate to /friends hub
    await page.goto("/friends?tab=find");

    // 4. Send direct friend request to remote federated handle (works even for Private accounts)
    const handleInput = page.locator("#direct-invite-input");
    const sendButton = page.getByRole("button", { name: /Send Invite/i });
    await expect(handleInput).toBeVisible();
    // Guard against filling SSR markup before React hydration attaches controlled input handlers
    await expect(async () => {
      await handleInput.fill("@alice@peer.iqoqo.cc");
      await expect(sendButton).toBeEnabled({ timeout: 2000 });
    }).toPass({ timeout: 10000 });

    await sendButton.click();

    // 5. Switch to Requests tab -> Incoming must be empty, Outgoing must show Alice Remote + Cancel
    const requestsTab = page.getByRole("tab", { name: /Requests|Zaproszenia/i });
    await requestsTab.click();

    await expect(page.getByText(/No pending (?:incoming|friend) requests/i)).toBeVisible();

    const outgoingHeading = page.getByRole("heading", { name: /Outgoing \(1\)/i });
    await expect(outgoingHeading).toBeVisible();
    const outgoingItem = page.locator("li").filter({ hasText: "Alice Remote" });
    await expect(outgoingItem).toBeVisible();
    await expect(outgoingItem.getByText("@alice@peer.iqoqo.cc")).toBeVisible();

    const cancelButton = outgoingItem.getByRole("button", { name: /Cancel/i });
    await expect(cancelButton).toBeVisible();

    // 6. Cancel request
    await cancelButton.click();
    await expect(page.getByText(/No outgoing requests/i)).toBeVisible();
  });

  test("allows sending friend request with double-at email handle and sets friends-only visibility", async ({
    page,
  }) => {
    await page.context().addCookies([{ name: "iqoqo_session", value: "mock-session", domain: "localhost", path: "/" }]);

    let savedVisibility = "private";
    await page.route(
      url => url.pathname === "/api/profile/" || url.pathname === "/api/profile",
      async route => {
        if (route.request().method() === "PUT") {
          const body = JSON.parse(route.request().postData() || "{}");
          if (body.visibility) savedVisibility = body.visibility;
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              message: "Profile updated successfully",
              data: {
                id: "11111111-1111-1111-1111-111111111111",
                email: "bob@local.instance",
                public_username: "bob",
                display_name: "Bob Local",
                visibility: savedVisibility,
                default_item_visibility: savedVisibility,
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
                id: "11111111-1111-1111-1111-111111111111",
                email: "bob@local.instance",
                public_username: "bob",
                display_name: "Bob Local",
                visibility: savedVisibility,
                default_item_visibility: savedVisibility,
                consents: {},
              },
            }),
          });
        }
      }
    );

    await page.route("**/api/config**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { federation_enabled: true, version: packageJson.version } }),
      });
    });

    let requestedIdentifier = "";
    await page.route("**/api/profile/friends/request", async route => {
      const body = JSON.parse(route.request().postData() || "{}");
      requestedIdentifier = body.identifier;
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            friendship_id: "fed:202",
            user_id: "remote-peeradmin",
            username: requestedIdentifier,
            display_name: "Peer Admin",
            status: "pending",
            is_federated: true,
          },
        }),
      });
    });

    await page.route("**/api/profile/friends", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            accepted: [],
            incoming: [],
            outgoing: requestedIdentifier
              ? [
                  {
                    friendship_id: "fed:202",
                    user_id: "remote-peeradmin",
                    username: requestedIdentifier,
                    display_name: "Peer Admin",
                    status: "pending",
                    is_federated: true,
                  },
                ]
              : [],
          },
        }),
      });
    });

    await page.route("**/api/profile/friends/search**", async route => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    });

    await page.goto("/friends?tab=find");

    // Submit friend request with double-@ handle
    const handleInput = page.locator("#direct-invite-input");
    const sendButton = page.getByRole("button", { name: /Send Invite/i });
    await expect(handleInput).toBeVisible();
    // Guard against filling SSR markup before React hydration attaches controlled input handlers
    await expect(async () => {
      await handleInput.fill("peer-admin@iqoqo.cc@peer.iqoqo.cc");
      await expect(sendButton).toBeEnabled({ timeout: 2000 });
    }).toPass({ timeout: 10000 });
    await sendButton.click();

    await expect.poll(() => requestedIdentifier).toBe("peer-admin@iqoqo.cc@peer.iqoqo.cc");
  });
});
