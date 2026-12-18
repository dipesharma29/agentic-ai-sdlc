import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { GatePanel, CONFLICT_MESSAGE } from "../components/GatePanel";
import { ApiError } from "../api";
import {
  NO_ROUND_LEFT_MESSAGE,
  SEND_BACK_MESSAGE,
  approveConfirmText,
  approveNeedsConfirm,
  canSendBack,
  roundLabel,
  sentMessage,
} from "../gate";
import type { Gate } from "../api";
import { architectureGate, prGate, runDetail } from "../mocks/fixtures";

afterEach(cleanup);

function setup(kind: "architecture" | "pr", submit = vi.fn(async () => ({})), extra: Partial<Gate> = {}) {
  const onAnswered = vi.fn();
  const onConflict = vi.fn();
  render(
    <GatePanel
      runId="run-1"
      gate={{ ...(kind === "architecture" ? architectureGate : prGate), ...extra }}
      changes={runDetail.changes}
      onAnswered={onAnswered}
      onConflict={onConflict}
      submit={submit}
    />,
  );
  return { submit, onAnswered, onConflict };
}

describe("GatePanel", () => {
  it("shows the design and the architecture actions", () => {
    setup("architecture");
    expect(screen.getByText("Architecture review: waiting for you")).toBeTruthy();
    expect(screen.getByText("Design changes")).toBeTruthy();
    expect(screen.getByText(architectureGate.architecture!.summary)).toBeTruthy();
    expect(screen.getAllByText("docs/adr/0004-contact-form.md").length).toBeGreaterThan(0);
    for (const name of ["Approve design", "Send back to Architecture", "Reject"]) {
      expect(screen.getByRole("button", { name })).toBeTruthy();
    }
  });

  it("does not send back without a comment and focuses the comment", async () => {
    const { submit } = setup("architecture");
    fireEvent.click(screen.getByRole("button", { name: "Send back to Architecture" }));
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getByText(SEND_BACK_MESSAGE)).toBeTruthy();
    const comment = screen.getByLabelText("Comment");
    expect(document.activeElement).toBe(comment);
    expect(comment.getAttribute("aria-invalid")).toBe("true");

    fireEvent.change(comment, { target: { value: "Name the fields" } });
    fireEvent.click(screen.getByRole("button", { name: "Send back to Architecture" }));
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", { action: "send_back", comment: "Name the fields", call_id: "adk-call-4" }),
    );
    expect(await screen.findByText("Sent back. It goes back to Architecture with your comment.")).toBeTruthy();
    expect(screen.queryByText(/continuing/)).toBeNull();
  });

  it("asks to confirm a reject before sending", async () => {
    const { submit } = setup("architecture");
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getByText("Stop this run?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Stop this run?")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject and stop" }));
    await waitFor(() => expect(submit).toHaveBeenCalledWith("run-1", { action: "reject", call_id: "adk-call-4" }));
    expect(await screen.findByText("Rejected. The run stops.")).toBeTruthy();
    expect(screen.queryByText(/continuing/)).toBeNull();
  });

  it("PR gate offers no edit and shows the change summary", () => {
    setup("pr");
    expect(screen.getByText("PR review: waiting for you")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approve and open PR" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send back to Coding" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Edit and approve" })).toBeNull();
    expect(screen.getByText("agent/contact-page")).toBeTruthy();
    expect(screen.getByText("contact.html")).toBeTruthy();
  });

  it("asks before approving with a comment, and can send it back instead", async () => {
    const { submit } = setup("pr");
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "Use plain words" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getByText(approveConfirmText("pr"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Send back instead" }));
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", { action: "send_back", comment: "Use plain words", call_id: prGate.call_id }),
    );
    expect(await screen.findByText("Sent back. It goes back to Coding with your comment.")).toBeTruthy();
  });

  it("approves with the comment as feedback only after Approve anyway", async () => {
    const { submit } = setup("architecture");
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "Fine, note the ADR number" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve design" }));
    expect(screen.getByText(approveConfirmText("architecture"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Approve anyway" }));
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", {
        action: "approve",
        comment: "Fine, note the ADR number",
        call_id: "adk-call-4",
      }),
    );
  });

  it("cancel, Escape or editing the comment closes the approval question without sending", () => {
    const { submit } = setup("pr");
    const box = screen.getByLabelText("Comment");
    fireEvent.change(box, { target: { value: "Hmm" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText(approveConfirmText("pr"))).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    fireEvent.keyDown(screen.getByRole("group", { name: "Confirm approval" }), { key: "Escape" });
    expect(screen.queryByText(approveConfirmText("pr"))).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    fireEvent.change(box, { target: { value: "Hmm, more" } });
    expect(screen.queryByText(approveConfirmText("pr"))).toBeNull();
    expect(submit).not.toHaveBeenCalled();
  });

  it("approves at once with no comment, or in the last round where nothing can be sent back", async () => {
    const { submit } = setup("pr", undefined, { round: 3, max_rounds: 3, can_send_back: false });
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "Good work" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    expect(screen.queryByText(approveConfirmText("pr"))).toBeNull();
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("run-1", { action: "approve", comment: "Good work", call_id: prGate.call_id }),
    );
  });

  it("reports a 409 as a conflict", async () => {
    const submit = vi.fn(async () => {
      throw new ApiError(409, "no gate");
    });
    const { onConflict } = setup("pr", submit);
    fireEvent.click(screen.getByRole("button", { name: "Approve and open PR" }));
    await waitFor(() => expect(onConflict).toHaveBeenCalledWith(CONFLICT_MESSAGE));
  });

  it("approve says the team is continuing", async () => {
    const { submit } = setup("architecture");
    fireEvent.click(screen.getByRole("button", { name: "Approve design" }));
    expect(await screen.findByText("Answer sent. The team is continuing.")).toBeTruthy();
    expect(submit).toHaveBeenCalledWith("run-1", { action: "approve", call_id: "adk-call-4" });
  });

  it("shows the round and keeps send back while rounds are left", () => {
    setup("pr", undefined, { round: 2, max_rounds: 3, can_send_back: true });
    expect(screen.getByText("Round 2 of 3")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send back to Coding" })).toBeTruthy();
    expect(screen.queryByText(NO_ROUND_LEFT_MESSAGE)).toBeNull();
  });

  it("in the last round hides send back and says approve or reject", async () => {
    const { submit } = setup("pr", undefined, { round: 3, max_rounds: 3, can_send_back: false });
    expect(screen.getByText("Round 3 of 3")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send back to Coding" })).toBeNull();
    expect(screen.getByText(NO_ROUND_LEFT_MESSAGE)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approve and open PR" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reject" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getByText("Stop this run? Your comment will not be saved.")).toBeTruthy();
    expect(submit).not.toHaveBeenCalled();
  });

  it("architecture gate without a round left hides Send back too", () => {
    setup("architecture", undefined, { round: 2, max_rounds: 2, can_send_back: false });
    expect(screen.queryByRole("button", { name: "Send back to Architecture" })).toBeNull();
    expect(screen.getByRole("button", { name: "Approve design" })).toBeTruthy();
    expect(screen.getByText(NO_ROUND_LEFT_MESSAGE)).toBeTruthy();
  });

  it("an older backend without round fields keeps send back and shows no round", () => {
    setup("pr", undefined, { round: undefined, max_rounds: undefined, can_send_back: undefined });
    expect(screen.queryByText(/^Round /)).toBeNull();
    expect(screen.getByRole("button", { name: "Send back to Coding" })).toBeTruthy();
  });

  it("shows a 422 detail from the server in the error line", async () => {
    const detail = "No PR review round is left (3 of 3 used), so it cannot be sent back to Coding: approve or reject";
    const submit = vi.fn(async () => {
      throw new ApiError(422, detail);
    });
    setup("pr", submit);
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "More tests" } });
    fireEvent.click(screen.getByRole("button", { name: "Send back to Coding" }));
    const alert = await screen.findByText(detail);
    expect(alert.getAttribute("role")).toBe("alert");
  });
});

describe("gate round helpers", () => {
  it("asks before approving only when a comment is typed and a send-back is possible", () => {
    expect(approveNeedsConfirm({ can_send_back: true }, "change it")).toBe(true);
    expect(approveNeedsConfirm({}, "change it")).toBe(true);
    expect(approveNeedsConfirm({ can_send_back: true }, "   ")).toBe(false);
    expect(approveNeedsConfirm({ can_send_back: false }, "change it")).toBe(false);
  });

  it("treats a missing can_send_back as allowed", () => {
    expect(canSendBack({})).toBe(true);
    expect(canSendBack({ can_send_back: true })).toBe(true);
    expect(canSendBack({ can_send_back: false })).toBe(false);
  });
  it("labels the round only when both numbers are known", () => {
    expect(roundLabel({ round: 1, max_rounds: 3 })).toBe("Round 1 of 3");
    expect(roundLabel({ round: null, max_rounds: 3 })).toBeNull();
    expect(roundLabel({})).toBeNull();
  });
  it("says what happens after each answer", () => {
    expect(sentMessage("pr", "reject")).toBe("Rejected. The run stops.");
    expect(sentMessage("story", "reject")).toBe("Rejected. The run stops.");
    expect(sentMessage("pr", "send_back")).toBe("Sent back. It goes back to Coding with your comment.");
    expect(sentMessage("pr", "approve")).toBe("Answer sent. The team is continuing.");
  });
});
