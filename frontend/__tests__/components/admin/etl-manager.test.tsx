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
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi, beforeEach } from "vitest";
import enMessages from "@/messages/en.json";
import { EtlManager } from "@/components/admin/etl-manager";

const mockGetPlugins = vi.fn();
const mockGetRuns = vi.fn();
const mockUpdatePlugin = vi.fn();
const mockTriggerPlugin = vi.fn();

vi.mock("@/lib/api/admin", () => ({
  getAdminEtlPlugins: (...args: unknown[]) => mockGetPlugins(...args),
  getAdminEtlRuns: (...args: unknown[]) => mockGetRuns(...args),
  updateAdminEtlPlugin: (...args: unknown[]) => mockUpdatePlugin(...args),
  triggerAdminEtlPlugin: (...args: unknown[]) => mockTriggerPlugin(...args),
}));

describe("EtlManager", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetPlugins.mockResolvedValue([
      {
        name: "metadata",
        description: "Enrich offline barcode stubs and stale metadata.",
        enabled: true,
        budget_minutes: 30,
        cooldown_days: 7,
        latest_run: null,
      },
    ]);
    mockGetRuns.mockResolvedValue({
      items: [
        {
          id: 1,
          plugin_name: "metadata",
          trigger: "nightly",
          status: "completed",
          started_at: "2026-12-13T02:00:00Z",
          finished_at: "2026-12-13T02:01:00Z",
          budget_seconds: 1800,
          processed_count: 5,
          updated_count: 4,
          failed_count: 0,
          skipped_count: 1,
          timed_out: false,
          error: null,
          summary_json: null,
        },
      ],
      total: 1,
      page: 1,
      per_page: 10,
      pages: 1,
    });
    mockUpdatePlugin.mockResolvedValue({
      name: "metadata",
      description: "Enrich offline barcode stubs and stale metadata.",
      enabled: true,
      budget_minutes: 45,
      cooldown_days: 7,
      latest_run: null,
    });
    mockTriggerPlugin.mockResolvedValue({ task_id: "t-1", plugin_name: "metadata", status: "queued" });
  });

  it("renders plugins and allows saving budget and triggering run", async () => {
    render(
      <NextIntlClientProvider locale="en" messages={enMessages}>
        <EtlManager />
      </NextIntlClientProvider>
    );

    await waitFor(() => {
      expect(screen.getAllByText("metadata").length).toBeGreaterThan(0);
    });

    const budgetInput = screen.getByLabelText("metadata budget minutes");
    fireEvent.change(budgetInput, { target: { value: "45" } });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() => {
      expect(mockUpdatePlugin).toHaveBeenCalledWith("metadata", { budget_minutes: 45 });
    });

    fireEvent.click(screen.getByRole("button", { name: /run now/i }));
    await waitFor(() => {
      expect(mockTriggerPlugin).toHaveBeenCalledWith("metadata");
    });
  });
});
