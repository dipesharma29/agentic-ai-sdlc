import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
import { normaliseRun, type RunDetail } from "../api";
import { installFetch } from "../mocks/fetch";
import { finishedDetail, runDetail } from "../mocks/fixtures";
import { setLocale } from "../format";
import {
  FALLBACK_GRAPH,
  L,
  agentState,
  frameLabel,
  gateState,
  graphStateOf,
  layoutGraph,
  loopRound,
  sharedTools,
  stateClass,
} from "../graph";
import { buildFlow } from "../components/TeamGraph";
import { ReplayLoader, clampSeq, nextSeq, stepInterval } from "../replay";
import { buildStream, isAtBottom, onNewItems } from "../stream";
import { Stream } from "../components/Stream";
import { pickRun } from "../pages/Dashboard";

// React Flow measures the DOM; jsdom has no layout, so give it the APIs it calls.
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
      m22: number;
      constructor(t?: string) {
        const scale = t?.match(/scale\(([1-9.])\)/)?.[1];
        this.m22 = scale !== undefined ? +scale : 1;
      }
    }
    vi.stubGlobal("DOMMatrixReadOnly", M);
  }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.stubGlobal("ResizeObserver", RO);
  vi.useRealTimers();
});

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <App />
    </MemoryRouter>,
  );
}

const waiting: RunDetail = normaliseRun(runDetail);

/* ---------- Graph layout ---------- */

describe("graph layout", () => {
  it("is deterministic and runs top to bottom in pipeline order", () => {
    const a = layoutGraph(FALLBACK_GRAPH);
    const b = layoutGraph(structuredClone(FALLBACK_GRAPH));
    expect(a).toEqual(b);
    expect(a.path).toEqual([
      "orchestrator",
      "code_analysis",
      "code_analysis/submit_stories",
      "architecture",
      "architecture/submit_architecture",
      "coding",
      "testing",
      "code_review",
      "code_review/commit_and_open_pr",
    ]);
    const ys = a.path.map((id) => [...a.agents, ...a.gates].find((n) => n.id === id)!.y);
    expect([...ys].sort((x, y) => x - y)).toEqual(ys);
    // every node on the main path shares one x: a straight spine
    expect(new Set([...a.agents, ...a.gates].map((n) => n.x)).size).toBe(1);
    expect(a.agents[0]).toMatchObject({ id: "orchestrator", x: L.framePadX, y: 0 });
  });

  it("does not depend on the order nodes arrive in", () => {
    const shuffled = { ...FALLBACK_GRAPH, nodes: [...FALLBACK_GRAPH.nodes].reverse() };
    expect(layoutGraph(shuffled).path).toEqual(layoutGraph(FALLBACK_GRAPH).path);
  });

  it("frames each loop around its members, with a send-back arrow from the gate", () => {
    const l = layoutGraph(FALLBACK_GRAPH);
    const story = l.frames.find((f) => f.id === "define_story")!;
    const build = l.frames.find((f) => f.id === "build_and_verify")!;
    expect(story).toMatchObject({ first: "code_analysis", last: "code_analysis/submit_stories", maxIterations: 2 });
    const design = l.frames.find((f) => f.id === "define_design")!;
    expect(design).toMatchObject({ first: "architecture", last: "architecture/submit_architecture", maxIterations: 2 });
    expect(build).toMatchObject({ first: "coding", last: "code_review/commit_and_open_pr", maxIterations: 3 });
    for (const n of [...l.agents, ...l.gates].filter((x) => x.loop === "build_and_verify")) {
      expect(n.y).toBeGreaterThan(build.y);
      expect(n.y + n.h).toBeLessThanOrEqual(build.y + build.h);
    }
    const back = l.edges.filter((e) => e.kind === "sendback").map((e) => `${e.source}->${e.target}`);
    expect(back).toEqual([
      "code_analysis/submit_stories->code_analysis",
      "architecture/submit_architecture->architecture",
      "code_review/commit_and_open_pr->coding",
    ]);
  });

  it("collapses the read tools every agent shares into one chip and keeps gates out of chips", () => {
    expect([...sharedTools(FALLBACK_GRAPH)].sort()).toEqual(["list_files", "read_file", "search_code", "semantic_search"]);
    const l = layoutGraph(FALLBACK_GRAPH);
    const coding = l.agents.find((a) => a.id === "coding")!;
    expect(coding.readTools).toHaveLength(4);
    expect(coding.tools.map((t) => t.name)).toEqual(["edit_file", "create_file", "run_tests", "show_changes"]);
    const review = l.agents.find((a) => a.id === "code_review")!;
    expect(review.tools.map((t) => t.name)).not.toContain("commit_and_open_pr");
    expect(l.gates.map((g) => g.label)).toEqual(["Story review (you)", "Architecture review (you)", "PR review (you)"]);
  });
});

/* ---------- Graph state mapping ---------- */

describe("graph state", () => {
  it("marks done, waiting and pending nodes from graph_state, and the waiting gate", () => {
    const l = layoutGraph(FALLBACK_GRAPH);
    const gs = graphStateOf(waiting);
    const flow = buildFlow(l, waiting, gs, () => {});
    expect(flow.states.orchestrator).toBe("done");
    expect(flow.states.code_analysis).toBe("waiting");
    expect(flow.states["code_analysis/submit_stories"]).toBe("waiting");
    expect(flow.states.coding).toBe("pending");
    expect(flow.states["code_review/commit_and_open_pr"]).toBe("pending");
    expect(flow.current).toBe("code_analysis/submit_stories");
    const into = flow.edges.find((e) => e.target === "code_analysis/submit_stories")!;
    expect(into.className).toContain("tg-edge-wait");
    expect(stateClass("waiting", true)).toBe("tg-waiting tg-is-active");
  });

  it("highlights the active agent, the edge into it and its active tool", () => {
    const l = layoutGraph(FALLBACK_GRAPH);
    const run: RunDetail = {
      ...waiting,
      status: "running",
      gate: null,
      graph_state: {
        agents: {
          orchestrator: { state: "done", calls: 1, tokens: { prompt: 1, output: 1 }, cost_usd: 0, duration_ms: 1, rounds: 1 },
          coding: { state: "active", calls: 3, tokens: { prompt: 10, output: 2 }, cost_usd: 0, duration_ms: 5, rounds: 2 },
        },
        tools: { "coding/edit_file": { calls: 2, last_status: "success", active: true } },
        active_agent: "coding",
        active_tool: "coding/edit_file",
      },
    };
    const gs = graphStateOf(run);
    const flow = buildFlow(l, run, gs, () => {});
    expect(flow.current).toBe("coding");
    expect(flow.states.coding).toBe("active");
    expect(flow.edges.find((e) => e.target === "coding" && !e.id.startsWith("b:"))!.className).toContain("tg-edge-active");
    expect(flow.edges.find((e) => e.target === "orchestrator")).toBeUndefined();
    const node = flow.nodes.find((n) => n.id === "coding")!;
    expect(node.data).toMatchObject({ current: true, activeTool: "coding/edit_file" });
    const build = l.frames.find((f) => f.id === "build_and_verify")!;
    expect(frameLabel(build, loopRound(build, l, gs, run))).toBe("Build loop · round 2 of 3");
  });

  it("falls back to stages when the server sends no graph_state", () => {
    const old: RunDetail = { ...waiting, graph_state: undefined };
    const gs = graphStateOf(old);
    expect(agentState("orchestrator", gs, old)).toBe("done");
    expect(agentState("coding", gs, old)).toBe("pending");
    expect(gateState("story", gs, old)).toBe("waiting");
    expect(gs.tools["code_analysis/read_file"]?.calls).toBe(1);
  });

  it("prefers the server's loop rounds over agent start counts", () => {
    const l = layoutGraph(FALLBACK_GRAPH);
    const story = l.frames.find((f) => f.id === "define_story")!;
    const gs = {
      ...graphStateOf(waiting),
      agents: { code_analysis: { state: "done" as const, calls: 3, tokens: { prompt: 0, output: 0 }, cost_usd: 0, duration_ms: 0, rounds: 2 } },
      loops: { define_story: { round: 1, max_rounds: 2 } },
    };
    expect(frameLabel(story, loopRound(story, l, gs, waiting), gs)).toBe("Story loop · round 1 of 2");
  });

  it("labels a loop that has not started", () => {
    const l = layoutGraph(FALLBACK_GRAPH);
    expect(frameLabel(l.frames[0], 0)).toBe("Story loop · up to 2 rounds");
  });
});

/* ---------- Replay ---------- */

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("replay stepping", () => {
  it("keeps one request in flight and skips ahead to the newest step", async () => {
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
    loader.request(1);
    loader.request(2);
    loader.request(3);
    loader.request(4);
    expect(calls.map((c) => c.seq)).toEqual([1]);
    expect(loader.inFlight).toBe(true);
    await act(async () => calls[0].d.resolve("one"));
    expect(calls.map((c) => c.seq)).toEqual([1, 4]);
    await act(async () => calls[1].d.resolve("four"));
    expect(shown).toEqual([1, 4]);
    expect(loader.inFlight).toBe(false);
    loader.request(4);
    expect(calls).toHaveLength(2); // already shown: no new request
  });

  it("stops on an error and ignores responses after dispose", async () => {
    const errors: unknown[] = [];
    const shown: number[] = [];
    const d1 = deferred<string>();
    const loader = new ReplayLoader<string>(() => d1.promise, (s) => shown.push(s), (e) => errors.push(e));
    loader.request(5);
    await act(async () => d1.reject(new Error("422")));
    expect(errors).toHaveLength(1);
    expect(loader.inFlight).toBe(false);

    const d2 = deferred<string>();
    const l2 = new ReplayLoader<string>(() => d2.promise, (s) => shown.push(s));
    l2.request(2);
    l2.dispose();
    await act(async () => d2.resolve("late"));
    expect(shown).toEqual([]);
  });

  it("speed shortens the step; playing stops at the end", () => {
    expect(stepInterval(1)).toBe(400);
    expect(stepInterval(2)).toBe(200);
    expect(stepInterval(4)).toBe(100);
    expect(nextSeq(null, 10)).toBe(1);
    expect(nextSeq(9, 10)).toBe(10);
    expect(nextSeq(10, 10)).toBeNull();
    expect(nextSeq(null, 0)).toBeNull();
    expect(clampSeq(0, 10)).toBe(1);
    expect(clampSeq(99, 10)).toBe(10);
    expect(clampSeq(3.6, 10)).toBe(4);
  });
});

/* ---------- Stream ---------- */

describe("stream", () => {
  it("follows only when scrolled to the bottom", () => {
    expect(isAtBottom({ scrollTop: 600, scrollHeight: 1000, clientHeight: 400 })).toBe(true);
    expect(isAtBottom({ scrollTop: 560, scrollHeight: 1000, clientHeight: 400 })).toBe(true);
    expect(isAtBottom({ scrollTop: 300, scrollHeight: 1000, clientHeight: 400 })).toBe(false);
    expect(onNewItems(true, 3, 5)).toBe("scroll");
    expect(onNewItems(false, 3, 5)).toBe("notify");
    expect(onNewItems(false, 5, 5)).toBe("none");
  });

  it("builds messages, tool lines, decisions and errors in order", () => {
    const items = buildStream(waiting);
    expect(items.map((i) => i.kind)).toEqual(["agent", "message", "tool", "message", "error", "tests"]);
    expect(items.find((i) => i.kind === "tool")).toMatchObject({ title: "Read file", detail: "index.html" });
  });

  it("shows New activity after the user scrolled up, and returns to the bottom on click", () => {
    const items = buildStream(waiting);
    const { container, rerender } = render(<Stream items={items.slice(0, 3)} resetKey="a" />);
    const el = container.querySelector<HTMLDivElement>(".stream-scroll")!;
    Object.defineProperty(el, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(el, "clientHeight", { configurable: true, value: 300 });
    el.scrollTop = 100;
    fireEvent.scroll(el);
    rerender(<Stream items={items} resetKey="a" />);
    const btn = screen.getByRole("button", { name: "New activity" });
    expect(el.scrollTop).toBe(100);
    fireEvent.click(btn);
    expect(screen.queryByRole("button", { name: "New activity" })).toBeNull();
    expect(el.scrollTop).toBe(1000);
  });

  it("keeps following when at the bottom", () => {
    const items = buildStream(waiting);
    const { container, rerender } = render(<Stream items={items.slice(0, 2)} resetKey="a" />);
    const el = container.querySelector<HTMLDivElement>(".stream-scroll")!;
    Object.defineProperty(el, "scrollHeight", { configurable: true, value: 800 });
    rerender(<Stream items={items} resetKey="a" />);
    expect(screen.queryByRole("button", { name: "New activity" })).toBeNull();
    expect(el.scrollTop).toBe(800);
  });
});

/* ---------- Dashboard page ---------- */

describe("dashboard", () => {
  it("is the first sidebar item and lives at /", async () => {
    installFetch();
    renderAt("/");
    const nav = screen.getByRole("navigation", { name: "Pages" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((l) => l.textContent?.replace(/\d+$/, "").trim())).toEqual(["Dashboard", "Runs", "Stories", "Feedback", "Usage"]);
    expect(links[0].getAttribute("href")).toBe("/");
    expect(links[0].getAttribute("aria-current")).toBe("page");
    expect(links[1].getAttribute("aria-current")).toBeNull();
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeTruthy();
  });

  it("follows the newest run and renders stream, graph, gate card and tokens from fixtures", async () => {
    installFetch();
    renderAt("/");
    expect(await screen.findByText(/^Story review needs you/, undefined, { timeout: 4000 })).toBeTruthy();
    // agent text is plain text: markup inside it is shown, never rendered
    expect(screen.getByText(/<b>Not bold<\/b>/)).toBeTruthy();
    expect(document.querySelector(".stream b")).toBeNull();
    expect(screen.getByText("Tokens and cost")).toBeTruthy();
    expect(screen.getByText("By agent")).toBeTruthy();
    expect(screen.getByRole("img", { name: /Tokens over the run: 12,951 after 2 model calls/ })).toBeTruthy();
    // graph nodes are real buttons with their state in the name
    expect(await screen.findByRole("button", { name: "Story review (you), waiting for you. Answer" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Orchestrator, done. Open details" })).toBeTruthy();
    // a live run has no replay bar
    expect(screen.queryByRole("group", { name: "Replay" })).toBeNull();
  });

  it("opens the gate drawer from the card, and Esc returns focus", async () => {
    installFetch();
    renderAt("/");
    const answer = await screen.findByRole("button", { name: "Answer" }, { timeout: 4000 });
    answer.focus();
    fireEvent.click(answer);
    expect(await screen.findByText("Story review: waiting for you")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByText("Story review: waiting for you")).toBeNull());
    expect(document.activeElement).toBe(answer);
  });

  it("opens an agent drawer with its tool calls", async () => {
    installFetch();
    renderAt("/");
    await screen.findByText(/^Story review needs you/, undefined, { timeout: 4000 });
    fireEvent.click(await screen.findByRole("button", { name: "Code analysis, paused for review. Open details" }));
    const drawer = await screen.findByRole("complementary", { name: "Code analysis" });
    // the agent is paused, neutral: only the gate square says "Waiting for you"
    expect(within(drawer).getByText("Paused for review").className).not.toContain("tg-word-waiting");
    expect(within(drawer).getByText("list_files")).toBeTruthy();
    expect(within(drawer).getByText("Last failed")).toBeTruthy();
  });

  it("offers replay for a finished run and fetches with upto", async () => {
    const fetch = installFetch();
    renderAt(`/?run=${finishedDetail.id}`);
    const bar = await screen.findByRole("group", { name: "Replay" }, { timeout: 4000 });
    const slider = within(bar).getByRole("slider") as HTMLInputElement;
    expect(slider.max).toBe("10");
    fireEvent.change(slider, { target: { value: "4" } });
    await waitFor(() => expect(fetch.mock.calls.some(([u]) => String(u).endsWith("?upto=4"))).toBe(true));
    expect(await screen.findByText("Step 4 of 10")).toBeTruthy();
    // a replay is not live: a neutral "Replay" badge, not the run's status
    expect(document.querySelector(".dash-run .badge")?.textContent).toBe("Replay");
    fireEvent.click(within(bar).getByRole("button", { name: "Live" }));
    expect(screen.queryByText(/Step \d+ of/)).toBeNull();
  });

  it("uses the built-in team layout when the server has no /api/graph", async () => {
    installFetch({ "/api/graph": () => [404, { detail: "Not Found" }] });
    renderAt("/");
    expect(await screen.findByText("Built-in team layout", undefined, { timeout: 4000 })).toBeTruthy();
  });

  it("picks the pinned run, else the newest", () => {
    const rs = [
      { id: "a", started_at: "2026-12-01T00:00:00Z" },
      { id: "b", started_at: "2026-12-03T00:00:00Z" },
    ] as Parameters<typeof pickRun>[1];
    expect(pickRun(null, rs)).toBe("b");
    expect(pickRun("a", rs)).toBe("a");
    expect(pickRun(null, [])).toBeNull();
  });
});
