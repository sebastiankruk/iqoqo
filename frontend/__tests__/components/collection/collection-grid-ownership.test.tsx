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

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CollectionGrid } from "@/components/collection/collection-grid";
import type { Item } from "@/types/frbr";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

describe("CollectionGrid ownership selection guard", () => {
  it("renders selection checkboxes only for owned items in household view and blocks partner copies", () => {
    const onToggleSelect = vi.fn();
    const items: Item[] = [
      {
        id: 101,
        manifestation_id: 501,
        owner_id: "user-a",
        is_owner: true,
        title: "My Own Book",
        status: "unread",
        collection_status: "available",
        household_id: 7,
        meta: {},
      },
      {
        id: 202,
        manifestation_id: 502,
        owner_id: "user-b",
        is_owner: false,
        owner_display_name: "Bob",
        title: "Partner Book",
        status: "read",
        collection_status: "available",
        household_id: 7,
        meta: {},
      },
    ];

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <CollectionGrid items={items} selectedIds={new Set([101])} onToggleSelect={onToggleSelect} />
      </QueryClientProvider>
    );

    const selectButtons = screen.getAllByRole("button", { name: /^(Select|Deselect)$/ });
    expect(selectButtons).toHaveLength(1);
    expect(selectButtons[0]).toHaveAttribute("aria-label", "Deselect");

    fireEvent.click(selectButtons[0]);
    expect(onToggleSelect).toHaveBeenCalledWith(101);
  });
});
