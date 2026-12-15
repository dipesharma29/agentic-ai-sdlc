import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type RunDetail, type RunSummary, type TeamGraph as TeamGraphData } from "../api";
import { useShared } from "../App";
import { useResource } from "../hooks";
import { isActive, runBadge } from "../status";
import { FALLBACK_GRAPH, layoutGraph } from "../graph";
import { buildStream, failureCard } from "../stream";
import { shortId } from "../format";
import { TeamGraph } from "../components/TeamGraph";
import { NodeDrawer } from "../components/NodeDrawer";
import { Stream, gateCardTitle, gateSummary } from "../components/Stream";
import { TokenPanel } from "../components/TokenPanel";
import { ReplayBar, useReplay } from "../components/ReplayBar";
import { Stepper } from "../components/Stepper";
import { Empty, ErrorBox, StatusBadge } from "../components/ui";

/** The run the dashboard shows: the one in the URL, else the newest. */
export function pickRun(pinned: string | null, runs: RunSummary[] | undefined): string | null {
  if (pinned) return pinned;
  if (!runs || runs.length === 0) return null;
  let best = runs[0];
  for (const r of runs) {
    if ((r.started_at ?? "") > (best.started_at ?? "")) best = r;
  }
  return best.id;
}

function truncate(s: string, n: number): string {
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
}

export default function DashboardPage() {
  const { runs, health } = useShared();
  const [params, setParams] = useSearchParams();
  const pinned = params.get("run");
  const runId = pickRun(pinned, runs.data);

  useEffect(() => {
    document.title = "Dashboard - AI DLC";
  }, []);

  const run = useResource<RunDetail | null>(
    () => (runId ? api.run(runId) : Promise.resolve(null)),
    [runId],
    (d) => d === undefined || (d != null && isActive(d.status)),
  );
  const graphRes = useResource(() => api.graph(), [], false);
  // The first /api/graph walks the team (seconds on a cold server): draw the built-in copy
  // straight away and swap in the server's quietly when it lands.
  const graph: TeamGraphData = graphRes.data ?? FALLBACK_GRAPH;
  const provisional = !graphRes.data && !graphRes.error;

  const liveRun = run.data ?? null;
  const isLive = liveRun ? isActive(liveRun.status) : false;
  const replay = useReplay(liveRun && !isLive ? liveRun.id : null, liveRun?.max_seq ?? 0);
  const replaying = replay.seq != null;
  const shown: RunDetail | null = replaying && replay.data ? replay.data : liveRun;

  /* drawer */
  const [open, setOpen] = useState<string | null>(null);
  const returnTo = useRef<HTMLElement | null>(null);
  const onOpen = useCallback((id: string, el: HTMLElement | null) => {
    returnTo.current = el;
    setOpen(id);
  }, []);
  const closeDrawer = useCallback(() => {
    setOpen(null);
    const el = returnTo.current;
    if (el && el.isConnected) el.focus();
  }, []);
  useEffect(() => {
    setOpen(null);
  }, [runId]);

  const [notice, setNotice] = useState<string | null>(null);
  const reload = () => {
    void run.reload();
    void runs.reload();
  };

  const items = useMemo(() => buildStream(shown), [shown]);
  const gateNodeId = useMemo(() => {
    if (!shown?.gate) return null;
    return layoutGraph(graph).gates.find((g) => g.gate === shown.gate!.kind)?.id ?? null;
  }, [graph, shown?.gate]);

  const adkDown = health.data?.adk === "down";

  const gateCard =
    shown?.gate && !replaying ? (
      <section className="gate-card" aria-label="Needs you">
        <h2 className="gate-card-title">{gateCardTitle(shown.gate)}</h2>
        <p className="gate-card-sum" title={gateSummary(shown.gate)}>
          {gateSummary(shown.gate)}
        </p>
        <div className="gate-card-row">
          <button
            type="button"
            className="btn btn-primary"
            disabled={!gateNodeId}
            onClick={(e) => gateNodeId && onOpen(gateNodeId, e.currentTarget)}
          >
            Answer
          </button>
          <Link className="gate-card-link" to={`/runs/${encodeURIComponent(shown.id)}`}>
            Open on the run page
          </Link>
        </div>
      </section>
    ) : null;

  const failure = failureCard(shown);
  const failCard = failure ? (
    <section className="gate-card fail-card" aria-label="Run stopped">
      <h2 className="gate-card-title">{failure.title}</h2>
      <p className="gate-card-sum" title={failure.reason}>
        {failure.reason}
      </p>
      <div className="gate-card-row">
        <Link className="gate-card-link" to={`/runs/${encodeURIComponent(shown!.id)}`}>
          Open on the run page
        </Link>
      </div>
    </section>
  ) : null;

  return (
    <div className={`dash${open ? " has-drawer" : ""}`}>
      <h1 className="sr-only">Dashboard</h1>

      <section className="dash-left" aria-label="Run and activity">
        <RunPicker runs={runs.data} pinned={pinned} current={runId} onPick={(id) => {
          const next = new URLSearchParams(params);
          if (id) next.set("run", id);
          else next.delete("run");
          setParams(next, { replace: true });
        }} />
        {adkDown ? (
          <p className="dash-warn" role="status">
            The dev team service is not reachable. The trail is still shown; answers and new runs wait for it.
          </p>
        ) : null}
        {notice ? (
          <p className="dash-warn" role="status">
            {notice}
          </p>
        ) : null}
        <Stream
          items={items}
          resetKey={runId ?? ""}
          announce={!replaying}
          empty={
            runs.data && runs.data.length === 0 ? (
              <Empty sentence="No runs yet." next="Describe a task below and press Ctrl+Enter." />
            ) : liveRun && items.length === 0 ? (
              <Empty sentence="Nothing has happened yet." next="Activity appears here as the team works." />
            ) : !liveRun && (run.loading || runs.loading) ? (
              <p className="note" style={{ padding: 12 }}>
                Loading activity…
              </p>
            ) : null
          }
        />
        {/* pinned between the stream and the prompt box: never scrolls away */}
        {gateCard ?? failCard}
        <PromptBox
          onStarted={(id) => {
            const next = new URLSearchParams(params);
            next.set("run", id);
            setParams(next);
            void runs.reload();
          }}
        />
      </section>

      <section className="dash-centre" aria-label="Team">
        <RunHead run={shown} replaySeq={replay.seq} maxSeq={liveRun?.max_seq ?? null} />
        <div className="dash-stepper">
          <Stepper stages={shown?.stages} />
        </div>
        <div className="dash-graph">
          {run.error && !run.data ? (
            <div style={{ padding: 16 }}>
              <ErrorBox title="Could not load this run" error={run.error} onRetry={() => void run.reload()} />
            </div>
          ) : (
            <TeamGraph graph={graph} run={shown} onOpen={onOpen} provisional={provisional} />
          )}
        </div>
        {liveRun && !isLive ? <ReplayBar replay={replay} maxSeq={liveRun.max_seq} /> : null}
        {run.error && run.data ? (
          <p className="note" role="status">
            Live updates paused: {run.error.message} Retrying…
          </p>
        ) : null}
      </section>

      <section className="dash-right" aria-label="Tokens and cost">
        <h2 className="dash-h">Tokens and cost</h2>
        <TokenPanel run={shown} graph={graph} />
      </section>

      {open ? (
        <NodeDrawer
          nodeId={open}
          graph={graph}
          run={shown}
          replaying={replaying}
          adkDown={adkDown}
          onClose={closeDrawer}
          onAnswered={() => {
            reload();
          }}
          onConflict={(m) => {
            setNotice(m);
            setTimeout(() => setNotice(null), 6000);
            closeDrawer();
            reload();
          }}
        />
      ) : null}
    </div>
  );
}

function RunHead({ run, replaySeq, maxSeq }: { run: RunDetail | null; replaySeq: number | null; maxSeq: number | null }) {
  if (!run) {
    return (
      <div className="dash-run">
        <p className="dash-task muted">No run selected</p>
      </div>
    );
  }
  const replaying = replaySeq != null;
  return (
    <div className="dash-run">
      {/* a replayed run is not live: a neutral badge, never the accent "Running" */}
      {replaying ? <span className="badge badge-neutral">Replay</span> : <StatusBadge status={run.status} />}
      <p className="dash-task" title={run.task}>
        {run.task || "Untitled run"}
      </p>
      {replaySeq != null ? (
        <span className="dash-replaying">
          Step {replaySeq}
          {maxSeq ? ` of ${maxSeq}` : ""}
        </span>
      ) : null}
      {/* announced live only; during a replay the bar announces on pause or scrub */}
      <p className="sr-only" role="status">
        {replaying ? "" : `Status: ${runBadge(run.status).label}`}
      </p>
    </div>
  );
}

function RunPicker({
  runs,
  pinned,
  current,
  onPick,
}: {
  runs: RunSummary[] | undefined;
  pinned: string | null;
  current: string | null;
  onPick: (id: string | null) => void;
}) {
  const id = useId();
  const list = runs ?? [];
  const pinnedMissing = pinned != null && runs != null && !list.some((r) => r.id === pinned);
  return (
    <div className="dash-picker">
      <label className="label" htmlFor={`${id}-run`}>
        Run
      </label>
      <select
        id={`${id}-run`}
        className="select"
        value={pinned ?? ""}
        onChange={(e) => onPick(e.target.value || null)}
        disabled={!runs}
      >
        <option value="">{current && !pinned ? "Newest run (follows new runs)" : "Newest run"}</option>
        {pinnedMissing ? <option value={pinned}>{shortId(pinned)}</option> : null}
        {list.map((r) => (
          <option key={r.id} value={r.id}>
            {runBadge(r.status).label}: {truncate(r.task || "Untitled run", 48)}
          </option>
        ))}
      </select>
    </div>
  );
}

function PromptBox({ onStarted }: { onStarted: (id: string) => void }) {
  const [task, setTask] = useState("");
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState<string | null>(null);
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
      onStarted(res.id);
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
    <form className="dash-prompt field" onSubmit={submit} noValidate>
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
