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
import { test, expect, type Page } from "@playwright/test";
import packageJson from "../../package.json" assert { type: "json" };

interface MockSemanticLink {
  id: number;
  entity_type: string;
  entity_id: number;
  authority: string;
  external_uri: string;
  pref_label: string | null;
  confidence: number;
  match_strategy: string | null;
  verified: boolean;
  status: string;
}

/** Setup common API mocks for /manifestation/1946 semantic-links E2E tests. */
async function setupManifestationMocks(
  page: Page,
  options: { permissions: string[]; initialLinks: MockSemanticLink[] }
) {
  let nextId = 900;
  let links: MockSemanticLink[] = [...options.initialLinks];

  await page.addInitScript(() => {
    window.localStorage.setItem("iqoqo-cookie-consent", "true");
  });

  await page
    .context()
    .addCookies([{ name: "iqoqo_session", value: "mock-session-token", domain: "localhost", path: "/" }]);

  await page.route("**/api/**", async route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();

    if (path === "/api/config") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { federation_enabled: false, federation_head_mode: false, version: packageJson.version },
        }),
      });
    }

    if (path === "/api/profile" || path === "/api/profile/") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "test-user-id",
            email: "curator@iqoqo.local",
            display_name: "Catalog Curator",
            roles: ["admin"],
            permissions: options.permissions,
          },
        }),
      });
    }

    if (path.startsWith("/api/notifications")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { notifications: [], total: 0, unread_count: 0, limit: 20, offset: 0 },
        }),
      });
    }

    if (path === "/api/manifestations/1946") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: 1946,
            expression_id: 202,
            work_id: 101,
            title: "Solaris",
            authors: ["Stanisław Lem"],
            content_type: "text",
            format: "book",
            format_type: "book",
            publisher: "Wydawnictwo Literackie",
            year: 1961,
            user_owns: false,
            owner_count: 1,
            meta: { type: "book" },
          },
        }),
      });
    }

    if (path === "/api/manifestations/1946/semantic-links" && method === "GET") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            manifestation_id: 1946,
            total: links.length,
            links,
            grouped: {},
          },
          error: null,
        }),
      });
    }

    if (path === "/api/semantic-links" && method === "POST") {
      const payload = req.postDataJSON() as {
        entity_type: string;
        entity_id: number;
        authority: string;
        external_uri: string;
        pref_label?: string;
      };
      const created: MockSemanticLink = {
        id: nextId++,
        entity_type: payload.entity_type,
        entity_id: payload.entity_id,
        authority: payload.authority,
        external_uri: payload.external_uri,
        pref_label: payload.pref_label ?? null,
        confidence: 1.0,
        match_strategy: "manual",
        verified: true,
        status: "accepted",
      };
      links = [...links, created];
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: created, error: null }),
      });
    }

    const manifDeleteMatch = path.match(/^\/api\/manifestations\/1946\/semantic-links\/(\d+)$/);
    if (manifDeleteMatch && method === "DELETE") {
      const linkId = Number(manifDeleteMatch[1]);
      links = links.filter(l => l.id !== linkId);
      return route.fulfill({ status: 204, body: "" });
    }

    if (path === "/api/manifestations/1946/images") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: [] }),
      });
    }

    if (path === "/api/manifestations/1946/stats") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            manifestation_id: 1946,
            total_items: 0,
            reader_count: 0,
            completed_count: 0,
            avg_reading_days: null,
            avg_session_minutes: null,
            popularity_over_time: [],
          },
        }),
      });
    }

    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ success: true, data: [] }),
    });
  });
}

test.describe("Manual LOD & Simple URL Linking E2E (C166)", () => {
  test("authorized curator attaches and removes formal LOD and custom_url links", async ({ page }) => {
    await setupManifestationMocks(page, {
      permissions: ["read:metadata", "write:metadata"],
      initialLinks: [],
    });

    await page.goto("/manifestation/1946");
    await page.waitForLoadState("networkidle");

    // 1. Add formal Wikidata link on Work level
    await page.getByTestId("semantic-links-add-button").click();
    await page.locator('select[name="entity_type"]').selectOption("work");
    await page.locator('select[name="authority"]').selectOption("wikidata");
    await page.locator('input[name="external_uri"]').fill("https://www.wikidata.org/wiki/Q261281");
    await page.locator('input[name="pref_label"]').fill("Solaris (Wikidata)");
    await page.getByTestId("semantic-links-submit-button").click();

    await expect(page.getByTestId("semantic-link-badge-wikidata")).toHaveText("Wikidata");
    await expect(page.getByRole("link", { name: /Solaris \(Wikidata\)/ })).toBeVisible();

    // 2. Add Simple URL reference on Manifestation level
    await page.getByTestId("semantic-links-add-button").click();
    await page.locator('select[name="entity_type"]').selectOption("manifestation");
    await page.locator('select[name="authority"]').selectOption("custom_url");
    await page.locator('input[name="external_uri"]').fill("https://lem.pl/ksiazki/solaris");
    await page.locator('input[name="pref_label"]').fill("Official Lem Page");
    await page.getByTestId("semantic-links-submit-button").click();

    await expect(page.getByTestId("semantic-link-badge-custom_url")).toHaveText("Simple URL");
    await expect(page.getByRole("link", { name: /Official Lem Page/ })).toBeVisible();

    // 3. Delete the custom URL link cleanly
    const customRow = page.locator('[data-testid="semantic-link-row-901"]');
    await customRow.getByRole("button", { name: "Remove link" }).click();
    await expect(page.getByRole("link", { name: /Official Lem Page/ })).toHaveCount(0);
    await expect(page.getByRole("link", { name: /Solaris \(Wikidata\)/ })).toBeVisible();
  });

  test("standard user views links in read-only mode without curator controls", async ({ page }) => {
    await setupManifestationMocks(page, {
      permissions: ["read:metadata"],
      initialLinks: [
        {
          id: 77,
          entity_type: "work",
          entity_id: 101,
          authority: "custom_url",
          external_uri: "https://lem.pl/ksiazki/solaris",
          pref_label: "Official Lem Page",
          confidence: 1.0,
          match_strategy: "manual",
          verified: true,
          status: "accepted",
        },
      ],
    });

    await page.goto("/manifestation/1946");
    await page.waitForLoadState("networkidle");

    await expect(page.getByTestId("semantic-link-badge-custom_url")).toHaveText("Simple URL");
    await expect(page.getByRole("link", { name: /Official Lem Page/ })).toBeVisible();
    await expect(page.getByTestId("semantic-links-add-button")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Remove link/i })).toHaveCount(0);
  });
});
