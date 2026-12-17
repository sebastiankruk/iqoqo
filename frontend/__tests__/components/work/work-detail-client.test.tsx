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
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import enMessages from "@/messages/en.json";
import * as seriesApi from "@/lib/api/series";
import { WorkDetailClient } from "@/components/work/work-detail-client";
import type { WorkDetail } from "@/types/frbr";

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "20" }),
  useRouter: () => ({ push: vi.fn(), back: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/work/20",
  useSearchParams: () => ({ get: () => null }),
}));

vi.mock("next/image", () => ({
  // eslint-disable-next-line @next/next/no-img-element, jsx-a11y/alt-text
  default: (props: React.ComponentProps<"img">) => <img {...props} />,
}));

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

vi.mock("@/components/dashboard/navbar-wrapper", () => ({
  NavbarWithSuspense: () => <nav data-testid="navbar" />,
}));

vi.mock("@/components/dashboard/footer", () => ({
  Footer: () => <footer data-testid="footer" />,
}));

vi.mock("@/components/manifestation/semantic-links", () => ({
  SemanticLinks: () => null,
}));

vi.mock("@/lib/api/hooks", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api/hooks")>("@/lib/api/hooks");
  return {
    ...actual,
    useWork: (id: number, initial?: WorkDetail | null) => ({ data: initial ?? null, isLoading: false }),
    useProfile: () => ({
      data: {
        id: "curator-1",
        email: "curator@example.com",
        role: "contributor",
        permissions: ["write:metadata"],
      },
    }),
  };
});

describe("WorkDetailClient Series Integration", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders SeriesNavigationBar for a member work and SeriesShelfSection for a series container", async () => {
    vi.spyOn(seriesApi, "getSeriesEntries").mockResolvedValue({
      series: { id: 100, title: "Dune Chronicles", work_kind: "series" },
      summary: { total_entries: 1, owned_count: 1, read_count: 0, wishlist_count: 0 },
      pagination: { total: 1, limit: 24, offset: 0, has_more: false },
      entries: [
        {
          id: 1,
          work_id: 20,
          series_work_id: 100,
          title: "Dune Messiah",
          authors: ["Frank Herbert"],
          sequence: 2,
          sequence_order: 2,
          source: "wikidata",
          user_owns: true,
          work_reading_status: null,
          in_wishlist: false,
        },
      ],
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const initialSeriesWork: WorkDetail = {
      id: 100,
      title: "Dune Chronicles",
      authors: ["Frank Herbert"],
      work_kind: "series",
      expressions: [],
      series_memberships: [
        {
          id: 10,
          series_work_id: 90,
          title: "Classic Sci-Fi",
          sequence: 1,
          sequence_order: 1,
          previous_work: null,
          next_work: { id: 101, title: "Foundation" },
        },
      ],
    };

    render(
      <QueryClientProvider client={qc}>
        <WorkDetailClient workId={100} initialWork={initialSeriesWork} />
      </QueryClientProvider>
    );

    expect(screen.getByTestId("series-navigation-bar")).toBeInTheDocument();
    expect(screen.getByTestId("fetch-series-info-btn")).toBeInTheDocument();
    await screen.findByTestId("series-shelf-section");
    expect(await screen.findByTestId("series-shelf-entry-20")).toBeInTheDocument();
  });
});
