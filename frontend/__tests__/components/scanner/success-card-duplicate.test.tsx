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
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AxiosError, AxiosHeaders } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SuccessCard } from "@/components/scanner/success-card";
import { apiClient } from "@/lib/api/client";
import { triggerErrorHaptic } from "@/lib/capacitor/haptics";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}));

vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

vi.mock("@/lib/api/client", () => ({
  apiClient: { post: vi.fn() },
}));

vi.mock("@/lib/capacitor/haptics", () => ({
  triggerSuccessHaptic: vi.fn(),
  triggerErrorHaptic: vi.fn(),
}));

describe("SuccessCard duplicate confirmation (C175)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows duplicate warning on 409 and allows opening existing or confirming second copy", async () => {
    const err409 = new AxiosError("Conflict", "409", undefined, undefined, {
      status: 409,
      statusText: "Conflict",
      headers: new AxiosHeaders(),
      config: { headers: new AxiosHeaders() },
      data: {
        success: false,
        data: {
          status: "duplicate_item_confirmation_required",
          match_level: "manifestation",
          manifestation_id: 10,
          existing_items: [{ id: 55, manifestation_id: 10, title: "Solaris", physical_location: "Shelf A" }],
        },
      },
    });

    vi.mocked(apiClient.post)
      .mockRejectedValueOnce(err409)
      .mockResolvedValueOnce({
        data: {
          success: true,
          data: { item_id: 56, manifestation_id: 10, action: "added_to_inventory" },
        },
      } as never);

    render(
      <SuccessCard
        isbn="9788308001751"
        meta={{
          Title: "Solaris",
          Authors: ["Stanislaw Lem"],
          title: "Solaris",
          isbn: "9788308001751",
          manifestation_id: 10,
        }}
        policy="inventory"
        onDismiss={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("successCard.addToShelf"));

    await waitFor(() => {
      expect(screen.getByTestId("scan-duplicate-warning")).toBeInTheDocument();
    });
    expect(triggerErrorHaptic).toHaveBeenCalled();

    // Confirm second copy sends confirm_duplicate: true
    fireEvent.click(screen.getByTestId("duplicate-confirm-add"));
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenLastCalledWith("/scan", expect.objectContaining({ confirm_duplicate: true }));
      expect(pushMock).toHaveBeenCalledWith("/item/56");
    });
  });

  it("allows adding another copy in single scan mode when meta.already_in_collection is true", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: {
        success: true,
        data: { item_id: 102, manifestation_id: 10, action: "added_to_inventory" },
      },
    } as never);

    render(
      <SuccessCard
        isbn="9788308001751"
        meta={{
          Title: "Solaris",
          Authors: ["Stanislaw Lem"],
          title: "Solaris",
          isbn: "9788308001751",
          manifestation_id: 10,
          item_id: 55,
          already_in_collection: true,
        }}
        policy="inventory"
        onDismiss={vi.fn()}
      />
    );

    const addAnotherBtn = screen.getByTestId("duplicate-confirm-add");
    expect(addAnotherBtn).toBeInTheDocument();
    fireEvent.click(addAnotherBtn);

    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith("/scan", expect.objectContaining({ confirm_duplicate: true }));
      expect(pushMock).toHaveBeenCalledWith("/item/102");
    });
  });
});
