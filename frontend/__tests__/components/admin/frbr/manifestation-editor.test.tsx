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
import { describe, it, expect, vi } from "vitest";
import { ManifestationEditor } from "@/components/admin/frbr/manifestation-editor";
import type { FrbrTree } from "@/lib/api/admin";

vi.mock("@/components/ui/dropdown-menu", () => ({
  DropdownMenu: ({ children }: any) => <div>{children}</div>,
  DropdownMenuTrigger: ({ children }: any) => <div>{children}</div>,
  DropdownMenuContent: ({ children }: any) => <div>{children}</div>,
  DropdownMenuItem: ({ children, onClick, disabled, className }: any) => (
    <button onClick={onClick} disabled={disabled} className={className}>
      {children}
    </button>
  ),
}));

const baseTree: FrbrTree = {
  work: { id: 1, title: "Test Movie", meta: {} },
  expression: {
    id: 2,
    work_id: 1,
    content_type: "music",
    language: "en",
    kind: null,
    meta: {},
  },
  manifestation: {
    id: 1946,
    expression_id: 2,
    isbn13: null,
    upc: "012345678905",
    ean: null,
    publisher: "Sony Music",
    publication_date: "2024-01-15",
    format: "cd",
    format_type: "cd",
    meta: { Format: "cd", format: "cd", type: "cd", Label: "Sony" },
    contributions: [],
  },
  items: [],
};

describe("ManifestationEditor", () => {
  it("prioritizes format_type over legacy meta keys and strips stale format fields from Dynamic Metadata", () => {
    const overriddenTree: FrbrTree = {
      ...baseTree,
      manifestation: {
        ...baseTree.manifestation,
        format_type: "bluray",
        format: "cd",
        meta: { Format: "cd", format: "cd", type: "cd", mechanics: ["tile"], Label: "Sony" },
      },
    };

    render(<ManifestationEditor tree={overriddenTree} onSubmit={vi.fn().mockResolvedValue(undefined)} />);

    expect(screen.getByLabelText("Type")).toHaveValue("bluray");
    expect(screen.getByTitle("Label")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Sony")).toBeInTheDocument();
    expect(screen.queryByTitle("Format")).not.toBeInTheDocument();
    expect(screen.queryByTitle("format")).not.toBeInTheDocument();
    expect(screen.queryByTitle("type")).not.toBeInTheDocument();
    expect(screen.queryByTitle("mechanics")).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue("cd")).not.toBeInTheDocument();
  });

  it("renders a grouped native select by MEDIA_HIERARCHY and submits chosen format_type", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    const { container } = render(<ManifestationEditor tree={baseTree} onSubmit={onSubmit} />);

    const select = screen.getByLabelText("Type");
    expect(select.tagName).toBe("SELECT");
    expect(container.querySelector('optgroup[label="Movie"]')).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Blu-ray" })).toHaveValue("bluray");

    fireEvent.change(select, { target: { value: "bluray" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Manifestation/i }));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          type: "bluray",
          publisher: "Sony Music",
        })
      );
    });
  });

  it("resynchronizes local fields and removes stale Format when tree.manifestation updates", () => {
    const { rerender } = render(
      <ManifestationEditor tree={baseTree} onSubmit={vi.fn().mockResolvedValue(undefined)} />
    );

    expect(screen.getByLabelText("Type")).toHaveValue("cd");
    expect(screen.getByLabelText("Publisher")).toHaveValue("Sony Music");

    const updatedTree: FrbrTree = {
      ...baseTree,
      expression: { ...baseTree.expression!, content_type: "movie" },
      manifestation: {
        ...baseTree.manifestation,
        format: "bluray",
        format_type: "bluray",
        publisher: "Criterion",
        meta: { Label: "Criterion Collection" },
      },
    };
    rerender(<ManifestationEditor tree={updatedTree} onSubmit={vi.fn().mockResolvedValue(undefined)} />);

    expect(screen.getByLabelText("Type")).toHaveValue("bluray");
    expect(screen.getByLabelText("Publisher")).toHaveValue("Criterion");
    expect(screen.getByDisplayValue("Criterion Collection")).toBeInTheDocument();
  });

  it("shows ISBN-13 only for book-like formats", () => {
    const bookTree: FrbrTree = {
      ...baseTree,
      manifestation: {
        ...baseTree.manifestation,
        format: "book",
        format_type: "book",
        isbn13: "9780441172719",
      },
    };
    render(<ManifestationEditor tree={bookTree} onSubmit={vi.fn().mockResolvedValue(undefined)} />);
    expect(screen.getByLabelText("ISBN-13")).toHaveValue("9780441172719");

    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "bluray" } });
    expect(screen.queryByLabelText("ISBN-13")).not.toBeInTheDocument();
  });
});
