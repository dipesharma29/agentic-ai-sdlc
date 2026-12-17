// Gate panel rules (SPEC.md gate endpoint + DESIGN.md "Gate panel"). Pure, so it is unit tested.
import type { Gate, GateAction, GateAnswer, GateKind, Story, StoryBody, StoryChoice, StoryDecision } from "./api";

export const SEND_BACK_MESSAGE = "Write what should change before sending back.";
export const EDIT_EMPTY_MESSAGE = "The edited story cannot be empty.";

export type GateValidation =
  | { ok: true; answer: GateAnswer }
  | { ok: false; field: "comment" | "edited_story" | "action"; message: string };

/** Actions a gate kind offers, in button order. */
export function gateActions(kind: GateKind): GateAction[] {
  if (kind === "story") return ["approve", "edit", "send_back", "reject"];
  return ["approve", "send_back", "reject"];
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
    case "decide":
      return { ok: false, field: "action", message: "Use buildStoryAnswer for per-story decisions." };
  }
}

export const ACTION_LABELS: Record<GateKind, Partial<Record<GateAction, string>>> = {
  story: { approve: "Approve", edit: "Edit and approve", send_back: "Send back", reject: "Reject" },
  architecture: { approve: "Approve design", send_back: "Send back to Architecture", reject: "Reject" },
  pr: { approve: "Approve and open PR", send_back: "Send back to Coding", reject: "Reject" },
};

/** Panel title of each gate. */
export const GATE_TITLE: Record<GateKind, string> = {
  story: "Story review: waiting for you",
  architecture: "Architecture review: waiting for you",
  pr: "PR review: waiting for you",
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

/**
 * Whether Approve must be confirmed before it is sent: a comment is typed and the gate can
 * still be sent back. A typed comment usually asks for a change, but Approve keeps it only
 * as feedback and goes ahead (opens the PR, or accepts the design). In the last round there
 * is no send-back, so a comment there is plainly feedback and nothing is asked.
 */
export function approveNeedsConfirm(gate: Pick<Gate, "can_send_back">, comment: string): boolean {
  return canSendBack(gate) && comment.trim() !== "";
}

/** The question asked before approving with a comment (see approveNeedsConfirm). */
export function approveConfirmText(kind: GateKind): string {
  return kind === "pr"
    ? "You wrote a comment. Approving opens the pull request now, and Coding will not see the comment: it is only saved as feedback. Send it back instead?"
    : "You wrote a comment. Approving accepts the design now, and Architecture will not revise it: the comment is only saved as feedback. Send it back instead?";
}

/** The one-line note that replaces the panel after an answer is accepted. */
export function sentMessage(kind: GateKind, action: GateAction): string {
  switch (action) {
    case "reject":
      return "Rejected. The run stops.";
    case "send_back":
      return kind === "pr"
        ? "Sent back. It goes back to Coding with your comment."
        : kind === "architecture"
          ? "Sent back. It goes back to Architecture with your comment."
          : "Sent back. It goes back to the agent with your comment.";
    default:
      return "Answer sent. The team is continuing.";
  }
}

/* ---------- Story review (several stories, one decision each) ---------- */

export const STORY_CHOICES: StoryChoice[] = ["approve", "edit", "send_back", "drop"];

/**
 * True for the single-story gate of older runs (tool submit_story). It takes approve, edit,
 * send_back and reject, not decide. A gate with no tool and no stories list (an older
 * backend) is one too.
 */
export function isLegacyStoryGate(gate: Pick<Gate, "kind" | "tool" | "story">): boolean {
  if (gate.kind !== "story") return false;
  if (gate.tool) return gate.tool !== "submit_stories";
  return !(gate.story?.stories && gate.story.stories.length > 0);
}

/** Choices offered on a story card. The old single-story gate has no Drop: Reject all does that. */
export function storyChoices(legacy: boolean, sendBack: boolean): StoryChoice[] {
  return STORY_CHOICES.filter((c) => (c !== "send_back" || sendBack) && (c !== "drop" || !legacy));
}

export const CHOICE_LABELS: Record<StoryChoice, string> = {
  approve: "Approve",
  edit: "Edit",
  send_back: "Send back",
  drop: "Drop",
};

export const STORY_SEND_BACK_MESSAGE = "Write what should change before sending this story back.";
export const ALL_DROPPED_MESSAGE = "Every story is dropped. To stop the run, use Reject all instead.";

/** The stories of a story gate. An older gate (one story, no list) becomes story S1. */
export function storiesOf(story: StoryBody | null | undefined): Story[] {
  if (!story) return [];
  if (story.stories && story.stories.length > 0) return story.stories;
  if (!story.user_story && (story.acceptance_criteria ?? []).length === 0 && !story.text) return [];
  return [
    {
      id: "S1",
      title: "",
      user_story: story.user_story || story.text,
      acceptance_criteria: story.acceptance_criteria ?? [],
      out_of_scope: story.out_of_scope ?? "",
      technical_notes: "",
      locked: false,
    },
  ];
}

/** Plain-language warnings for one story: "S2: 'endpoint'" -> "'endpoint'". */
export function warningsFor(id: string, warnings: string[] | undefined): string[] {
  const prefix = `${id}:`;
  return (warnings ?? []).filter((w) => w.startsWith(prefix)).map((w) => w.slice(prefix.length).trim());
}

/** Warnings that name no story of the gate. */
export function otherWarnings(stories: Story[], warnings: string[] | undefined): string[] {
  return (warnings ?? []).filter((w) => !stories.some((s) => w.startsWith(`${s.id}:`)));
}

export interface StoryDraft {
  choice: StoryChoice;
  comment: string;
  edited: string;
}

export function draftFor(story: Story): StoryDraft {
  return { choice: "approve", comment: "", edited: story.user_story };
}

export interface StoryTally {
  approved: number;
  sentBack: number;
  dropped: number;
  edited: number;
}

/** Counts for the summary line. Locked stories count as approved; an edit is an approval. */
export function tallyStories(stories: Story[], drafts: Record<string, StoryDraft>): StoryTally {
  const t: StoryTally = { approved: 0, sentBack: 0, dropped: 0, edited: 0 };
  for (const s of stories) {
    if (s.locked) {
      t.approved += 1;
      continue;
    }
    const c = drafts[s.id]?.choice ?? "approve";
    if (c === "send_back") t.sentBack += 1;
    else if (c === "drop") t.dropped += 1;
    else {
      t.approved += 1;
      if (c === "edit") t.edited += 1;
    }
  }
  return t;
}

/** "3 approved, 1 sent back, 0 dropped". */
export function tallyLine(t: StoryTally): string {
  return `${t.approved} approved, ${t.sentBack} sent back, ${t.dropped} dropped`;
}

/** True when nothing would be approved or revised: Submit is off, Reject all is the way out. */
export function allDropped(t: StoryTally): boolean {
  return t.approved === 0 && t.sentBack === 0;
}

export type StoryFieldError = { field: "comment" | "edited"; message: string };

export type StoryValidation =
  | { ok: true; answer: GateAnswer }
  | { ok: false; errors: Record<string, StoryFieldError>; message: string | null };

/**
 * Validate the per-story decisions and build the "decide" body.
 * - send_back needs that story's comment, and a round left
 * - edit needs non-empty text
 * - locked stories send no decision
 * - every story dropped is refused (use reject instead)
 */
export function buildStoryAnswer(
  stories: Story[],
  drafts: Record<string, StoryDraft>,
  input: { comment?: string; callId?: string; canSendBack?: boolean; legacy?: boolean },
): StoryValidation {
  const errors: Record<string, StoryFieldError> = {};
  const decisions: StoryDecision[] = [];
  for (const s of stories) {
    if (s.locked) continue;
    const d = drafts[s.id] ?? draftFor(s);
    const comment = d.comment.trim();
    let choice = d.choice;
    if (choice === "send_back" && input.canSendBack === false) choice = "approve";
    if (choice === "send_back" && !comment) {
      errors[s.id] = { field: "comment", message: STORY_SEND_BACK_MESSAGE };
      continue;
    }
    const edited = d.edited.trim();
    if (choice === "edit" && !edited) {
      errors[s.id] = { field: "edited", message: EDIT_EMPTY_MESSAGE };
      continue;
    }
    decisions.push({ id: s.id, decision: choice, comment, edited: choice === "edit" ? edited : "" });
  }
  if (Object.keys(errors).length > 0) return { ok: false, errors, message: null };
  if (allDropped(tallyStories(stories, drafts))) return { ok: false, errors, message: ALL_DROPPED_MESSAGE };
  const comment = (input.comment ?? "").trim();
  const answer: GateAnswer = input.legacy ? legacyAnswer(decisions[0], comment) : { action: "decide", decisions, comment };
  if (input.callId) answer.call_id = input.callId;
  return { ok: true, answer };
}

/** The old single-story gate's answer for the S1 decision: approve, edit, send_back or reject. */
function legacyAnswer(d: StoryDecision | undefined, setComment: string): GateAnswer {
  const comment = [d?.comment ?? "", setComment].filter(Boolean).join("\n\n");
  switch (d?.decision ?? "approve") {
    case "edit":
      return comment ? { action: "edit", edited_story: d!.edited, comment } : { action: "edit", edited_story: d!.edited };
    case "send_back":
      return { action: "send_back", comment };
    case "drop":
      return { action: "reject" };
    default:
      return comment ? { action: "approve", comment } : { action: "approve" };
  }
}

/** The note that replaces the story panel once the decisions are accepted. */
export function storySentMessage(t: StoryTally): string {
  if (t.sentBack > 0) {
    const what = t.sentBack === 1 ? "The story you sent back goes" : `The ${t.sentBack} stories you sent back go`;
    return `Decisions sent. ${what} back to the agent with your comments.`;
  }
  return "Decisions sent. The team is continuing.";
}
