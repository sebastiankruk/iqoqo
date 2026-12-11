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
import ImportPage from "@/app/import/page";
import { apiClient } from "@/lib/api/client";
import { useAppConfig } from "@/lib/api/hooks";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

vi.mock("@/components/dashboard/navbar-wrapper", () => ({
  NavbarWithSuspense: () => null,
}));

vi.mock("@/components/dashboard/footer", () => ({
  Footer: () => null,
}));

vi.mock("@/lib/api/client", () => ({
  apiClient: { post: vi.fn(), get: vi.fn() },
}));

vi.mock("@/lib/api/hooks", () => ({
  useAppConfig: vi.fn(() => ({ data: { federation_head_mode: false }, isLoading: false })),
}));

describe("ImportPage wizard (C161)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAppConfig).mockReturnValue({ data: { federation_head_mode: false }, isLoading: false } as never);
  });

  it("runs 3-step CSV preview, commit, and completion flow", async () => {
    vi.mocked(apiClient.post)
      .mockResolvedValueOnce({
        data: {
          success: true,
          data: {
            preview_id: "prev-161",
            source: "goodreads_csv",
            counts: {
              total: 2,
              matched_existing: 1,
              will_create_new: 1,
              duplicate_already_owned: 0,
              unresolvable: 0,
            },
            rows: [
              {
                row_index: 1,
                title: "Dune",
                authors: ["Frank Herbert"],
                identifier: "9780441172719",
                classification: "will_create_new",
              },
            ],
          },
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          success: true,
          data: { task_id: "task-161" },
        },
      } as never);

    vi.mocked(apiClient.get).mockResolvedValue({
      data: {
        success: true,
        data: {
          task_id: "task-161",
          state: "SUCCESS",
          status: "completed",
          created_items: 2,
          created_wishlist: 0,
          skipped_owned: 0,
        },
      },
    } as never);

    render(<ImportPage />);

    const fileInput = screen.getByTestId("import-csv-input");
    const csvFile = new File(["Book Id,Title\n1,Dune\n"], "goodreads.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [csvFile] } });
    fireEvent.click(screen.getByTestId("import-preview-button"));

    await waitFor(() => {
      expect(screen.getByTestId("import-preview-summary")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("import-commit-button"));

    await waitFor(() => {
      expect(screen.getByTestId("import-progress-card")).toBeInTheDocument();
    });
  });

  it("renders selected import source without red accent styling and surfaces expired task errors", async () => {
    vi.mocked(apiClient.post)
      .mockResolvedValueOnce({
        data: {
          success: true,
          data: {
            preview_id: "prev-exp",
            source: "goodreads_csv",
            counts: {
              total: 1,
              matched_existing: 0,
              will_create_new: 1,
              duplicate_already_owned: 0,
              unresolvable: 0,
            },
            rows: [],
          },
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          success: true,
          data: { task_id: "task-exp" },
        },
      } as never);

    vi.mocked(apiClient.get).mockResolvedValue({
      data: {
        success: false,
        data: {
          task_id: "task-exp",
          state: "SUCCESS",
          status: "expired",
          error: "Import preview expired; please re-run preview",
        },
        error: "Import preview expired; please re-run preview",
      },
    } as never);

    render(<ImportPage />);

    const goodreadsBtn = screen.getByTestId("import-source-goodreads_csv");
    expect(goodreadsBtn.className).not.toContain("bg-accent");
    expect(goodreadsBtn.className).not.toContain("border-accent");

    const fileInput = screen.getByTestId("import-csv-input");
    const csvFile = new File(["Book Id,Title\n1,Dune\n"], "goodreads.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [csvFile] } });
    fireEvent.click(screen.getByTestId("import-preview-button"));

    await waitFor(() => {
      expect(screen.getByTestId("import-preview-summary")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("import-commit-button"));

    await waitFor(
      () => {
        expect(screen.getByTestId("import-error-alert")).toBeInTheDocument();
      },
      { timeout: 2500 }
    );
    expect(screen.queryByText(/completedSummary/)).not.toBeInTheDocument();
  });
});
