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
 * Tests for the SuccessCard component.
 *
 * Simulates post-scan state: the card receives isbn + meta props, lets the
 * user dismiss the result or add the item to the library.
 *
 * Mocks:
 * - next/navigation (useRouter) – global in vitest.setup.ts
 * - sonner (toast) – global in vitest.setup.ts
 * - @/lib/api/client (apiClient.post) – per-test via the mock factory below
 */
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { toast } from "sonner";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import type { IsbnMeta } from "@/types/frbr";

vi.mock("@/lib/api/client", () => ({
  apiClient: {
    post: vi.fn(),
    get: vi.fn(),
  },
  apiFetch: vi.fn(),
}));

import { apiClient } from "@/lib/api/client";
import { SuccessCard } from "@/components/scanner/success-card";

const mockPush = vi.fn();
const mockApiPost = vi.mocked(apiClient.post);
const mockToastSuccess = vi.mocked(toast.success);
const mockToastError = vi.mocked(toast.error);

const SAMPLE_META: IsbnMeta = {
  Title: "Dune",
  Authors: ["Frank Herbert"],
  title: "Dune",
  author: "Frank Herbert",
  Publisher: "Chilton Books",
  Year: "1965",
  "ISBN-13": "9780441013593",
  isbn: "9780441013593",
  format: "book",
};

describe("SuccessCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useQueryClient).mockReturnValue({
      clear: vi.fn(),
      invalidateQueries: vi.fn().mockResolvedValue(undefined),
      removeQueries: vi.fn(),
      resetQueries: vi.fn(),
      cancelQueries: vi.fn(),
      getQueryData: vi.fn(),
      setQueryData: vi.fn(),
    } as unknown as ReturnType<typeof useQueryClient>);
    vi.mocked(useRouter).mockReturnValue({
      push: mockPush,
      replace: vi.fn(),
      prefetch: vi.fn(),
      back: vi.fn(),
      forward: vi.fn(),
      refresh: vi.fn(),
    } as unknown as ReturnType<typeof useRouter>);
  });

  it("displays the item title from meta", () => {
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={vi.fn()} />);
    expect(screen.getByText("Dune")).toBeInTheDocument();
  });

  it("displays the author name", () => {
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={vi.fn()} />);
    expect(screen.getByText("Frank Herbert")).toBeInTheDocument();
  });

  it("shows an 'Item Found' success header", () => {
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={vi.fn()} />);
    expect(screen.getByText("Successfully Found!")).toBeInTheDocument();
  });

  it("calls onDismiss when the header X button is clicked", () => {
    const onDismiss = vi.fn();
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={onDismiss} />);
    // Testing the UI interaction of clicking the close icon button
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it("calls onDismiss when the bottom Dismiss button is clicked", () => {
    const onDismiss = vi.fn();
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={onDismiss} />);
    fireEvent.click(screen.getByRole("button", { name: "Scan Another" }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it("calls apiClient.post to /scan and shows success toast when 'Add to Shelf' succeeds", async () => {
    mockApiPost.mockResolvedValueOnce({ data: { success: true, data: { item_id: 99, manifestation_id: 100 } } });
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} policy="inventory" onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /add to (shelf|library)/i }));

    await waitFor(() => {
      expect(mockApiPost).toHaveBeenCalledWith("/scan", {
        barcode: "9780441013593",
        format: "book",
        manifestation_id: undefined,
        collection_status: "available",
        policy: "inventory",
      });
      expect(mockToastSuccess).toHaveBeenCalledWith('"Dune" added to your library!');
      expect(mockPush).toHaveBeenCalledWith("/item/99");
    });
  });

  it("shows an error toast when 'Add to Shelf' fails", async () => {
    mockApiPost.mockRejectedValueOnce(new Error("Network error"));
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /add to (shelf|library)/i }));

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Network error");
    });
  });

  it("calls apiClient.post to /scan and shows success toast when 'Add to Wishlist' succeeds", async () => {
    mockApiPost.mockResolvedValueOnce({
      data: { success: true, data: { item_id: 101, manifestation_id: 102, action: "added_to_wishlist" } },
    });
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} policy="wishlist" onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /add to wishlist/i }));

    await waitFor(() => {
      expect(mockApiPost).toHaveBeenCalledWith("/scan", {
        barcode: "9780441013593",
        format: "book",
        manifestation_id: undefined,
        collection_status: "wish_list",
        policy: "wishlist",
      });
      expect(mockToastSuccess).toHaveBeenCalledWith('"Dune" added to your Wishlist!');
      expect(mockPush).toHaveBeenCalledWith("/manifestation/102");
    });
  });

  it("calls apiClient.post to /scan and shows success toast when 'Add to Catalog' succeeds in catalog policy", async () => {
    mockApiPost.mockResolvedValueOnce({
      data: { success: true, data: { manifestation_id: 103, action: "cataloged" } },
    });
    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} policy="catalog" onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /add to catalog/i }));

    await waitFor(() => {
      expect(mockApiPost).toHaveBeenCalledWith("/scan", {
        barcode: "9780441013593",
        format: "book",
        manifestation_id: undefined,
        collection_status: "available",
        policy: "catalog",
      });
      expect(mockToastSuccess).toHaveBeenCalledWith('"Dune" added to Catalog!');
    });
  });

  it("displays the barcode under the title", () => {
    // Provide meta without its own ISBN to test fallback to the 'isbn' prop
    const metaWithoutIsbn = { ...SAMPLE_META, isbn: undefined, barcode: undefined, identifier: undefined };
    render(<SuccessCard isbn="074646493524" meta={metaWithoutIsbn as IsbnMeta} onDismiss={vi.fn()} />);
    expect(screen.getByText("074646493524")).toBeInTheDocument();
  });

  it("renders correctly with audio barcode fallback", () => {
    const meta: IsbnMeta = {
      Title: "Dark Side of the Moon",
      Authors: ["Pink Floyd"],
      title: "Dark Side of the Moon",
      author: "Pink Floyd",
      format: "audio",
      barcode: "077774600125",
    };

    render(<SuccessCard isbn="077774600125" meta={meta} onDismiss={vi.fn()} />);

    expect(screen.getByText("Dark Side of the Moon")).toBeInTheDocument();
    expect(screen.getByText("Pink Floyd")).toBeInTheDocument();
    expect(screen.getByText("077774600125")).toBeInTheDocument();
    expect(screen.getByText("Audio Media")).toBeInTheDocument();
    expect(screen.getByText("AUDIO")).toBeInTheDocument(); // Uppercase check
  });

  it("shows a warning when no standard identifier is found", () => {
    const meta: IsbnMeta = {
      Title: "Generic Item",
      Authors: ["Unknown"],
      format: "book",
    };

    render(<SuccessCard isbn="" meta={meta} onDismiss={vi.fn()} />);

    expect(screen.getByText(/no standard ISBN\/Barcode found/i)).toBeInTheDocument();
  });

  it("applies correct aspect ratio classes based on format", () => {
    const { container: audioContainer } = render(
      <SuccessCard isbn="123" meta={{ format: "audio" } as IsbnMeta} onDismiss={vi.fn()} />
    );
    expect(audioContainer.querySelector(".aspect-square")).toBeInTheDocument();

    const { container: bookContainer } = render(
      <SuccessCard isbn="123" meta={{ format: "book" } as IsbnMeta} onDismiss={vi.fn()} />
    );
    expect(bookContainer.querySelector(".aspect-\\[2\\/3\\]")).toBeInTheDocument();
  });

  it("renders board game player count", () => {
    const meta: IsbnMeta = {
      Title: "Catan",
      Authors: [],
      format: "boardgame",
      min_players: 3,
      max_players: 4,
    };

    render(<SuccessCard isbn="681706704" meta={meta} onDismiss={vi.fn()} />);

    expect(screen.getByText("Catan")).toBeInTheDocument();
    expect(screen.getByText("3-4 players")).toBeInTheDocument();
    expect(screen.getAllByText("Board Game")[0]).toBeInTheDocument();
  });

  it("renders video metadata with directors and cast", () => {
    const meta: IsbnMeta = {
      Title: "Inception",
      Authors: [],
      format: "video",
      directors: ["Christopher Nolan"],
      cast: ["Leonardo DiCaprio", "Joseph Gordon-Levitt"],
      runtime: 148,
    };

    render(<SuccessCard isbn="883929153526" meta={meta} onDismiss={vi.fn()} />);

    expect(screen.getByText("Inception")).toBeInTheDocument();
    expect(screen.getByText(/Director:/)).toBeInTheDocument();
    expect(screen.getByText(/Cast:/)).toBeInTheDocument();
    expect(screen.getByText("148 min")).toBeInTheDocument();
    expect(screen.getAllByText("Video Media")[0]).toBeInTheDocument();
  });

  it("calls onScanAnother when provided and 'Scan Another' is clicked", () => {
    const onScanAnother = vi.fn();
    render(<SuccessCard isbn="123" meta={SAMPLE_META} onDismiss={vi.fn()} onScanAnother={onScanAnother} />);

    fireEvent.click(screen.getByRole("button", { name: "Scan Another" }));
    expect(onScanAnother).toHaveBeenCalledOnce();
  });

  it("falls back to onDismiss when onScanAnother is not provided and 'Scan Another' is clicked", () => {
    const onDismiss = vi.fn();
    render(<SuccessCard isbn="123" meta={SAMPLE_META} onDismiss={onDismiss} />);

    fireEvent.click(screen.getByRole("button", { name: "Scan Another" }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it("invalidates items, shelf, and stats queries after successful scan", async () => {
    const mockInvalidateQueries = vi.fn();
    vi.mocked(useQueryClient).mockReturnValue({
      clear: vi.fn(),
      invalidateQueries: mockInvalidateQueries,
      removeQueries: vi.fn(),
      resetQueries: vi.fn(),
      cancelQueries: vi.fn(),
      getQueryData: vi.fn(),
      setQueryData: vi.fn(),
    } as unknown as ReturnType<typeof useQueryClient>);

    mockApiPost.mockResolvedValueOnce({
      data: { success: true, data: { item_id: 42, manifestation_id: 55 } },
    });

    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /add to (shelf|library)/i }));

    await waitFor(() => {
      expect(mockInvalidateQueries).toHaveBeenCalledWith(expect.objectContaining({ queryKey: ["items"] }));
      expect(mockInvalidateQueries).toHaveBeenCalledWith(expect.objectContaining({ queryKey: ["works", "shelf"] }));
      expect(mockInvalidateQueries).toHaveBeenCalledWith(
        expect.objectContaining({ queryKey: ["expressions", "shelf"] })
      );
      expect(mockInvalidateQueries).toHaveBeenCalledWith(expect.objectContaining({ queryKey: ["stats"] }));
    });
  });

  it("arms sessionStorage auto_start_camera when adding item to shelf", async () => {
    mockApiPost.mockResolvedValueOnce({
      data: { success: true, data: { item_id: 42, manifestation_id: 55 } },
    });

    render(<SuccessCard isbn="9780441013593" meta={SAMPLE_META} onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /add to (shelf|library)/i }));

    await waitFor(() => {
      expect(window.sessionStorage.getItem("iqoqo_auto_start_camera")).toBe("true");
    });
  });

  it("renders both 'View in Collection' and 'Scan Another' when already in collection", () => {
    const onScanAnother = vi.fn();
    const alreadyMeta: IsbnMeta = {
      ...SAMPLE_META,
      already_in_collection: true,
      item_id: 99,
    };

    render(<SuccessCard isbn="9780441013593" meta={alreadyMeta} onDismiss={vi.fn()} onScanAnother={onScanAnother} />);

    expect(screen.getByText("Already in your collection")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View in Collection" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Scan Another" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Scan Another" }));
    expect(onScanAnother).toHaveBeenCalledOnce();
  });

  it("arms sessionStorage auto_start_camera when clicking 'View in Collection'", () => {
    window.sessionStorage.removeItem("iqoqo_auto_start_camera");
    const alreadyMeta: IsbnMeta = {
      ...SAMPLE_META,
      already_in_collection: true,
      item_id: 99,
    };

    render(<SuccessCard isbn="9780441013593" meta={alreadyMeta} onDismiss={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: "View in Collection" }));

    expect(window.sessionStorage.getItem("iqoqo_auto_start_camera")).toBe("true");
    expect(mockPush).toHaveBeenCalledWith("/item/99");
  });

  it("renders Rebrickable LEGO standard_set with LEGO badge, set number 21065-1, and submits LEGO payload", async () => {
    mockApiPost.mockResolvedValueOnce({
      data: { success: true, data: { item_id: 201, manifestation_id: 10021 } },
    });

    const legoMeta: IsbnMeta = {
      Title: "Sagrada Família",
      title: "Sagrada Família",
      Authors: [],
      category: "lego",
      format: "standard_set",
      set_number: "21065-1",
      identifier: "21065",
      data_source: "rebrickable",
    };

    render(<SuccessCard isbn="21065" meta={legoMeta} policy="inventory" onDismiss={vi.fn()} />);

    expect(screen.getByText("Sagrada Família")).toBeInTheDocument();
    expect(screen.getByText("LEGO Set")).toBeInTheDocument();
    expect(screen.getByText("21065-1")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /format/i })).toHaveValue("standard_set");
    expect(screen.queryByText("Book / Text", { selector: "span, div" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add to (shelf|library)/i }));

    await waitFor(() => {
      expect(mockApiPost).toHaveBeenCalledWith(
        "/scan",
        expect.objectContaining({
          barcode: "21065-1",
          format: "standard_set",
          collection_status: "available",
          policy: "inventory",
          meta: legoMeta,
        })
      );
    });
  });
});
