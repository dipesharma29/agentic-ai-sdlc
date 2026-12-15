// Tests for the frontend review findings: gate read-only states, gate interaction details,
// latest test counts, humanised timeline titles, short ids and the runs Stage column.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
import {
  ADK_DOWN_MESSAGE,
  GatePanel,
  REJECT_CONFIRM_WITH_COMMENT,
  TRAIL_ONLY_MESSAGE,
  submitErrorText,
} from "../components/GatePanel";
import { humanDetail, humanise } from "../components/Timeline";
import { ApiError, countsFromResults, normaliseRun, type RunDetailWire, type TestResult } from "../api";
import { SEND_BACK_MESSAGE } from "../gate";
import { setLocale, shortId, toolLabel } from "../format";
import { installFetch } from "../mocks/fetch";
import { prGate, runDetail, runs, storyGate } from "../mocks/fixtures";

beforeAll(() => setLocale("en-GB"));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderGate(props: Partial<Parameters<typeof GatePanel>[0]> = {}) {
  const submit = vi.fn(async () => ({}));
  render(
    <GatePanel
      runId="run-1"
      gate={storyGate}
      changes={runDetail.changes}
      onAnswered={vi.fn()}
      onConflict={vi.fn()}
      submit={submit}
      {...props}
    />,
  );
  return submit;
}

function result(total: number, passed: number, failed: number, ts: string): TestResult {
  return { ts, agent: "testing", status: failed ? "failed" : "passed", total, passed, failed, skipped: 0, failures: [] };
}

describe("gate panel read-only states", () => {
  it("disables every action with a reason when the gate cannot be answered", () => {
    const submit = renderGate({ gate: { ...prGate, call_id: null }, disabledReason: TRAIL_ONLY_MESSAGE });
    expect(screen.getByText(TRAIL_ONLY_MESSAGE)).toBeTruthy();
    for (const name of ["Approve and open PR", "Send back to Coding", "Reject"]) {
      expect((screen.getByRole("button", { name }) as HTMLButtonElement).disabled).toBe(true);
    }
    // the comment can still be written and is kept
    const comment = screen.getByLabelText("Comment") as HTMLTextAreaElement;
    expect(comment.disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    expect(submit).not.toHaveBeenCalled();
  });

  it("disables the story decisions with a reason when the gate cannot be answered", () => {
    const submit = renderGate({ gate: { ...storyGate, call_id: null }, disabledReason: TRAIL_ONLY_MESSAGE });
    expect(screen.getByText(TRAIL_ONLY_MESSAGE)).toBeTruthy();
    for (const name of ["Submit decisions", "Reject all"]) {
      expect((screen.getByRole("button", { name }) as HTMLButtonElement).disabled).toBe(true);
    }
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    expect(submit).not.toHaveBeenCalled();
  });

  it("maps a 502 to a plain sentence, not the exception text", async () => {
    const submit = vi.fn(async () => {
      throw new ApiError(502, "ADK unreachable: ADK unreachable at http://127.0.0.1:9: [Errno 111]");
    });
    renderGate({ submit });
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    expect(await screen.findByText(ADK_DOWN_MESSAGE)).toBeTruthy();
    expect(screen.queryByText(/Errno/)).toBeNull();
    expect(submitErrorText(new ApiError(500, "boom"))).toBe("Could not send the answer: boom");
  });

  it("run detail shows the gate read-only when call_id is null", async () => {
    installFetch({ [`/api/runs/${runDetail.id}`]: { ...runDetail, gate: { ...storyGate, call_id: null } } });
    render(
      <MemoryRouter initialEntries={[`/runs/${runDetail.id}`]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    expect(await screen.findByText(TRAIL_ONLY_MESSAGE)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Submit decisions" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("gate panel interaction details", () => {
  it("clears the send-back error when another action is pressed", async () => {
    const submit = renderGate({ gate: prGate });
    fireEvent.click(screen.getByRole("button", { name: "Send back to Coding" }));
    expect(screen.getByText(SEND_BACK_MESSAGE)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    expect(screen.queryByText(SEND_BACK_MESSAGE)).toBeNull();
    await waitFor(() => expect(submit).toHaveBeenCalled());
  });

  it("warns that a reject drops the comment, focuses Cancel, and Escape cancels", () => {
    renderGate({ gate: prGate });
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "Too broad" } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getByText(REJECT_CONFIRM_WITH_COMMENT)).toBeTruthy();
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(cancel, { key: "Escape" });
    expect(screen.queryByText(REJECT_CONFIRM_WITH_COMMENT)).toBeNull();
    expect(screen.getByRole("button", { name: "Reject" })).toBeTruthy();
  });

  it("opens a small PR diff instead of collapsing it", () => {
    renderGate({ gate: prGate });
    const details = Array.from(document.querySelectorAll("details.diff-file")) as HTMLDetailsElement[];
    expect(details.length).toBeGreaterThan(0);
    expect(details.every((d) => d.open)).toBe(true);
  });

  it("says when the diff was cut short", () => {
    renderGate({ gate: prGate, changes: { ...runDetail.changes!, truncated: true } });
    expect(screen.getByText(/The diff was cut short/)).toBeTruthy();
  });
});

describe("latest test counts", () => {
  const list = [result(18, 18, 0, "1"), result(22, 21, 1, "2"), result(22, 22, 0, "3")];

  it("takes the newest result, not the first", () => {
    expect(countsFromResults(list)).toEqual({ passed: 22, failed: 0, total: 22 });
  });

  it("prefers the backend's tests_summary", () => {
    const wire = { ...runDetail, tests: list, tests_summary: { passed: 9, failed: 0, total: 9 } } as unknown as RunDetailWire;
    const r = normaliseRun(wire);
    expect(r.tests).toEqual({ passed: 9, failed: 0, total: 9 });
    expect(r.tests_results).toHaveLength(3);
    expect("tests_summary" in r).toBe(false);
  });

  it("the Tests tab count is not red when only an earlier round failed", async () => {
    installFetch({ [`/api/runs/${runDetail.id}`]: { ...runDetail, tests: list } });
    render(
      <MemoryRouter initialEntries={[`/runs/${runDetail.id}`]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    const tab = await screen.findByRole("tab", { name: /Tests/ });
    expect(tab.querySelector(".cnt")!.className).not.toContain("bad");
  });
});

describe("timeline titles", () => {
  const base = { seq: 1, ts: "2026-12-11T09:30:00Z", detail: null, status: null, duration_ms: null };

  it("names agents and tools the way the user sees them", () => {
    expect(humanise({ ...base, agent: "code_analysis", kind: "agent", title: "code_analysis started" }).title).toBe(
      "Code analysis started",
    );
    const tool = humanise({ ...base, agent: "code_analysis", kind: "tool", title: "list_files", detail: '{"path": "app"}' });
    expect(tool.title).toBe("List files");
    expect(tool.detail).toBe("path: app");
    expect(humanise({ ...base, agent: "coding", kind: "error", title: "edit_file failed" }).title).toBe("Edit file failed");
  });

  it("builds decision titles from the verdict and comment", () => {
    const d = { ...base, agent: "code_analysis", kind: "decision" as const };
    expect(humanise({ ...d, title: "Human: story gate", status: "approved" }).title).toBe("Story approved by you");
    const back = humanise({ ...d, title: "Human: pr gate", status: "sent_back", detail: "Add a test" });
    expect(back.title).toBe("PR sent back: Add a test");
    expect(back.detail).toBeNull();
  });

  it("leaves text that is not JSON alone", () => {
    expect(humanDetail("index.html")).toBe("index.html");
    expect(humanDetail("{ not json")).toBe("{ not json");
    expect(toolLabel("submit_story")).toBe("Submit story");
  });

  it("reads the pairs a cut JSON object still has, instead of showing raw JSON", () => {
    expect(humanDetail('{"path": "a…')).toBe("path: a…");
    expect(humanDetail('{"title": "Add vets", "draft": false, "body": "Long \\"quoted\\" te…')).toBe(
      'title: Add vets, draft: false, body: Long "quoted" te…',
    );
  });
});

describe("ids and the Stage column", () => {
  it("shortId skips the s- prefix", () => {
    expect(shortId("s-demo0001")).toBe("demo0001");
    expect(shortId("s-demo0002")).not.toBe(shortId("s-demo0001"));
  });

  it("a run waiting on you shows the gate as its stage", async () => {
    installFetch();
    render(
      <MemoryRouter initialEntries={["/runs"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    const link = await screen.findByRole("link", { name: new RegExp(runs[0].task.slice(0, 20)) });
    const row = link.closest("tr")!;
    expect(within(row).getByText("Story review (you)")).toBeTruthy();
    expect(within(row).queryByText("Code analysis")).toBeNull();
  });
});
