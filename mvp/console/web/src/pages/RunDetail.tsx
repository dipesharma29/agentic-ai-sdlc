import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError, api, latestTestResult, type RunDetail } from "../api";
import { useShared } from "../App";
import { useResource } from "../hooks";
import { isActive, runBadge } from "../status";
import { costLabel, formatDuration, liveDuration, prLabel } from "../format";
import { CopyId, ErrorBox, SkeletonLines, StatusBadge, Time } from "../components/ui";
import { Stepper } from "../components/Stepper";
import { ADK_DOWN_MESSAGE, GatePanel, TRAIL_ONLY_MESSAGE } from "../components/GatePanel";
import { Timeline } from "../components/Timeline";
import { StoriesPanel, TestsPanel, UsagePanel } from "../components/Panels";
import { ChangesView } from "../components/DiffView";
import { driveErrorText } from "../stream";

const TABS = ["timeline", "tests", "usage", "stories", "changes"] as const;
type Tab = (typeof TABS)[number];
const TAB_LABEL: Record<Tab, string> = {
  timeline: "Timeline",
  tests: "Tests",
  usage: "Usage",
  stories: "Stories",
  changes: "Changes",
};

export default function RunDetailPage() {
  const { id = "" } = useParams();
  const shared = useShared();
  const run = useResource(() => api.run(id), [id], (d) => !d || isActive(d.status));
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const t = run.data?.task;
    document.title = `${t ? (t.length > 40 ? `${t.slice(0, 40)}…` : t) : "Run"} - AI DLC`;
  }, [run.data?.task]);

  // clear the 409 note once the gate it referred to is gone
  useEffect(() => {
    if (notice && !run.data?.gate) {
      const t = setTimeout(() => setNotice(null), 6000);
      return () => clearTimeout(t);
    }
  }, [notice, run.data?.gate]);

  if (run.error && !run.data) {
    const notFound = run.error instanceof ApiError && run.error.status === 404;
    return (
      <>
        <header className="page-header">
          <h1>{notFound ? "Run not found" : "Run"}</h1>
          <p className="page-sub">
            <Link to="/runs">Back to runs</Link>
          </p>
        </header>
        {notFound ? (
          <div className="empty">
            <p className="s">There is no audit trail or session with the id {id}.</p>
            <p className="n">It may belong to another ADK user, or the trail was deleted.</p>
          </div>
        ) : (
          <ErrorBox title="Could not load this run" error={run.error} onRetry={() => void run.reload()} />
        )}
      </>
    );
  }

  if (!run.data) {
    return (
      <div aria-busy="true">
        <p className="sr-only" role="status">
          Loading run…
        </p>
        <header className="page-header">
          <span className="sk" style={{ width: "40%", height: 20 }} />
          <div className="meta-row" style={{ marginTop: 12 }}>
            <span className="sk" style={{ width: 96 }} />
            <span className="sk" style={{ width: 64 }} />
            <span className="sk" style={{ width: 80 }} />
          </div>
        </header>
        <Stepper stages={[]} />
        <SkeletonLines rows={6} />
      </div>
    );
  }

  const r = run.data;
  const adkDown = shared.health.data?.adk === "down";
  const reload = () => {
    void run.reload();
    void shared.runs.reload();
  };

  return (
    <>
      <RunHeader run={r} />
      <Stepper stages={r.stages} />
      {notice ? (
        <p className="gate-sent" role="status">
          {notice}
        </p>
      ) : null}
      {r.gate ? (
        <GatePanel
          // one panel per gate: a new decision means a new gate. Not keyed on call_id, so a
          // comment survives ADK going away and coming back (call_id null -> id).
          key={`${r.gate.kind}-${r.decisions.length}`}
          runId={r.id}
          gate={r.gate}
          changes={r.changes}
          disabledReason={
            adkDown ? ADK_DOWN_MESSAGE : r.gate.call_id == null ? TRAIL_ONLY_MESSAGE : null
          }
          onAnswered={reload}
          onConflict={(m) => {
            setNotice(m);
            reload();
          }}
        />
      ) : null}
      {run.error ? (
        <p className="note" role="status" style={{ marginBottom: 12 }}>
          Live updates paused: {run.error.message} Retrying…
        </p>
      ) : null}
      <RunTabs run={r} />
    </>
  );
}

function RunHeader({ run: r }: { run: RunDetail }) {
  const tokens = r.tokens.prompt + r.tokens.output;
  const cost = costLabel(r.cost_usd, tokens, r.priced);
  const dur = liveDuration(r.started_at, r.duration_ms, isActive(r.status) && !r.ended_at);
  return (
    <header className="page-header">
      <p className="page-sub" style={{ marginTop: 0, marginBottom: 4 }}>
        <Link to="/runs">Runs</Link>
      </p>
      <h1 className="clamp" title={r.task}>
        {r.task || "Untitled run"}
      </h1>
      {/* announce status changes only; the meta row holds a duration that ticks every poll */}
      <p className="sr-only" role="status">
        Status: {runBadge(r.status).label}
      </p>
      <div className="meta-row">
        <StatusBadge status={r.status} />
        <CopyId id={r.id} />
        <span>
          Started <Time value={r.started_at} />
        </span>
        {dur != null ? <span>{formatDuration(dur)}</span> : null}
        {tokens > 0 ? (
          <span title={cost.title}>
            {cost.text} <span className="sr-only">estimated cost</span>
            <span aria-hidden="true"> est.</span>
          </span>
        ) : null}
        {r.pr_url ? (
          <a href={r.pr_url} target="_blank" rel="noreferrer">
            {prLabel(r.pr_url)}
          </a>
        ) : null}
      </div>
      {r.last_error ? (
        <div className="run-error">
          <p>
            <span className="k">The console stopped driving this run.</span> {driveErrorText(r.last_error)}
          </p>
          {driveErrorText(r.last_error) !== r.last_error ? (
            <details className="run-error-detail">
              <summary>Details</summary>
              <p className="mono">{r.last_error}</p>
            </details>
          ) : null}
        </div>
      ) : null}
    </header>
  );
}

function RunTabs({ run: r }: { run: RunDetail }) {
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab");
  const tab: Tab = (TABS as readonly string[]).includes(raw ?? "") ? (raw as Tab) : "timeline";
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const results = r.tests_results ?? [];
  // red only when the newest round fails; an earlier failure that was fixed is not "failing"
  const failing = (latestTestResult(results)?.failed ?? 0) > 0;
  const diffFiles = r.changes ? (r.changes.diff.match(/^diff --git /gm)?.length ?? 0) || r.changes.new_files.length : 0;

  const counts: Record<Tab, number | null> = {
    timeline: r.timeline.length,
    tests: results.length,
    usage: null,
    stories: r.stories.length,
    changes: r.changes ? diffFiles : null,
  };

  const select = (t: Tab, focus = false) => {
    const next = new URLSearchParams(params);
    if (t === "timeline") next.delete("tab");
    else next.set("tab", t);
    setParams(next, { replace: true });
    if (focus) refs.current[t]?.focus();
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = TABS.indexOf(tab);
    let n = -1;
    if (e.key === "ArrowRight") n = (i + 1) % TABS.length;
    else if (e.key === "ArrowLeft") n = (i - 1 + TABS.length) % TABS.length;
    else if (e.key === "Home") n = 0;
    else if (e.key === "End") n = TABS.length - 1;
    if (n >= 0) {
      e.preventDefault();
      select(TABS[n], true);
    }
  };

  return (
    <section>
      <div className="tabs" role="tablist" aria-label="Run details" onKeyDown={onKey}>
        {TABS.map((t) => (
          <button
            key={t}
            ref={(el) => {
              refs.current[t] = el;
            }}
            type="button"
            role="tab"
            id={`tab-${t}`}
            aria-selected={tab === t}
            aria-controls={`panel-${t}`}
            tabIndex={tab === t ? 0 : -1}
            className="tab"
            onClick={() => select(t)}
          >
            {TAB_LABEL[t]}
            {counts[t] != null ? (
              <span className={`cnt${t === "tests" && failing ? " bad" : ""}`}>{counts[t]}</span>
            ) : null}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} tabIndex={0}>
        {tab === "timeline" ? <Timeline items={r.timeline} /> : null}
        {tab === "tests" ? <TestsPanel results={results} /> : null}
        {tab === "usage" ? <UsagePanel usage={r.usage} /> : null}
        {tab === "stories" ? <StoriesPanel stories={r.stories} /> : null}
        {tab === "changes" ? <ChangesView changes={r.changes} /> : null}
      </div>
    </section>
  );
}
