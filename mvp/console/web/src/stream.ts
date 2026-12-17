// Stream items for the dashboard (DASHBOARD_SPEC.md, "Stream"). Pure logic, no React.
import { type RunDetail } from "./api";
import { agentLabel } from "./format";
import { humanise } from "./components/Timeline";

export type StreamItem =
  | { kind: "message"; key: string; ts: string; seq: number; agent: string | null; text: string }
  | { kind: "agent"; key: string; ts: string; seq: number; agent: string | null; title: string }
  | { kind: "tool"; key: string; ts: string; seq: number; agent: string | null; title: string; detail: string | null; status: string | null }
  | { kind: "tests"; key: string; ts: string; seq: number; agent: string | null; passed: number; failed: number; skipped: number; total: number | null; status: string }
  | { kind: "decision"; key: string; ts: string; seq: number; agent: string | null; title: string; detail: string | null }
  | { kind: "error"; key: string; ts: string; seq: number; agent: string | null; title: string; detail: string | null };

function time(ts: string): number {
  const t = Date.parse(ts);
  return Number.isNaN(t) ? 0 : t;
}

/** An agent start comes before anything else recorded at the same moment. */
function rank(it: StreamItem): number {
  return it.kind === "agent" ? 0 : 1;
}

/** Agent messages, agent starts, tool calls, test results, human decisions and errors, in order. */
export function buildStream(run: RunDetail | undefined | null): StreamItem[] {
  if (!run) return [];
  const items: StreamItem[] = [];
  (run.messages ?? []).forEach((m, i) => {
    if (!m.text?.trim()) return;
    items.push({ kind: "message", key: `m${i}`, ts: m.ts, seq: m.seq ?? 0, agent: m.agent, text: m.text });
  });
  for (const raw of run.timeline) {
    const t = humanise(raw);
    const base = { key: `t${t.seq}`, ts: t.ts, seq: t.seq, agent: t.agent };
    if (t.kind === "tool") {
      // run_tests results show as their own test line below.
      if (raw.title === "run_tests" && (run.tests_results?.length ?? 0) > 0) continue;
      items.push({ ...base, kind: "tool", title: t.title, detail: t.detail, status: t.status });
    } else if (t.kind === "decision") {
      items.push({ ...base, kind: "decision", title: t.title, detail: t.detail });
    } else if (t.kind === "error") {
      items.push({ ...base, kind: "error", title: t.title, detail: t.detail });
    } else if (t.kind === "agent" && t.status !== "done" && !/finished$/.test(t.title)) {
      items.push({ ...base, kind: "agent", title: t.title });
    }
  }
  (run.tests_results ?? []).forEach((r, i) => {
    items.push({
      kind: "tests",
      key: `r${i}`,
      ts: r.ts,
      seq: Number.MAX_SAFE_INTEGER,
      agent: r.agent,
      passed: r.passed ?? 0,
      failed: r.failed ?? 0,
      skipped: r.skipped ?? 0,
      total: r.total,
      status: r.status,
    });
  });
  return items
    .map((it, i) => ({ it, i }))
    .sort((a, b) => time(a.it.ts) - time(b.it.ts) || a.it.seq - b.it.seq || rank(a.it) - rank(b.it) || a.i - b.i)
    .map(({ it }) => it);
}

/** Pixels from the bottom that still count as "at the bottom". */
export const FOLLOW_SLACK = 48;

/** True when the list is scrolled to (or near) its end: new items keep it pinned there. */
export function isAtBottom(m: { scrollTop: number; scrollHeight: number; clientHeight: number }, slack = FOLLOW_SLACK): boolean {
  return m.scrollHeight - m.scrollTop - m.clientHeight <= slack;
}

/**
 * What to do when items change: follow (scroll to the end) when the user is following;
 * otherwise show the "New activity" button if anything was added.
 */
export function onNewItems(following: boolean, before: number, after: number): "scroll" | "notify" | "none" {
  if (after <= before) return following && after > 0 ? "scroll" : "none";
  return following ? "scroll" : "notify";
}

/** A model or service error in plain words; anything unknown is shown as it came. */
export function plainReason(detail: string | null | undefined): string {
  const d = (detail ?? "").trim();
  if (!d) return "The trail does not say why.";
  if (/\b503\b|UNAVAILABLE|overloaded/i.test(d)) return "The model was overloaded (503). Starting the task again usually works.";
  if (/\b429\b|RESOURCE_EXHAUSTED|quota|rate limit/i.test(d)) return "The model's rate limit was reached (429). Wait a minute and start the task again.";
  if (/\b(401|403)\b|PERMISSION_DENIED|UNAUTHENTICATED/i.test(d)) return `The model refused the credentials: ${d}`;
  return d;
}

/**
 * The run header's line when the console stopped driving a run (its last_error), in plain
 * words. The raw error stays available as the detail. An ADK error means the dev team
 * service refused or missed the answer, not the model: it gets its own sentence.
 */
export function driveErrorText(detail: string | null | undefined): string {
  const d = (detail ?? "").trim();
  if (!d) return "";
  if (/^ADK unreachable/i.test(d)) return "The dev team service could not be reached. Check that it is running, then try again.";
  if (/^ADK (answered|sent)/i.test(d)) return "The dev team service did not accept the answer. Try again, or check the dev team service.";
  return plainReason(d);
}

/**
 * Why a run stopped, for the card under the stream: "Run failed in Coding" plus the reason,
 * or the human rejection that ended it. Null while the run has not failed or stopped.
 */
export function failureCard(run: RunDetail | null | undefined): { title: string; reason: string } | null {
  if (!run || (run.status !== "failed" && run.status !== "stopped")) return null;
  const errors = run.timeline.filter((t) => t.kind === "error");
  const last = [...errors].reverse().find((e) => e.detail) ?? errors[errors.length - 1] ?? null;
  const rejected = [...(run.decisions ?? [])].reverse().find((d) => d.verdict === "rejected");
  if (!last && rejected) {
    const what = rejected.gate === "story" ? "story" : rejected.gate === "architecture" ? "design" : "pull request";
    return {
      title: `Run stopped: you rejected the ${what}`,
      reason: rejected.comment?.trim() ? `Your comment: ${rejected.comment.trim()}` : "No comment was given.",
    };
  }
  if (!last && !run.last_error) {
    return run.status === "stopped" ? { title: "Run stopped", reason: "The trail does not say why." } : null;
  }
  const agent = [...errors].reverse().find((e) => e.agent)?.agent ?? run.current_agent ?? null;
  return {
    title: `${run.status === "stopped" ? "Run stopped" : "Run failed"}${agent ? ` in ${agentLabel(agent)}` : ""}`,
    reason: last?.detail ? plainReason(last.detail) : driveErrorText(run.last_error) || plainReason(null),
  };
}
