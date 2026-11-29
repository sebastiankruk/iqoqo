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
import { test, expect, type APIRequestContext } from "@playwright/test";

const flaskApiUrl = process.env.FLASK_API_URL || "http://127.0.0.1:5000/api";

interface SeededManifestation {
  token: string;
  authHeaders: Record<string, string>;
  workId: number;
  expressionId: number;
  manifestationId: number;
}

/** Seed a fresh Work -> Expression -> Manifestation via the E2E Flask backend as e2e-admin. */
async function seedManifestation(request: APIRequestContext): Promise<SeededManifestation> {
  const loginRes = await request.post(`${flaskApiUrl}/auth/login`, {
    data: { email: "e2e-admin@iqoqo.local", password: "E2ETestPassword123!" },
  });
  expect(loginRes.ok()).toBeTruthy();
  const { token } = (await loginRes.json()) as { token: string };
  const authHeaders = { Authorization: `Bearer ${token}` };

  const uniqueTitle = `C166 Semantic Links Solaris ${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  const createRes = await request.post(`${flaskApiUrl}/items/manual`, {
    headers: authHeaders,
    data: {
      Title: uniqueTitle,
      Authors: ["Stanisław Lem"],
      Format: "text",
    },
  });
  expect(createRes.ok()).toBeTruthy();
  const created = (await createRes.json()) as { data: { item_id: number } };

  const itemRes = await request.get(`${flaskApiUrl}/items/${created.data.item_id}`, {
    headers: authHeaders,
  });
  expect(itemRes.ok()).toBeTruthy();
  const itemJson = (await itemRes.json()) as {
    data: { work?: { id: number }; expression?: { id: number }; manifestation_id?: number };
  };

  const workId = itemJson.data.work?.id;
  const expressionId = itemJson.data.expression?.id;
  const manifestationId = itemJson.data.manifestation_id;
  expect(workId).toBeTruthy();
  expect(expressionId).toBeTruthy();
  expect(manifestationId).toBeTruthy();

  return {
    token,
    authHeaders,
    workId: workId!,
    expressionId: expressionId!,
    manifestationId: manifestationId!,
  };
}

test.describe("Manual LOD & Simple URL Linking E2E (C166)", () => {
  test("authorized curator attaches and removes formal LOD and custom_url links", async ({ page, request }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    const { token, workId, manifestationId } = await seedManifestation(request);

    const exchangeRes = await page.request.post("/api/auth-exchange", { data: { token } });
    expect(exchangeRes.ok()).toBeTruthy();

    await page.goto(`/manifestation/${manifestationId}`);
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

    // 3. Reload to verify persistence in PostgreSQL
    await page.reload();
    await page.waitForLoadState("networkidle");
    await expect(page.getByTestId("semantic-link-badge-wikidata")).toHaveText("Wikidata");
    await expect(page.getByRole("link", { name: /Solaris \(Wikidata\)/ })).toBeVisible();
    await expect(page.getByTestId("semantic-link-badge-custom_url")).toHaveText("Simple URL");
    await expect(page.getByRole("link", { name: /Official Lem Page/ })).toBeVisible();

    // 4. Delete the custom URL link cleanly
    const customRow = page.locator('[data-testid^="semantic-link-row-"]', { hasText: "Official Lem Page" });
    await customRow.getByRole("button", { name: "Remove link" }).click();
    await expect(page.getByRole("link", { name: /Official Lem Page/ })).toHaveCount(0);
    await expect(page.getByRole("link", { name: /Solaris \(Wikidata\)/ })).toBeVisible();

    // 5. Verify Work-level link renders directly on /work/<workId>
    await page.goto(`/work/${workId}`);
    await page.waitForLoadState("networkidle");
    await expect(page.getByTestId("semantic-link-badge-wikidata")).toHaveText("Wikidata");
    await expect(page.getByRole("link", { name: /Solaris \(Wikidata\)/ })).toBeVisible();
  });

  test("standard user views links in read-only mode without curator controls", async ({ page, request }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    const { authHeaders, workId, manifestationId } = await seedManifestation(request);

    const createLinkRes = await request.post(`${flaskApiUrl}/semantic-links`, {
      headers: authHeaders,
      data: {
        entity_type: "work",
        entity_id: workId,
        authority: "custom_url",
        external_uri: "https://lem.pl/ksiazki/solaris-readonly",
        pref_label: "Official Lem Page",
      },
    });
    expect(createLinkRes.ok()).toBeTruthy();

    const borrowerLoginRes = await request.post(`${flaskApiUrl}/auth/login`, {
      data: { email: "borrower@iqoqo.local", password: "SecurePassword123!" },
    });
    expect(borrowerLoginRes.ok()).toBeTruthy();
    const { token: borrowerToken } = (await borrowerLoginRes.json()) as { token: string };

    const exchangeRes = await page.request.post("/api/auth-exchange", { data: { token: borrowerToken } });
    expect(exchangeRes.ok()).toBeTruthy();

    await page.goto(`/manifestation/${manifestationId}`);
    await page.waitForLoadState("networkidle");

    await expect(page.getByTestId("semantic-link-badge-custom_url")).toHaveText("Simple URL");
    await expect(page.getByRole("link", { name: /Official Lem Page/ })).toBeVisible();
    await expect(page.getByTestId("semantic-links-add-button")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Remove link/i })).toHaveCount(0);
  });
});
