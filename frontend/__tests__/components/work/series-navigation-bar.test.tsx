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

import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import enMessages from "@/messages/en.json";
import * as seriesApi from "@/lib/api/series";
import { SeriesNavigationBar } from "@/components/work/series-navigation-bar";

vi.mock("next-intl", () => ({
  useTranslations: (ns?: string) => (key: string, values?: Record<string, string | number>) => {
    const dict = (ns ? (enMessages as unknown as Record<string, Record<string, string>>)[ns] : {}) ?? {};
    let str = dict[key] ?? key;
    if (values) {
      for (const [k, v] of Object.entries(values)) {
        str = str.replace(`{${k}}`, String(v));
      }
    }
    return str;
  },
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    info: vi.fn(),
    error: vi.fn(),
  },
}));

/**
 * Render a component wrapped with an isolated React Query provider.
 *
 * @param ui - React element under test
 * @returns Testing Library render result
 */
function renderBar(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("SeriesNavigationBar", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders independent per-series Prev/Next links for dual-series Works", () => {
    renderBar(
      <SeriesNavigationBar
        workId={20}
        initialMemberships={[
          {
            id: 1,
            series_work_id: 100,
            title: "Mistborn Era 1",
            sequence: 2,
            sequence_order: 2,
            volume_label: "Book 2",
            previous_work: { id: 19, title: "The Final Empire" },
            next_work: { id: 21, title: "The Hero of Ages" },
          },
          {
            id: 2,
            series_work_id: 200,
            title: "The Cosmere",
            sequence: 1,
            sequence_order: 1.5,
            previous_work: { id: 10, title: "Elantris" },
            next_work: { id: 30, title: "Warbreaker" },
          },
        ]}
      />
    );

    expect(screen.getByTestId("series-nav-row-100")).toBeInTheDocument();
    expect(screen.getByTestId("series-nav-row-200")).toBeInTheDocument();
    expect(screen.getByTestId("series-prev-link-100")).toHaveAttribute("href", "/work/19");
    expect(screen.getByTestId("series-next-link-100")).toHaveAttribute("href", "/work/21");
    expect(screen.getByTestId("series-prev-link-200")).toHaveAttribute("href", "/work/10");
    expect(screen.getByTestId("series-next-link-200")).toHaveAttribute("href", "/work/30");
    expect(screen.getByText("#1.5")).toBeInTheDocument();
    expect(screen.getByText("Book 2")).toBeInTheDocument();
  });

  it("renders sequel_to fallback links when uncontained in any series", () => {
    renderBar(
      <SeriesNavigationBar
        workId={50}
        initialMemberships={[]}
        relatedLinks={{
          predecessors: [{ id: 49, title: "First Stand" }],
          successors: [{ id: 51, title: "Last Stand" }],
        }}
      />
    );

    expect(screen.getByTestId("sequel-fallback-bar")).toBeInTheDocument();
    expect(screen.getByText(/First Stand/)).toBeInTheDocument();
    expect(screen.getByText(/Last Stand/)).toBeInTheDocument();
  });

  it("allows curators to trigger Fetch Series Info and attach a decimal series entry", async () => {
    const fetchSpy = vi.spyOn(seriesApi, "fetchWorkSeriesExternal").mockResolvedValue({
      work_id: 20,
      attached: [{ id: 3, series_work_id: 300, title: "Dune", sequence: 1, sequence_order: 1 }],
      skipped_manual: 0,
      providers_checked: ["wikidata"],
    });
    const upsertSpy = vi.spyOn(seriesApi, "upsertWorkSeries").mockResolvedValue({
      id: 4,
      series_work_id: 301,
      title: "Custom Cycle",
      sequence: 1,
      sequence_order: 1.5,
      volume_label: "Novella 1.5",
    });

    renderBar(<SeriesNavigationBar workId={20} initialMemberships={[]} canCurate />);

    fireEvent.click(screen.getByTestId("fetch-series-info-btn"));
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledWith(20));

    fireEvent.click(screen.getByTestId("toggle-add-series-btn"));
    fireEvent.change(screen.getByLabelText("Series title (e.g. Mistborn Era 1)"), {
      target: { value: "Custom Cycle" },
    });
    fireEvent.change(screen.getByLabelText("Order (decimal)"), {
      target: { value: "1.5" },
    });
    fireEvent.change(screen.getByLabelText("Label (e.g. Book 1.5)"), {
      target: { value: "Novella 1.5" },
    });
    fireEvent.submit(screen.getByTestId("add-series-form"));

    await waitFor(() =>
      expect(upsertSpy).toHaveBeenCalledWith(20, {
        series_title: "Custom Cycle",
        sequence_order: 1.5,
        volume_label: "Novella 1.5",
      })
    );
  });
});
