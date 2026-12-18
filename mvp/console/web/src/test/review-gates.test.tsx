// Review gates v2 (REVIEW_GATES_SPEC section 3): story review, architecture review, PR tests.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
import { GatePanel, TestsBlock } from "../components/GatePanel";
import { REJECT_ALL_CONFIRM, STORY_NO_ROUND_LEFT_MESSAGE } from "../components/StoryReview";
import { Stepper, mergeStages } from "../components/Stepper";
import { VersionStories } from "../components/Panels";
import { gateCardTitle, gateSummary } from "../components/Stream";
import { ApiError, type Gate } from "../api";
import {
  ALL_DROPPED_MESSAGE,
  STORY_SEND_BACK_MESSAGE,
  buildStoryAnswer,
  draftFor,
  isLegacyStoryGate,
  otherWarnings,
  storiesOf,
  tallyLine,
  tallyStories,
  warningsFor,
} from "../gate";
import { runBadge, verdictBadge } from "../status";
import { gateStageLabel } from "../pages/Runs";
import { storyRef } from "../pages/Feedback";
import { setLocale } from "../format";
import { installFetch } from "../mocks/fetch";
import {
  architectureGate,
  designDetail,
  legacyStoryGate,
  prGate,
  runDetail,
  storyGate,
  storyGateRound2,
} from "../mocks/fixtures";

// React Flow measures the DOM; jsdom has no layout, so give it the APIs it calls.
class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
class M {
  m22 = 1;
}
function stubLayout() {
  vi.stubGlobal("ResizeObserver", RO);
  if (!("DOMMatrixReadOnly" in window)) vi.stubGlobal("DOMMatrixReadOnly", M);
}
beforeAll(() => {
  setLocale("en-GB");
  stubLayout();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  stubLayout();
});

function renderGate(gate: Gate, submit = vi.fn(async (..._args: unknown[]) => ({}))) {
  const onAnswered = vi.fn();
  const onConflict = vi.fn();
  render(
    <GatePanel
      runId="run-1"
      gate={gate}
      changes={runDetail.changes}
      onAnswered={onAnswered}
      onConflict={onConflict}
      submit={submit}
    />,
  );
  return { submit, onAnswered, onConflict };
}

function card(id: string): HTMLElement {
  return screen.getByText(id, { selector: ".story-id" }).closest("li")!;
}

function choose(id: string, label: string) {
  fireEvent.click(within(card(id)).getByRole("button", { name: label }));
}

describe("story review panel", () => {
  it("shows the feature summary and one card per story", () => {
    renderGate(storyGate);
    expect(screen.getByText("Story review: waiting for you")).toBeTruthy();
    expect(screen.getByText("Round 1 of 2")).toBeTruthy();
    expect(screen.getByText(storyGate.story!.feature_summary!)).toBeTruthy();
    for (const s of storyGate.story!.stories!) {
      const c = card(s.id);
      expect(within(c).getByText(s.title)).toBeTruthy();
      expect(within(c).getByText(s.user_story)).toBeTruthy();
      expect(within(c).getByRole("group", { name: `Decision on ${s.id}: ${s.title}` })).toBeTruthy();
      for (const name of ["Approve", "Edit", "Send back", "Drop"]) {
        expect(within(c).getByRole("button", { name })).toBeTruthy();
      }
    }
    expect(within(card("S1")).getByText("Spam protection")).toBeTruthy();
    expect(within(card("S1")).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("3 approved, 0 sent back, 0 dropped")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Submit decisions" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reject all" })).toBeTruthy();
  });

  it("keeps technical notes in a closed disclosure and shows warnings on their card", () => {
    renderGate(storyGate);
    const notes = within(card("S2")).getByText("Technical notes (for developers)").closest("details")!;
    expect(notes.open).toBe(false);
    expect(within(notes).getByText(/POST \/api\/contact/)).toBeTruthy();
    // S3 has no technical notes: no disclosure
    expect(within(card("S3")).queryByText("Technical notes (for developers)")).toBeNull();
    expect(within(card("S2")).getByText("Plain-language check: still uses 'endpoint'")).toBeTruthy();
    expect(within(card("S1")).queryByText(/Plain-language check/)).toBeNull();
    expect(
      within(card("S1")).getByText("Size check: 3 acceptance criteria. Consider sending it back to be split."),
    ).toBeTruthy();
    expect(within(card("S2")).queryByText(/Size check/)).toBeNull();
  });

  it("approves every story by default and sends one decision each", async () => {
    const { submit, onAnswered } = renderGate(storyGate);
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit).toHaveBeenCalledWith("run-1", {
      action: "decide",
      decisions: [
        { id: "S1", decision: "approve", comment: "", edited: "" },
        { id: "S2", decision: "approve", comment: "", edited: "" },
        { id: "S3", decision: "approve", comment: "", edited: "" },
      ],
      comment: "",
      call_id: "adk-call-1",
    });
    expect(await screen.findByText("Decisions sent. The team is continuing.")).toBeTruthy();
    expect(onAnswered).toHaveBeenCalled();
  });

  it("sends a mix of approve, edit, send back and drop, with comments", async () => {
    const { submit } = renderGate(storyGate);
    choose("S1", "Edit");
    const area = within(card("S1")).getByLabelText("Edited user story") as HTMLTextAreaElement;
    expect(area.value).toBe(storyGate.story!.stories![0].user_story);
    fireEvent.change(area, { target: { value: "As a visitor, I want to write to the team." } });

    choose("S2", "Send back");
    // a send back needs a comment: refused, and the comment is focused
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    expect(submit).not.toHaveBeenCalled();
    const s2Comment = within(card("S2")).getByLabelText("What should change in S2");
    expect(within(card("S2")).getByText(STORY_SEND_BACK_MESSAGE)).toBeTruthy();
    expect(document.activeElement).toBe(s2Comment);
    fireEvent.change(s2Comment, { target: { value: "Say it without the word endpoint." } });

    choose("S3", "Drop");
    fireEvent.change(within(card("S3")).getByLabelText("Comment on S3"), { target: { value: "Not now." } });
    fireEvent.change(screen.getByLabelText("Comment on the whole set"), { target: { value: "Good split." } });
    expect(screen.getByText("1 approved, 1 sent back, 1 dropped")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", {
        action: "decide",
        decisions: [
          { id: "S1", decision: "edit", comment: "", edited: "As a visitor, I want to write to the team." },
          { id: "S2", decision: "send_back", comment: "Say it without the word endpoint.", edited: "" },
          { id: "S3", decision: "drop", comment: "Not now.", edited: "" },
        ],
        comment: "Good split.",
        call_id: "adk-call-1",
      }),
    );
    expect(await screen.findByText(/The story you sent back goes back to the agent/)).toBeTruthy();
  });

  it("refuses an empty edit", () => {
    const { submit } = renderGate(storyGate);
    choose("S1", "Edit");
    fireEvent.change(within(card("S1")).getByLabelText("Edited user story"), { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    expect(submit).not.toHaveBeenCalled();
    expect(within(card("S1")).getByText("The edited story cannot be empty.")).toBeTruthy();
  });

  it("turns Submit off when every story is dropped and points to Reject all", () => {
    renderGate(storyGate);
    for (const id of ["S1", "S2", "S3"]) choose(id, "Drop");
    expect(screen.getByText("0 approved, 0 sent back, 3 dropped")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Submit decisions" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/use Reject all instead/)).toBeTruthy();
  });

  it("asks before rejecting all, and Escape cancels", async () => {
    const { submit } = renderGate(storyGate);
    fireEvent.click(screen.getByRole("button", { name: "Reject all" }));
    expect(screen.getByText(REJECT_ALL_CONFIRM)).toBeTruthy();
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(cancel, { key: "Escape" });
    expect(screen.queryByText(REJECT_ALL_CONFIRM)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reject all" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject all and stop" }));
    await waitFor(() => expect(submit).toHaveBeenCalledWith("run-1", { action: "reject", call_id: "adk-call-1" }));
    expect(await screen.findByText("Rejected. The run stops.")).toBeTruthy();
  });

  it("shows locked stories without controls and hides send back in the last round", async () => {
    const { submit } = renderGate(storyGateRound2);
    const s1 = card("S1");
    expect(within(s1).getByText("Approved in an earlier round")).toBeTruthy();
    expect(within(s1).queryByRole("group", { name: /^Decision on/ })).toBeNull();
    expect(screen.getByText(STORY_NO_ROUND_LEFT_MESSAGE)).toBeTruthy();
    expect(within(card("S2")).queryByRole("button", { name: "Send back" })).toBeNull();
    expect(within(card("S2")).getByRole("button", { name: "Drop" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    await waitFor(() => expect(submit).toHaveBeenCalled());
    const body = submit.mock.calls[0][1] as { decisions: { id: string }[] };
    // locked stories send no decision
    expect(body.decisions.map((d) => d.id)).toEqual(["S2", "S3"]);
  });

  it("shows a 422 detail and a 409 as a conflict", async () => {
    const detail = "S2: a send back needs a comment";
    renderGate(storyGate, vi.fn(async () => Promise.reject(new ApiError(422, detail))));
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    expect((await screen.findByText(detail)).getAttribute("role")).toBe("alert");
    cleanup();
    const { onConflict } = renderGate(storyGate, vi.fn(async () => Promise.reject(new ApiError(409, "gone"))));
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    await waitFor(() => expect(onConflict).toHaveBeenCalled());
  });

  it("shows an old single-story gate as one card S1", async () => {
    const { submit } = renderGate(legacyStoryGate);
    expect(screen.getAllByRole("group", { name: /^Decision on S1/ })).toHaveLength(1);
    expect(screen.getByText(legacyStoryGate.story!.user_story)).toBeTruthy();
    expect(screen.queryByText("Technical notes (for developers)")).toBeNull();
    expect(screen.getByText("1 approved, 0 sent back, 0 dropped")).toBeTruthy();
    // The old gate takes approve/edit/send_back/reject, not decide, and has no Drop.
    expect(screen.queryByRole("button", { name: "Drop" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    await waitFor(() => expect(submit).toHaveBeenCalledWith("run-1", { action: "approve", call_id: "adk-call-old" }));
  });

  it("answers an old single-story gate with its own actions", () => {
    const stories = storiesOf(legacyStoryGate.story);
    const opts = { callId: "c", legacy: true };
    const draft = (patch: object) => ({ S1: { ...draftFor(stories[0]), ...patch } });
    expect(buildStoryAnswer(stories, draft({ choice: "edit", edited: "As a vet, I want Y." }), opts)).toEqual({
      ok: true,
      answer: { action: "edit", edited_story: "As a vet, I want Y.", call_id: "c" },
    });
    expect(buildStoryAnswer(stories, draft({ choice: "send_back", comment: "Add prices" }), { ...opts, comment: "Thanks" })).toEqual({
      ok: true,
      answer: { action: "send_back", comment: "Add prices\n\nThanks", call_id: "c" },
    });
    expect(buildStoryAnswer(stories, draft({ comment: "Fine" }), opts)).toEqual({
      ok: true,
      answer: { action: "approve", comment: "Fine", call_id: "c" },
    });
    expect(isLegacyStoryGate(legacyStoryGate)).toBe(true);
    expect(isLegacyStoryGate(storyGate)).toBe(false);
  });

  it("sends an edit on an old single-story gate as action edit", async () => {
    const { submit } = renderGate(legacyStoryGate);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Edited user story"), { target: { value: "As a visitor, I want prices." } });
    fireEvent.click(screen.getByRole("button", { name: "Submit decisions" }));
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", {
        action: "edit",
        edited_story: "As a visitor, I want prices.",
        call_id: "adk-call-old",
      }),
    );
  });

  it("builds story S1 from an older backend's gate with no stories list", () => {
    const old: Gate = {
      kind: "story",
      call_id: "c",
      story: { user_story: "As a user, I want X.", acceptance_criteria: ["X works"], out_of_scope: "", text: "As a user, I want X." },
      pr: null,
    };
    expect(storiesOf(old.story)).toEqual([
      { id: "S1", title: "", user_story: "As a user, I want X.", acceptance_criteria: ["X works"], out_of_scope: "", technical_notes: "", locked: false },
    ]);
    renderGate(old);
    expect(screen.getByText("As a user, I want X.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send back" })).toBeTruthy();
  });
});

describe("story review helpers", () => {
  const stories = storyGate.story!.stories!;
  it("splits warnings by story", () => {
    expect(warningsFor("S2", ["S2: 'endpoint'", "S20: 'JSON'"])).toEqual(["'endpoint'"]);
    expect(otherWarnings(stories, ["S2: 'x'", "general: 'y'"])).toEqual(["general: 'y'"]);
  });
  it("counts locked and edited stories as approved", () => {
    const locked = storyGateRound2.story!.stories!;
    const drafts = { S2: { ...draftFor(locked[1]), choice: "edit" as const }, S3: { ...draftFor(locked[2]), choice: "drop" as const } };
    const t = tallyStories(locked, drafts);
    expect(tallyLine(t)).toBe("2 approved, 0 sent back, 1 dropped");
    expect(t.edited).toBe(1);
  });
  it("refuses all dropped, and treats a send back with no round left as approve", () => {
    const drop = Object.fromEntries(stories.map((s) => [s.id, { ...draftFor(s), choice: "drop" as const }]));
    const v = buildStoryAnswer(stories, drop, {});
    expect(v.ok).toBe(false);
    expect(!v.ok && v.message).toBe(ALL_DROPPED_MESSAGE);
    const back = { S1: { ...draftFor(stories[0]), choice: "send_back" as const } };
    const w = buildStoryAnswer(stories, back, { canSendBack: false });
    expect(w.ok && w.answer.decisions![0].decision).toBe("approve");
  });
});

describe("architecture review panel", () => {
  it("shows impact, summary, files and the docs diff", () => {
    renderGate(architectureGate);
    expect(screen.getByText("Design changes")).toBeTruthy();
    expect(screen.getByText("Files changed")).toBeTruthy();
    expect(document.querySelector(".diff-table")).toBeTruthy();
    expect(screen.getByText("We reuse the mailer so no new service is added.")).toBeTruthy();
  });

  it("says when there is no design impact, and shows a plain docs text that is not a diff", () => {
    renderGate({
      ...architectureGate,
      architecture: { design_impact: false, summary: "Only page copy changes.", files: [], docs_diff: "plain text" },
    });
    expect(screen.getByText("No design impact")).toBeTruthy();
    expect(screen.getByText("No documents changed.")).toBeTruthy();
    expect(screen.getByText("plain text")).toBeTruthy();
  });

  it("approves with an optional comment once the approval is confirmed", async () => {
    const { submit } = renderGate(architectureGate);
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "Fine." } });
    fireEvent.click(screen.getByRole("button", { name: "Approve design" }));
    // A comment typed while a send-back is possible may have been meant as one: confirm first.
    expect(submit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve anyway" }));
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", { action: "approve", comment: "Fine.", call_id: "adk-call-4" }),
    );
  });
});

describe("PR review tests block", () => {
  it("shows counts, freshness, failures, new test files and the cases", () => {
    renderGate(prGate);
    const block = screen.getByRole("region", { name: "Tests" });
    expect(within(block).getByText(/11 passed/)).toBeTruthy();
    expect(within(block).getByText("1 failed").className).toContain("danger-num");
    expect(within(block).getByText("Code changed after the last test run")).toBeTruthy();
    expect(within(block).getByText("AssertionError: form missing")).toBeTruthy();
    expect(within(block).getByText("tests/test_contact.py")).toBeTruthy();
    const cases = within(block).getByText("All 3 test cases").closest("details")!;
    expect(cases.open).toBe(false);
    expect(within(cases).getByText("tests/test_contact.py::test_spam")).toBeTruthy();
    // the block sits above the diff
    const diff = document.querySelector(".diff-list")!;
    expect(block.compareDocumentPosition(diff) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("says plainly when no tests ran, and when results are fresh", () => {
    render(<TestsBlock tests={{ latest: null, fresh: true, new_test_files: [] }} />);
    expect(screen.getByText("No tests ran in this run.")).toBeTruthy();
    cleanup();
    render(<TestsBlock tests={{ ...prGate.pr!.tests!, fresh: true, latest: { ...prGate.pr!.tests!.latest!, cases: [] } }} />);
    expect(screen.getByText("Ran after the last change")).toBeTruthy();
    expect(screen.queryByText(/test cases/)).toBeNull();
  });

  it("shows no tests block for an older backend", () => {
    renderGate({ ...prGate, pr: { title: "t", body: "b" } });
    expect(screen.queryByRole("region", { name: "Tests" })).toBeNull();
  });
});

describe("PR review dropped stories", () => {
  it("lists the stories dropped at the story review beside the change", () => {
    renderGate({ ...prGate, pr: { ...prGate.pr!, dropped: [{ id: "S2", title: "Unknown pet" }, { id: "S4", title: "" }] } });
    const block = screen.getByRole("region", { name: "Dropped stories" });
    expect(within(block).getByText("Dropped at the story review")).toBeTruthy();
    expect(within(block).getByText("These should not be in this change.")).toBeTruthy();
    expect(within(block).getByText("S2")).toBeTruthy();
    expect(within(block).getByText(/Unknown pet/)).toBeTruthy();
    expect(within(block).getByText(/Untitled/)).toBeTruthy();
  });

  it("shows nothing when no story was dropped, or on an older backend", () => {
    renderGate({ ...prGate, pr: { ...prGate.pr!, dropped: [] } });
    expect(screen.queryByRole("region", { name: "Dropped stories" })).toBeNull();
    cleanup();
    renderGate({ ...prGate, pr: { title: "t", body: "b" } });
    expect(screen.queryByRole("region", { name: "Dropped stories" })).toBeNull();
  });
});

describe("everywhere else", () => {
  it("the stepper has the architecture review as a gate", () => {
    expect(mergeStages([]).map((s) => s.key)).toEqual([
      "orchestrator",
      "code_analysis",
      "story_gate",
      "architecture",
      "design_gate",
      "coding",
      "testing",
      "code_review",
      "pr_gate",
    ]);
    render(<Stepper stages={designDetail.stages} />);
    const step = document.querySelector('[data-key="design_gate"]')!;
    expect(step.className).toContain("is-gate");
    expect(step.className).toContain("waiting");
    expect(step.textContent).toContain("Architecture review (you)");
  });

  it("names the architecture gate on the Runs list, the card and badges", () => {
    expect(runBadge("waiting_design")).toEqual({ label: "Needs you: architecture", family: "warning" });
    expect(gateStageLabel("waiting_design")).toBe("Architecture review (you)");
    expect(gateCardTitle(architectureGate)).toBe("Architecture review needs you, round 1 of 2");
    expect(gateSummary(architectureGate)).toMatch(/^Design changes: The contact form/);
    expect(gateSummary(storyGate)).toBe("3 stories: Visitors can reach the team through a contact page.");
    expect(verdictBadge("drop")).toEqual({ label: "Dropped", family: "neutral" });
    expect(verdictBadge("send_back").label).toBe("Sent back");
    expect(storyRef("S2: Confirmation\nAs a patient")).toBe("S2");
    expect(storyRef(null)).toBeNull();
  });

  it("the dashboard opens the architecture review in the drawer", async () => {
    installFetch();
    render(
      <MemoryRouter initialEntries={[`/?run=${designDetail.id}`]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/^Architecture review needs you/, undefined, { timeout: 4000 })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(await screen.findByText("Architecture review: waiting for you")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approve design" })).toBeTruthy();
  });

  it("the Runs list shows Needs you: architecture", async () => {
    installFetch();
    render(
      <MemoryRouter initialEntries={["/runs"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    const link = await screen.findByRole("link", { name: /book a clinic appointment/ });
    const row = link.closest("tr")!;
    expect(within(row).getByText("Needs you: architecture")).toBeTruthy();
    expect(within(row).getByText("Architecture review (you)")).toBeTruthy();
  });

  it("the Stories page lists every story of a version with its verdict", async () => {
    installFetch();
    render(
      <MemoryRouter initialEntries={["/stories"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    const group = (await screen.findByRole("link", { name: designDetail.task })).closest("section")!;
    expect(within(group).getAllByText("Confirmation")).toHaveLength(2);
    expect(within(group).getByText(/see my booking confirmed/)).toBeTruthy();
    // version 1, in the earlier versions: one story sent back, one dropped
    expect(within(group).getByText("Dropped")).toBeTruthy();
    expect(within(group).getByText("Say it in plain words.")).toBeTruthy();
  });

  it("the Feedback page filters on the architecture review", async () => {
    const fetch = installFetch();
    render(
      <MemoryRouter initialEntries={["/feedback"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Good, keep the mailer.")).toBeTruthy();
    expect(screen.getAllByText("Architecture review").length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText("Review"), { target: { value: "architecture" } });
    await waitFor(() => expect(fetch.mock.calls.some(([u]) => String(u) === "/api/feedback?gate=architecture")).toBe(true));
  });

  it("a locked story in a later round's version reads Approved in an earlier round, not Pending", () => {
    const [s1, s2] = storyGateRound2.story!.stories!;
    render(
      <VersionStories
        v={{
          user_story: "",
          acceptance_criteria: [],
          out_of_scope: "",
          stories: [
            { ...s1, locked: true, verdict: "pending" },
            { ...s2, locked: false, verdict: "pending" },
          ],
        }}
      />,
    );
    expect(screen.getByText("Approved in an earlier round").className).toContain("badge-success");
    expect(screen.getAllByText("Pending")).toHaveLength(1);
  });

  it("the Feedback page keeps Repo optional so Comment is the widest column", async () => {
    installFetch();
    render(
      <MemoryRouter initialEntries={["/feedback"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Good, keep the mailer.")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Repo" }).className).toContain("col-xl");
    const cols = Array.from(document.querySelectorAll("table.data col")) as HTMLTableColElement[];
    expect(cols[3].style.width).toBe("");
  });
});

describe("story card details", () => {
  it("marks a dropped story with a Dropped badge and mutes the whole card", () => {
    renderGate(storyGate);
    choose("S3", "Drop");
    const c = card("S3");
    expect(c.className).toContain("choice-drop");
    expect(within(c).getByText("Dropped").className).toContain("badge-neutral");
    expect(within(card("S1")).queryByText("Dropped")).toBeNull();
  });

  it("keeps the docs diff inside its column", () => {
    renderGate(architectureGate);
    const view = document.querySelector(".diff-view");
    expect(view).toBeTruthy();
    expect(view!.closest(".gate-main")).toBeTruthy();
  });
});

