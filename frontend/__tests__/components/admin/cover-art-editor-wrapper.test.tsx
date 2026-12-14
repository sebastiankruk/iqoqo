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
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";
import enMessages from "@/messages/en.json";
import { CoverArtEditorWrapper } from "@/components/admin/cover-editor/cover-art-editor-wrapper";

const mockTriggerBatch = vi.fn();
const mockGetStatus = vi.fn();
const mockCancelBatch = vi.fn();
const mockToastSuccess = vi.fn();
const mockToastError = vi.fn();

vi.mock("@/lib/api/admin", () => ({
  triggerAdminBatchCoverRefetch: (...args: unknown[]) => mockTriggerBatch(...args),
  getAdminBatchCoverRefetchStatus: (...args: unknown[]) => mockGetStatus(...args),
  cancelAdminBatchCoverRefetch: (...args: unknown[]) => mockCancelBatch(...args),
  searchFrbrEntities: vi.fn(),
  uploadEntityCover: vi.fn(),
}));

vi.mock("@/lib/api/hooks", () => ({
  useManifestation: () => ({ data: null, isLoading: false }),
}));

vi.mock("@/hooks/use-media-query", () => ({
  useMediaQuery: () => true,
}));

vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => mockToastSuccess(...args),
    error: (...args: unknown[]) => mockToastError(...args),
  },
}));

describe("CoverArtEditorWrapper batch cover recheck cancellation", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockTriggerBatch.mockResolvedValue({ task_id: "task-123", status: "queued" });
    mockGetStatus.mockResolvedValue({ task_id: "task-123", status: "STARTED" });
  });

  it("shows toast.error and keeps active batch status when cancel fails", async () => {
    mockCancelBatch.mockRejectedValueOnce(new Error("Cancel failed"));

    render(
      <NextIntlClientProvider locale="en" messages={enMessages}>
        <CoverArtEditorWrapper />
      </NextIntlClientProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: enMessages.CoverRecheck.runBatch }));

    const cancelButton = await screen.findByRole("button", { name: enMessages.CoverRecheck.cancelBatch });
    fireEvent.click(cancelButton);

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Cancel failed");
    });
    expect(screen.getByRole("button", { name: enMessages.CoverRecheck.cancelBatch })).toBeInTheDocument();
  });
});
