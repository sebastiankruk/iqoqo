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
import { DuplicateReviewer } from "@/components/admin/duplicate-reviewer";

const mockGetCandidates = vi.fn();
const mockBulkDismiss = vi.fn();
const mockBulkMerge = vi.fn();

vi.mock("@/lib/api/admin", () => ({
  getDuplicateCandidates: (...args: unknown[]) => mockGetCandidates(...args),
  bulkDismissDuplicates: (...args: unknown[]) => mockBulkDismiss(...args),
  bulkMergeDuplicates: (...args: unknown[]) => mockBulkMerge(...args),
  dismissDuplicateCandidate: vi.fn(),
  mergeDuplicateCandidate: vi.fn(),
  runDuplicateScan: vi.fn(),
}));

describe("DuplicateReviewer bulk actions", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetCandidates.mockResolvedValue({
      data: [
        {
          id: 10,
          entity_tier: "manifestation",
          source_id: 101,
          target_id: 102,
          resolution_source: "llama",
          confidence: 0.85,
          llm_reasoning: "Same edition",
          status: "pending",
          source: { id: 101, title: "Book A", creators: ["Author"], item_count: 1 },
          target: { id: 102, title: "Book A (2)", creators: ["Author"], item_count: 0 },
        },
        {
          id: 11,
          entity_tier: "work",
          source_id: 201,
          target_id: 202,
          resolution_source: "llama",
          confidence: 0.78,
          llm_reasoning: "Same work",
          status: "pending",
          source: { id: 201, title: "Work B", creators: ["Author"], item_count: 1 },
          target: { id: 202, title: "Work B2", creators: ["Author"], item_count: 0 },
        },
      ],
      meta: { total: 2, page: 1, limit: 10 },
    });
    mockBulkDismiss.mockResolvedValue({
      dismissed: 2,
      succeeded_count: 2,
      failed: 0,
      failed_count: 0,
      errors: [],
    });
    mockBulkMerge.mockResolvedValue({
      merged: 1,
      succeeded_count: 1,
      failed: 0,
      failed_count: 0,
      errors: [],
    });
  });

  it("supports Select all visible and Bulk Dismiss Selected confirmation", async () => {
    render(<DuplicateReviewer canEdit />);

    await waitFor(() => {
      expect(screen.getByTestId("select-all-visible-duplicates")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("select-all-visible-duplicates"));
    expect(screen.getByTestId("bulk-duplicate-toolbar")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("bulk-dismiss-btn"));
    fireEvent.click(screen.getByTestId("confirm-bulk-duplicate-action"));

    await waitFor(() => {
      expect(mockBulkDismiss).toHaveBeenCalledWith([10, 11]);
    });
  });

  it("supports single-row selection and Bulk Merge Selected confirmation", async () => {
    render(<DuplicateReviewer canEdit />);

    await waitFor(() => {
      expect(screen.getByTestId("select-duplicate-10")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("select-duplicate-10"));
    fireEvent.click(screen.getByTestId("bulk-merge-btn"));
    fireEvent.click(screen.getByTestId("confirm-bulk-duplicate-action"));

    await waitFor(() => {
      expect(mockBulkMerge).toHaveBeenCalledWith([{ candidate_id: 10, primary_id: 101 }]);
    });
  });
});
