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
/**
 * Tests for the CurrentContext component.
 *
 * CurrentContext fetches items filtered by "reading" and "wish_list" statuses
 * in a single request, then renders two distinct sections:
 *   - "Currently Reading" – items with status "reading"
 *   - "Wish List"         – items with status "wish_list"
 *
 * useItems is mocked so we can drive every state (loading, empty, populated)
 * without touching the network.
 */
import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Item, ProgressStatus, CollectionStatus } from "@/types/frbr";

vi.mock("@/lib/api/hooks", () => ({
  useItems: vi.fn(),
  useManifestations: vi.fn(),
  useRecentManifestations: vi.fn(() => ({ data: undefined, isLoading: false, isError: false })),
}));

vi.mock("@/lib/api/wishlist", () => ({
  useWishlist: vi.fn(),
  useDeleteWishlistItem: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  wishlistQueryKeys: { all: ["wishlist"] },
}));

import { useItems } from "@/lib/api/hooks";
import { useWishlist } from "@/lib/api/wishlist";
import { CurrentContext } from "@/components/dashboard/current-context";

const mockUseItems = vi.mocked(useItems);
const mockUseWishlist = vi.mocked(useWishlist);

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false } },
});

/**
 * Render component with QueryClientProvider.
 *
 * @param ui - Component to render
 */
function renderWithProviders(ui: React.ReactElement) {
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}

/**
 * Make a mock API response for items.
 *
 * @param items - Items to include in the response
 * @returns {ReturnType<typeof useItems>} Mock API response
 */
function makeApiResponse(items: Item[]) {
  return {
    data: { success: true, data: items, error: null, meta: { page: 1, limit: 10, total: items.length, pages: 1 } },
    isLoading: false,
    isError: false,
  } as ReturnType<typeof useItems>;
}

/**
 * Make a mock Item.
 *
 * @param id - Item ID
 * @param progress - Item progress status
 * @param collection - Item collection status
 * @param title - Item title
 * @returns {Item} Mock Item
 */
function makeItem(id: number, progress: ProgressStatus, collection: CollectionStatus, title: string): Item {
  return {
    id,
    manifestation_id: id,
    owner_id: "u1",
    status: progress,
    collection_status: collection,
    meta: {},
    title,
    authors: ["Test Author"],
  };
}

const READING_ITEM = makeItem(4, "reading", "available", "1984");
const WISH_LIST_ITEM = makeItem(5, "want_to_read", "wish_list", "Project Hail Mary");

/** Items with statuses that should never appear in either section. */
const IRRELEVANT_ITEMS: Item[] = [
  makeItem(1, "want_to_read", "available", "The Martian"),
  makeItem(2, "read", "lent", "Dune"),
  makeItem(3, "read", "lost", "Fahrenheit 451"),
  makeItem(6, "read", "available", "Brave New World"),
];

describe("CurrentContext", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    queryClient.clear();
  });

  // ── Loading state ────────────────────────────────────────────────────────

  it("does not show item titles while loading", () => {
    mockUseItems.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
    } as ReturnType<typeof useItems>);
    mockUseWishlist.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
    } as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.queryByText("Project Hail Mary")).not.toBeInTheDocument();
    expect(screen.queryByText("1984")).not.toBeInTheDocument();
  });

  it("shows a loading skeleton section while loading", () => {
    mockUseItems.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
    } as ReturnType<typeof useItems>);
    mockUseWishlist.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
    } as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByRole("region", { name: /currently active items/i })).toBeInTheDocument();
  });

  // ── Empty state (both arrays empty) ─────────────────────────────────────

  it("is wrapped in a landmark section when both lists are empty", () => {
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByRole("region", { name: /currently active items/i })).toBeInTheDocument();
  });

  it("shows the unified empty-state message when both lists are empty", () => {
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    // The paragraph has copy that includes both the heading and the word "empty"
    expect(screen.getByText(/is empty/i)).toBeInTheDocument();
  });

  it("renders a link to /collection from the empty state", () => {
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    const link = screen.getByRole("link", { name: /browse your collection/i });
    expect(link).toHaveAttribute("href", "/collection");
  });

  it("shows the empty state when only irrelevant-status items are present", () => {
    mockUseItems.mockReturnValue(makeApiResponse(IRRELEVANT_ITEMS));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    // The empty-state paragraph is the only element containing "is empty"
    expect(screen.getByText(/is empty/i)).toBeInTheDocument();
    // None of the irrelevant items should be rendered
    for (const item of IRRELEVANT_ITEMS) {
      expect(screen.queryByText(item.title as string)).not.toBeInTheDocument();
    }
  });

  // ── "Currently Reading" section ──────────────────────────────────────────

  it("renders the 'Currently Reading' section when reading items are present", () => {
    mockUseItems.mockReturnValue(makeApiResponse([READING_ITEM]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByRole("region", { name: /currently reading items/i })).toBeInTheDocument();
    expect(screen.getByText("Currently Reading")).toBeInTheDocument();
  });

  it("displays reading items in the 'Currently Reading' section", () => {
    mockUseItems.mockReturnValue(makeApiResponse([READING_ITEM]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByText("1984")).toBeInTheDocument();
  });

  it("shows the item count badge for reading items", () => {
    mockUseItems.mockReturnValue(makeApiResponse([READING_ITEM]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByText("1 active")).toBeInTheDocument();
  });

  it("does not render the 'Currently Reading' section when no reading items exist", () => {
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [WISH_LIST_ITEM], total: 1 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.queryByRole("region", { name: /currently reading items/i })).not.toBeInTheDocument();
  });

  // ── "Wish List" section ──────────────────────────────────────────────────

  it("renders the 'Wish List' section when wish_list items are present", () => {
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [WISH_LIST_ITEM], total: 1 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByRole("region", { name: /wish list items/i })).toBeInTheDocument();
    expect(screen.getByText("Wish List")).toBeInTheDocument();
  });

  it("displays wish_list items in the 'Wish List' section", () => {
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [WISH_LIST_ITEM], total: 1 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByText("Project Hail Mary")).toBeInTheDocument();
  });

  it("renders cover images with unoptimized attribute for wishlist items in the 'Wish List' section", () => {
    const itemWithCover = {
      ...WISH_LIST_ITEM,
      cover_url: "/static/covers/hail-mary.jpg",
    };
    mockUseItems.mockReturnValue(makeApiResponse([]));
    mockUseWishlist.mockReturnValue({
      data: { data: [itemWithCover], total: 1 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    const img = screen.getByRole("img", { name: "Project Hail Mary" });
    expect(img).toBeInTheDocument();
    expect(img).toHaveAttribute("src", "/api/static/covers/hail-mary.jpg");
    expect(img).toHaveAttribute("data-unoptimized", "true");
  });

  it("does not render the 'Wish List' section when no wish_list items exist", () => {
    mockUseItems.mockReturnValue(makeApiResponse([READING_ITEM]));
    mockUseWishlist.mockReturnValue({
      data: { data: [], total: 0 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.queryByRole("region", { name: /wish list items/i })).not.toBeInTheDocument();
  });

  // ── Both sections visible ────────────────────────────────────────────────

  it("renders both sections when both reading and wish_list items are present", () => {
    mockUseItems.mockReturnValue(makeApiResponse([READING_ITEM]));
    mockUseWishlist.mockReturnValue({
      data: { data: [WISH_LIST_ITEM], total: 1 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    expect(screen.getByRole("region", { name: /currently reading items/i })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /wish list items/i })).toBeInTheDocument();
    expect(screen.getByText("1984")).toBeInTheDocument();
    expect(screen.getByText("Project Hail Mary")).toBeInTheDocument();
  });

  // IRRELEVANT_ITEMS test is now slightly different as tests for BOTH fields
  it("never renders items that are neither 'reading' nor 'wish_list'", () => {
    mockUseItems.mockReturnValue(makeApiResponse([READING_ITEM, ...IRRELEVANT_ITEMS]));
    mockUseWishlist.mockReturnValue({
      data: { data: [WISH_LIST_ITEM], total: 1 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);
    renderWithProviders(<CurrentContext />);
    for (const item of IRRELEVANT_ITEMS) {
      expect(screen.queryByText(item.title as string)).not.toBeInTheDocument();
    }
  });

  // ── C180 Compact Shelf Tile Semantics ────────────────────────────────────

  it("renders w-16 sm:w-20 covers with aspect-[2/3] vs aspect-square, creator captions, view-all links, and zero inline buttons (C180)", () => {
    const serialReading: Item = {
      id: 14,
      manifestation_id: 114,
      owner_id: "u1",
      status: "reading",
      collection_status: "available",
      meta: {},
      title: "Fantasy & Science Fiction",
      authors: ["Unknown"],
      issue_number: "3",
      cumulative_issue_number: 24,
      publication_month: 6,
      publication_year: 2025,
      content_type: "text",
      format: "magazine",
    };

    const musicReading: Item = {
      id: 15,
      manifestation_id: 115,
      owner_id: "u1",
      status: "reading",
      collection_status: "available",
      meta: {},
      title: "Kind of Blue",
      authors: ["Miles Davis"],
      content_type: "music",
      format: "vinyl",
    };

    const wishManifestation = {
      id: 21,
      work_id: 201,
      expression_id: 202,
      manifestation_id: 203,
      owner_id: "u1",
      status: "want_to_read",
      collection_status: "wish_list",
      is_hidden: false,
      title: "Azul",
      authors: ["Michael Kiesling"],
      publisher: "Next Move Games",
      cover_url: null,
      cover_status: null,
      content_type: "game",
      work_type: "GameWork",
      medium_type: "board_game",
      manifestation_meta: { format: "board_game" },
      is_owner: true,
      tags: [],
      added_at: "",
      updated_at: "",
    };

    const wishWorkFallback = {
      ...wishManifestation,
      id: 22,
      work_id: 301,
      manifestation_id: null,
      title: "Work Only Wish",
      authors: ["Unknown"],
      publisher: "Clean Publisher Press",
      content_type: "text",
      work_type: null,
      medium_type: "hardcover",
      manifestation_meta: { format: "hardcover" },
    };

    const wishRootFallback = {
      ...wishWorkFallback,
      id: 23,
      work_id: 0,
      manifestation_id: null,
      title: "Orphan Wish",
      authors: [],
      publisher: null,
    };

    mockUseItems.mockReturnValue(makeApiResponse([serialReading, musicReading]));
    mockUseWishlist.mockReturnValue({
      data: { data: [wishManifestation, wishWorkFallback, wishRootFallback], total: 3 },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useWishlist>);

    renderWithProviders(<CurrentContext />);

    const readingStrip = screen.getByTestId("dashboard-reading-strip");
    const wishlistStrip = screen.getByTestId("dashboard-wishlist-strip");

    // Zero inline action buttons/badge triggers inside compact dashboard strips
    expect(readingStrip.querySelectorAll("button")).toHaveLength(0);
    expect(wishlistStrip.querySelectorAll("button")).toHaveLength(0);

    // Covers stay compact w-16 sm:w-20 (never w-36/w-40) with format-aware aspect classes
    const serialTile = screen.getByTestId("reading-tile-14");
    const serialCover = serialTile.querySelector('[data-testid="compact-media-tile-cover"]');
    expect(serialCover?.className).toContain("w-16");
    expect(serialCover?.className).toContain("sm:w-20");
    expect(serialCover?.className).toContain("aspect-[2/3]");
    expect(serialCover?.className).not.toContain("w-36");
    expect(serialTile).toHaveAttribute("href", "/item/14");

    const musicCover = screen.getByTestId("reading-tile-15").querySelector('[data-testid="compact-media-tile-cover"]');
    expect(musicCover?.className).toContain("aspect-square");

    const boardGameTile = screen.getByTestId("wishlist-tile-21");
    const boardGameCover = boardGameTile.querySelector('[data-testid="compact-media-tile-cover"]');
    expect(boardGameCover?.className).toContain("w-16");
    expect(boardGameCover?.className).toContain("sm:w-20");
    expect(boardGameCover?.className).toContain("aspect-square");
    expect(boardGameTile).toHaveAttribute("href", "/manifestation/203");

    // Work fallback and wishlist fallback hrefs
    expect(screen.getByTestId("wishlist-tile-22")).toHaveAttribute("href", "/work/301");
    expect(screen.getByTestId("wishlist-tile-23")).toHaveAttribute("href", "/wishlist");

    // Creator caption formatting & Unknown sanitization
    expect(screen.getByText("#3 (24) · 06/2025")).toBeInTheDocument();
    expect(screen.getByText("Miles Davis")).toBeInTheDocument();
    expect(screen.getByText("Michael Kiesling")).toBeInTheDocument();
    expect(screen.getByText("Clean Publisher Press")).toBeInTheDocument();
    expect(screen.queryByText("Unknown")).not.toBeInTheDocument();

    // Section view-all links
    const viewAllLinks = screen.getAllByRole("link", { name: /view all/i });
    expect(viewAllLinks[0]).toHaveAttribute("href", "/collection?status=reading");
    expect(viewAllLinks[1]).toHaveAttribute("href", "/wishlist");
  });
});
