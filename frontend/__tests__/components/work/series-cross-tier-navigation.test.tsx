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
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import enMessages from "@/messages/en.json";
import * as seriesApi from "@/lib/api/series";
import { ManifestationDetailClient } from "@/components/manifestation/manifestation-detail-client";
import { ItemPageClient } from "@/components/item/item-page-client";
import type { CatalogEntry, Item } from "@/types/frbr";

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "55" }),
  useRouter: () => ({ push: vi.fn(), back: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/manifestation/55",
  useSearchParams: () => ({ get: () => null }),
}));

vi.mock("next/image", () => ({
  // eslint-disable-next-line @next/next/no-img-element, jsx-a11y/alt-text
  default: (props: React.ComponentProps<"img">) => <img {...props} />,
}));

vi.mock("next-intl", () => ({
  useTranslations: (ns?: string) => (key: string, values?: Record<string, string | number>) => {
    const table = (enMessages as unknown as Record<string, Record<string, string>>)[ns || "Series"] || {};
    let str = table[key] ?? key;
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

vi.mock("@/components/manifestation/manifestation-actions", () => ({
  ManifestationActions: () => null,
}));

vi.mock("@/components/manifestation/semantic-links", () => ({
  SemanticLinks: () => null,
}));

vi.mock("@/components/social/frbr-feedback", () => ({
  FRBRFeedback: () => null,
}));

vi.mock("@/components/item/extended-metadata", () => ({
  ExtendedMetadata: () => null,
}));

vi.mock("@/components/cover/cover-provenance", () => ({
  CoverProvenance: () => null,
}));

vi.mock("@/components/item/hero-banner", () => ({
  HeroBanner: () => null,
}));

vi.mock("@/components/item/item-sidebar", () => ({
  ItemSidebar: () => null,
}));

vi.mock("@/components/item/item-header", () => ({
  ItemHeader: () => null,
}));

vi.mock("@/components/item/item-tabs", () => ({
  ItemTabs: () => null,
}));

const mockItem: Item = {
  id: 77,
  manifestation_id: 55,
  owner_id: "user-1",
  status: "reading",
  collection_status: "available",
  meta: {},
  work_id: 20,
  work: {
    id: 20,
    title: "Children of Dune",
    authors: ["Frank Herbert"],
    meta: {},
  },
};

vi.mock("@/lib/api/hooks", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api/hooks")>("@/lib/api/hooks");
  return {
    ...actual,
    useProfile: () => ({
      data: { id: "user-1", email: "curator@example.com", role: "contributor", permissions: ["write:metadata"] },
    }),
    useWorkParts: () => ({ data: { data: [] } }),
    useItem: () => ({ data: mockItem, isLoading: false, isError: false }),
    useManifestationWithPolling: (item: Item) => ({ item }),
    useManifestation: (_id: number, initial?: CatalogEntry | null) => ({ data: initial ?? null, isLoading: false }),
  };
});

/**
 * Render element inside a fresh React Query provider.
 *
 * @param ui - Element under test
 * @returns Render result
 */
function renderWithQc(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("Cross-tier SeriesNavigationBar across Manifestation and Item views", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders per-series Prev/Next links on ManifestationDetailClient and supports curator detach", async () => {
    vi.spyOn(seriesApi, "getWorkSeriesNavigation").mockResolvedValue({
      series_memberships: [
        {
          id: 1,
          series_work_id: 100,
          title: "Dune Chronicles",
          sequence: 3,
          sequence_order: 3,
          previous_work: { id: 19, title: "Dune Messiah" },
          next_work: { id: 21, title: "God Emperor of Dune" },
        },
      ],
    });
    const removeSpy = vi.spyOn(seriesApi, "removeWorkSeries").mockResolvedValue();

    const manifestation: CatalogEntry = {
      id: 55,
      work_id: 20,
      expression_id: 30,
      title: "Children of Dune",
      authors: ["Frank Herbert"],
      content_type: "text",
      format: "hardcover",
      user_owns: false,
      meta: {},
    };

    renderWithQc(<ManifestationDetailClient manifestationId={55} initialManifestation={manifestation} />);

    await screen.findByTestId("series-nav-row-100");
    expect(screen.getByTestId("series-prev-link-100")).toHaveAttribute("href", "/work/19");
    expect(screen.getByTestId("series-next-link-100")).toHaveAttribute("href", "/work/21");

    fireEvent.click(screen.getByLabelText("Remove"));
    await waitFor(() => expect(removeSpy).toHaveBeenCalledWith(20, 100));
  });

  it("renders per-series Prev/Next links on ItemPageClient", async () => {
    vi.spyOn(seriesApi, "getWorkSeriesNavigation").mockResolvedValue({
      series_memberships: [
        {
          id: 2,
          series_work_id: 200,
          title: "Science Fiction Classics",
          sequence: 1,
          sequence_order: 1.5,
          previous_work: null,
          next_work: { id: 22, title: "Chapterhouse" },
        },
      ],
    });

    renderWithQc(<ItemPageClient itemId={77} />);

    await screen.findByTestId("series-nav-row-200");
    expect(screen.getByTestId("series-next-link-200")).toHaveAttribute("href", "/work/22");
  });
});
