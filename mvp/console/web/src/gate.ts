// Gate panel rules (SPEC.md gate endpoint + DESIGN.md "Gate panel"). Pure, so it is unit tested.
import type { Gate, GateAction, GateAnswer, GateKind } from "./api";

export const SEND_BACK_MESSAGE = "Write what should change before sending back.";
export const EDIT_EMPTY_MESSAGE = "The edited story cannot be empty.";

export type GateValidation =
  | { ok: true; answer: GateAnswer }
  | { ok: false; field: "comment" | "edited_story" | "action"; message: string };

/** Actions a gate kind offers, in button order. */
export function gateActions(kind: GateKind): GateAction[] {
  return kind === "story" ? ["approve", "edit", "send_back", "reject"] : ["approve", "send_back", "reject"];
}

/** Reject is two-step: the first click only asks to confirm. */
export function needsConfirm(action: GateAction): boolean {
  return action === "reject";
}

/**
 * Validate an answer and build the request body.
 * - send_back needs a non-empty comment
 * - edit (story gate only) needs non-empty edited text
 * - reject sends no comment (a comment would turn it into a send back on the server)
 * - approve may carry the optional comment as feedback
 */
export function buildGateAnswer(
  kind: GateKind,
  action: GateAction,
  input: { comment?: string; editedStory?: string; callId?: string },
): GateValidation {
  const comment = (input.comment ?? "").trim();
  const withCall = (a: GateAnswer): GateAnswer => (input.callId ? { ...a, call_id: input.callId } : a);
  if (!gateActions(kind).includes(action)) {
    return { ok: false, field: "action", message: "Editing is only possible at the story review." };
  }
  switch (action) {
    case "send_back":
      if (!comment) return { ok: false, field: "comment", message: SEND_BACK_MESSAGE };
      return { ok: true, answer: withCall({ action, comment }) };
    case "edit": {
      const edited = (input.editedStory ?? "").trim();
      if (!edited) return { ok: false, field: "edited_story", message: EDIT_EMPTY_MESSAGE };
      return { ok: true, answer: withCall(comment ? { action, edited_story: edited, comment } : { action, edited_story: edited }) };
    }
    case "reject":
      return { ok: true, answer: withCall({ action }) };
    case "approve":
      return { ok: true, answer: withCall(comment ? { action, comment } : { action }) };
  }
}

export const ACTION_LABELS: Record<GateKind, Partial<Record<GateAction, string>>> = {
  story: { approve: "Approve", edit: "Edit and approve", send_back: "Send back", reject: "Reject" },
  pr: { approve: "Approve and open PR", send_back: "Send back to Coding", reject: "Reject" },
};

/** Whether the gate may be sent back. A missing field (older backend) allows it. */
export function canSendBack(gate: Pick<Gate, "can_send_back">): boolean {
  return gate.can_send_back !== false;
}

/** "Round 2 of 3", or null when the backend does not know the round. */
export function roundLabel(gate: Pick<Gate, "round" | "max_rounds">): string | null {
  const { round, max_rounds } = gate;
  if (typeof round !== "number" || typeof max_rounds !== "number") return null;
  return `Round ${round} of ${max_rounds}`;
}

export const NO_ROUND_LEFT_MESSAGE = "No revision round is left, so this cannot be sent back. Approve or reject.";

/** The one-line note that replaces the panel after an answer is accepted. */
export function sentMessage(kind: GateKind, action: GateAction): string {
  switch (action) {
    case "reject":
      return "Rejected. The run stops.";
    case "send_back":
      return kind === "pr"
        ? "Sent back. It goes back to Coding with your comment."
        : "Sent back. It goes back to the agent with your comment.";
    default:
      return "Answer sent. The team is continuing.";
  }
}
