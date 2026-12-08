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
import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { Disc, Film } from "lucide-react";
import {
  CompactMediaTile,
  formatDashboardCreatorCaption,
  resolveCompactMediaPresentation,
  resolveSafeHttpCoverFallback,
} from "@/components/dashboard/compact-media-tile";

describe("compact-media-tile helpers & component", () => {
  describe("formatDashboardCreatorCaption", () => {
    it("prefers first meaningful author from array or string and ignores placeholder tokens", () => {
      expect(formatDashboardCreatorCaption({ authors: ["Unknown", "N/A", "  Stanislaw Lem  "] })).toBe("Stanislaw Lem");
      expect(formatDashboardCreatorCaption({ authors: "Ursula K. Le Guin" })).toBe("Ursula K. Le Guin");
      expect(formatDashboardCreatorCaption({ authors: ["none", "unknown"], publisher: "MIT Press" })).toBe("MIT Press");
    });

    it("formats serial issue, cumulative number, and publication date when no author is present", () => {
      expect(
        formatDashboardCreatorCaption({
          issue_number: "12",
          cumulative_issue_number: 144,
          publication_month: 3,
          publication_year: 2026,
        })
      ).toBe("#12 (144) · 03/2026");

      expect(
        formatDashboardCreatorCaption({
          meta: { cumulative_issue_number: 5, Year: 2024 },
        })
      ).toBe("#5 · 2024");
    });

    it("falls back to meta publisher or null when no meaningful metadata exists", () => {
      expect(formatDashboardCreatorCaption({ meta: { Publisher: "Orbit" } })).toBe("Orbit");
      expect(formatDashboardCreatorCaption({ publisher: "unknown" })).toBeNull();
      expect(formatDashboardCreatorCaption({})).toBeNull();
    });
  });

  describe("resolveSafeHttpCoverFallback", () => {
    it("allows http and https URLs and rejects unsafe, relative, malformed, or empty strings", () => {
      expect(resolveSafeHttpCoverFallback("https://example.org/cover.jpg")).toBe("https://example.org/cover.jpg");
      expect(resolveSafeHttpCoverFallback("  http://covers.openlibrary.org/b/id/1-L.jpg  ")).toBe(
        "http://covers.openlibrary.org/b/id/1-L.jpg"
      );
      expect(resolveSafeHttpCoverFallback("javascript:alert(1)")).toBeUndefined();
      expect(resolveSafeHttpCoverFallback("data:image/png;base64,abc")).toBeUndefined();
      expect(resolveSafeHttpCoverFallback("/local/cover.png")).toBeUndefined();
      expect(resolveSafeHttpCoverFallback("not a url")).toBeUndefined();
      expect(resolveSafeHttpCoverFallback("   ")).toBeUndefined();
      expect(resolveSafeHttpCoverFallback(null)).toBeUndefined();
      expect(resolveSafeHttpCoverFallback(undefined)).toBeUndefined();
    });
  });

  describe("resolveCompactMediaPresentation", () => {
    it("selects square aspect and appropriate icon for audio, board games, and puzzles", () => {
      expect(resolveCompactMediaPresentation({ contentType: "audio", format: "vinyl" })).toEqual({
        isSquare: true,
        MediaIcon: Disc,
      });
      expect(resolveCompactMediaPresentation({ contentType: "board_game" }).isSquare).toBe(true);
      expect(resolveCompactMediaPresentation({ contentType: "puzzle", format: "puzzle" }).isSquare).toBe(true);
    });

    it("selects portrait aspect and Film/BookOpen icon for video and books", () => {
      expect(resolveCompactMediaPresentation({ contentType: "movie", format: "blu-ray" })).toEqual({
        isSquare: false,
        MediaIcon: Film,
      });
      const book = resolveCompactMediaPresentation({ contentType: "book", format: "hardcover" });
      expect(book.isSquare).toBe(false);
    });
  });

  describe("CompactMediaTile", () => {
    it("renders cover image, title, creator, hidden opacity, and sepia style for generated covers", () => {
      render(
        <CompactMediaTile
          href="/items/42"
          title="Solaris"
          creator="Stanislaw Lem"
          coverUrl="https://example.org/solaris.jpg"
          isSquare
          isGeneratedCover
          isProcessingCover
          isHidden
          testId="tile-42"
          coverTestId="tile-cover-42"
        />
      );

      const link = screen.getByTestId("tile-42");
      expect(link).toHaveAttribute("href", "/items/42");
      expect(link.className).toContain("opacity-60");

      const coverBox = screen.getByTestId("tile-cover-42");
      expect(coverBox.className).toContain("aspect-square");
      expect(coverBox.querySelector(".animate-spin")).toBeInTheDocument();

      const img = screen.getByAltText("Solaris");
      expect(img).toHaveAttribute("src", "https://example.org/solaris.jpg");
      expect(img.className).toContain("sepia-[.15]");
      expect(screen.getByText("Stanislaw Lem")).toBeInTheDocument();
    });

    it("renders placeholder icon when coverUrl is absent and omits creator when null", () => {
      const { container } = render(
        <CompactMediaTile href="/wishlist/7" title="Dune" coverUrl={null} mediaIcon={Disc} />
      );

      expect(screen.getByTestId("compact-media-tile-cover").className).toContain("aspect-[2/3]");
      expect(container.querySelector('[data-cover-type="placeholder"]')).toBeInTheDocument();
      expect(screen.getByText("Dune")).toBeInTheDocument();
    });
  });
});
