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
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { EditItemDialog } from "@/components/item/edit-item-dialog";
import * as householdsApi from "@/lib/api/households";

const mockMutateAsync = vi.fn().mockResolvedValue({});

vi.mock("@/lib/api/hooks", () => ({
  useUpdateItem: () => ({
    mutateAsync: mockMutateAsync,
    isPending: false,
  }),
  useProfile: () => ({
    data: { id: "user-1", email: "user1@example.com", permissions: [] },
    isLoading: false,
  }),
}));

/**
 * Render a dialog wrapped with a fresh non-retrying QueryClientProvider.
 *
 * @param ui - React element to render.
 * @returns Testing Library render result.
 */
function renderDialog(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe("EditItemDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([]);
  });

  const mockItem = {
    id: 123,
    manifestation_id: 10,
    owner_id: "user-1",
    status: "read",
    collection_status: "available",
    condition: "Good",
    local_barcode: "TAG-456",
    meta: {},
  } as any;

  it("renders local barcode and condition fields with initial item values", () => {
    renderDialog(<EditItemDialog item={mockItem} isOpen={true} onOpenChange={vi.fn()} />);

    expect(screen.getByDisplayValue("TAG-456")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Good")).toBeInTheDocument();
  });

  it("submits updated local barcode on save", async () => {
    const onOpenChange = vi.fn();
    renderDialog(<EditItemDialog item={mockItem} isOpen={true} onOpenChange={onOpenChange} />);

    const barcodeInput = screen.getByLabelText(/Local Barcode/i);
    fireEvent.change(barcodeInput, { target: { value: "NEW-SHELF-99" } });

    const submitBtn = screen.getByRole("button", { name: /Save Changes/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        local_barcode: "NEW-SHELF-99",
        condition: "Good",
        visibility: "public",
      });
      expect(onOpenChange).toHaveBeenCalledWith(false);
    });
  });

  it("submits null when local barcode is cleared", async () => {
    renderDialog(<EditItemDialog item={mockItem} isOpen={true} onOpenChange={vi.fn()} />);

    const barcodeInput = screen.getByLabelText(/Local Barcode/i);
    fireEvent.change(barcodeInput, { target: { value: "" } });

    const submitBtn = screen.getByRole("button", { name: /Save Changes/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        local_barcode: null,
        condition: "Good",
        visibility: "public",
      });
    });
  });

  it("submits updated condition on save", async () => {
    renderDialog(<EditItemDialog item={mockItem} isOpen={true} onOpenChange={vi.fn()} />);

    const conditionInput = screen.getByLabelText(/Condition/i);
    fireEvent.change(conditionInput, { target: { value: "Near Mint" } });

    const submitBtn = screen.getByRole("button", { name: /Save Changes/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        local_barcode: "TAG-456",
        condition: "Near Mint",
        visibility: "public",
      });
    });
  });

  it("submits updated visibility to friends_only on save", async () => {
    renderDialog(<EditItemDialog item={mockItem} isOpen={true} onOpenChange={vi.fn()} />);

    const visibilitySelect = screen.getByLabelText(/Visibility Tier/i);
    fireEvent.change(visibilitySelect, { target: { value: "friends_only" } });

    const submitBtn = screen.getByRole("button", { name: /Save Changes/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        local_barcode: "TAG-456",
        condition: "Good",
        visibility: "friends_only",
      });
    });
  });

  it("submits updated physical_location and null when cleared", async () => {
    const itemWithLoc = { ...mockItem, physical_location: "Shelf A1" };
    renderDialog(<EditItemDialog item={itemWithLoc} isOpen={true} onOpenChange={vi.fn()} />);

    const locInput = screen.getByLabelText(/Physical Location/i) as HTMLInputElement;
    expect(locInput.value).toBe("Shelf A1");

    fireEvent.change(locInput, { target: { value: "Archive / Box 9" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/i }));

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        local_barcode: "TAG-456",
        condition: "Good",
        visibility: "public",
        physical_location: "Archive / Box 9",
      });
    });

    fireEvent.change(locInput, { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/i }));

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenLastCalledWith({
        local_barcode: "TAG-456",
        condition: "Good",
        visibility: "public",
        physical_location: null,
      });
    });
  });

  it("allows item owner to assign, switch, and clear household_id", async () => {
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

    const itemInHome = { ...mockItem, household_id: 7 };
    renderDialog(<EditItemDialog item={itemInHome} isOpen={true} onOpenChange={vi.fn()} />);

    const householdSelect = (await screen.findByLabelText(/Household Library/i)) as HTMLSelectElement;
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "Kruk Home" })).toBeInTheDocument();
      expect(screen.getByRole("option", { name: "Summer Cabin" })).toBeInTheDocument();
    });
    expect(householdSelect.value).toBe("7");

    fireEvent.change(householdSelect, { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/i }));

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenLastCalledWith({
        local_barcode: "TAG-456",
        condition: "Good",
        visibility: "public",
        household_id: 9,
      });
    });

    fireEvent.change(householdSelect, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/i }));

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenLastCalledWith({
        local_barcode: "TAG-456",
        condition: "Good",
        visibility: "public",
        household_id: null,
      });
    });
  });
});
