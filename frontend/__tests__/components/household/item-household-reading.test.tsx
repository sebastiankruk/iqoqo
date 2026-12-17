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
import { AxiosError, AxiosHeaders } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ItemHeader } from "@/components/item/item-header";
import { PersonalReadingCard } from "@/components/item/personal-reading-card";
import { SuccessCard } from "@/components/scanner/success-card";
import { apiClient } from "@/lib/api/client";
import type { Item } from "@/types/frbr";

const mockPush = vi.fn();
const mockUpdateItemMutateAsync = vi.fn();
const mockUpdateMyReadingMutate = vi.fn();
const mockLogMySessionMutate = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
}));

vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string, values?: Record<string, unknown>) =>
    values?.owner ? `${key}:${String(values.owner)}` : key,
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

vi.mock("@/lib/api/client", () => ({
  apiClient: { post: vi.fn() },
}));

vi.mock("@/lib/capacitor/haptics", () => ({
  triggerSuccessHaptic: vi.fn(),
  triggerErrorHaptic: vi.fn(),
}));

vi.mock("@/lib/api/hooks", () => ({
  useProfile: () => ({ data: { id: "bob-uuid", email: "bob@example.com" } }),
  useWorkParts: () => ({ data: { data: [] } }),
  useUpdateItem: () => ({ mutateAsync: mockUpdateItemMutateAsync, isPending: false }),
  useMyItemReading: () => ({
    data: { status: "reading", total_minutes: 45, sessions_count: 1 },
  }),
  useUpdateMyItemReading: () => ({ mutate: mockUpdateMyReadingMutate, isPending: false }),
  useLogMyItemReadingSession: () => ({ mutate: mockLogMySessionMutate, isPending: false }),
  queryKeys: {
    stats: () => ["stats"],
  },
}));

const SHARED_ITEM: Item = {
  id: 42,
  manifestation_id: 200,
  owner_id: "alice-uuid",
  is_owner: false,
  is_household_member: true,
  household_id: 5,
  household_name: "Home Shelves",
  owner_display_name: "Alice Home",
  physical_location: "Living Room Shelf 2",
  status: "read",
  collection_status: "available",
  meta: {},
  work: { id: 10, title: "The Hobbit", authors: ["J.R.R. Tolkien"], meta: {} },
  expression: { id: 20, content_type: "book", language: "en" },
};

describe("Household ItemHeader, PersonalReadingCard & Scan Duplicate Prompt (C190)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUpdateItemMutateAsync.mockResolvedValue({ success: true });
  });

  it("renders household owner attribution and lets household companion edit physical_location inline", async () => {
    render(<ItemHeader item={SHARED_ITEM} />);

    expect(screen.getByTestId("household-owner-attribution")).toHaveTextContent("ownedByLabel:Alice Home");
    expect(screen.getByTestId("household-location-editor")).toHaveTextContent("Living Room Shelf 2");

    fireEvent.click(screen.getByTestId("household-location-edit-btn"));
    fireEvent.change(screen.getByTestId("household-location-input"), { target: { value: "Study Shelf A" } });
    fireEvent.click(screen.getByTestId("household-location-save"));

    await waitFor(() => {
      expect(mockUpdateItemMutateAsync).toHaveBeenCalledWith({ physical_location: "Study Shelf A" });
    });
  });

  it("allows household companion to update independent reading status and log personal sessions", () => {
    render(<PersonalReadingCard item={SHARED_ITEM} />);

    fireEvent.change(screen.getByTestId("my-reading-status-select"), { target: { value: "read" } });
    expect(mockUpdateMyReadingMutate).toHaveBeenCalledWith("read", expect.any(Object));

    fireEvent.click(screen.getByTestId("my-reading-log-button"));
    fireEvent.click(screen.getByRole("button", { name: "+30m" }));
    expect(mockLogMySessionMutate).toHaveBeenCalledWith({ duration_minutes: 30 }, expect.any(Object));
  });

  it("shows Open Household Copy and Add My Own Copy when /scan returns household_duplicate_confirmation_required", async () => {
    const err409 = new AxiosError("Conflict", "409", undefined, undefined, {
      status: 409,
      statusText: "Conflict",
      headers: new AxiosHeaders(),
      config: { headers: new AxiosHeaders() },
      data: {
        success: false,
        data: {
          status: "household_duplicate_confirmation_required",
          match_level: "manifestation",
          manifestation_id: 200,
          existing_items: [],
          household_matches: [
            {
              item_id: 42,
              manifestation_id: 200,
              household_id: 5,
              owner_id: "alice-uuid",
              owner_display_name: "Alice Home",
              physical_location: "Living Room Shelf 2",
              exact_manifestation: true,
            },
          ],
        },
      },
    });
    vi.mocked(apiClient.post).mockRejectedValueOnce(err409);

    render(
      <SuccessCard
        isbn="9780547928227"
        meta={{
          Title: "The Hobbit",
          Authors: ["J.R.R. Tolkien"],
          title: "The Hobbit",
          isbn: "9780547928227",
          manifestation_id: 200,
        }}
        policy="inventory"
        onDismiss={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("successCard.addToShelf"));

    expect(await screen.findByTestId("scan-duplicate-warning")).toBeInTheDocument();
    expect(screen.getByTestId("household-duplicate-match-info")).toHaveTextContent("Alice Home · Living Room Shelf 2");

    fireEvent.click(screen.getByTestId("duplicate-open-household"));
    expect(mockPush).toHaveBeenCalledWith("/item/42");
  });
});
