// Team graph: layout and state mapping for the dashboard (DASHBOARD_SPEC.md, "TeamGraph").
// Pure functions only, so positions and classes are testable without React Flow.
import type {
  AgentGraphState,
  AgentRunState,
  GateKind,
  GraphNode,
  GraphState,
  RunDetail,
  TeamGraph,
  ToolGraphState,
} from "./api";
import { agentLabel } from "./format";

/* ---------- Fallback topology ---------- */

const READ = ["list_files", "search_code", "semantic_search", "read_file"];
const TEAM_MODEL = "gemini-3.5-flash-lite";
const REVIEW_MODEL = "gemini-3.5-flash";

function agent(id: string, parent: string, order: number, model: string, tools: string[], gates: Record<string, GateKind> = {}): GraphNode[] {
  return [
    { id, kind: "agent", label: agentLabel(id), parent, model, order },
    ...tools.map((t, i) => ({
      id: `${id}/${t}`,
      kind: "tool" as const,
      label: t,
      parent: id,
      order: i,
      ...(gates[t] ? { gate: gates[t] } : {}),
    })),
  ];
}

/**
 * Used only while the console server has no /api/graph (an older backend): the same team as
 * mvp/dev_team/agent.py. The server's own copy (topology.py STATIC_GRAPH) is the tested one.
 */
export const FALLBACK_GRAPH: TeamGraph = {
  source: "static",
  root: "dev_team",
  nodes: [
    { id: "dev_team", kind: "sequential", label: "Dev team", parent: null },
    ...agent("orchestrator", "dev_team", 0, TEAM_MODEL, ["create_branch", ...READ]),
    { id: "define_story", kind: "loop", label: "Story loop", parent: "dev_team", max_iterations: 2, order: 1 },
    ...agent("code_analysis", "define_story", 0, TEAM_MODEL, [...READ, "run_tests", "submit_stories"], { submit_stories: "story" }),
    { id: "define_design", kind: "loop", label: "Design loop", parent: "dev_team", max_iterations: 2, order: 2 },
    ...agent("architecture", "define_design", 0, TEAM_MODEL, [...READ, "write_doc", "submit_architecture"], {
      submit_architecture: "architecture",
    }),
    { id: "build_and_verify", kind: "loop", label: "Build loop", parent: "dev_team", max_iterations: 3, order: 3 },
    ...agent("coding", "build_and_verify", 0, TEAM_MODEL, [...READ, "edit_file", "create_file", "run_tests", "show_changes"]),
    ...agent("testing", "build_and_verify", 1, TEAM_MODEL, [...READ, "create_file", "edit_new_test", "run_tests"]),
    ...agent(
      "code_review",
      "build_and_verify",
      2,
      REVIEW_MODEL,
      [...READ, "show_changes", "run_tests", "approve_changes", "request_changes", "commit_and_open_pr"],
      { commit_and_open_pr: "pr" },
    ),
  ],
};

/* ---------- Layout ---------- */

export const L = {
  /** Agent node box: circle on the left, text to its right. */
  agentW: 340,
  circle: 40,
  textX: 52,
  /** Label + meta lines beside the circle. */
  agentHead: 40,
  /** "Beside" layout: label, model and tokens in a column this wide, chips to its right. */
  textW: 150,
  /** Label plus model and tokens on two meta lines. */
  agentHeadBeside: 56,
  chipH: 22,
  chipGap: 4,
  gateW: 220,
  gateH: 40,
  gap: 20,
  frameTop: 32,
  framePadX: 40,
  framePadRight: 16,
  frameBottom: 12,
} as const;

/** Handle x inside every agent and gate node: the circle's centre. */
export const HANDLE_X = L.circle / 2;

export interface ToolChip {
  /** Tool node id, "<agent>/<tool>". */
  id: string;
  name: string;
}

export interface LaidAgent {
  kind: "agent";
  id: string;
  label: string;
  model: string | null;
  x: number;
  y: number;
  w: number;
  h: number;
  /** Tools other than the shared read tools and the gate tools, in order. */
  tools: ToolChip[];
  /** The shared read tools of this agent, collapsed into one chip. */
  readTools: ToolChip[];
  loop: string | null;
  /** Where the chip area sits inside the node, and how wide it is. */
  chipsX: number;
  chipsY: number;
  chipsW: number;
  /** Chips beside the text (wide panes) or under it (narrow panes). */
  beside: boolean;
}

export interface LaidGate {
  kind: "gate";
  /** The gate tool's id, "<agent>/<tool>". */
  id: string;
  gate: GateKind;
  agent: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
  loop: string | null;
}

export interface LaidFrame {
  kind: "frame";
  id: string;
  label: string;
  maxIterations: number | null;
  x: number;
  y: number;
  w: number;
  h: number;
  /** First agent in the loop (target of the send-back arrow). */
  first: string | null;
  /** Gate inside the loop, or its last agent (source of the send-back arrow). */
  last: string | null;
}

export interface LaidEdge {
  id: string;
  source: string;
  target: string;
  kind: "next" | "sendback";
}

export interface Layout {
  agents: LaidAgent[];
  gates: LaidGate[];
  frames: LaidFrame[];
  edges: LaidEdge[];
  /** Agents and gates in pipeline order. */
  path: string[];
  width: number;
  height: number;
}

export const GATE_LABEL: Record<GateKind, string> = {
  story: "Story review (you)",
  architecture: "Architecture review (you)",
  pr: "PR review (you)",
};

function byOrder(a: GraphNode, b: GraphNode): number {
  return (a.order ?? 0) - (b.order ?? 0);
}

function toolName(n: GraphNode): string {
  return n.label || n.id.split("/").pop() || n.id;
}

/** Tool names every agent has: these collapse into one "read ×N" chip per agent. */
export function sharedTools(graph: TeamGraph): Set<string> {
  const agents = graph.nodes.filter((n) => n.kind === "agent");
  if (agents.length < 2) return new Set();
  const sets = agents.map((a) => new Set(graph.nodes.filter((n) => n.kind === "tool" && n.parent === a.id).map(toolName)));
  const [first, ...rest] = sets;
  return new Set([...first].filter((t) => rest.every((s) => s.has(t))));
}

/** Chip width estimate (deterministic): 12px mono is about 7.2px a character, plus padding, border and a 2-digit count. */
export function chipWidth(label: string): number {
  return Math.ceil(label.length * 7.2 + 16 + 22);
}

/** Rows of chips for a given width: deterministic, so node heights are too. */
export function chipRows(labels: string[], width: number): number {
  if (labels.length === 0) return 0;
  let rows = 1;
  let x = 0;
  for (const l of labels) {
    const w = chipWidth(l);
    if (x > 0 && x + w > width) {
      rows += 1;
      x = 0;
    }
    x += w + L.chipGap;
  }
  return rows;
}

/**
 * Label of the collapsed read-tools chip. Only the word: the chip's number is the call count,
 * like every other chip, and the list of tools is in its popover (no "read ×4 2").
 */
export function readChipLabel(): string {
  return "read";
}

/** "4 read tools, 2 calls": the accessible name of the read chip. */
export function readChipName(tools: number, calls: number): string {
  return `${tools} read ${tools === 1 ? "tool" : "tools"}, ${calls} ${calls === 1 ? "call" : "calls"}`;
}

function rowsHeight(rows: number): number {
  return rows > 0 ? rows * L.chipH + (rows - 1) * L.chipGap : 0;
}

/**
 * How the graph is drawn. "below": tool chips under each agent's label (tall and narrow, for
 * narrow panes). "beside": chips to the right of the label in a column `chipsW` wide (shorter
 * and wider, so a wider pane can show the team bigger).
 */
export type LayoutMode = { chips: "below" } | { chips: "beside"; chipsW: number };

export const BELOW: LayoutMode = { chips: "below" };

/** The layouts the graph chooses from: the one that fits its pane at the largest zoom wins. */
export const LAYOUT_MODES: LayoutMode[] = [
  BELOW,
  { chips: "beside", chipsW: 240 },
  { chips: "beside", chipsW: 320 },
  { chips: "beside", chipsW: 400 },
];

function agentBox(chipLabels: string[], mode: LayoutMode) {
  if (mode.chips === "beside") {
    const chipsX = L.textX + L.textW + 12;
    const rows = chipRows(chipLabels, mode.chipsW);
    return {
      w: chipsX + mode.chipsW,
      h: Math.max(L.agentHeadBeside, rowsHeight(rows)),
      chipsX,
      chipsY: 0,
      chipsW: mode.chipsW,
    };
  }
  const chipsW = L.agentW - L.textX;
  const rows = chipRows(chipLabels, chipsW);
  return {
    w: L.agentW,
    h: Math.max(L.circle, L.agentHead + (rows > 0 ? rowsHeight(rows) + 4 : 0)),
    chipsX: L.textX,
    chipsY: L.agentHead,
    chipsW,
  };
}

/**
 * Fixed positions from the graph: the main path top to bottom in pipeline order, loops as
 * labelled frames, each human gate as its own node right after its agent. No layout library.
 */
export function layoutGraph(graph: TeamGraph, mode: LayoutMode = BELOW): Layout {
  const kids = new Map<string | null, GraphNode[]>();
  for (const n of graph.nodes) {
    const list = kids.get(n.parent) ?? [];
    list.push(n);
    kids.set(n.parent, list);
  }
  for (const list of kids.values()) list.sort(byOrder);
  const shared = sharedTools(graph);

  const out: Layout = { agents: [], gates: [], frames: [], edges: [], path: [], width: 0, height: 0 };
  const x0 = L.framePadX;
  let y = 0;
  // every agent of one layout has the same width
  let agentW = agentBox([], mode).w;

  const place = (n: GraphNode, loop: string | null) => {
    if (n.kind === "agent") {
      const tools = (kids.get(n.id) ?? []).filter((t) => t.kind === "tool");
      const gates = tools.filter((t) => t.gate);
      const readTools = tools.filter((t) => !t.gate && shared.has(toolName(t))).map((t) => ({ id: t.id, name: toolName(t) }));
      const other = tools.filter((t) => !t.gate && !shared.has(toolName(t))).map((t) => ({ id: t.id, name: toolName(t) }));
      const labels = [...other.map((t) => t.name), ...(readTools.length ? [readChipLabel()] : [])];
      const box = agentBox(labels, mode);
      const h = box.h;
      agentW = box.w;
      out.agents.push({
        kind: "agent",
        id: n.id,
        label: n.label || agentLabel(n.id),
        model: n.model ?? null,
        x: x0,
        y,
        w: box.w,
        h,
        tools: other,
        readTools,
        loop,
        chipsX: box.chipsX,
        chipsY: box.chipsY,
        chipsW: box.chipsW,
        beside: mode.chips === "beside",
      });
      out.path.push(n.id);
      y += h + L.gap;
      for (const g of gates) {
        out.gates.push({
          kind: "gate",
          id: g.id,
          gate: g.gate!,
          agent: n.id,
          label: GATE_LABEL[g.gate!],
          x: x0,
          y,
          w: L.gateW,
          h: L.gateH,
          loop,
        });
        out.path.push(g.id);
        y += L.gateH + L.gap;
      }
      return;
    }
    if (n.kind === "loop") {
      const top = y;
      const pathStart = out.path.length;
      y += L.frameTop;
      for (const c of kids.get(n.id) ?? []) place(c, n.id);
      y -= L.gap; // the last child's trailing gap becomes the frame's bottom padding
      y += L.frameBottom;
      const inside = out.path.slice(pathStart);
      out.frames.push({
        kind: "frame",
        id: n.id,
        label: n.label || agentLabel(n.id),
        maxIterations: n.max_iterations ?? null,
        x: 0,
        y: top,
        w: 0, // set below, once the agent width is known
        h: y - top,
        first: inside.find((id) => out.agents.some((a) => a.id === id)) ?? null,
        last: [...inside].reverse().find((id) => out.gates.some((g) => g.id === id)) ?? inside[inside.length - 1] ?? null,
      });
      y += L.gap;
      return;
    }
    if (n.kind === "sequential") {
      for (const c of kids.get(n.id) ?? []) place(c, loop);
    }
  };

  const root = graph.nodes.find((n) => n.id === graph.root) ?? graph.nodes.find((n) => n.parent === null);
  if (root) place(root, null);

  for (let i = 1; i < out.path.length; i++) {
    out.edges.push({ id: `e:${out.path[i - 1]}->${out.path[i]}`, source: out.path[i - 1], target: out.path[i], kind: "next" });
  }
  for (const f of out.frames) {
    if (f.first && f.last && f.first !== f.last) {
      out.edges.push({ id: `b:${f.last}->${f.first}`, source: f.last, target: f.first, kind: "sendback" });
    }
  }
  out.width = L.framePadX + agentW + L.framePadRight;
  for (const f of out.frames) f.w = out.width;
  out.height = Math.max(0, y - L.gap);
  return out;
}

/** Fit-to-view padding, as a fraction of the layout box (React Flow's meaning). */
export const FIT_PADDING = 0.06;

/** Band kept clear at the top of the pane for the zoom buttons, so they never cover a node. */
export const FIT_TOP = 36;

/** The zoom at which the whole layout box fits a w x h pane. */
export function fitZoom(layout: Pick<Layout, "width" | "height">, w: number, h: number, padding = FIT_PADDING): number {
  if (layout.width <= 0 || layout.height <= 0 || w <= 0 || h <= 0) return 1;
  return Math.min(w / (layout.width * (1 + padding)), h / (layout.height * (1 + padding)));
}

/**
 * The smallest zoom the graph opens at. Its smallest text is 12px, the floor for any text
 * (DESIGN.md section 2), so below 100% it would be unreadable on a projector. When the team
 * does not fit at this zoom, the pane scrolls instead ("Fit" still shows all of it).
 */
export const READABLE_ZOOM = 1;

/** Whether the layout's width fits the pane at the readable zoom, so it only scrolls down. */
function fitsWidth(l: Pick<Layout, "width">, w: number): boolean {
  return l.width * READABLE_ZOOM <= w;
}

/**
 * The layout that shows the team biggest in a w x h pane (capped at 100%, where every
 * candidate is equally readable, so the first, the narrow one, wins a tie). When none fits
 * at the readable zoom, one whose width fits wins, so the pane scrolls one way only.
 */
export function bestLayout(graph: TeamGraph, w: number | null, h: number | null): Layout {
  if (!w || !h) return layoutGraph(graph, BELOW);
  const scored = LAYOUT_MODES.map((mode) => {
    const l = layoutGraph(graph, mode);
    return { l, z: Math.min(1, fitZoom(l, w, h - FIT_TOP)) };
  });
  const pick = (list: typeof scored): Layout | null => {
    let best: Layout | null = null;
    let bestZoom = -1;
    for (const { l, z } of list) {
      if (z > bestZoom + 0.005) {
        best = l;
        bestZoom = z;
      }
    }
    return best;
  };
  if (!scored.some((c) => c.z >= READABLE_ZOOM)) {
    const wide = pick(scored.filter((c) => fitsWidth(c.l, w)));
    if (wide) return wide;
  }
  return pick(scored) ?? layoutGraph(graph, BELOW);
}

/**
 * How far the pane must change size before the layout is chosen again. The layouts switch
 * 80px apart in width; without this, a pane that wobbles across a switch point (a scrollbar
 * appearing, a window being resized) flips the team between a narrow and a wide layout on
 * its own, and every box jumps in size.
 */
export const LAYOUT_HYSTERESIS = 48;

/** A layout, and the pane size it was chosen for. */
export interface LayoutChoice {
  graph: TeamGraph;
  layout: Layout;
  w: number;
  h: number;
}

/**
 * bestLayout, but steady: the previous choice is kept while the pane is within
 * LAYOUT_HYSTERESIS of the size it was chosen for, the team is the same, and the layout
 * still fits the pane's width if it did then (a layout never starts to scroll sideways).
 */
export function stableLayout(graph: TeamGraph, w: number | null, h: number | null, prev: LayoutChoice | null): LayoutChoice {
  if (
    prev &&
    w &&
    h &&
    prev.graph === graph &&
    Math.abs(w - prev.w) <= LAYOUT_HYSTERESIS &&
    Math.abs(h - prev.h) <= LAYOUT_HYSTERESIS &&
    (fitsWidth(prev.layout, w) || !fitsWidth(prev.layout, prev.w))
  ) {
    return prev;
  }
  return { graph, layout: bestLayout(graph, w, h), w: w ?? 0, h: h ?? 0 };
}

/**
 * Where the view should move when the run reaches another node, or null to stay put: null
 * when there is no current node, or when it is already wholly in view. Otherwise the view
 * centres on it at the zoom the person chose (never resetting a zoom or a "Fit"), kept
 * inside the layout box like the opening view.
 */
export function followViewport(
  layout: Pick<Layout, "width" | "height">,
  w: number,
  h: number,
  view: { x: number; y: number; zoom: number },
  node: { x: number; y: number; w: number; h: number } | null | undefined,
): { x: number; y: number; zoom: number } | null {
  if (!node || w <= 0 || h <= 0) return null;
  const { zoom } = view;
  const margin = 8;
  const left = view.x + node.x * zoom;
  const top = view.y + node.y * zoom;
  const inView =
    left >= margin && top >= FIT_TOP && left + node.w * zoom <= w - margin && top + node.h * zoom <= h - margin;
  if (inView) return null;
  const inner = Math.max(1, h - FIT_TOP);
  const place = (size: number, pane: number, start: number, at: number) => {
    if (size * zoom <= pane) return start + (pane - size * zoom) / 2;
    const want = start + pane / 2 - at * zoom;
    return Math.min(start + margin, Math.max(start + pane - size * zoom - margin, want));
  };
  return {
    zoom,
    x: place(layout.width, w, 0, node.x + node.w / 2),
    y: place(layout.height, inner, FIT_TOP, node.y + node.h / 2),
  };
}

/* ---------- State ---------- */

export type NodeState = AgentRunState | "skipped";

const STAGE_OF_GATE: Record<GateKind, string> = { story: "story_gate", architecture: "design_gate", pr: "pr_gate" };

/**
 * The run's graph state: the backend's `graph_state`, or (older backend) one derived from
 * stages, usage and the timeline so the graph still lights up.
 */
export function graphStateOf(run: RunDetail | undefined | null): GraphState {
  if (!run) return { agents: {}, tools: {}, active_agent: null, active_tool: null };
  if (run.graph_state) return run.graph_state;
  const agents: Record<string, AgentGraphState> = {};
  for (const s of run.stages) {
    if (s.key.endsWith("_gate")) continue;
    const u = run.usage.by_agent.find((a) => a.agent === s.key);
    agents[s.key] = {
      state: s.state === "skipped" ? "pending" : s.state,
      calls: u?.turns ?? 0,
      tokens: { prompt: u?.prompt ?? 0, output: u?.output ?? 0 },
      cost_usd: u?.cost_usd ?? 0,
      duration_ms: s.duration_ms ?? u?.duration_ms ?? null,
      rounds: s.rounds,
    };
  }
  const tools: Record<string, ToolGraphState> = {};
  for (const t of run.timeline) {
    if (t.kind !== "tool" || !t.agent) continue;
    const id = `${t.agent}/${t.title}`;
    const prev = tools[id];
    tools[id] = {
      calls: (prev?.calls ?? 0) + 1,
      last_status: t.status,
      active: false,
      last_args: t.detail,
      last_result: null,
      last_ts: t.ts,
    };
  }
  const active = run.stages.find((s) => s.state === "active" && !s.key.endsWith("_gate"));
  return { agents, tools, active_agent: active?.key ?? null, active_tool: null };
}

/** State of an agent node. */
export function agentState(id: string, gs: GraphState, run: RunDetail | undefined | null): NodeState {
  const a = gs.agents[id];
  if (a) {
    if (gs.active_agent === id && a.state !== "failed" && a.state !== "waiting") return "active";
    return a.state;
  }
  if (gs.active_agent === id) return "active";
  const s = run?.stages.find((st) => st.key === id);
  return s ? s.state : "pending";
}

/** State of a gate node: waiting while the run's gate is this one, otherwise from its stage. */
export function gateState(gate: GateKind, gs: GraphState, run: RunDetail | undefined | null, toolId?: string): NodeState {
  if (run?.gate?.kind === gate) return "waiting";
  const stage = run?.stages.find((s) => s.key === STAGE_OF_GATE[gate]);
  const last = [...(run?.decisions ?? [])].reverse().find((d) => d.gate === gate);
  if (last && /reject/.test(last.verdict) && run?.status === "failed") return "failed";
  if (stage && stage.state !== "pending") return stage.state;
  if (toolId && (gs.tools[toolId]?.calls ?? 0) > 0) return "done";
  if (last) return "done";
  return "pending";
}

/** CSS class for a node in a given state. */
export function stateClass(state: NodeState, active = false): string {
  return `tg-${state}${active ? " tg-is-active" : ""}`;
}

/** Revision round a loop is in: the highest round any of its agents reached. */
export function loopRound(frame: LaidFrame, layout: Layout, gs: GraphState, run?: RunDetail | null): number {
  const known = gs.loops?.[frame.id];
  if (known && typeof known.round === "number") return known.round;
  // an open gate inside this loop knows its round (older graph_state has no design loop)
  const open = run?.gate;
  if (open && typeof open.round === "number" && layout.gates.some((g) => g.loop === frame.id && g.gate === open.kind)) {
    return open.round;
  }
  let round = 0;
  for (const a of layout.agents) {
    if (a.loop !== frame.id) continue;
    const r = gs.agents[a.id]?.rounds ?? run?.stages.find((s) => s.key === a.id)?.rounds ?? 0;
    round = Math.max(round, r);
  }
  return round;
}

/** "Story loop · round 1 of 2"; "Story loop · up to 2 rounds" before it starts. */
export function frameLabel(frame: LaidFrame, round: number, gs?: GraphState): string {
  const max = gs?.loops?.[frame.id]?.max_rounds ?? frame.maxIterations;
  if (round > 0) return `${frame.label} · round ${round}${max ? ` of ${max}` : ""}`;
  return max ? `${frame.label} · up to ${max} rounds` : frame.label;
}

/** The node the run is on right now: a waiting gate wins over the active agent. */
export function currentNode(layout: Layout, gs: GraphState, run: RunDetail | undefined | null): string | null {
  const waiting = layout.gates.find((g) => run?.gate?.kind === g.gate);
  if (waiting) return waiting.id;
  if (gs.active_agent && layout.agents.some((a) => a.id === gs.active_agent)) return gs.active_agent;
  return null;
}

/**
 * The viewport that fits the whole layout box in a w x h pane, centred: computed from the
 * deterministic layout, never from React Flow's measured nodes (those lose their measured
 * size whenever a poll replaces the node objects, and then drop out of its own fit).
 */
export function fitViewport(
  layout: Pick<Layout, "width" | "height">,
  w: number,
  h: number,
  opts: { padding?: number; minZoom?: number; maxZoom?: number; top?: number } = {},
): { x: number; y: number; zoom: number } {
  const { padding = FIT_PADDING, minZoom = 0.3, maxZoom = 1, top = FIT_TOP } = opts;
  const inner = Math.max(1, h - top);
  const zoom = Math.min(maxZoom, Math.max(minZoom, fitZoom(layout, w, inner, padding)));
  return { x: (w - layout.width * zoom) / 2, y: top + (inner - layout.height * zoom) / 2, zoom };
}

/**
 * The viewport the graph opens at: the fit, but never below READABLE_ZOOM. When the team is
 * bigger than the pane at that zoom, the view centres on the focus node (the one the run is
 * on), kept inside the layout box, and the pane scrolls for the rest.
 */
export function readableViewport(
  layout: Pick<Layout, "width" | "height">,
  w: number,
  h: number,
  focus?: { x: number; y: number; w: number; h: number } | null,
): { x: number; y: number; zoom: number } {
  const fit = fitViewport(layout, w, h, { minZoom: READABLE_ZOOM });
  const { zoom } = fit;
  const inner = Math.max(1, h - FIT_TOP);
  const pad = 8;
  const place = (size: number, pane: number, start: number, centred: number, at: number | null) => {
    if (size * zoom <= pane) return centred;
    const want = at == null ? start + pad : start + pane / 2 - at * zoom;
    return Math.min(start + pad, Math.max(start + pane - size * zoom - pad, want));
  };
  return {
    zoom,
    x: place(layout.width, w, 0, fit.x, focus ? focus.x + focus.w / 2 : null),
    y: place(layout.height, inner, FIT_TOP, fit.y, focus ? focus.y + focus.h / 2 : null),
  };
}
