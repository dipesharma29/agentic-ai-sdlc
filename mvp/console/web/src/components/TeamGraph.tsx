import { memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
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
import type { AgentGraphState, GraphState, RunDetail, TeamGraph as TeamGraphData, ToolGraphState } from "../api";
import { formatCost, formatDuration, formatInt, formatTokens } from "../format";
import {
  HANDLE_X,
  L,
  agentState,
  currentNode,
  fitViewport,
  followViewport,
  readableViewport,
  stableLayout,
  type LayoutChoice,
  frameLabel,
  gateState,
  graphStateOf,
  loopRound,
  readChipLabel,
  readChipName,
  stateClass,
  type LaidAgent,
  type LaidFrame,
  type LaidGate,
  type Layout,
  type NodeState,
} from "../graph";

/** Opens the drawer for a node; `el` gets focus back when the drawer closes. */
export type OpenNode = (id: string, el: HTMLElement | null) => void;

const STATE_WORD: Record<NodeState, string> = {
  pending: "not started",
  active: "working now",
  done: "done",
  waiting: "waiting for you",
  failed: "failed",
  skipped: "skipped",
};

/** An agent whose gate is open is paused, not waiting: only the gate square asks for a person. */
export const AGENT_PAUSED = "Paused for review";

/** How an agent node's state reads aloud. */
function agentWord(state: NodeState): string {
  return state === "waiting" ? AGENT_PAUSED.toLowerCase() : STATE_WORD[state];
}

function Glyph({ state }: { state: NodeState }) {
  if (state === "done")
    return (
      <svg viewBox="0 0 10 10" aria-hidden="true">
        <path d="M2 5.2 4.1 7.3 8 3" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  if (state === "failed")
    return (
      <svg viewBox="0 0 10 10" aria-hidden="true">
        <path d="M3 3l4 4M7 3 3 7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
    );
  return null;
}

/** "gemini-3.5-flash-lite" -> "3.5-flash-lite": the family is the same for the whole team. */
export function shortModel(model: string | null | undefined): string | null {
  if (!model) return null;
  return model.replace(/^gemini-/, "");
}

const hidden = { opacity: 0, width: 1, height: 1, minWidth: 0, minHeight: 0, border: 0, pointerEvents: "none" } as const;

/** Invisible handles at the circle's centre line: top/bottom for the path, left for send-back. */
function Handles() {
  return (
    <>
      <Handle id="t" type="target" position={Position.Top} isConnectable={false} style={{ ...hidden, left: HANDLE_X }} />
      <Handle id="b" type="source" position={Position.Bottom} isConnectable={false} style={{ ...hidden, left: HANDLE_X }} />
      <Handle id="l-in" type="target" position={Position.Left} isConnectable={false} style={{ ...hidden, top: HANDLE_X, left: 0 }} />
      <Handle id="l-out" type="source" position={Position.Left} isConnectable={false} style={{ ...hidden, top: HANDLE_X, left: 0 }} />
    </>
  );
}

/* ---------- Agent node ---------- */

interface AgentData extends Record<string, unknown> {
  a: LaidAgent;
  state: NodeState;
  current: boolean;
  stats: AgentGraphState | undefined;
  tools: Record<string, ToolGraphState>;
  activeTool: string | null;
  onOpen: OpenNode;
}

function ToolChipView({ id, name, t, active }: { id: string; name: string; t: ToolGraphState | undefined; active: boolean }) {
  const calls = t?.calls ?? 0;
  const failed = t?.last_status === "error";
  const cls = ["tg-chip", calls === 0 ? "tg-chip-idle" : "", active ? "tg-chip-active" : "", failed ? "tg-chip-error" : ""]
    .filter(Boolean)
    .join(" ");
  const title = [name, `${calls} ${calls === 1 ? "call" : "calls"}`, failed ? "last call failed" : null, t?.last_args ? `last: ${t.last_args}` : null]
    .filter(Boolean)
    .join(", ");
  return (
    <li className={cls} title={title} data-tool={id}>
      <span className="tg-chip-name" translate="no">
        {name}
      </span>
      {calls > 0 ? <span className="tg-chip-n">{calls}</span> : null}
      {active ? <span className="sr-only"> (running now)</span> : null}
    </li>
  );
}

function ReadChip({ tools, state, activeTool }: { tools: LaidAgent["readTools"]; state: Record<string, ToolGraphState>; activeTool: string | null }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const total = tools.reduce((n, t) => n + (state[t.id]?.calls ?? 0), 0);
  const active = tools.some((t) => t.id === activeTool);
  const close = (e: KeyboardEvent) => {
    if (e.key === "Escape" && open) {
      e.stopPropagation();
      setOpen(false);
    }
  };
  return (
    <li
      className={`tg-chip tg-chip-read${total === 0 ? " tg-chip-idle" : ""}${active ? " tg-chip-active" : ""}`}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onKeyDown={close}
    >
      <button
        type="button"
        className="tg-chip-btn nodrag"
        aria-expanded={open}
        aria-controls={id}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((o) => !o);
        }}
        onBlur={(e) => {
          if (!e.currentTarget.parentElement?.contains(e.relatedTarget as globalThis.Node | null)) setOpen(false);
        }}
      >
        <span className="tg-chip-name" aria-hidden="true">
          {readChipLabel()}
        </span>
        {total > 0 ? (
          <span className="tg-chip-n" aria-hidden="true">
            {total}
          </span>
        ) : null}
        <span className="sr-only">
          {readChipName(tools.length, total)}
          {active ? ", one running now" : ""}
        </span>
      </button>
      {open ? (
        <ul id={id} className="tg-pop" role="list">
          {tools.map((t) => {
            const s = state[t.id];
            return (
              <li key={t.id} className={t.id === activeTool ? "on" : undefined}>
                <span translate="no">{t.name}</span>
                <span className="n">{s?.calls ?? 0}</span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </li>
  );
}

const AgentNode = memo(function AgentNode({ data }: NodeProps<Node<AgentData>>) {
  const { a, state, current, stats, tools, activeTool, onOpen } = data;
  const tokens = stats ? stats.tokens.prompt + stats.tokens.output : 0;
  const model = shortModel(a.model);
  return (
    <div
      className={`tg-agent ${stateClass(state, current)}${a.beside ? " tg-beside" : ""}`}
      style={{ width: a.w, height: a.h }}
      data-id={a.id}
    >
      <Handles />
      <button
        type="button"
        className="tg-hit nodrag"
        onClick={(e) => onOpen(a.id, e.currentTarget)}
        aria-label={`${a.label}, ${agentWord(state)}. Open details`}
      >
        <span className="tg-circle">
          <Glyph state={state} />
        </span>
        <span className="tg-text">
          <span className="tg-label">{a.label}</span>
          <span className="tg-meta">
            {state === "waiting" ? <span className="tg-wait">{AGENT_PAUSED}</span> : null}
            {model ? (
              <span className="mono" title={a.model ?? undefined} translate="no">
                {model}
              </span>
            ) : null}
            {tokens > 0 ? <span title={`${formatInt(tokens)} tokens`}>{formatTokens(tokens)} tok</span> : null}
          </span>
        </span>
      </button>
      {a.tools.length > 0 || a.readTools.length > 0 ? (
        <ul className="tg-chips" aria-label={`${a.label} tools`} style={{ left: a.chipsX, top: a.chipsY, width: a.chipsW }}>
          {a.tools.map((t) => (
            <ToolChipView key={t.id} id={t.id} name={t.name} t={tools[t.id]} active={t.id === activeTool} />
          ))}
          {a.readTools.length > 0 ? <ReadChip tools={a.readTools} state={tools} activeTool={activeTool} /> : null}
        </ul>
      ) : null}
    </div>
  );
});

/* ---------- Gate node ---------- */

interface GateData extends Record<string, unknown> {
  g: LaidGate;
  state: NodeState;
  meta: string;
  onOpen: OpenNode;
}

const GateNode = memo(function GateNode({ data }: NodeProps<Node<GateData>>) {
  const { g, state, meta, onOpen } = data;
  return (
    <div className={`tg-gate ${stateClass(state, state === "waiting")}`} style={{ width: g.w, height: g.h }} data-id={g.id}>
      <Handles />
      <button
        type="button"
        className="tg-hit nodrag"
        onClick={(e) => onOpen(g.id, e.currentTarget)}
        aria-label={`${g.label}, ${STATE_WORD[state]}. ${state === "waiting" ? "Answer" : "Open details"}`}
      >
        <span className="tg-square-box">
          <span className="tg-square">
            <Glyph state={state} />
          </span>
        </span>
        <span className="tg-text">
          <span className="tg-label">{g.label}</span>
          <span className="tg-meta">{meta}</span>
        </span>
      </button>
    </div>
  );
});

/* ---------- Loop frame ---------- */

interface FrameData extends Record<string, unknown> {
  f: LaidFrame;
  label: string;
}

const FrameNode = memo(function FrameNode({ data }: NodeProps<Node<FrameData>>) {
  return (
    <div className="tg-frame" style={{ width: data.f.w, height: data.f.h }}>
      {/* label starts right of the spine so the path never crosses it */}
      <span className="tg-frame-label" style={{ left: L.framePadX + L.textX }}>
        {data.label}
      </span>
    </div>
  );
});

const nodeTypes = { agent: AgentNode, gate: GateNode, frame: FrameNode };

/* ---------- Building nodes and edges ---------- */

/**
 * Handle positions given up front (same places as <Handles />). React Flow drops measured
 * handle bounds whenever a node object is replaced (every poll), and our node sizes never
 * change, so it would not measure again; with these, edges never depend on measuring.
 */
export function nodeHandles(h: number) {
  const c = HANDLE_X - 0.5;
  return [
    { id: "t", type: "target" as const, position: Position.Top, x: c, y: 0, width: 1, height: 1 },
    { id: "b", type: "source" as const, position: Position.Bottom, x: c, y: h - 1, width: 1, height: 1 },
    { id: "l-in", type: "target" as const, position: Position.Left, x: 0, y: c, width: 1, height: 1 },
    { id: "l-out", type: "source" as const, position: Position.Left, x: 0, y: c, width: 1, height: 1 },
  ];
}

export function gateMeta(state: NodeState, run: RunDetail | null | undefined, gate: LaidGate["gate"]): string {
  if (state === "waiting") return "Waiting for you";
  const last = [...(run?.decisions ?? [])].reverse().find((d) => d.gate === gate);
  if (last) {
    const v = last.verdict;
    if (v === "approved") return "Approved";
    if (v === "approved_edited") return "Edited and approved";
    if (v === "sent_back") return "Sent back";
    if (v === "rejected") return "Rejected";
  }
  if (state === "done") return "Answered";
  if (state === "failed") return "Rejected";
  return "Not reached yet";
}

export function buildFlow(
  layout: Layout,
  run: RunDetail | null | undefined,
  gs: GraphState,
  onOpen: OpenNode,
): { nodes: Node[]; edges: Edge[]; states: Record<string, NodeState>; current: string | null } {
  const states: Record<string, NodeState> = {};
  const current = currentNode(layout, gs, run);
  const nodes: Node[] = [];
  for (const f of layout.frames) {
    nodes.push({
      id: `frame:${f.id}`,
      type: "frame",
      position: { x: f.x, y: f.y },
      width: f.w,
      height: f.h,
      data: { f, label: frameLabel(f, loopRound(f, layout, gs, run), gs) } satisfies FrameData,
      selectable: false,
      focusable: false,
      draggable: false,
      zIndex: 0,
    });
  }
  for (const a of layout.agents) {
    const state = agentState(a.id, gs, run);
    states[a.id] = state;
    nodes.push({
      id: a.id,
      type: "agent",
      position: { x: a.x, y: a.y },
      width: a.w,
      height: a.h,
      handles: nodeHandles(a.h),
      data: {
        a,
        state,
        current: current === a.id,
        stats: gs.agents[a.id],
        tools: gs.tools,
        activeTool: gs.active_tool,
        onOpen,
      } satisfies AgentData,
      draggable: false,
      selectable: false,
      focusable: false,
      zIndex: 1,
    });
  }
  for (const g of layout.gates) {
    const state = gateState(g.gate, gs, run, g.id);
    states[g.id] = state;
    nodes.push({
      id: g.id,
      type: "gate",
      position: { x: g.x, y: g.y },
      width: g.w,
      height: g.h,
      handles: nodeHandles(g.h),
      data: { g, state, meta: gateMeta(state, run, g.gate), onOpen } satisfies GateData,
      draggable: false,
      selectable: false,
      focusable: false,
      zIndex: 1,
    });
  }
  const edges: Edge[] = layout.edges.map((e) => {
    const into = states[e.target];
    const tone =
      e.kind === "sendback"
        ? "tg-edge-back"
        : e.target === current
          ? into === "waiting"
            ? "tg-edge-wait"
            : "tg-edge-active"
          : into === "done" || into === "active" || into === "waiting" || into === "failed"
            ? "tg-edge-done"
            : "tg-edge-idle";
    const color =
      tone === "tg-edge-active" ? "var(--accent)" : tone === "tg-edge-wait" ? "var(--warning-solid)" : tone === "tg-edge-done" ? "var(--text-1)" : "var(--border-control)";
    return {
      id: e.id,
      source: e.source,
      target: e.target,
      sourceHandle: e.kind === "sendback" ? "l-out" : "b",
      targetHandle: e.kind === "sendback" ? "l-in" : "t",
      type: e.kind === "sendback" ? "smoothstep" : "straight",
      ...(e.kind === "sendback" ? { pathOptions: { offset: 28, borderRadius: 8 } } : {}),
      className: `tg-edge ${tone}`,
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color },
      focusable: false,
      selectable: false,
      zIndex: 1,
      ...(e.kind === "sendback" ? { ariaLabel: "Send back" } : {}),
    } as Edge;
  });
  return { nodes, edges, states, current };
}

/* ---------- Component ---------- */

const MIN_ZOOM = 0.3;

function reducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

interface Size {
  w: number;
  h: number;
}

/** The pane's size, from the wrapper (React Flow fills it). Null until it has one. */
function usePaneSize(target: React.RefObject<HTMLDivElement>): Size | null {
  const [size, setSize] = useState<Size | null>(null);
  useLayoutEffect(() => {
    const el = target.current;
    if (!el) return;
    const set = (w: number, h: number) => {
      const W = Math.round(w);
      const H = Math.round(h);
      if (W > 0 && H > 0) setSize((s) => (s && s.w === W && s.h === H ? s : { w: W, h: H }));
    };
    set(el.clientWidth, el.clientHeight);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const r = entries[0]?.contentRect;
      if (r) set(r.width, r.height);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [target]);
  return size;
}

/**
 * Zoom buttons, the opening view, and "Fit". The opening view (on load, and when the pane or
 * the layout changes size) fits the team but never goes below READABLE_ZOOM, so text stays
 * at least 12px; past that the pane scrolls, centred on the current node. When the run moves
 * to another node, the view only pans, at the zoom the person chose, and only if that node
 * is out of view: a poll never resets a zoom or a "Fit", and never jumps sideways. "Fit"
 * shows every agent and gate at once, at whatever zoom that takes.
 */
function Zoom({ layout, size, focus }: { layout: Layout; size: Size | null; focus: string | null }) {
  const rf = useReactFlow();
  const dur = reducedMotion() ? 0 : 160;
  const fit = (duration = 0) => {
    if (!size) return;
    void rf.setViewport(fitViewport(layout, size.w, size.h, { minZoom: MIN_ZOOM }), { duration });
  };
  const open = () => {
    if (!size) return;
    const node = [...layout.agents, ...layout.gates].find((n) => n.id === focus) ?? null;
    void rf.setViewport(readableViewport(layout, size.w, size.h, node), { duration: 0 });
  };
  const follow = () => {
    if (!size) return;
    const node = [...layout.agents, ...layout.gates].find((n) => n.id === focus) ?? null;
    const next = followViewport(layout, size.w, size.h, rf.getViewport(), node);
    if (next) void rf.setViewport(next, { duration: dur });
  };
  const openRef = useRef(open);
  openRef.current = open;
  const followRef = useRef(follow);
  followRef.current = follow;
  useEffect(() => {
    openRef.current();
  }, [layout.width, layout.height, size?.w, size?.h]);
  useEffect(() => {
    followRef.current();
  }, [focus]);
  return (
    <div className="tg-zoom" role="group" aria-label="Graph view">
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => void rf.zoomIn({ duration: dur })} aria-label="Zoom in">
        +
      </button>
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => void rf.zoomOut({ duration: dur })} aria-label="Zoom out">
        -
      </button>
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => fit(dur)}>
        Fit
      </button>
    </div>
  );
}

export interface TeamGraphProps {
  graph: TeamGraphData;
  run: RunDetail | null | undefined;
  onOpen: OpenNode;
  /** The built-in copy is standing in while the server's /api/graph loads: no "built-in" note. */
  provisional?: boolean;
}

export function TeamGraph(props: TeamGraphProps) {
  return (
    <ReactFlowProvider>
      <TeamGraphInner {...props} />
    </ReactFlowProvider>
  );
}

function TeamGraphInner({ graph, run, onOpen, provisional = false }: TeamGraphProps) {
  const wrap = useRef<HTMLDivElement>(null);
  const size = usePaneSize(wrap);
  // The layout is chosen again only when the pane really changes size (stableLayout), so it
  // never flips between a narrow and a wide layout on its own.
  const chosen = useRef<LayoutChoice | null>(null);
  const layout = useMemo(() => {
    chosen.current = stableLayout(graph, size?.w ?? null, size?.h ?? null, chosen.current);
    return chosen.current.layout;
  }, [graph, size?.w, size?.h]);
  const gs = useMemo(() => graphStateOf(run), [run]);
  const flow = useMemo(() => buildFlow(layout, run, gs, onOpen), [layout, run, gs, onOpen]);
  const summary = layout.path
    .map((id) => {
      const a = layout.agents.find((x) => x.id === id);
      const g = layout.gates.find((x) => x.id === id);
      const state = flow.states[id] ?? "pending";
      return `${a?.label ?? g?.label ?? id}: ${a ? agentWord(state) : STATE_WORD[state]}`;
    })
    .join("; ");

  return (
    <div className="tg" ref={wrap} data-source={graph.source} aria-busy={provisional || undefined}>
      <p className="sr-only">Team graph. {summary}.</p>
      <ReactFlow
        nodes={flow.nodes}
        edges={flow.edges}
        nodeTypes={nodeTypes}
        minZoom={MIN_ZOOM}
        maxZoom={1.75}
        nodesDraggable={false}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        elementsSelectable={false}
        zoomOnDoubleClick={false}
        panOnScroll
        preventScrolling
        proOptions={{ hideAttribution: false }}
      >
        <Zoom layout={layout} size={size} focus={flow.current} />
      </ReactFlow>
      {graph.source === "static" && !provisional ? (
        <p className="tg-note" title="The console server did not describe the team; this is the built-in copy.">
          Built-in team layout
        </p>
      ) : null}
    </div>
  );
}

/* ---------- Drawer helpers ---------- */

export function agentFacts(stats: AgentGraphState | undefined): { k: string; v: string }[] {
  // an agent that has not run yet has no facts, not a row of zeros
  if (!stats || (stats.calls === 0 && stats.tokens.prompt + stats.tokens.output === 0)) return [];
  return [
    { k: "Tokens", v: `${formatInt(stats.tokens.prompt)} in, ${formatInt(stats.tokens.output)} out` },
    { k: "Cost (est.)", v: formatCost(stats.cost_usd) },
    { k: "Time", v: formatDuration(stats.duration_ms) },
    { k: "Model calls", v: formatInt(stats.calls) },
    { k: "Rounds", v: formatInt(stats.rounds) },
  ];
}
