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

import type { GraphNode } from "@/types/frbr";

export interface Point {
  x: number;
  y: number;
}

/** Truncate node labels cleanly for compact SVG presentation. */
export function truncateLabel(text: string, maxLen = 22): string {
  if (text.length <= maxLen) return text;
  return `${text.slice(0, maxLen - 1)}…`;
}

/** Compute deterministic concentric radial coordinates around the anchor node (supports hop 0..6+). */
export function computeRadialLayout(nodes: GraphNode[]): Record<string, Point> {
  const positions: Record<string, Point> = {};
  const byHop = new Map<number, GraphNode[]>();

  for (const node of nodes) {
    const bucket = byHop.get(node.hop) ?? [];
    bucket.push(node);
    byHop.set(node.hop, bucket);
  }

  for (const node of byHop.get(0) ?? []) {
    positions[node.id] = { x: 0, y: 0 };
  }

  const ringSpec: Record<
    number,
    { base: number; staggerLow: number; staggerHigh: number; threshold: number; offset: number }
  > = {
    1: { base: 235, staggerLow: 210, staggerHigh: 295, threshold: 12, offset: -Math.PI / 2 },
    2: { base: 445, staggerLow: 415, staggerHigh: 510, threshold: 18, offset: -Math.PI / 3 },
    3: { base: 670, staggerLow: 640, staggerHigh: 740, threshold: 24, offset: -Math.PI / 4 },
    4: { base: 910, staggerLow: 880, staggerHigh: 980, threshold: 30, offset: -Math.PI / 5 },
    5: { base: 1155, staggerLow: 1120, staggerHigh: 1225, threshold: 36, offset: -Math.PI / 6 },
    6: { base: 1405, staggerLow: 1365, staggerHigh: 1475, threshold: 42, offset: -Math.PI / 7 },
  };

  for (const [hop, bucket] of byHop.entries()) {
    if (hop === 0) continue;
    const spec = ringSpec[hop] ?? {
      base: 235 + (hop - 1) * 230,
      staggerLow: 210 + (hop - 1) * 230,
      staggerHigh: 295 + (hop - 1) * 230,
      threshold: 24,
      offset: -Math.PI / 4,
    };
    bucket.forEach((node, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(bucket.length, 1) + spec.offset;
      const radius = bucket.length > spec.threshold ? (idx % 2 === 0 ? spec.staggerLow : spec.staggerHigh) : spec.base;
      positions[node.id] = {
        x: Math.round(Math.cos(angle) * radius),
        y: Math.round(Math.sin(angle) * radius),
      };
    });
  }

  return positions;
}

/** Deterministic grid packing for unanchored multi-component library graphs. */
export function computeComponentGridLayout(nodes: GraphNode[]): Record<string, Point> {
  const positions: Record<string, Point> = {};
  if (nodes.length === 0) return positions;
  const cols = Math.max(1, Math.ceil(Math.sqrt(nodes.length)));
  const spacingX = 190;
  const spacingY = 120;
  const rows = Math.ceil(nodes.length / cols);
  const offsetX = ((cols - 1) * spacingX) / 2;
  const offsetY = ((rows - 1) * spacingY) / 2;
  nodes.forEach((node, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    positions[node.id] = {
      x: Math.round(col * spacingX - offsetX),
      y: Math.round(row * spacingY - offsetY),
    };
  });
  return positions;
}
