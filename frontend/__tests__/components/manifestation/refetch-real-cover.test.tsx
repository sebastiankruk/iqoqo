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
import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi, beforeEach } from "vitest";
import enMessages from "@/messages/en.json";
import { ManifestationDetailClient } from "@/components/manifestation/manifestation-detail-client";
import { PermissionName } from "@/lib/permissions";
import type { CatalogEntry } from "@/types/frbr";

const mockUseProfile = vi.fn();
const mockUseManifestation = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  useParams: () => ({ id: "1" }),
}));

vi.mock("@/lib/capacitor/route-params", () => ({
  useResolvedRouteParam: () => "1",
}));

vi.mock("@/lib/api/hooks", () => ({
  queryKeys: {
    manifestation: (id: number) => ["manifestation", id],
  },
  useProfile: () => mockUseProfile(),
  useManifestation: () => mockUseManifestation(),
  useWorkParts: () => ({ data: { data: [] } }),
}));

vi.mock("@/lib/api/wishlist", () => ({
  useDeleteWishlistItem: () => ({ mutate: vi.fn(), isPending: false }),
  wishlistQueryKeys: { all: ["wishlist"] },
}));

vi.mock("@/components/dashboard/navbar-wrapper", () => ({
  NavbarWithSuspense: () => <div data-testid="navbar" />,
}));
vi.mock("@/components/dashboard/footer", () => ({
  Footer: () => <div data-testid="footer" />,
}));
vi.mock("@/components/manifestation/manifestation-actions", () => ({
  ManifestationActions: () => <div />,
}));
vi.mock("@/components/collection/add-to-collection-dropdown", () => ({
  AddToCollectionDropdown: () => <div />,
}));
vi.mock("@/components/scanner/cover-upload-picker", () => ({
  CoverUploadPicker: () => <div />,
}));
vi.mock("@/components/social/frbr-feedback", () => ({
  FRBRFeedback: () => <div />,
}));
vi.mock("@/components/item/extended-metadata", () => ({
  ExtendedMetadata: () => <div />,
}));
vi.mock("@/components/cover/cover-provenance", () => ({
  CoverProvenance: () => <div />,
}));
vi.mock("@/components/manifestation/manifestation-covers-gallery", () => ({
  ManifestationCoversGallery: () => <div />,
}));
vi.mock("@/components/manifestation/manifestation-stats-card", () => ({
  ManifestationStatsCard: () => <div />,
}));
vi.mock("@/components/manifestation/semantic-links", () => ({
  SemanticLinks: () => <div />,
}));

/**
 * Render ManifestationDetailClient with mocked manifestation data.
 *
 * @param manifestation - Partial manifestation fields to override
 * @returns Render result
 */
function renderDetail(manifestation: Partial<CatalogEntry>) {
  const qc = new QueryClient();
  mockUseManifestation.mockReturnValue({
    data: {
      id: 1,
      title: "Test Book",
      authors: ["Author"],
      format_type: "book",
      meta: {},
      ...manifestation,
    },
    isLoading: false,
    isError: false,
  });

  return render(
    <QueryClientProvider client={qc}>
      <NextIntlClientProvider locale="en" messages={enMessages}>
        <ManifestationDetailClient manifestationId={1} />
      </NextIntlClientProvider>
    </QueryClientProvider>
  );
}

describe("ManifestationDetailClient Refetch real cover visibility", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseProfile.mockReturnValue({
      data: { id: "u1", permissions: [PermissionName.EDIT_COVER] },
    });
  });

  it("shows Refetch real cover for missing, fallback_pil, and llm_gemini covers", () => {
    const { unmount } = renderDetail({ cover_url: undefined, meta: {} });
    expect(screen.getByTestId("refetch-real-cover-btn")).toBeInTheDocument();
    unmount();

    const { unmount: u2 } = renderDetail({
      cover_url: "/static/covers/p.jpg",
      meta: { cover_source: "fallback_pil" },
    });
    expect(screen.getByTestId("refetch-real-cover-btn")).toBeInTheDocument();
    u2();

    renderDetail({
      cover_url: "/static/covers/g.jpg",
      meta: { cover_source: "llm_gemini" },
    });
    expect(screen.getByTestId("refetch-real-cover-btn")).toBeInTheDocument();
  });

  it("hides Refetch real cover for user_photo, api_openlibrary, or users without EDIT_COVER", () => {
    const { unmount } = renderDetail({
      cover_url: "/static/covers/u.jpg",
      meta: { cover_source: "user_photo" },
    });
    expect(screen.queryByTestId("refetch-real-cover-btn")).not.toBeInTheDocument();
    unmount();

    const { unmount: u2 } = renderDetail({
      cover_url: "/static/covers/a.jpg",
      meta: { cover_source: "api_openlibrary" },
    });
    expect(screen.queryByTestId("refetch-real-cover-btn")).not.toBeInTheDocument();
    u2();

    mockUseProfile.mockReturnValue({ data: { id: "u2", permissions: [] } });
    renderDetail({ cover_url: undefined, meta: {} });
    expect(screen.queryByTestId("refetch-real-cover-btn")).not.toBeInTheDocument();
  });
});
