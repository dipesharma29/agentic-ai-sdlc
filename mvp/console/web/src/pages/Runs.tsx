import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type RunSummary } from "../api";
import { useShared } from "../App";
import { Dash, Empty, ErrorBox, PageHeader, SkeletonRows, StatusBadge, Time } from "../components/ui";
import { agentLabel, costLabel, formatDuration, formatInt, formatTokens, liveDuration, prLabel } from "../format";
import { isActive, needsHuman } from "../status";
import { driveErrorText } from "../stream";

export default function RunsPage() {
  const { runs, health } = useShared();
  useEffect(() => {
    document.title = "Runs - AI DLC";
  }, []);
  const h = health.data;
  return (
    <>
      <PageHeader title="Runs" />
      <NewTask onStarted={() => void runs.reload()} />
      {h && h.adk === "down" ? (
        <div className="warn-box" role="status">
          The dev team service is not reachable at <code>{h.adk_url}</code>. Runs from the audit trail are still shown.
        </div>
      ) : null}
      <RunsTable runs={runs.data} loading={runs.loading} error={runs.error} onRetry={() => void runs.reload()} />
    </>
  );
}

function NewTask({ onStarted }: { onStarted: () => void }) {
  const [task, setTask] = useState("");
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();
  const id = useId();
  const ref = useRef<HTMLTextAreaElement>(null);

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    if (posting) return;
    if (!task.trim()) {
      setError("Describe the task before starting a run.");
      ref.current?.focus();
      return;
    }
    setPosting(true);
    setError(null);
    try {
      const res = await api.startRun(task.trim());
      setTask("");
      onStarted();
      navigate(`/runs/${encodeURIComponent(res.id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setPosting(false);
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      void submit();
    }
  };

  return (
    <form className="new-task field" onSubmit={submit} noValidate>
      <label className="label" htmlFor={`${id}-task`}>
        New task
      </label>
      <textarea
        id={`${id}-task`}
        ref={ref}
        className="textarea"
        rows={3}
        name="task"
        autoComplete="off"
        placeholder="Describe the change, e.g. Add a contact page…"
        value={task}
        onChange={(e) => {
          setTask(e.target.value);
          if (error) setError(null);
        }}
        onKeyDown={onKey}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-err` : `${id}-hint`}
      />
      {error ? (
        <p id={`${id}-err`} className="field-error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="row">
        <span id={`${id}-hint`} className="helper">
          <kbd>Ctrl</kbd>+<kbd>Enter</kbd> to start
        </span>
        <button type="submit" className="btn btn-primary" disabled={posting} style={{ minWidth: 96 }}>
          {posting ? "Starting…" : "Start run"}
        </button>
      </div>
    </form>
  );
}

const COLS = 9;

export function RunsTable({
  runs,
  loading,
  error,
  onRetry,
}: {
  runs: RunSummary[] | undefined;
  loading: boolean;
  error: Error | null;
  onRetry: () => void;
}) {
  if (error && !runs) return <ErrorBox title="Could not load runs" error={error} onRetry={onRetry} />;
  const now = new Date();
  return (
    <div className="table-wrap">
      <div className="table-scroll">
        <table className="data" aria-busy={loading && !runs ? true : undefined}>
          <caption className="sr-only">Runs, newest first</caption>
          <colgroup>
            <col style={{ width: 180 }} />
            <col />
            <col className="col-opt col-md" style={{ width: 184 }} />
            <col style={{ width: 80 }} />
            <col className="col-opt col-xl" style={{ width: 96 }} />
            <col style={{ width: 96 }} />
            <col style={{ width: 128 }} />
            <col className="col-opt col-md" style={{ width: 88 }} />
            <col style={{ width: 80 }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Status</th>
              <th scope="col">Task</th>
              <th scope="col" className="col-opt col-md">
                Stage
              </th>
              <th scope="col" className="num">
                Tests
              </th>
              <th scope="col" className="num col-opt col-xl">
                Tokens
              </th>
              <th scope="col" className="num">
                Cost (est.)
              </th>
              <th scope="col">Started</th>
              <th scope="col" className="num col-opt col-md">
                Duration
              </th>
              <th scope="col">PR</th>
            </tr>
          </thead>
          <tbody>
            {!runs ? (
              <SkeletonRows cols={COLS} />
            ) : runs.length === 0 ? (
              <tr>
                <td colSpan={COLS} style={{ height: "auto", whiteSpace: "normal" }}>
                  <Empty inTable sentence="No runs yet." next="Describe a task above and press Ctrl+Enter." />
                </td>
              </tr>
            ) : (
              runs.map((r) => <RunRow key={r.id} run={r} now={now} />)
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Stage column for a run waiting on a person: the gate, matching the stepper labels. */
export function gateStageLabel(status: string): string {
  if (status === "waiting_pr") return "PR review (you)";
  if (status === "waiting_design") return "Architecture review (you)";
  return "Story review (you)";
}

function RunRow({ run: r, now }: { run: RunSummary; now: Date }) {
  const tokens = (r.tokens?.prompt ?? 0) + (r.tokens?.output ?? 0);
  const cost = costLabel(r.cost_usd, tokens, r.priced);
  const dur = liveDuration(r.started_at, r.duration_ms, isActive(r.status) && !r.ended_at, now);
  const human = needsHuman(r.status);
  return (
    <tr className={human ? "human" : undefined}>
      <td>
        <StatusBadge status={r.status} />
      </td>
      <td className="wrap task-cell" title={r.task}>
        <Link className="row-link clamp-2" to={`/runs/${encodeURIComponent(r.id)}`}>
          {r.task || "Untitled run"}
        </Link>
        {r.last_error ? (
          <span className="row-error" title={r.last_error}>
            {driveErrorText(r.last_error)}
          </span>
        ) : null}
      </td>
      <td className="col-opt col-md" title={human ? undefined : (r.current_agent ?? undefined)}>
        {human ? (
          <span className="human-text">{gateStageLabel(r.status)}</span>
        ) : r.current_agent ? (
          agentLabel(r.current_agent)
        ) : (
          <Dash />
        )}
      </td>
      <td className="num">
        {r.tests ? (
          <span title={`${r.tests.passed} passed, ${r.tests.failed} failed, ${r.tests.total} total`}>
            <span className={r.tests.failed > 0 ? "danger-num" : undefined}>
              {r.tests.passed}/{r.tests.total}
            </span>
          </span>
        ) : (
          <Dash />
        )}
      </td>
      <td className="num col-opt col-xl" title={formatInt(tokens)}>
        {tokens > 0 ? formatTokens(tokens) : <Dash />}
      </td>
      <td className="num" title={cost.title}>
        {tokens > 0 || r.cost_usd > 0 ? cost.text : <Dash />}
      </td>
      <td>
        <Time value={r.started_at} now={now} />
      </td>
      <td className="num col-opt col-md">{dur != null ? formatDuration(dur) : <Dash />}</td>
      <td>
        {r.pr_url ? (
          <a href={r.pr_url} target="_blank" rel="noreferrer">
            {prLabel(r.pr_url)}
          </a>
        ) : (
          <Dash />
        )}
      </td>
    </tr>
  );
}
