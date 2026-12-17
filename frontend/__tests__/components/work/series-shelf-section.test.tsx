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
import { SeriesShelfSection } from "@/components/work/series-shelf-section";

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

vi.mock("next/image", () => ({
  // eslint-disable-next-line @next/next/no-img-element, jsx-a11y/alt-text
  default: (props: React.ComponentProps<"img">) => <img {...props} />,
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

/**
 * Render SeriesShelfSection inside a fresh React Query provider.
 *
 * @param ui - React element under test
 * @returns Testing Library render result
 */
function renderShelf(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("SeriesShelfSection", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("displays ordered entries with Owned/Read/Wishlist badges and allows curator decimal reorder", async () => {
    vi.spyOn(seriesApi, "getSeriesEntries").mockResolvedValue({
      series: { id: 100, title: "Mistborn", work_kind: "series" },
      summary: { total_entries: 3, owned_count: 1, read_count: 1, wishlist_count: 1 },
      pagination: { total: 3, limit: 24, offset: 0, has_more: false },
      entries: [
        {
          id: 1,
          work_id: 11,
          series_work_id: 100,
          title: "The Eleventh Metal",
          authors: ["Brandon Sanderson"],
          sequence: 0,
          sequence_order: 0.5,
          volume_label: "Prequel 0.5",
          source: "manual",
          user_owns: false,
          work_reading_status: null,
          in_wishlist: true,
        },
        {
          id: 2,
          work_id: 12,
          series_work_id: 100,
          title: "The Final Empire",
          authors: ["Brandon Sanderson"],
          sequence: 1,
          sequence_order: 1.0,
          volume_label: null,
          source: "wikidata",
          user_owns: true,
          work_reading_status: "read",
          in_wishlist: false,
        },
      ],
    });
    const reorderSpy = vi.spyOn(seriesApi, "reorderSeriesEntries").mockResolvedValue([]);

    renderShelf(<SeriesShelfSection seriesWorkId={100} workKind="series" canCurate />);

    await screen.findByTestId("series-shelf-entry-11");
    expect(screen.getByTestId("series-owned-summary")).toHaveTextContent("1 / 3 owned");
    expect(screen.getByTestId("series-read-summary")).toHaveTextContent("1 / 3 read");
    expect(screen.getByText("Prequel 0.5")).toBeInTheDocument();
    expect(screen.getByText("Owned")).toBeInTheDocument();
    expect(screen.getByText("Read")).toBeInTheDocument();
    expect(screen.getByText("Wishlist")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("series-curate-order-btn"));
    fireEvent.change(screen.getByLabelText("sequence-11"), { target: { value: "1.5" } });
    fireEvent.change(screen.getByLabelText("volume-label-11"), { target: { value: "Interlude 1.5" } });
    fireEvent.click(screen.getByTestId("series-save-order-btn"));

    await waitFor(() =>
      expect(reorderSpy).toHaveBeenCalledWith(100, [
        { work_id: 11, sequence_order: 1.5, volume_label: "Interlude 1.5" },
        { work_id: 12, sequence_order: 1, volume_label: null },
      ])
    );
  });

  it("moves an entry multiple steps cleanly via Move Up/Down without toggling back and forth", async () => {
    vi.spyOn(seriesApi, "getSeriesEntries").mockResolvedValue({
      series: { id: 100, title: "Triad Series", work_kind: "series", meta: {} },
      summary: { total_entries: 3, owned_count: 0, read_count: 0, wishlist_count: 0 },
      pagination: { total: 3, limit: 24, offset: 0, has_more: false },
      entries: [
        {
          id: 1,
          work_id: 11,
          series_work_id: 100,
          title: "Book One",
          authors: [],
          sequence: 1,
          sequence_order: 1.0,
          volume_label: null,
          source: "manual",
          user_owns: false,
          work_reading_status: null,
          in_wishlist: false,
        },
        {
          id: 2,
          work_id: 12,
          series_work_id: 100,
          title: "Book Two",
          authors: [],
          sequence: 2,
          sequence_order: 2.0,
          volume_label: null,
          source: "manual",
          user_owns: false,
          work_reading_status: null,
          in_wishlist: false,
        },
        {
          id: 3,
          work_id: 13,
          series_work_id: 100,
          title: "Book Three",
          authors: [],
          sequence: 3,
          sequence_order: 3.0,
          volume_label: null,
          source: "manual",
          user_owns: false,
          work_reading_status: null,
          in_wishlist: false,
        },
      ],
    });
    const reorderSpy = vi.spyOn(seriesApi, "reorderSeriesEntries").mockResolvedValue([]);

    renderShelf(<SeriesShelfSection seriesWorkId={100} workKind="series" canCurate />);
    await screen.findByTestId("series-shelf-entry-13");

    fireEvent.click(screen.getByTestId("series-curate-order-btn"));
    fireEvent.click(screen.getByLabelText("move-up-13"));
    fireEvent.click(screen.getByLabelText("move-up-13"));
    fireEvent.click(screen.getByTestId("series-save-order-btn"));

    await waitFor(() =>
      expect(reorderSpy).toHaveBeenCalledWith(100, [
        { work_id: 13, sequence_order: 1, volume_label: null },
        { work_id: 11, sequence_order: 2, volume_label: null },
        { work_id: 12, sequence_order: 3, volume_label: null },
      ])
    );
  });
});
