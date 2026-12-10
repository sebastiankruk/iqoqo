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

import { describe, expect, it } from "vitest";
import { computeComponentGridLayout, computeRadialLayout, truncateLabel } from "@/components/graph/graph-layout";
import type { GraphNode } from "@/types/frbr";

/** Create a minimal GraphNode fixture for layout tests. */
function makeNode(id: string, hop: number): GraphNode {
  return {
    id,
    entity_type: "work",
    entity_id: 1,
    label: id,
    subtitle: null,
    hop,
    is_anchor: hop === 0,
  };
}

describe("graph-layout helpers", () => {
  it("places hop 0 at origin and distributes hop 1..6 nodes on concentric rings", () => {
    const nodes = [
      makeNode("work:1", 0),
      makeNode("work:2", 1),
      makeNode("work:3", 2),
      makeNode("work:4", 5),
      makeNode("work:5", 6),
    ];
    const positions = computeRadialLayout(nodes);
    expect(positions["work:1"]).toEqual({ x: 0, y: 0 });
    const dist = (p: { x: number; y: number }) => Math.hypot(p.x, p.y);
    expect(dist(positions["work:2"])).toBeCloseTo(235, -1);
    expect(dist(positions["work:3"])).toBeCloseTo(445, -1);
    expect(dist(positions["work:4"])).toBeCloseTo(1155, -1);
    expect(dist(positions["work:5"])).toBeCloseTo(1405, -1);
  });

  it("computes deterministic grid positions for unanchored library graphs", () => {
    const positions = computeComponentGridLayout([
      makeNode("n1", 0),
      makeNode("n2", 0),
      makeNode("n3", 0),
      makeNode("n4", 0),
    ]);
    expect(Object.keys(positions)).toHaveLength(4);
    expect(positions.n1).not.toEqual(positions.n2);
    expect(computeComponentGridLayout([])).toEqual({});
  });

  it("truncates long labels with an ellipsis", () => {
    expect(truncateLabel("Short")).toBe("Short");
    expect(truncateLabel("Very Long Bibliographic Title Here", 10)).toBe("Very Long…");
  });
});
