import { useEffect, useId, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type FeedbackDecision, type GateKind } from "../api";
import { useResource } from "../hooks";
import { Dash, Empty, ErrorBox, FeedbackBadge, PageHeader, SkeletonRows, Time } from "../components/ui";
import { shortId } from "../format";

const COLS = 7;

const GATES: GateKind[] = ["story", "architecture", "pr"];
const GATE_NAME: Record<string, string> = { story: "Story review", architecture: "Architecture review", pr: "PR review" };

function isGate(v: string | null): v is GateKind {
  return v != null && (GATES as string[]).includes(v);
}

export default function FeedbackPage() {
  const id = useId();
  const [params, setParams] = useSearchParams();
  const raw = params.get("gate");
  const gate: GateKind | undefined = isGate(raw) ? raw : undefined;
  useEffect(() => {
    document.title = "Feedback - AI DLC";
  }, []);
  const res = useResource(() => api.feedback(gate), [gate], true, 5000);

  const setGate = (v: string) => {
    const next = new URLSearchParams(params);
    if (isGate(v)) next.set("gate", v);
    else next.delete("gate");
    setParams(next, { replace: true });
  };

  return (
    <>
      <PageHeader
        title="Feedback"
        sub="Every decision made at a review, as saved in the feedback store."
        actions={
          <label htmlFor={`${id}-gate`} className="filters" style={{ marginBottom: 0 }}>
            Review
            <select id={`${id}-gate`} className="select" value={gate ?? "all"} onChange={(e) => setGate(e.target.value)}>
              <option value="all">All reviews</option>
              {GATES.map((g) => (
                <option key={g} value={g}>
                  {GATE_NAME[g]}
                </option>
              ))}
            </select>
          </label>
        }
      />
      {res.error && !res.data ? (
        <ErrorBox title="Could not load feedback" error={res.error} onRetry={() => void res.reload()} />
      ) : (
        <div className="table-wrap">
          <div className="table-scroll">
            <table className="data" aria-busy={!res.data ? true : undefined}>
              <caption className="sr-only">Review decisions, newest first</caption>
              <colgroup>
                <col style={{ width: 128 }} />
                <col style={{ width: 176 }} />
                <col style={{ width: 120 }} />
                {/* Comment is the fluid, widest column; Repo is optional and yields below 1440px */}
                <col />
                <col style={{ width: 200 }} />
                <col style={{ width: 168 }} />
                <col className="col-opt col-xl" style={{ width: 176 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Review</th>
                  <th scope="col">Verdict</th>
                  <th scope="col">Comment</th>
                  <th scope="col">Run</th>
                  <th scope="col">Lesson</th>
                  <th scope="col" className="col-opt col-xl">
                    Repo
                  </th>
                </tr>
              </thead>
              <tbody>
                {!res.data ? (
                  <SkeletonRows cols={COLS} />
                ) : res.data.length === 0 ? (
                  <tr>
                    <td colSpan={COLS} style={{ height: "auto", whiteSpace: "normal" }}>
                      <Empty
                        inTable
                        sentence="No decisions recorded yet."
                        next={gate ? "Try All reviews, or answer a review in a run." : "Decisions appear when you answer a review in a run."}
                      />
                    </td>
                  </tr>
                ) : (
                  res.data.map((d) => (
                    <tr key={d.id}>
                      <td>
                        <Time value={d.created_at} />
                      </td>
                      <td>{GATE_NAME[d.stage] ?? d.stage}</td>
                      <td>
                        <FeedbackBadge decision={d.decision} />
                      </td>
                      <td className="wrap" title={d.comment ?? undefined}>
                        {storyRef(d.story) ? <span className="mono fb-story">{storyRef(d.story)}</span> : null}
                        {d.comment ? <span style={{ whiteSpace: "pre-wrap" }}>{d.comment}</span> : <Dash />}
                      </td>
                      <RunCell sessionId={d.session_id ?? null} task={d.task ?? ""} runId={d.run_id} />
                      <LessonCell decision={d} onChanged={() => void res.reload()} />
                      <td className="col-opt col-xl mono" style={{ fontSize: "var(--text-sm)" }} title={d.repo ?? undefined}>
                        {d.repo ?? <Dash />}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}

export const NEVER_A_LESSON = "Approvals and decisions without a comment are never given to later runs.";

/**
 * Whether later runs read this decision as a lesson, and the switch to change it. Only a
 * send-back or rejection with a comment can be one; the switch keeps a test comment out.
 */
function LessonCell({ decision, onChanged }: { decision: FeedbackDecision; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (decision.used_as_lesson === undefined) {
    return (
      <td>
        <Dash />
      </td>
    );
  }
  const correction = decision.decision !== "approved" && Boolean((decision.comment ?? "").trim());
  if (!correction) {
    return (
      <td className="muted" title={NEVER_A_LESSON}>
        Never
      </td>
    );
  }
  const on = decision.lesson !== false;
  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.setLesson(decision.id, !on);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <td className="wrap">
      <span>{on ? "Used" : "Off"}</span>{" "}
      <button
        type="button"
        className="btn btn-sm"
        aria-pressed={on}
        aria-label={`Use as a lesson: ${(decision.comment ?? "").slice(0, 60)}`}
        disabled={busy}
        onClick={() => void toggle()}
      >
        {on ? "Turn off" : "Turn on"}
      </button>
      {error ? (
        <span role="alert" style={{ display: "block", color: "var(--danger-text)" }}>
          {error}
        </span>
      ) : null}
    </td>
  );
}

/** The story id a story-review row is about ("S2: title ..." -> "S2"), if any. */
export function storyRef(story: string | null | undefined): string | null {
  return /^(S\d+):/.exec(story ?? "")?.[1] ?? null;
}

/**
 * The console run a decision belongs to. Links to the session (the console's run id), never
 * to run_id: that is the ADK invocation id and has no run page.
 */
function RunCell({ sessionId, task, runId }: { sessionId: string | null; task: string; runId: string | null }) {
  if (!sessionId) {
    return (
      <td className="mono" style={{ fontSize: "var(--text-sm)" }} title={runId ?? undefined}>
        {runId ? shortId(runId) : <Dash />}
      </td>
    );
  }
  const label = task.trim();
  return (
    <td className="wrap" title={label ? `${label}\n${sessionId}` : sessionId}>
      <Link
        className={label ? "clamp-2" : "mono"}
        style={label ? undefined : { fontSize: "var(--text-sm)" }}
        to={`/runs/${encodeURIComponent(sessionId)}`}
      >
        {label || shortId(sessionId)}
      </Link>
    </td>
  );
}
