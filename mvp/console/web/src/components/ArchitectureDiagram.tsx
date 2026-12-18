import { memo, useEffect, useMemo, useRef } from "react";
import {
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import type { ArchDiagram, DiagramPart } from "../api";
import {
  DIAGRAM_PAD,
  MIN_READABLE_ZOOM,
  PART_H,
  PART_W,
  STATUS_WORD,
  describeDiagram,
  diagramViewport,
  layoutDiagram,
} from "../archdiagram";

type PartData = { part: DiagramPart };

const hidden = { opacity: 0, width: 1, height: 1, minWidth: 0, minHeight: 0, border: 0, pointerEvents: "none" } as const;

const PartNode = memo(function PartNode({ data }: NodeProps<Node<PartData>>) {
  const { part } = data;
  return (
    <div className={`ad-part ad-${part.status}`} style={{ width: PART_W, height: PART_H }}>
      <Handle id="t" type="target" position={Position.Top} isConnectable={false} style={hidden} />
      <span className="ad-name" title={part.name}>
        {part.name}
      </span>
      <span className="ad-meta">
        {part.kind ? <span className="ad-kind">{part.kind}</span> : null}
        {part.status !== "existing" ? <span className={`badge badge-${part.status === "new" ? "accent" : "warning"}`}>{STATUS_WORD[part.status]}</span> : null}
      </span>
      <Handle id="b" type="source" position={Position.Bottom} isConnectable={false} style={hidden} />
    </div>
  );
});

const nodeTypes = { part: PartNode };

const MIN_HEIGHT = 160;

/**
 * Sets the view from the box's own size (diagramViewport): when the diagram changes, and
 * when the box is resized. Never while nothing changed, so a drag is never undone by a poll.
 */
function PlaceView({ box, size, content }: { box: React.RefObject<HTMLDivElement>; size: { width: number; height: number }; content: string }) {
  const rf = useReactFlow();
  const { width, height } = size;
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const place = () => void rf.setViewport(diagramViewport(el.clientWidth, el.clientHeight, { width, height }));
    place();
    if (typeof ResizeObserver === "undefined") return;
    let last = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth !== last) {
        last = el.clientWidth;
        place();
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [rf, box, width, height, content]);
  return null;
}

/**
 * Handle positions given up front, at the middle of the top and bottom edges. A node with a
 * size given up front is never measured, so without these React Flow has nothing to attach
 * a link to and draws none (TeamGraph.nodeHandles does the same).
 */
const PART_HANDLES = [
  { id: "t", type: "target" as const, position: Position.Top, x: PART_W / 2 - 0.5, y: 0, width: 1, height: 1 },
  { id: "b", type: "source" as const, position: Position.Bottom, x: PART_W / 2 - 0.5, y: PART_H - 1, width: 1, height: 1 },
];

/**
 * The application's architecture after the change, as the Architecture agent sent it: its
 * parts in layers that follow the links, new parts in the accent colour, changed ones in
 * amber. Read-only: it can be panned, and it fits its box. A text version is always there
 * for screen readers, and shown when the diagram cannot be drawn.
 */
export function ArchitectureDiagram({ diagram, maxHeight = 560 }: { diagram: ArchDiagram | null | undefined; maxHeight?: number }) {
  const box = useRef<HTMLDivElement>(null);
  // Polls send a new object each time: key the drawing on its content, so it is not rebuilt.
  const key = diagram ? JSON.stringify(diagram) : "";
  const flow = useMemo(() => {
    if (!diagram || diagram.parts.length === 0) return null;
    const laid = layoutDiagram(diagram);
    const nodes: Node<PartData>[] = laid.parts.map((p) => ({
      id: p.id,
      type: "part",
      position: { x: p.x, y: p.y },
      width: PART_W,
      height: PART_H,
      handles: PART_HANDLES,
      data: { part: p },
      draggable: false,
      selectable: false,
      focusable: false,
    }));
    const edges: Edge[] = laid.links.map((l, i) => ({
      id: `${l.source}->${l.target}-${i}`,
      source: l.source,
      target: l.target,
      sourceHandle: "b",
      targetHandle: "t",
      type: "smoothstep",
      label: l.label || undefined,
      className: "ad-link",
      labelBgPadding: [4, 2] as [number, number],
      labelBgBorderRadius: 4,
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: "var(--text-2)" },
      focusable: false,
      selectable: false,
    }));
    // The box is as tall as the diagram at full size, up to maxHeight, so it is read at
    // 75-100% and never shrunk to an unreadable thumbnail; a bigger one is dragged.
    const height = Math.min(maxHeight, Math.max(MIN_HEIGHT, laid.height + 2 * DIAGRAM_PAD));
    return { nodes, edges, height, size: { width: laid.width, height: laid.height } };
  }, [key, maxHeight]); // the content, not the object: see above
  if (!diagram || !flow) {
    return <p className="note">No architecture diagram was sent with this design.</p>;
  }
  const lines = describeDiagram(diagram);
  const changed = diagram.parts.filter((p) => p.status !== "existing").length;
  return (
    <div className="ad">
      <div
        ref={box}
        className="ad-canvas"
        style={{ height: flow.height }}
        role="img"
        aria-label={`Architecture diagram: ${diagram.parts.length} parts, ${changed} new or changed by this change.`}
      >
        <ReactFlowProvider>
          <ReactFlow
            nodes={flow.nodes}
            edges={flow.edges}
            nodeTypes={nodeTypes}
            minZoom={MIN_READABLE_ZOOM}
            maxZoom={1.5}
            nodesDraggable={false}
            nodesConnectable={false}
            nodesFocusable={false}
            edgesFocusable={false}
            elementsSelectable={false}
            zoomOnScroll={false}
            zoomOnDoubleClick={false}
            preventScrolling={false}
            proOptions={{ hideAttribution: false }}
          >
            <PlaceView box={box} size={flow.size} content={key} />
          </ReactFlow>
        </ReactFlowProvider>
      </div>
      <ul className="ad-legend" aria-label="Legend">
        <li>
          <span className="ad-swatch ad-new" aria-hidden="true" /> New in this change
        </li>
        <li>
          <span className="ad-swatch ad-changed" aria-hidden="true" /> Changed by it
        </li>
        <li>
          <span className="ad-swatch ad-existing" aria-hidden="true" /> Unchanged
        </li>
      </ul>
      <details className="ad-text">
        <summary>Diagram as text</summary>
        <ul>
          {lines.map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}
