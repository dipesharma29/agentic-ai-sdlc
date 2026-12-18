// Layout of the application's architecture diagram (REVIEW_GATES_SPEC "Architecture
// diagram"): the parts the Architecture agent sent, in layers that follow the links, top to
// bottom. Deterministic and pure, so the drawing never depends on measured sizes.
import type { ArchDiagram, DiagramPart } from "./api";

export const PART_W = 168;
export const PART_H = 52;
export const GAP_X = 24;
export const GAP_Y = 56;

export interface LaidPart extends DiagramPart {
  x: number;
  y: number;
  layer: number;
}

export interface DiagramLayout {
  parts: LaidPart[];
  links: ArchDiagram["links"];
  width: number;
  height: number;
}

/**
 * Each part's layer: the longest chain of links that leads to it, so requests read top to
 * bottom. A part in a cycle takes the layer it had reached when the cycle was found, so a
 * cycle never loops for ever. Parts keep the agent's order inside their layer.
 */
export function partLayers(diagram: ArchDiagram): Map<string, number> {
  const ids = diagram.parts.map((p) => p.id);
  const known = new Set(ids);
  const into = new Map<string, number>(ids.map((id) => [id, 0]));
  const out = new Map<string, string[]>(ids.map((id) => [id, []]));
  for (const l of diagram.links) {
    if (!known.has(l.source) || !known.has(l.target) || l.source === l.target) continue;
    out.get(l.source)!.push(l.target);
    into.set(l.target, (into.get(l.target) ?? 0) + 1);
  }
  const layer = new Map<string, number>(ids.map((id) => [id, 0]));
  const queue = ids.filter((id) => into.get(id) === 0);
  const left = new Map(into);
  const seen = new Set<string>();
  while (queue.length > 0) {
    const id = queue.shift()!;
    seen.add(id);
    for (const next of out.get(id)!) {
      layer.set(next, Math.max(layer.get(next)!, layer.get(id)! + 1));
      left.set(next, left.get(next)! - 1);
      if (left.get(next) === 0) queue.push(next);
    }
  }
  // Parts in a cycle were never released: place each below what already leads to it.
  for (const id of ids) {
    if (seen.has(id)) continue;
    let deepest = -1;
    for (const l of diagram.links) {
      if (l.target === id && seen.has(l.source)) deepest = Math.max(deepest, layer.get(l.source)!);
    }
    layer.set(id, deepest + 1);
    seen.add(id);
  }
  return layer;
}

export function layoutDiagram(diagram: ArchDiagram): DiagramLayout {
  const layers = partLayers(diagram);
  const rows = new Map<number, DiagramPart[]>();
  for (const p of diagram.parts) {
    const n = layers.get(p.id) ?? 0;
    rows.set(n, [...(rows.get(n) ?? []), p]);
  }
  const order = [...rows.keys()].sort((a, b) => a - b);
  const widest = Math.max(0, ...order.map((n) => rows.get(n)!.length));
  const width = widest * PART_W + Math.max(0, widest - 1) * GAP_X;
  const parts: LaidPart[] = [];
  order.forEach((n, row) => {
    const items = rows.get(n)!;
    const rowW = items.length * PART_W + (items.length - 1) * GAP_X;
    const x0 = (width - rowW) / 2;
    items.forEach((p, i) => parts.push({ ...p, layer: n, x: x0 + i * (PART_W + GAP_X), y: row * (PART_H + GAP_Y) }));
  });
  const height = order.length * PART_H + Math.max(0, order.length - 1) * GAP_Y;
  const known = new Set(diagram.parts.map((p) => p.id));
  return {
    parts,
    links: diagram.links.filter((l) => known.has(l.source) && known.has(l.target) && l.source !== l.target),
    width,
    height,
  };
}

/** Below this zoom a part's name is too small to read: the diagram is dragged instead. */
export const MIN_READABLE_ZOOM = 0.75;
export const DIAGRAM_PAD = 24;

/**
 * The view of a laid-out diagram in a w x h box: as large as fits, between
 * MIN_READABLE_ZOOM and 1, centred when it fits; when it does not, its top-left corner is
 * shown with the margin, and the rest is reached by dragging. Computed here rather than with
 * React Flow's fitView, which counts only nodes it has measured, and these never are.
 */
export function diagramViewport(w: number, h: number, size: { width: number; height: number }) {
  const room = (n: number) => Math.max(1, n - 2 * DIAGRAM_PAD);
  const fit = Math.min(room(w) / Math.max(1, size.width), room(h) / Math.max(1, size.height));
  const zoom = Math.min(1, Math.max(MIN_READABLE_ZOOM, fit));
  const place = (box: number, len: number) => Math.max(DIAGRAM_PAD, (box - len * zoom) / 2);
  return { x: place(w, size.width), y: place(h, size.height), zoom };
}

export const STATUS_WORD: Record<DiagramPart["status"], string> = {
  new: "New",
  changed: "Changed",
  existing: "Existing",
};

/** One sentence per part and per link, for screen readers and as the text version. */
export function describeDiagram(diagram: ArchDiagram): string[] {
  const name = new Map(diagram.parts.map((p) => [p.id, p.name]));
  return [
    ...diagram.parts.map((p) => `${p.name}${p.kind ? ` (${p.kind})` : ""}: ${STATUS_WORD[p.status] ?? p.status}.`),
    ...diagram.links
      .filter((l) => name.has(l.source) && name.has(l.target))
      .map((l) => `${name.get(l.source)} to ${name.get(l.target)}${l.label ? `: ${l.label}` : ""}.`),
  ];
}
