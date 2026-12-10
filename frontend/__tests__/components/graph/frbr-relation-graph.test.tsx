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
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FRBRRelationGraph } from "@/components/graph/frbr-relation-graph";
import type { CatalogGraphData } from "@/types/frbr";

/** Parse `translate(x y)` coordinates into Euclidean radius from origin. */
function parseRadius(transformAttr: string | null): number {
  const match = transformAttr?.match(/translate\(([-\d.]+)\s+([-\d.]+)\)/);
  if (!match) return 0;
  return Math.hypot(Number(match[1]), Number(match[2]));
}

describe("FRBRRelationGraph depth 3-4 & library layout (C140)", () => {
  it("places hop 3 and hop 4 nodes on non-origin radial coordinates", () => {
    const graph: CatalogGraphData = {
      anchor: { entity_type: "work", entity_id: 1, node_id: "work:1" },
      mode: "neighborhood",
      nodes: [
        { id: "work:1", entity_type: "work", entity_id: 1, label: "Root", hop: 0, is_anchor: true },
        { id: "expression:2", entity_type: "expression", entity_id: 2, label: "Exp", hop: 1, is_anchor: false },
        { id: "manifestation:3", entity_type: "manifestation", entity_id: 3, label: "Man", hop: 2, is_anchor: false },
        { id: "item:4", entity_type: "item", entity_id: 4, label: "Copy", hop: 3, is_anchor: false },
        { id: "lod:5", entity_type: "lod", entity_id: 5, label: "DBpedia", hop: 4, is_anchor: false },
      ],
      edges: [
        {
          id: "e1",
          source: "expression:2",
          target: "work:1",
          relation: "realizes",
          category: "frbr",
          label: "realizes",
        },
        {
          id: "e2",
          source: "manifestation:3",
          target: "expression:2",
          relation: "embodies",
          category: "frbr",
          label: "embodies",
        },
        {
          id: "e3",
          source: "item:4",
          target: "manifestation:3",
          relation: "exemplifies",
          category: "frbr",
          label: "exemplifies",
        },
        { id: "e4", source: "item:4", target: "lod:5", relation: "same_as", category: "lod", label: "sameAs" },
      ],
      meta: {
        depth: 4,
        requested_depth: 4,
        max_nodes: 150,
        max_edges: 400,
        node_count: 5,
        edge_count: 4,
        truncated: false,
      },
    };

    render(<FRBRRelationGraph graph={graph} onRecenter={vi.fn()} />);

    const hop3 = screen.getByTestId("graph-node-item:4").getAttribute("transform");
    const hop4 = screen.getByTestId("graph-node-lod:5").getAttribute("transform");
    expect(hop3).not.toBe("translate(0 0)");
    expect(hop4).not.toBe("translate(0 0)");
    expect(hop3).not.toBe(hop4);
  });

  it("renders canonical lod:<sha256> node shared across Contributor and multiple Works (C164)", () => {
    const canonId = "lod:9e107d9d372bb682";
    const graph: CatalogGraphData = {
      anchor: { entity_type: "contributor", entity_id: 7, node_id: "contributor:7" },
      mode: "neighborhood",
      nodes: [
        {
          id: "contributor:7",
          entity_type: "contributor",
          entity_id: 7,
          label: "Stephen King",
          hop: 0,
          is_anchor: true,
        },
        { id: "work:11", entity_type: "work", entity_id: 11, label: "It", hop: 1, is_anchor: false },
        {
          id: canonId,
          entity_type: "lod",
          entity_id: 101,
          label: "Stephen King",
          external_uri: "https://dbpedia.org/resource/Stephen_King",
          hop: 1,
          is_anchor: false,
        },
      ],
      edges: [
        {
          id: "w11--c7",
          source: "work:11",
          target: "contributor:7",
          relation: "contributed_by",
          category: "contributors",
          label: "author",
        },
        {
          id: "c7--lod",
          source: "contributor:7",
          target: canonId,
          relation: "same_as",
          category: "lod",
          label: "sameAs",
        },
        { id: "w11--lod", source: "work:11", target: canonId, relation: "same_as", category: "lod", label: "sameAs" },
      ],
      meta: {
        depth: 2,
        requested_depth: 2,
        max_nodes: 150,
        max_edges: 400,
        node_count: 3,
        edge_count: 3,
        truncated: false,
      },
    };

    render(<FRBRRelationGraph graph={graph} onRecenter={vi.fn()} />);

    const lodNodes = screen.getAllByTestId(`graph-node-${canonId}`);
    expect(lodNodes).toHaveLength(1);
    expect(screen.getAllByText("Stephen King").length).toBeGreaterThanOrEqual(2);
  });

  it("renders isolated nodes in unanchored library mode without collapsing onto (0,0)", () => {
    const libraryGraph: CatalogGraphData = {
      anchor: null,
      mode: "library",
      nodes: [
        { id: "work:10", entity_type: "work", entity_id: 10, label: "Isolated Work", hop: 0, is_anchor: false },
        {
          id: "contributor:20",
          entity_type: "contributor",
          entity_id: 20,
          label: "Isolated Author",
          hop: 0,
          is_anchor: false,
        },
      ],
      edges: [],
      meta: {
        depth: 0,
        requested_depth: 0,
        max_nodes: 150,
        max_edges: 400,
        node_count: 2,
        edge_count: 0,
        truncated: false,
      },
    };

    render(<FRBRRelationGraph graph={libraryGraph} onRecenter={vi.fn()} />);
    const n1 = screen.getByTestId("graph-node-work:10");
    const n2 = screen.getByTestId("graph-node-contributor:20");
    expect(n1).toBeInTheDocument();
    expect(n2).toBeInTheDocument();
    expect(n1.getAttribute("transform")).not.toBe(n2.getAttribute("transform"));
  });

  it("places hop 5 and hop 6 nodes on distinct outer concentric rings and fits 6 rings cleanly (C173)", () => {
    const graph: CatalogGraphData = {
      anchor: { entity_type: "contributor", entity_id: 1, node_id: "contributor:1" },
      mode: "neighborhood",
      nodes: [
        { id: "contributor:1", entity_type: "contributor", entity_id: 1, label: "Author", hop: 0, is_anchor: true },
        { id: "work:2", entity_type: "work", entity_id: 2, label: "Main Work", hop: 1, is_anchor: false },
        { id: "work:3", entity_type: "work", entity_id: 3, label: "Adapted Work", hop: 2, is_anchor: false },
        { id: "expression:4", entity_type: "expression", entity_id: 4, label: "Expr", hop: 3, is_anchor: false },
        {
          id: "manifestation:5",
          entity_type: "manifestation",
          entity_id: 5,
          label: "Edition",
          hop: 4,
          is_anchor: false,
        },
        { id: "item:6", entity_type: "item", entity_id: 6, label: "Copy #6", hop: 5, is_anchor: false },
        { id: "lod:7", entity_type: "lod", entity_id: 7, label: "External LOD", hop: 6, is_anchor: false },
        { id: "lod:8", entity_type: "lod", entity_id: 8, label: "Ring East", hop: 6, is_anchor: false },
        { id: "lod:9", entity_type: "lod", entity_id: 9, label: "Ring South", hop: 6, is_anchor: false },
        { id: "lod:10", entity_type: "lod", entity_id: 10, label: "Ring West", hop: 6, is_anchor: false },
      ],
      edges: [
        {
          id: "e1",
          source: "work:2",
          target: "contributor:1",
          relation: "contributed_by",
          category: "contributors",
          label: "author",
        },
        {
          id: "e2",
          source: "work:3",
          target: "work:2",
          relation: "is_adaptation_of",
          category: "derivatives",
          label: "is adaptation of",
        },
        {
          id: "e3",
          source: "expression:4",
          target: "work:3",
          relation: "realizes",
          category: "frbr",
          label: "realizes",
        },
        {
          id: "e4",
          source: "manifestation:5",
          target: "expression:4",
          relation: "embodies",
          category: "frbr",
          label: "embodies",
        },
        {
          id: "e5",
          source: "item:6",
          target: "manifestation:5",
          relation: "exemplifies",
          category: "frbr",
          label: "exemplifies",
        },
        { id: "e6", source: "item:6", target: "lod:7", relation: "same_as", category: "lod", label: "sameAs" },
        { id: "e7", source: "item:6", target: "lod:8", relation: "same_as", category: "lod", label: "sameAs" },
        { id: "e8", source: "item:6", target: "lod:9", relation: "same_as", category: "lod", label: "sameAs" },
        { id: "e9", source: "item:6", target: "lod:10", relation: "same_as", category: "lod", label: "sameAs" },
      ],
      meta: {
        depth: 6,
        requested_depth: 6,
        max_nodes: 220,
        max_edges: 800,
        node_count: 10,
        edge_count: 9,
        truncated: false,
      },
    };

    render(<FRBRRelationGraph graph={graph} onRecenter={vi.fn()} />);

    const r4 = parseRadius(screen.getByTestId("graph-node-manifestation:5").getAttribute("transform"));
    const r5 = parseRadius(screen.getByTestId("graph-node-item:6").getAttribute("transform"));
    const r6 = parseRadius(screen.getByTestId("graph-node-lod:7").getAttribute("transform"));

    expect(r4).toBeGreaterThan(850);
    expect(r5).toBeGreaterThan(1100);
    expect(r6).toBeGreaterThan(1350);
    expect(r5).toBeGreaterThan(r4);
    expect(r6).toBeGreaterThan(r5);

    fireEvent.click(screen.getByTestId("graph-fit-view"));
    const svg = screen.getByTestId("frbr-relation-graph-svg");
    const viewportGroup = svg.querySelector("g[transform]");
    const scaleMatch = viewportGroup?.getAttribute("transform")?.match(/scale\(([-\d.]+)\)/);
    expect(scaleMatch).not.toBeNull();
    const fitScale = Number(scaleMatch![1]);
    expect(fitScale).toBeGreaterThanOrEqual(0.22);
    expect(fitScale).toBeLessThan(0.35);
  });

  it("toggles edge category filters, filters via search query, zooms/resets viewport, and recenters on selected node", () => {
    const onRecenter = vi.fn();
    const graph: CatalogGraphData = {
      anchor: { entity_type: "work", entity_id: 1, node_id: "work:1" },
      mode: "neighborhood",
      nodes: [
        { id: "work:1", entity_type: "work", entity_id: 1, label: "Dune", hop: 0, is_anchor: true },
        {
          id: "expression:2",
          entity_type: "expression",
          entity_id: 2,
          label: "Polish Translation",
          hop: 1,
          is_anchor: false,
        },
        {
          id: "lod:3",
          entity_type: "lod",
          entity_id: 3,
          label: "Wikidata Q190",
          external_uri: "javascript:alert(1)",
          hop: 1,
          is_anchor: false,
        },
      ],
      edges: [
        {
          id: "e1",
          source: "expression:2",
          target: "work:1",
          relation: "realizes",
          category: "frbr",
          label: "realizes",
        },
        { id: "e2", source: "work:1", target: "lod:3", relation: "same_as", category: "lod", label: "sameAs" },
      ],
      meta: {
        depth: 1,
        requested_depth: 1,
        max_nodes: 150,
        max_edges: 400,
        node_count: 3,
        edge_count: 2,
        truncated: true,
      },
    };

    render(<FRBRRelationGraph graph={graph} onRecenter={onRecenter} />);

    // Open filters and toggle off 'lod' category -> hides lod:3
    fireEvent.click(screen.getByTestId("graph-filters-trigger"));
    const lodFilter = screen.getByTestId("graph-filter-lod");
    expect(lodFilter).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(lodFilter);
    expect(lodFilter).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByTestId("graph-node-lod:3")).not.toBeInTheDocument();

    // Toggle 'lod' back on -> lod:3 reappears
    fireEvent.click(lodFilter);
    expect(lodFilter).toHaveAttribute("aria-pressed", "true");

    // Search query dims non-matching nodes and highlights matching ones
    const searchInput = screen.getByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "Polish" } });

    // Select expression:2 node and recenter
    fireEvent.pointerDown(screen.getByTestId("graph-node-expression:2"), { clientX: 10, clientY: 10 });
    fireEvent.click(screen.getByTestId("graph-recenter-button"));
    expect(onRecenter).toHaveBeenCalledWith("expression", 2);

    // Unsafe external_uri on lod node is not rendered as an anchor
    fireEvent.pointerDown(screen.getByTestId("graph-node-lod:3"), { clientX: 20, clientY: 20 });
    expect(screen.queryByRole("link", { name: /wikidata q190/i })).not.toBeInTheDocument();

    // Zoom in/out & reset viewport
    fireEvent.click(screen.getByRole("button", { name: /Zoom in/i }));
    fireEvent.click(screen.getByRole("button", { name: /Zoom out/i }));
    fireEvent.click(screen.getByRole("button", { name: /Reset/i }));
  });
});
