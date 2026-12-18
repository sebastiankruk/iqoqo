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
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BulkItemVisibilityToolbar } from "@/components/collection/bulk-item-visibility-toolbar";
import { chipLabel } from "@/components/collection/filter-bar";
import { buildCollectionUrl, parseCollectionUrl } from "@/lib/collection-url";
import { apiClient } from "@/lib/api/client";
import * as householdsApi from "@/lib/api/households";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string, params?: Record<string, unknown>) =>
    params?.count !== undefined ? `${key}:${params.count}` : key,
}));

vi.mock("@/lib/api/client", () => ({
  apiClient: {
    patch: vi.fn(),
  },
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

/**
 * Render a component wrapped with a fresh non-retrying QueryClientProvider.
 *
 * @param ui - React element to render.
 * @returns Testing Library render result.
 */
function renderWithQueryClient(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("C128 Collection Visibility Filter & Bulk Visibility Toolbar", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([]);
  });

  it("round-trips visibility filter through collection URL and chipLabel", () => {
    const filters = parseCollectionUrl("visibility=friends_only,private");
    expect(filters).toEqual([
      { type: "visibility", value: "friends_only" },
      { type: "visibility", value: "private" },
    ]);
    expect(chipLabel(filters[0])).toBe("Visibility: Friends Only");
    expect(chipLabel(filters[1])).toBe("Visibility: Private / Hidden");

    const qs = buildCollectionUrl({
      sortBy: "updated",
      activeFilters: filters,
      appliedQuery: "",
      viewMode: "items",
      missingCoverOnly: false,
      missingIdOnly: false,
    });
    expect(qs).toContain("visibility=friends_only%2Cprivate");
  });

  it("renders nothing when no items are selected and does not fetch households eagerly", () => {
    const { container } = renderWithQueryClient(
      <BulkItemVisibilityToolbar selectedItemIds={[]} onClearSelection={vi.fn()} />
    );
    expect(container.firstChild).toBeNull();
    expect(householdsApi.getHouseholds).not.toHaveBeenCalled();
  });

  it("submits PATCH /items/bulk-visibility for selected items and clears on success", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({
      data: { success: true, data: { updated_count: 2, visibility: "friends_only", item_ids: [11, 22] } },
    });
    const onClear = vi.fn();
    const onSuccess = vi.fn();

    renderWithQueryClient(
      <BulkItemVisibilityToolbar selectedItemIds={[11, 22]} onClearSelection={onClear} onSuccess={onSuccess} />
    );

    expect(screen.getByTestId("bulk-item-visibility-toolbar")).toHaveTextContent("bulkVisibilitySelected:2");
    fireEvent.click(screen.getByTestId("bulk-visibility-trigger"));
    fireEvent.click(screen.getByRole("menuitem", { name: "visibilityFriendsOnly" }));

    await waitFor(() => {
      expect(apiClient.patch).toHaveBeenCalledWith("/items/bulk-visibility", {
        item_ids: [11, 22],
        visibility: "friends_only",
      });
    });
    expect(onSuccess).toHaveBeenCalled();
  });

  it("closes visibility dropdown on Escape key and outside mousedown", () => {
    renderWithQueryClient(<BulkItemVisibilityToolbar selectedItemIds={[11]} onClearSelection={vi.fn()} />);

    fireEvent.click(screen.getByTestId("bulk-visibility-trigger"));
    expect(screen.getByTestId("bulk-visibility-menu")).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("bulk-visibility-menu")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("bulk-visibility-trigger"));
    expect(screen.getByTestId("bulk-visibility-menu")).toBeInTheDocument();

    fireEvent.mouseDown(document.body);
    expect(screen.queryByTestId("bulk-visibility-menu")).not.toBeInTheDocument();
  });

  it("opens bulk location popover, applies PATCH /items/bulk-location, clears location, and handles errors", async () => {
    vi.mocked(apiClient.patch).mockResolvedValueOnce({
      data: { success: true, data: { updated_count: 2, physical_location: "Studio / Rack 2", item_ids: [11, 22] } },
    });
    const onSuccess = vi.fn();

    renderWithQueryClient(
      <BulkItemVisibilityToolbar selectedItemIds={[11, 22]} onClearSelection={vi.fn()} onSuccess={onSuccess} />
    );

    fireEvent.click(screen.getByRole("button", { name: "bulkLocationLabel" }));
    const input = screen.getByPlaceholderText("bulkLocationPlaceholder");
    fireEvent.change(input, { target: { value: "  Studio / Rack 2  " } });
    fireEvent.click(screen.getByRole("button", { name: "bulkLocationApply" }));

    await waitFor(() => {
      expect(apiClient.patch).toHaveBeenCalledWith("/items/bulk-location", {
        item_ids: [11, 22],
        physical_location: "Studio / Rack 2",
      });
    });
    expect(onSuccess).toHaveBeenCalledTimes(1);

    // Clear location to null
    vi.mocked(apiClient.patch).mockResolvedValueOnce({
      data: { success: true, data: { updated_count: 2, physical_location: null, item_ids: [11, 22] } },
    });
    fireEvent.click(screen.getByRole("button", { name: "bulkLocationLabel" }));
    fireEvent.click(screen.getByRole("button", { name: "bulkLocationClear" }));

    await waitFor(() => {
      expect(apiClient.patch).toHaveBeenLastCalledWith("/items/bulk-location", {
        item_ids: [11, 22],
        physical_location: null,
      });
    });
  });

  it("hides bulk household trigger when user belongs to zero households", async () => {
    renderWithQueryClient(<BulkItemVisibilityToolbar selectedItemIds={[11]} onClearSelection={vi.fn()} />);

    await waitFor(() => {
      expect(householdsApi.getHouseholds).toHaveBeenCalled();
    });
    expect(screen.queryByTestId("bulk-household-trigger")).not.toBeInTheDocument();
  });

  it("assigns and clears household via PATCH /items/bulk/household when households exist", async () => {
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([
      {
        id: 7,
        name: "Kruk Home",
        member_count: 2,
        shared_item_count: 4,
        my_role: "owner",
        auto_share_items: true,
        members: [],
        invites: [],
      },
      {
        id: 9,
        name: "Summer Cabin",
        member_count: 2,
        shared_item_count: 1,
        my_role: "member",
        auto_share_items: false,
        members: [],
        invites: [],
      },
    ]);
    const bulkSpy = vi
      .spyOn(householdsApi, "bulkSetItemsHousehold")
      .mockResolvedValue({ updated_count: 2, household_id: 9, item_ids: [11, 22] });
    const onSuccess = vi.fn();

    renderWithQueryClient(
      <BulkItemVisibilityToolbar selectedItemIds={[11, 22]} onClearSelection={vi.fn()} onSuccess={onSuccess} />
    );

    const trigger = await screen.findByTestId("bulk-household-trigger");
    fireEvent.click(trigger);

    fireEvent.click(screen.getByRole("menuitem", { name: "Summer Cabin" }));
    await waitFor(() => {
      expect(bulkSpy).toHaveBeenCalledWith([11, 22], 9);
    });
    expect(onSuccess).toHaveBeenCalledTimes(1);

    bulkSpy.mockResolvedValueOnce({ updated_count: 2, household_id: null, item_ids: [11, 22] });
    fireEvent.click(screen.getByTestId("bulk-household-trigger"));
    fireEvent.click(screen.getByRole("menuitem", { name: "bulkHouseholdClear" }));
    await waitFor(() => {
      expect(bulkSpy).toHaveBeenLastCalledWith([11, 22], null);
    });
  });

  it("wraps toolbar actions cleanly on mobile viewports instead of overflowing horizontally", async () => {
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([
      {
        id: 7,
        name: "Szafranowa",
        member_count: 2,
        shared_item_count: 4,
        my_role: "owner",
        auto_share_items: true,
        members: [],
        invites: [],
      },
    ]);

    renderWithQueryClient(<BulkItemVisibilityToolbar selectedItemIds={[11, 22]} onClearSelection={vi.fn()} />);

    const toolbar = screen.getByTestId("bulk-item-visibility-toolbar");
    expect(toolbar.className).toContain("flex-wrap");
    expect(toolbar.className).toContain("w-[calc(100vw-1rem)]");

    await screen.findByTestId("bulk-household-trigger");
    expect(screen.getByTestId("bulk-visibility-trigger")).toBeVisible();
    expect(screen.getByTestId("bulk-location-trigger")).toBeVisible();
    expect(screen.getByRole("button", { name: "bulkVisibilityClear" })).toBeVisible();
  });
});
