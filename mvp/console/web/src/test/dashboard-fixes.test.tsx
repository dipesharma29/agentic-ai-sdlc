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
} from "../graph";
import { agentFacts } from "../components/TeamGraph";
import { ReplayLoader } from "../replay";
import { failureCard, plainReason } from "../stream";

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

  it("shows the team bigger at the projector size than the tall layout did", () => {
    // the 1280x720 graph pane with the 1280-1439 grid
    const [w, h] = [432, 570];
    const tall = fitZoom(layoutGraph(FALLBACK_GRAPH, BELOW), w, h - FIT_TOP);
    const best = fitZoom(bestLayout(FALLBACK_GRAPH, w, h), w, h - FIT_TOP);
    expect(tall).toBeLessThan(0.62);
    expect(best).toBeGreaterThan(0.72);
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
