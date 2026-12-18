// Status badge mapping (DESIGN.md "Status badge").
import type { RunStatus, StoryVerdict } from "./api";

export type BadgeFamily = "accent" | "warning" | "success" | "neutral" | "stopped" | "danger";

export interface BadgeSpec {
  label: string;
  family: BadgeFamily;
}

const RUN: Record<RunStatus, BadgeSpec> = {
  running: { label: "Running", family: "accent" },
  waiting_story: { label: "Needs you: story", family: "warning" },
  waiting_design: { label: "Needs you: architecture", family: "warning" },
  waiting_pr: { label: "Needs you: PR", family: "warning" },
  pr_opened: { label: "PR opened", family: "success" },
  committed: { label: "Committed", family: "success" },
  finished: { label: "Finished", family: "neutral" },
  stopped: { label: "Stopped", family: "stopped" },
  failed: { label: "Failed", family: "danger" },
  expired: { label: "Gate expired", family: "stopped" },
};

const VERDICT: Record<StoryVerdict, BadgeSpec> = {
  approved: { label: "Approved", family: "success" },
  approved_edited: { label: "Approved, edited", family: "success" },
  sent_back: { label: "Sent back", family: "warning" },
  rejected: { label: "Rejected", family: "danger" },
  pending: { label: "Pending", family: "neutral" },
};

/** Per-story decisions, in the console's words or the answer's words. */
const STORY_DECISION: Record<string, BadgeSpec> = {
  approve: VERDICT.approved,
  edit: VERDICT.approved_edited,
  edited: VERDICT.approved_edited,
  send_back: VERDICT.sent_back,
  changes_requested: VERDICT.sent_back,
  drop: { label: "Dropped", family: "neutral" },
  dropped: { label: "Dropped", family: "neutral" },
};

const FEEDBACK: Record<string, BadgeSpec> = {
  approved: { label: "Approved", family: "success" },
  changes_requested: { label: "Sent back", family: "warning" },
  rejected: { label: "Rejected", family: "danger" },
};

function humanise(s: string): string {
  const t = s.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function runBadge(status: string): BadgeSpec {
  return RUN[status as RunStatus] ?? { label: humanise(status || "unknown"), family: "neutral" };
}

export function verdictBadge(verdict: string): BadgeSpec {
  return (
    VERDICT[verdict as StoryVerdict] ?? STORY_DECISION[verdict] ?? { label: humanise(verdict || "unknown"), family: "neutral" }
  );
}

export function feedbackBadge(decision: string): BadgeSpec {
  return FEEDBACK[decision] ?? { label: humanise(decision || "unknown"), family: "neutral" };
}

export function needsHuman(status: string): boolean {
  return status === "waiting_story" || status === "waiting_design" || status === "waiting_pr";
}

export function isActive(status: string): boolean {
  return status === "running" || needsHuman(status);
}
