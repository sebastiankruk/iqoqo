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
import { beforeEach, describe, expect, it, vi } from "vitest";
import { downloadCollectionExport } from "@/lib/api/export";
import { apiClient } from "@/lib/api/client";
import { toast } from "sonner";

vi.mock("@/lib/api/client", () => ({
  apiClient: {
    get: vi.fn(),
  },
}));

describe("downloadCollectionExport", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.URL.createObjectURL = vi.fn().mockReturnValue("blob:mock-export-url");
    window.URL.revokeObjectURL = vi.fn();
  });

  it("downloads export via apiClient so Capacitor native interceptors apply", async () => {
    const mockBlob = new Blob(['{"items": []}'], { type: "application/ld+json" });
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: mockBlob,
      headers: { "content-disposition": 'attachment; filename="library.jsonld"' },
    } as never);

    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    await downloadCollectionExport("json-ld");

    expect(apiClient.get).toHaveBeenCalledWith("/v1/items/export", {
      params: { format: "json-ld" },
      headers: { Accept: "application/ld+json" },
      responseType: "blob",
    });
    expect(clickSpy).toHaveBeenCalled();
    expect(window.URL.revokeObjectURL).toHaveBeenCalledWith("blob:mock-export-url");
    expect(toast.success).toHaveBeenCalledWith("Export downloaded: library.jsonld");

    clickSpy.mockRestore();
  });

  it("shows error toast and rethrows when apiClient export fails", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("Unauthorized"));

    await expect(downloadCollectionExport("turtle")).rejects.toThrow("Unauthorized");
    expect(toast.error).toHaveBeenCalledWith("Unauthorized");
  });
});
