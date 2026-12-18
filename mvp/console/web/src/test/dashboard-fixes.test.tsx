// Fixes from the dashboard review: fit-to-view, layout choice, replay reset, failure card,
// pinned gate card, read chip, drawer facts and the first load.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
import { normaliseRun, type RunDetail } from "../api";
import { installFetch } from "../mocks/fetch";
import { finishedDetail, runDetail } from "../mocks/fixtures";
import { setLocale } from "../format";
import {
  BELOW,
  FALLBACK_GRAPH,
  LAYOUT_MODES,
  bestLayout,
  fitViewport,
  FIT_TOP,
  fitZoom,
  layoutGraph,
  readChipLabel,
  readChipName,
  READABLE_ZOOM,
  readableViewport,
  LAYOUT_HYSTERESIS,
  followViewport,
  stableLayout,
} from "../graph";
import { agentFacts } from "../components/TeamGraph";
import { ReplayLoader } from "../replay";
import { driveErrorText, failureCard, plainReason } from "../stream";

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
beforeAll(() => {
  setLocale("en-GB");
  vi.stubGlobal("ResizeObserver", RO);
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

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <App />
    </MemoryRouter>,
  );
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

/* ---------- Fit and layout ---------- */

describe("fit to view", () => {
  // panes measured in a browser: 1280x720 (old and new grid), 1280x800, 1440x900, stacked
  const panes: [number, number][] = [
    [352, 572],
    [432, 570],
    [350, 650],
    [512, 750],
    [700, 520],
    [1000, 420],
  ];

  it("keeps every node, both gates included, inside the pane in every layout", () => {
    for (const mode of LAYOUT_MODES) {
      const l = layoutGraph(FALLBACK_GRAPH, mode);
      for (const [w, h] of panes) {
        const v = fitViewport(l, w, h);
        for (const n of [...l.agents, ...l.gates, ...l.frames]) {
          expect(v.x + n.x * v.zoom).toBeGreaterThanOrEqual(0);
          // clear of the zoom buttons' band at the top
          expect(v.y + n.y * v.zoom).toBeGreaterThanOrEqual(FIT_TOP);
          expect(v.x + (n.x + n.w) * v.zoom).toBeLessThanOrEqual(w + 0.01);
          expect(v.y + (n.y + n.h) * v.zoom).toBeLessThanOrEqual(h + 0.01);
        }
        // the PR gate, the end of the story, is inside the pane
        const pr = l.gates.find((g) => g.gate === "pr")!;
        expect(v.y + (pr.y + pr.h) * v.zoom).toBeLessThanOrEqual(h);
      }
    }
  });

  it("never zooms in past 100%", () => {
    const l = layoutGraph(FALLBACK_GRAPH);
    expect(fitViewport(l, 4000, 4000).zoom).toBe(1);
  });

  it("every node and frame lies within the layout box", () => {
    for (const mode of LAYOUT_MODES) {
      const l = layoutGraph(FALLBACK_GRAPH, mode);
      for (const n of [...l.agents, ...l.gates, ...l.frames]) {
        expect(n.x + n.w).toBeLessThanOrEqual(l.width);
        expect(n.y + n.h).toBeLessThanOrEqual(l.height);
      }
    }
  });
});

describe("layout choice", () => {
  it("keeps the narrow layout for a narrow pane and goes wide for a wide one", () => {
    expect(bestLayout(FALLBACK_GRAPH, null, null)).toEqual(layoutGraph(FALLBACK_GRAPH, BELOW));
    expect(bestLayout(FALLBACK_GRAPH, 300, 900).agents[0].beside).toBe(false);
    expect(bestLayout(FALLBACK_GRAPH, 900, 520).agents[0].beside).toBe(true);
  });

  it("at the projector size, picks a layout that fits the pane's width at 100%", () => {
    // the 1280x720 graph pane with the 1280-1439 grid: no layout fits at 100%, so the one
    // that only needs to scroll down wins (text stays 12px)
    const [w, h] = [432, 570];
    const best = bestLayout(FALLBACK_GRAPH, w, h);
    expect(fitZoom(best, w, h - FIT_TOP)).toBeLessThan(READABLE_ZOOM);
    expect(best.width * READABLE_ZOOM).toBeLessThanOrEqual(w);
    expect(best).toEqual(layoutGraph(FALLBACK_GRAPH, BELOW));
  });

  it("opens the graph at a readable zoom, centred on the current node", () => {
    const [w, h] = [432, 570];
    const l = bestLayout(FALLBACK_GRAPH, w, h);
    const pr = l.gates.find((g) => g.gate === "pr")!;
    const v = readableViewport(l, w, h, pr);
    expect(v.zoom).toBeGreaterThanOrEqual(READABLE_ZOOM);
    // the PR gate is in view
    expect(v.y + pr.y * v.zoom).toBeGreaterThanOrEqual(FIT_TOP);
    expect(v.y + (pr.y + pr.h) * v.zoom).toBeLessThanOrEqual(h);
    // the view never scrolls past the layout box
    expect(v.y + l.height * v.zoom).toBeGreaterThanOrEqual(h - 8 - 0.01);
    // with no focus it starts at the top
    expect(readableViewport(l, w, h).y).toBe(FIT_TOP + 8);
    // a pane big enough is the plain fit, centred
    expect(readableViewport(l, 4000, 4000)).toEqual(fitViewport(l, 4000, 4000));
  });

  it("never flips between layouts when the pane wobbles across a switch point", () => {
    // Find a width where the best layout changes, then wobble 15px (a scrollbar) across it.
    const h = 780;
    let edge = 0;
    for (let w = 440; w < 1200 && !edge; w += 1) {
      if (bestLayout(FALLBACK_GRAPH, w, h).width !== bestLayout(FALLBACK_GRAPH, w + 1, h).width) edge = w + 1;
    }
    expect(edge).toBeGreaterThan(0);
    let choice = stableLayout(FALLBACK_GRAPH, edge, h, null);
    const first = choice.layout;
    const widths = new Set<number>();
    for (const w of [edge - 15, edge, edge - 15, edge, edge - 15, edge]) {
      choice = stableLayout(FALLBACK_GRAPH, w, h, choice);
      widths.add(choice.layout.width);
    }
    // at most one change (when the wider layout stops fitting), then it holds
    expect(widths.size).toBeLessThanOrEqual(2);
    const settled = choice.layout;
    for (const w of [edge - 15, edge, edge - 15, edge]) {
      choice = stableLayout(FALLBACK_GRAPH, w, h, choice);
      expect(choice.layout).toBe(settled);
    }
    // it started from the layout chosen at the edge
    expect(first.width).toBe(bestLayout(FALLBACK_GRAPH, edge, h).width);
  });

  it("chooses again once the pane really changes size, or the team changes", () => {
    const narrow = stableLayout(FALLBACK_GRAPH, 440, 780, null);
    const wide = stableLayout(FALLBACK_GRAPH, 440 + LAYOUT_HYSTERESIS + 400, 780, narrow);
    expect(wide).not.toBe(narrow);
    expect(wide.layout).toEqual(bestLayout(FALLBACK_GRAPH, 440 + LAYOUT_HYSTERESIS + 400, 780));
    const same = stableLayout(FALLBACK_GRAPH, 450, 790, narrow);
    expect(same).toBe(narrow);
    const otherTeam = { ...FALLBACK_GRAPH, nodes: [...FALLBACK_GRAPH.nodes] };
    expect(stableLayout(otherTeam, 450, 790, narrow)).not.toBe(narrow);
  });

  it("never keeps a layout that has started to scroll sideways", () => {
    const wide = stableLayout(FALLBACK_GRAPH, 1100, 780, null);
    expect(wide.layout.width).toBeLessThanOrEqual(1100);
    const w = wide.layout.width - 10; // within the hysteresis, but the layout no longer fits
    const next = stableLayout(FALLBACK_GRAPH, w, 780, wide);
    expect(next.layout.width).toBeLessThanOrEqual(w);
  });

  it("follows the run without resetting the zoom, and stays put when the node is in view", () => {
    const [w, h] = [432, 570];
    const l = bestLayout(FALLBACK_GRAPH, w, h);
    const first = l.agents[0];
    const pr = l.gates.find((g) => g.gate === "pr")!;
    const view = readableViewport(l, w, h, first);
    // in view, or no current node: no move at all (no sideways jump between agents)
    expect(followViewport(l, w, h, view, first)).toBeNull();
    expect(followViewport(l, w, h, view, null)).toBeNull();
    // out of view: pan to it at the same zoom
    const zoomed = { ...view, zoom: 0.6 };
    const moved = followViewport(l, w, h, { ...zoomed, y: 4000 }, pr)!;
    expect(moved.zoom).toBe(0.6);
    expect(moved.y + pr.y * moved.zoom).toBeGreaterThanOrEqual(FIT_TOP);
    expect(moved.y + (pr.y + pr.h) * moved.zoom).toBeLessThanOrEqual(h);
    // after "Fit" the whole team is in view, so nothing moves
    const fit = fitViewport(l, w, h, { minZoom: 0.3 });
    for (const n of [...l.agents, ...l.gates]) expect(followViewport(l, w, h, fit, n)).toBeNull();
  });

  it("puts chips beside the label without overlapping it", () => {
    const l = layoutGraph(FALLBACK_GRAPH, { chips: "beside", chipsW: 320 });
    for (const a of l.agents) {
      expect(a.chipsY).toBe(0);
      expect(a.chipsX).toBeGreaterThanOrEqual(52 + 150);
      expect(a.chipsX + a.chipsW).toBe(a.w);
    }
  });
});

describe("read chip", () => {
  it("shows the word and the call count apart; the tool count is in the name", () => {
    expect(readChipLabel()).toBe("read");
    expect(readChipName(4, 2)).toBe("4 read tools, 2 calls");
    expect(readChipName(1, 1)).toBe("1 read tool, 1 call");
  });
});

/* ---------- Replay ---------- */

describe("replay reset", () => {
  it("drops a response that was in flight when Live was pressed", async () => {
    const calls: { seq: number; d: ReturnType<typeof deferred<string>> }[] = [];
    const shown: [number, string][] = [];
    const loader = new ReplayLoader<string>(
      (seq) => {
        const d = deferred<string>();
        calls.push({ seq, d });
        return d.promise;
      },
      (seq, data) => shown.push([seq, data]),
    );
    loader.request(35);
    loader.reset(); // Live
    await act(async () => calls[0].d.resolve("step 35"));
    expect(shown).toEqual([]);
    expect(loader.inFlight).toBe(false);
    // Play again: step 1 is fetched and only step 1 is shown
    loader.request(1);
    expect(calls.map((c) => c.seq)).toEqual([35, 1]);
    await act(async () => calls[1].d.resolve("step 1"));
    expect(shown).toEqual([[1, "step 1"]]);
  });

  it("fetches the new target when Play comes before the stale response", async () => {
    const calls: { seq: number; d: ReturnType<typeof deferred<string>> }[] = [];
    const shown: number[] = [];
    const loader = new ReplayLoader<string>(
      (seq) => {
        const d = deferred<string>();
        calls.push({ seq, d });
        return d.promise;
      },
      (seq) => shown.push(seq),
    );
    loader.request(35);
    loader.reset();
    loader.request(1);
    await act(async () => calls[0].d.resolve("stale"));
    expect(calls.map((c) => c.seq)).toEqual([35, 1]);
    await act(async () => calls[1].d.resolve("one"));
    expect(shown).toEqual([1]);
  });
});

/* ---------- Failure card ---------- */

const failedRun: RunDetail = {
  ...normaliseRun(finishedDetail),
  status: "failed",
  current_agent: "coding",
  timeline: [
    { seq: 31, ts: "2026-12-13T11:48:51Z", agent: "coding", kind: "tool", title: "edit_file", detail: "old text not found", status: "error", duration_ms: 400 },
    { seq: 32, ts: "2026-12-13T11:49:22Z", agent: "coding", kind: "error", title: "model error", detail: "ServerError: 503 UNAVAILABLE. The model is overloaded.", status: "error", duration_ms: null },
    { seq: 34, ts: "2026-12-13T11:49:23Z", agent: null, kind: "error", title: "run error", detail: "ServerError: 503 UNAVAILABLE. The model is overloaded.", status: "error", duration_ms: null },
  ],
};

describe("failure card", () => {
  it("says where the run failed and why, in plain words", () => {
    expect(failureCard(failedRun)).toEqual({
      title: "Run failed in Coding",
      reason: "The model was overloaded (503). Starting the task again usually works.",
    });
    expect(plainReason("ServerError: 429 RESOURCE_EXHAUSTED")).toMatch(/rate limit/);
    expect(plainReason("disk full")).toBe("disk full");
    expect(plainReason(null)).toBe("The trail does not say why.");
  });

  it("names a human rejection, and is absent for a run that did not fail", () => {
    const rejected: RunDetail = {
      ...failedRun,
      status: "stopped",
      timeline: [],
      decisions: [{ ts: "2026-12-13T11:00:00Z", gate: "story", verdict: "rejected", comment: "Wrong scope" }],
    };
    expect(failureCard(rejected)).toEqual({ title: "Run stopped: you rejected the story", reason: "Your comment: Wrong scope" });
    expect(failureCard(normaliseRun(finishedDetail))).toBeNull();
    expect(failureCard(null)).toBeNull();
  });
});

/* ---------- Drawer facts ---------- */

describe("agent facts", () => {
  it("shows nothing for an agent that has not run, instead of zeros", () => {
    expect(agentFacts({ state: "pending", calls: 0, tokens: { prompt: 0, output: 0 }, cost_usd: 0, duration_ms: 0, rounds: 0 })).toEqual([]);
    expect(agentFacts({ state: "done", calls: 2, tokens: { prompt: 10, output: 5 }, cost_usd: 0.01, duration_ms: 900, rounds: 1 })).toHaveLength(5);
  });
});

/* ---------- Dashboard page ---------- */

describe("dashboard page", () => {
  it("pins the gate card outside the scrolling stream", async () => {
    installFetch();
    renderAt("/");
    const card = await screen.findByRole("region", { name: "Needs you" }, { timeout: 4000 });
    const log = screen.getByRole("log", { name: "Activity" });
    expect(log.contains(card)).toBe(false);
    expect(within(card).getByRole("button", { name: "Answer" })).toBeTruthy();
  });

  it("shows the graph and the token panel before /api/graph answers", async () => {
    const base = installFetch();
    // /api/graph never answers (a cold server walking the team)
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).startsWith("/api/graph") ? new Promise<Response>(() => {}) : base(input, init),
    );
    renderAt("/");
    expect(await screen.findByText("By agent", undefined, { timeout: 4000 })).toBeTruthy();
    expect(screen.queryByText("Loading the team…")).toBeNull();
    expect(await screen.findByRole("button", { name: "Orchestrator, done. Open details" })).toBeTruthy();
    // the stand-in copy is not labelled as the server's fallback
    expect(screen.queryByText("Built-in team layout")).toBeNull();
  });

  it("shows the failure card for a failed run", async () => {
    installFetch({ [`/api/runs/${runDetail.id}`]: { ...runDetail, status: "failed", gate: null, timeline: failedRun.timeline, current_agent: "coding" } });
    renderAt(`/?run=${runDetail.id}`);
    const card = await screen.findByRole("region", { name: "Run stopped" }, { timeout: 4000 });
    expect(within(card).getByText("Run failed in Coding")).toBeTruthy();
    expect(within(card).getByText(/overloaded \(503\)/)).toBeTruthy();
  });
});

describe("drive error", () => {
  it("says an ADK refusal in plain words, not as a model overload", () => {
    const raw = 'ADK answered 503 for /run_sse: {"detail": "stub: answers are not accepted"}';
    expect(driveErrorText(raw)).toBe("The dev team service did not accept the answer. Try again, or check the dev team service.");
    expect(driveErrorText("ADK unreachable at http://x: refused")).toMatch(/could not be reached/);
    expect(driveErrorText("503 UNAVAILABLE")).toBe(plainReason("503 UNAVAILABLE"));
    expect(driveErrorText(null)).toBe("");
  });

  it("shows the plain sentence in the run header, the raw error under Details", async () => {
    const raw = 'ADK answered 503 for /run_sse: {"detail": "stub"}';
    installFetch({ [`/api/runs/${runDetail.id}`]: { ...runDetail, last_error: raw } });
    render(
      <MemoryRouter initialEntries={[`/runs/${runDetail.id}`]}>
        <App />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/did not accept the answer/)).toBeTruthy();
    expect(screen.getByText("Details")).toBeTruthy();
    expect(screen.getByText(raw)).toBeTruthy();
  });
});
