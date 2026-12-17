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

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as householdsApi from "@/lib/api/households";

const mockReplace = vi.fn();
let mockSearchParams = new URLSearchParams("scope=household&household_id=7");

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: vi.fn() }),
  useSearchParams: () => mockSearchParams,
  usePathname: () => "/collection",
}));

vi.mock("@/components/dashboard/navbar", () => ({
  Navbar: () => <nav data-testid="navbar" />,
}));

vi.mock("@/components/collection/collection-grid", () => ({
  CollectionGrid: ({ items, onToggleSelect }: { items: unknown[]; onToggleSelect?: (id: number) => void }) => (
    <div data-testid="collection-grid" data-selectable={String(Boolean(onToggleSelect))}>
      {items.length} rendered
    </div>
  ),
}));

vi.mock("@/components/collection/mobile-filter-drawer", () => ({
  MobileFilterDrawer: () => <div data-testid="mobile-filter-drawer" />,
}));

vi.mock("@/lib/api/hooks", () => ({
  useInfiniteItems: vi.fn(),
  useStats: vi.fn(),
  useProfile: vi.fn(),
  useInfiniteManifestations: vi.fn(),
  useRecentManifestations: vi.fn(() => ({ data: undefined, isLoading: false, isError: false })),
  useInfiniteWorksShelf: vi.fn(),
  useInfiniteExpressionsShelf: vi.fn(),
  useTaxonomies: vi.fn(() => ({
    data: { collections: [], tags: [], genres: [], publishers: [] },
    isLoading: false,
  })),
  useFacetStats: vi.fn(() => ({ data: undefined, isLoading: false })),
}));

import {
  useFacetStats,
  useInfiniteExpressionsShelf,
  useInfiniteItems,
  useInfiniteManifestations,
  useInfiniteWorksShelf,
  useProfile,
  useStats,
} from "@/lib/api/hooks";
import CollectionPage from "@/app/collection/page";

describe("CollectionPage single-household filter selector", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSearchParams = new URLSearchParams("scope=household&household_id=7");
    vi.mocked(useProfile).mockReturnValue({
      data: { id: "u-1", email: "a@example.com", permissions: [] },
      isLoading: false,
    } as never);
    vi.mocked(useInfiniteItems).mockReturnValue({
      data: { pages: [{ data: [], meta: { total: 0, page: 1, limit: 20, pages: 0 } }] },
      isLoading: false,
      isError: false,
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
    } as never);
    vi.mocked(useInfiniteManifestations).mockReturnValue({
      data: { pages: [] },
      isLoading: false,
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
    } as never);
    vi.mocked(useInfiniteWorksShelf).mockReturnValue({ data: { pages: [] }, isLoading: false } as never);
    vi.mocked(useInfiniteExpressionsShelf).mockReturnValue({ data: { pages: [] }, isLoading: false } as never);
    vi.mocked(useStats).mockReturnValue({ data: { total_items: 0 }, isLoading: false } as never);
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([
      {
        id: 7,
        name: "Kruk Home",
        member_count: 2,
        shared_item_count: 5,
        my_role: "owner",
        auto_share_items: true,
        members: [],
        invites: [],
      },
      {
        id: 9,
        name: "Summer Cabin",
        member_count: 3,
        shared_item_count: 8,
        my_role: "member",
        auto_share_items: false,
        members: [],
        invites: [],
      },
    ]);
  });

  it("forwards selected household_id to items and facet queries and switches households cleanly", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <CollectionPage />
      </QueryClientProvider>
    );

    const select = await screen.findByTestId("household-filter-select");
    await waitFor(() => {
      expect(screen.getByRole("option", { name: /Kruk Home/ })).toBeInTheDocument();
      expect(screen.getByRole("option", { name: /Summer Cabin/ })).toBeInTheDocument();
    });
    expect((select as HTMLSelectElement).value).toBe("7");

    // Selected household_id forwarded to useInfiniteItems (final arg) & useFacetStats
    expect(vi.mocked(useInfiniteItems).mock.calls.at(-1)?.at(-1)).toBe(7);
    expect(vi.mocked(useFacetStats).mock.calls.at(-1)?.[1]).toEqual(
      expect.objectContaining({ scope: "household", household_id: "7" })
    );

    fireEvent.change(select, { target: { value: "9" } });
    expect(mockReplace).toHaveBeenCalledWith("/collection?scope=household&household_id=9", { scroll: false });
    expect(screen.getByTestId("collection-grid")).toHaveAttribute("data-selectable", "true");
  });
});
