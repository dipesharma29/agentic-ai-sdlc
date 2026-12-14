import { useEffect, useId } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type GateKind } from "../api";
import { useResource } from "../hooks";
import { Dash, Empty, ErrorBox, FeedbackBadge, PageHeader, SkeletonRows, Time } from "../components/ui";
import { shortId } from "../format";

const COLS = 6;

export default function FeedbackPage() {
  const id = useId();
  const [params, setParams] = useSearchParams();
  const raw = params.get("gate");
  const gate: GateKind | undefined = raw === "story" || raw === "pr" ? raw : undefined;
  useEffect(() => {
    document.title = "Feedback - AI DLC";
  }, []);
  const res = useResource(() => api.feedback(gate), [gate], true, 5000);

  const setGate = (v: string) => {
    const next = new URLSearchParams(params);
    if (v === "story" || v === "pr") next.set("gate", v);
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
              <option value="story">Story review</option>
              <option value="pr">PR review</option>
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
                <col style={{ width: 120 }} />
                <col style={{ width: 120 }} />
                <col />
                <col style={{ width: 240 }} />
                <col className="col-opt" style={{ width: 200 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Review</th>
                  <th scope="col">Verdict</th>
                  <th scope="col">Comment</th>
                  <th scope="col">Run</th>
                  <th scope="col" className="col-opt">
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
                      <td>{d.stage === "story" ? "Story review" : d.stage === "pr" ? "PR review" : d.stage}</td>
                      <td>
                        <FeedbackBadge decision={d.decision} />
                      </td>
                      <td className="wrap" title={d.comment ?? undefined}>
                        {d.comment ? <span style={{ whiteSpace: "pre-wrap" }}>{d.comment}</span> : <Dash />}
                      </td>
                      <RunCell sessionId={d.session_id ?? null} task={d.task ?? ""} runId={d.run_id} />
                      <td className="col-opt mono" style={{ fontSize: "var(--text-sm)" }} title={d.repo ?? undefined}>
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
