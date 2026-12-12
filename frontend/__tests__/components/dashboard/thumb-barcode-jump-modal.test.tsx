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
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ThumbBarcodeJumpModal } from "@/components/dashboard/thumb-barcode-jump-modal";
import { apiClient } from "@/lib/api/client";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

vi.mock("@/lib/api/client", () => ({
  apiClient: { get: vi.fn() },
}));

vi.mock("@/lib/capacitor/offline-cache", () => ({
  findOfflineDuplicate: vi.fn(async () => null),
}));

describe("ThumbBarcodeJumpModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders multi-copy picker and navigates to chosen item", async () => {
    const onClose = vi.fn();
    const onNavigate = vi.fn();

    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        success: true,
        data: {
          found: true,
          barcode: "5099968421024",
          item_id: 1,
          manifestation_id: 9,
          route: "/collection?q=5099968421024",
          owned_count: 2,
          items: [
            { id: 1, manifestation_id: 9, title: "Kind of Blue", physical_location: "Living Room" },
            { id: 2, manifestation_id: 9, title: "Kind of Blue", physical_location: "Studio" },
          ],
        },
      },
    } as never);

    render(<ThumbBarcodeJumpModal open={true} onClose={onClose} onNavigate={onNavigate} />);

    const input = screen.getByTestId("thumb-barcode-manual-input");
    fireEvent.change(input, { target: { value: "5099968421024" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);

    await waitFor(() => {
      expect(screen.getByTestId("thumb-barcode-multi-copy-picker")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("Studio"));
    expect(onClose).toHaveBeenCalled();
    expect(onNavigate).toHaveBeenCalledWith("/item/2");
  });

  it("closes cleanly when Escape key is pressed", () => {
    const onClose = vi.fn();
    const onNavigate = vi.fn();

    render(<ThumbBarcodeJumpModal open={true} onClose={onClose} onNavigate={onNavigate} />);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
