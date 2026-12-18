// The application's architecture diagram (REVIEW_GATES_SPEC "Architecture diagram"): its
// layout, the architecture review panel and the Architecture drawer.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { GatePanel } from "../components/GatePanel";
import { NodeDrawer } from "../components/NodeDrawer";
import { ArchitectureDiagram } from "../components/ArchitectureDiagram";
import {
  DIAGRAM_PAD,
  GAP_Y,
  MIN_READABLE_ZOOM,
  PART_H,
  PART_W,
  describeDiagram,
  diagramViewport,
  layoutDiagram,
  partLayers,
} from "../archdiagram";
import { normaliseRun, type ArchDiagram, type RunDetail } from "../api";
import { FALLBACK_GRAPH } from "../graph";
import { architectureGate, designDetail, runDetail } from "../mocks/fixtures";
import { setLocale } from "../format";

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
beforeAll(() => {
  setLocale("en-GB");
  vi.stubGlobal("ResizeObserver", RO);
  // jsdom has no SVG layout; React Flow measures each link label with getBBox.
  if (!("getBBox" in SVGElement.prototype)) {
    Object.defineProperty(SVGElement.prototype, "getBBox", {
      configurable: true,
      value: () => ({ x: 0, y: 0, width: 40, height: 12 }),
    });
  }
  if (!("DOMMatrixReadOnly" in window)) {
    class M {
      m22 = 1;
    }
    vi.stubGlobal("DOMMatrixReadOnly", M);
  }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.stubGlobal("ResizeObserver", RO);
});

const DIAGRAM: ArchDiagram = {
  parts: [
    { id: "client", name: "Reception app", kind: "client", status: "existing" },
    { id: "appointments", name: "Appointments router", kind: "module", status: "changed" },
    { id: "cancel", name: "Cancel route", kind: "module", status: "new" },
    { id: "store", name: "Clinic store", kind: "store", status: "existing" },
  ],
  links: [
    { source: "client", target: "appointments", label: "HTTP" },
    { source: "client", target: "cancel", label: "cancel request" },
    { source: "appointments", target: "store", label: "" },
    { source: "cancel", target: "store", label: "frees the slot" },
    { source: "cancel", target: "nowhere", label: "dropped" },
  ],
};

describe("diagram layout", () => {
  it("puts parts in layers that follow the links, top to bottom", () => {
    const layers = partLayers(DIAGRAM);
    expect([...layers.entries()]).toEqual([
      ["client", 0],
      ["appointments", 1],
      ["cancel", 1],
      ["store", 2],
    ]);
    const laid = layoutDiagram(DIAGRAM);
    const y = Object.fromEntries(laid.parts.map((p) => [p.id, p.y]));
    expect(y.client).toBe(0);
    expect(y.appointments).toBe(PART_H + GAP_Y);
    expect(y.store).toBe(2 * (PART_H + GAP_Y));
    expect(laid.height).toBe(3 * PART_H + 2 * GAP_Y);
    // parts in one row never overlap, and the box holds every part
    const row = laid.parts.filter((p) => p.layer === 1).sort((a, b) => a.x - b.x);
    expect(row[1].x - row[0].x).toBeGreaterThanOrEqual(PART_W);
    for (const p of laid.parts) {
      expect(p.x).toBeGreaterThanOrEqual(0);
      expect(p.x + PART_W).toBeLessThanOrEqual(laid.width + 0.001);
    }
    // a link to an unknown part is not drawn
    expect(laid.links.map((l) => l.target)).not.toContain("nowhere");
  });

  it("finishes on a cycle and on parts without links", () => {
    const cyclic: ArchDiagram = {
      parts: [
        { id: "a", name: "A", kind: "", status: "existing" },
        { id: "b", name: "B", kind: "", status: "existing" },
        { id: "c", name: "C", kind: "", status: "new" },
        { id: "lonely", name: "Lonely", kind: "", status: "existing" },
      ],
      links: [
        { source: "a", target: "b", label: "" },
        { source: "b", target: "c", label: "" },
        { source: "c", target: "b", label: "" },
      ],
    };
    const layers = partLayers(cyclic);
    expect(layers.get("a")).toBe(0);
    expect(layers.get("lonely")).toBe(0);
    expect(layers.get("b")).toBeGreaterThan(0);
    expect(layoutDiagram(cyclic).parts).toHaveLength(4);
  });

  it("shows the diagram centred at full size when it fits, and never below a readable zoom", () => {
    const size = { width: 360, height: 484 };
    // exactly fits with the margin: full size at the margin
    expect(diagramViewport(360 + 2 * DIAGRAM_PAD, 484 + 2 * DIAGRAM_PAD, size)).toEqual({ x: DIAGRAM_PAD, y: DIAGRAM_PAD, zoom: 1 });
    // a little too wide: shrunk just enough, centred vertically
    const narrow = diagramViewport(336 + 2 * DIAGRAM_PAD, 600, size);
    expect(narrow.zoom).toBeCloseTo(336 / 360);
    expect(narrow.y).toBeCloseTo((600 - 484 * narrow.zoom) / 2);
    // too short to fit readably: the zoom stops at the readable floor, centred across
    const short = diagramViewport(383, 300, size);
    expect(short).toEqual({ x: (383 - 360 * MIN_READABLE_ZOOM) / 2, y: DIAGRAM_PAD, zoom: MIN_READABLE_ZOOM });
    // far too big: the readable zoom holds, the top-left corner shows, the rest is dragged
    const huge = diagramViewport(383, 300, { width: 2000, height: 2000 });
    expect(huge).toEqual({ x: DIAGRAM_PAD, y: DIAGRAM_PAD, zoom: MIN_READABLE_ZOOM });
    // a small diagram in a big box: full size, centred
    const small = diagramViewport(600, 400, { width: 168, height: 52 });
    expect(small).toEqual({ x: (600 - 168) / 2, y: (400 - 52) / 2, zoom: 1 });
  });

  it("describes every part and link in words", () => {
    const lines = describeDiagram(DIAGRAM);
    expect(lines).toContain("Cancel route (module): New.");
    expect(lines).toContain("Cancel route to Clinic store: frees the slot.");
    expect(lines).toContain("Appointments router to Clinic store.");
    expect(lines.some((l) => l.includes("nowhere"))).toBe(false);
  });
});

describe("architecture diagram component", () => {
  it("draws the parts, says what changed, and keeps a text version", () => {
    render(<ArchitectureDiagram diagram={DIAGRAM} />);
    const img = screen.getByRole("img", { name: /Architecture diagram: 4 parts, 2 new or changed/ });
    expect(img).toBeTruthy();
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(within(legend).getByText(/New in this change/)).toBeTruthy();
    expect(screen.getByText("Diagram as text")).toBeTruthy();
    expect(screen.getByText("Cancel route to Clinic store: frees the slot.")).toBeTruthy();
  });

  it("gives every part its handles up front, so links draw without measuring", () => {
    const { container } = render(<ArchitectureDiagram diagram={DIAGRAM} />);
    // jsdom lays nothing out: a link is only drawn when the handles were given up front.
    expect(container.querySelectorAll(".react-flow__edge").length).toBe(4);
  });

  it("says plainly when no diagram was sent", () => {
    render(<ArchitectureDiagram diagram={null} />);
    expect(screen.getByText("No architecture diagram was sent with this design.")).toBeTruthy();
    cleanup();
    render(<ArchitectureDiagram diagram={{ parts: [], links: [] }} />);
    expect(screen.getByText("No architecture diagram was sent with this design.")).toBeTruthy();
  });
});

function gatePanel(diagram: ArchDiagram | null | undefined) {
  const architecture = { ...architectureGate.architecture!, diagram };
  if (diagram === undefined) delete (architecture as { diagram?: unknown }).diagram;
  return render(
    <GatePanel
      runId="run-1"
      gate={{ ...architectureGate, architecture }}
      changes={runDetail.changes}
      onAnswered={vi.fn()}
      onConflict={vi.fn()}
      submit={vi.fn(async () => ({}))}
    />,
  );
}

describe("architecture review panel", () => {
  it("shows the architecture after the change, before the files", () => {
    gatePanel(DIAGRAM);
    const heading = screen.getByRole("heading", { name: "Architecture after this change" });
    const files = screen.getByRole("heading", { name: "Files changed" });
    expect(heading.compareDocumentPosition(files) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("img", { name: /Architecture diagram/ })).toBeTruthy();
  });

  it("says when the design came without a diagram, and shows nothing on an older backend", () => {
    gatePanel(null);
    expect(screen.getByText("No architecture diagram was sent with this design.")).toBeTruthy();
    cleanup();
    gatePanel(undefined);
    expect(screen.queryByRole("heading", { name: "Architecture after this change" })).toBeNull();
  });
});

function drawer(nodeId: string, design: RunDetail["design"]) {
  const run = normaliseRun({ ...designDetail, gate: null });
  if (design !== undefined) run.design = design;
  else delete run.design;
  return render(
    <NodeDrawer
      nodeId={nodeId}
      graph={FALLBACK_GRAPH}
      run={run}
      replaying={false}
      adkDown={false}
      onClose={vi.fn()}
      onAnswered={vi.fn()}
      onConflict={vi.fn()}
    />,
  );
}

const DESIGN = {
  round: 2,
  verdict: "approved",
  design_impact: true,
  summary: "A cancel route frees the slot in the store.",
  files: ["docs/adr/0004-cancel.md"],
  docs_diff: "",
  diagram: DIAGRAM,
};

describe("Architecture drawer", () => {
  it("shows the application's architecture when the Architecture agent is clicked", () => {
    drawer("architecture", DESIGN);
    const section = screen.getByRole("region", { name: "Application architecture" });
    expect(within(section).getByText(/Design round 2: Approved\. Changes the design\./)).toBeTruthy();
    expect(within(section).getByRole("img", { name: /Architecture diagram/ })).toBeTruthy();
    expect(within(section).getByText(DESIGN.summary)).toBeTruthy();
  });

  it("shows it on the answered Architecture review too", () => {
    drawer("architecture/submit_architecture", DESIGN);
    expect(screen.getByRole("region", { name: "Application architecture" })).toBeTruthy();
  });

  it("says when no design was submitted yet, or the server does not send one", () => {
    drawer("architecture", null);
    expect(screen.getByText("The Architecture agent has not submitted a design in this run yet.")).toBeTruthy();
    cleanup();
    drawer("architecture", undefined);
    expect(screen.getByText("This console's server does not send the design yet.")).toBeTruthy();
  });

  it("is not shown for other agents", () => {
    drawer("coding", DESIGN);
    expect(screen.queryByRole("region", { name: "Application architecture" })).toBeNull();
  });
});
