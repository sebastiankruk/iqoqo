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
    await page.addInitScript(() => {
      window.localStorage.setItem("iqoqo-cookie-consent", "true");
    });

    const flaskApiUrl = process.env.FLASK_API_URL || "http://127.0.0.1:5000/api";
    const loginRes = await page.request.post(`${flaskApiUrl}/auth/login`, {
      data: { email: "e2e-admin@iqoqo.local", password: "E2ETestPassword123!" },
    });
    expect(loginRes.ok()).toBeTruthy();
    const { token } = (await loginRes.json()) as { token: string };
    const authHeaders = { Authorization: `Bearer ${token}` };

    const exchangeRes = await page.request.post("/api/auth-exchange", { data: { token } });
    expect(exchangeRes.ok()).toBeTruthy();

    const createdItemIds: number[] = [];
    const suffix = Date.now();
    const createWorkForTitle = async (title: string): Promise<number> => {
      const createRes = await page.request.post(`${flaskApiUrl}/items/manual`, {
        headers: authHeaders,
        data: { Title: title, Authors: ["E2E Series Author"], Format: "text" },
      });
      expect(createRes.ok()).toBeTruthy();
      const created = (await createRes.json()) as { data: { item_id: number } };
      createdItemIds.push(created.data.item_id);
      const itemRes = await page.request.get(`${flaskApiUrl}/items/${created.data.item_id}`, {
        headers: authHeaders,
      });
      expect(itemRes.ok()).toBeTruthy();
      const itemJson = (await itemRes.json()) as { data: { work?: { id: number }; work_id?: number } };
      const wid = itemJson.data.work?.id ?? itemJson.data.work_id;
      expect(wid).toBeTruthy();
      return wid!;
    };

    try {
      const wA1 = await createWorkForTitle(`E2E Series Alpha One ${suffix}`);
      const wBridge = await createWorkForTitle(`E2E Bridge Novel ${suffix}`);
      const wA3 = await createWorkForTitle(`E2E Series Alpha Three ${suffix}`);
      const wB1 = await createWorkForTitle(`E2E Series Beta One ${suffix}`);

      const attachSeries = async (
        workId: number,
        seriesTitle: string,
        sequenceOrder: number,
        volumeLabel?: string
      ): Promise<number> => {
        const res = await page.request.post(`${flaskApiUrl}/works/${workId}/series`, {
          headers: authHeaders,
          data: {
            series_title: seriesTitle,
            sequence_order: sequenceOrder,
            volume_label: volumeLabel,
          },
        });
        expect(res.ok(), `attach series failed: ${res.status()} ${await res.text()}`).toBeTruthy();
        const json = (await res.json()) as { data: { series_work_id: number } };
        return json.data.series_work_id;
      };

      const seriesATitle = `E2E Main Cycle ${suffix}`;
      const seriesBTitle = `E2E Companion Cycle ${suffix}`;

      const seriesAId = await attachSeries(wA1, seriesATitle, 1.0, "Book 1");
      await attachSeries(wBridge, seriesATitle, 2.0, "Book 2");
      await attachSeries(wA3, seriesATitle, 3.0, "Book 3");

      await attachSeries(wB1, seriesBTitle, 1.0, "Vol 1");
      const seriesBId = await attachSeries(wBridge, seriesBTitle, 1.5, "Interlude 1.5");

      // 1. Open Bridge Work before SSR cache warms up and verify dual Prev/Next navigation bars
      await page.goto(`/work/${wBridge}`);
      await page.waitForLoadState("networkidle");

      await expect(page.getByTestId(`series-nav-row-${seriesAId}`)).toBeVisible();
      await expect(page.getByTestId(`series-nav-row-${seriesBId}`)).toBeVisible();
      await expect(page.getByTestId(`series-prev-link-${seriesAId}`)).toHaveAttribute("href", `/work/${wA1}`);
      await expect(page.getByTestId(`series-next-link-${seriesAId}`)).toHaveAttribute("href", `/work/${wA3}`);

      // Click Next -> Work A3
      await page.getByTestId(`series-next-link-${seriesAId}`).click();
      await expect(page).toHaveURL(new RegExp(`/work/${wA3}`));
      await expect(page.getByRole("heading", { level: 1, name: `E2E Series Alpha Three ${suffix}` })).toBeVisible();

      // 2. Navigate to Series A container Shelf and curate fractional ordering
      await page.goto(`/work/${seriesAId}`);
      await page.waitForLoadState("networkidle");

      await expect(page.getByTestId("series-shelf-section")).toBeVisible();
      await expect(page.getByTestId(`series-shelf-entry-${wBridge}`)).toBeVisible();

      await page.getByTestId("series-curate-order-btn").click();
      await page.getByLabel(`sequence-${wBridge}`).fill("2.5");
      await page.getByLabel(`volume-label-${wBridge}`).fill("Revised 2.5");
      await page.getByTestId("series-save-order-btn").click();

      await expect(page.getByTestId(`series-shelf-entry-${wBridge}`).getByText("Revised 2.5")).toBeVisible();
    } finally {
      for (const itemId of createdItemIds) {
        await page.request.delete(`${flaskApiUrl}/items/${itemId}`, { headers: authHeaders });
      }
    }
  });
});
