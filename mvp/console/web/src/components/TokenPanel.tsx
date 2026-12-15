import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { latestTestResult, type RunDetail, type UsagePoint } from "../api";
import { agentLabel, costLabel, formatCost, formatInt, formatTokens } from "../format";
import { FALLBACK_GRAPH, frameLabel, graphStateOf, layoutGraph, loopRound } from "../graph";
import type { TeamGraph } from "../api";

function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (el.clientWidth) setW(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const cw = entries[0]?.contentRect.width;
      if (cw) setW(cw);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

/** Points of the cumulative token line, scaled into a w x h box. */
export function linePoints(series: UsagePoint[], w: number, h: number): { x: number; y: number }[] {
  if (series.length === 0) return [];
  const max = Math.max(1, ...series.map((p) => p.prompt + p.output));
  const n = series.length;
  return series.map((p, i) => ({
    x: n === 1 ? w : (i / (n - 1)) * w,
    y: h - ((p.prompt + p.output) / max) * h,
  }));
}

function TokenLine({ series }: { series: UsagePoint[] }) {
  const [ref, width] = useWidth<HTMLDivElement>(268);
  const H = 72;
  const left = 0;
  const top = 6;
  const pts = linePoints(series, Math.max(10, width - 6), H);
  const last = series[series.length - 1];
  const total = last ? last.prompt + last.output : 0;
  const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${(left + p.x).toFixed(1)},${(top + p.y).toFixed(1)}`).join(" ");
  const label = last
    ? `Tokens over the run: ${formatInt(total)} after ${series.length} model ${series.length === 1 ? "call" : "calls"}, ${formatCost(last.cost_usd)} estimated.`
    : "No model calls yet.";
  return (
    <div ref={ref} className="tp-line">
      {/* width 100% of a min-width:0 box: the line follows the column, never widens it */}
      <svg
        width="100%"
        height={H + top + 2}
        viewBox={`0 0 ${width} ${H + top + 2}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={label}
      >
        <title>Cumulative tokens</title>
        <line x1={0} x2={width} y1={top + H + 0.5} y2={top + H + 0.5} stroke="var(--border)" strokeWidth="1" shapeRendering="crispEdges" vectorEffect="non-scaling-stroke" />
        <line x1={0} x2={width} y1={top + 0.5} y2={top + 0.5} stroke="var(--border-subtle)" strokeWidth="1" shapeRendering="crispEdges" vectorEffect="non-scaling-stroke" />
        {pts.length > 1 ? (
          <path d={d} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        ) : null}
        {pts.length > 0 ? <circle cx={left + pts[pts.length - 1].x} cy={top + pts[pts.length - 1].y} r="3" fill="var(--accent)" /> : null}
      </svg>
      <div className="tp-axis">
        <span>{series.length > 0 ? `${series.length} model ${series.length === 1 ? "call" : "calls"}` : "No model calls yet"}</span>
        <span>{series.length > 0 ? `${formatTokens(total)} max` : ""}</span>
      </div>
    </div>
  );
}

function Bars({ title, rows }: { title: string; rows: { key: string; label: string; value: number; text: string; title?: string }[] }) {
  const sorted = [...rows].sort((a, b) => b.value - a.value);
  const max = Math.max(0, ...sorted.map((r) => r.value));
  return (
    <section className="tp-sec" aria-label={title}>
      <h3>{title}</h3>
      {sorted.length === 0 ? (
        <p className="note">No usage yet.</p>
      ) : (
        <ul className="tp-bars">
          {sorted.map((r) => (
            <li key={r.key}>
              <span className="k" title={r.label}>
                {r.label}
              </span>
              <span className="v" title={r.title}>
                {r.text}
              </span>
              <span className="bar" aria-hidden="true">
                <span style={{ width: `${max > 0 ? Math.max(1, (r.value / max) * 100) : 0}%` }} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Needs only the run; the graph (for loop names) falls back to the built-in copy while it loads. */
export function TokenPanel({ run, graph = FALLBACK_GRAPH }: { run: RunDetail | null | undefined; graph?: TeamGraph | null }) {
  if (!run) {
    return (
      <div className="tp">
        <p className="note">Token usage appears when a run starts.</p>
      </div>
    );
  }
  const u = run.usage;
  const tokens = u.total.prompt + u.total.output;
  const cost = costLabel(u.total.cost_usd, tokens, run.priced);
  const series = u.series;
  const layout = layoutGraph(graph ?? FALLBACK_GRAPH);
  const gs = graphStateOf(run);
  const loops = layout.frames
    .map((f) => ({ f, round: loopRound(f, layout, gs, run) }))
    .filter((x) => x.round > 0);
  const tests = latestTestResult(run.tests_results ?? []);

  return (
    <div className="tp">
      <dl className="tp-totals">
        <div>
          <dt>Prompt</dt>
          <dd title={formatInt(u.total.prompt)}>{formatTokens(u.total.prompt)}</dd>
        </div>
        <div>
          <dt>Output</dt>
          <dd title={formatInt(u.total.output)}>{formatTokens(u.total.output)}</dd>
        </div>
        <div>
          <dt>Cost (est.)</dt>
          <dd title={cost.title}>{cost.text}</dd>
        </div>
      </dl>

      <section className="tp-sec" aria-label="Tokens over the run">
        <h3>Tokens over the run</h3>
        {series ? <TokenLine series={series} /> : <p className="note">The token line needs a newer console server.</p>}
      </section>

      <Bars
        title="By agent"
        rows={u.by_agent.map((a) => {
          const t = a.prompt + a.output;
          return { key: a.agent, label: agentLabel(a.agent), value: t, text: formatTokens(t), title: `${formatInt(t)} tokens, ${formatCost(a.cost_usd)}` };
        })}
      />
      <Bars
        title="By model"
        rows={u.by_model.map((m) => {
          const t = m.prompt + m.output;
          return { key: m.model, label: m.model.replace(/^gemini-/, ""), value: t, text: formatTokens(t), title: `${m.model}: ${formatInt(t)} tokens, ${formatCost(m.cost_usd)}` };
        })}
      />

      <section className="tp-sec" aria-label="Progress">
        <h3>Progress</h3>
        <ul className="tp-facts">
          {loops.length === 0 ? <li className="note">No loop has started yet.</li> : null}
          {loops.map(({ f, round }) => (
            <li key={f.id}>{frameLabel(f, round, gs)}</li>
          ))}
          <li>
            {tests && tests.total != null ? (
              <>
                Latest tests: {tests.passed ?? 0} passed,{" "}
                <span className={(tests.failed ?? 0) > 0 ? "danger-num" : undefined}>{tests.failed ?? 0} failed</span>
              </>
            ) : (
              <span className="note">No test run yet.</span>
            )}
          </li>
        </ul>
      </section>

      <p className="tp-link">
        <Link to={`/runs/${encodeURIComponent(run.id)}`}>Open the full run page</Link>
      </p>
    </div>
  );
}
