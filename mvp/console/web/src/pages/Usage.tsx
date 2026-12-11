import { useEffect } from "react";
import { Link } from "react-router-dom";
import { api, type TokenPair, type UsageReport } from "../api";
import { useResource } from "../hooks";
import { Dash, Empty, ErrorBox, PageHeader, Time } from "../components/ui";
import { HBars, VBars, type BarDatum } from "../components/Charts";
import { agentLabel, formatCost, formatDay, formatInt, formatTokens } from "../format";

function tokenTotal(t: number | TokenPair | null | undefined): number {
  if (t == null) return 0;
  return typeof t === "number" ? t : (t.prompt ?? 0) + (t.output ?? 0);
}

/** Fill missing days between the first and last day so the chart has no gaps. */
export function fillDays(days: UsageReport["by_day"]): UsageReport["by_day"] {
  if (days.length === 0) return [];
  const sorted = [...days].sort((a, b) => a.day.localeCompare(b.day));
  const parse = (s: string) => {
    const [y, m, d] = s.split("-").map(Number);
    return new Date(y, (m ?? 1) - 1, d ?? 1);
  };
  const key = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const byDay = new Map(sorted.map((d) => [d.day, d]));
  const out: UsageReport["by_day"] = [];
  const end = parse(sorted[sorted.length - 1].day);
  for (let d = parse(sorted[0].day); d <= end && out.length < 120; d.setDate(d.getDate() + 1)) {
    const k = key(d);
    out.push(byDay.get(k) ?? { day: k, runs: 0, cost_usd: 0, tokens: 0 });
  }
  return out;
}

function costText(cost: number, tokens: number): string {
  return `${formatCost(cost)}, ${formatTokens(tokens)} tokens`;
}

export default function UsagePage() {
  useEffect(() => {
    document.title = "Usage - AI DLC";
  }, []);
  const res = useResource(() => api.usage(), [], true, 10_000);
  const prices = useResource(() => api.prices(), [], false);
  const asOf = prices.data?.as_of ?? "2026-12";

  return (
    <>
      <PageHeader title="Usage" />
      {res.error && !res.data ? (
        <ErrorBox title="Could not load usage" error={res.error} onRetry={() => void res.reload()} />
      ) : !res.data ? (
        <div aria-busy="true">
          <p className="sr-only" role="status">
            Loading usage…
          </p>
          <div className="figures" aria-hidden="true">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="figure">
                <span className="sk" style={{ width: 80, marginBottom: 8 }} />
                <span className="sk" style={{ width: 120, height: 24 }} />
              </div>
            ))}
          </div>
        </div>
      ) : res.data.total.runs === 0 && res.data.runs.length === 0 ? (
        <>
          <Totals data={res.data} />
          <p className="note" style={{ marginTop: 8 }}>
            Estimated from list prices as of {asOf}. Unpriced models count as $0.
          </p>
          <div className="section">
            <Empty sentence="No usage yet." next="Usage appears after the first run calls a model." />
          </div>
        </>
      ) : (
        <UsageBody data={res.data} asOf={asOf} />
      )}
    </>
  );
}

function Totals({ data }: { data: UsageReport }) {
  const t = data.total;
  return (
    <dl className="figures">
      <div className="figure">
        <dt>Runs</dt>
        <dd>{formatInt(t.runs)}</dd>
      </div>
      <div className="figure">
        <dt>Prompt tokens</dt>
        <dd>{formatInt(t.prompt)}</dd>
      </div>
      <div className="figure">
        <dt>Output tokens</dt>
        <dd>{formatInt(t.output)}</dd>
      </div>
      <div className="figure">
        <dt>Estimated cost</dt>
        <dd>{formatCost(t.cost_usd)}</dd>
      </div>
    </dl>
  );
}

function UsageBody({ data, asOf }: { data: UsageReport; asOf: string }) {
  const days = fillDays(data.by_day);
  const dayBars: BarDatum[] = days.map((d) => ({
    key: d.day,
    label: formatDay(d.day),
    value: d.cost_usd,
    valueText: `${formatCost(d.cost_usd)}, ${d.runs} ${d.runs === 1 ? "run" : "runs"}`,
  }));
  const modelBars: BarDatum[] = data.by_model.map((m) => ({
    key: m.model,
    label: m.model,
    value: m.cost_usd,
    valueText: m.priced === false ? `n/a, ${formatTokens(m.prompt + m.output)} tokens` : costText(m.cost_usd, m.prompt + m.output),
  }));
  const agentMap = new Map<string, { cost: number; tokens: number }>();
  for (const a of data.by_agent) {
    const cur = agentMap.get(a.agent) ?? { cost: 0, tokens: 0 };
    cur.cost += a.cost_usd;
    cur.tokens += a.prompt + a.output;
    agentMap.set(a.agent, cur);
  }
  const agentBars: BarDatum[] = Array.from(agentMap, ([agent, v]) => ({
    key: agent,
    label: agentLabel(agent),
    value: v.cost,
    valueText: costText(v.cost, v.tokens),
  }));
  const top = [...data.runs].sort((a, b) => b.cost_usd - a.cost_usd).slice(0, 10);

  return (
    <>
      <Totals data={data} />
      <p className="note" style={{ marginTop: 8 }}>
        Estimated from list prices as of {asOf}. Unpriced models count as $0.
      </p>

      <section className="section" aria-labelledby="u-day">
        <h2 id="u-day">Cost per day</h2>
        <VBars title="Estimated cost per day" data={dayBars} formatValue={(v) => formatCost(v)} />
      </section>

      <div className="charts-2 section">
        <section aria-labelledby="u-model">
          <h2 id="u-model">By model</h2>
          <HBars title="Estimated cost by model" data={modelBars} unitLabel="Cost and tokens" />
        </section>
        <section aria-labelledby="u-agent">
          <h2 id="u-agent">By agent</h2>
          <HBars title="Estimated cost by agent" data={agentBars} unitLabel="Cost and tokens" />
        </section>
      </div>

      <section className="section" aria-labelledby="u-top">
        <h2 id="u-top">Top runs by cost</h2>
        <div className="table-wrap">
          <div className="table-scroll">
            <table className="data">
              <caption className="sr-only">Top runs by estimated cost</caption>
              <colgroup>
                <col />
                <col style={{ width: 128 }} />
                <col className="col-opt" style={{ width: 112 }} />
                <col style={{ width: 112 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Task</th>
                  <th scope="col">Started</th>
                  <th scope="col" className="num col-opt">
                    Tokens
                  </th>
                  <th scope="col" className="num">
                    Cost (est.)
                  </th>
                </tr>
              </thead>
              <tbody>
                {top.length === 0 ? (
                  <tr>
                    <td colSpan={4} style={{ height: "auto", whiteSpace: "normal" }}>
                      <Empty inTable sentence="No runs with usage yet." />
                    </td>
                  </tr>
                ) : (
                  top.map((r) => {
                    const tok = tokenTotal(r.tokens);
                    return (
                      <tr key={r.id}>
                        <td title={r.task}>
                          <Link className="row-link" to={`/runs/${encodeURIComponent(r.id)}?tab=usage`}>
                            {r.task || "Untitled run"}
                          </Link>
                        </td>
                        <td>
                          <Time value={r.started_at} />
                        </td>
                        <td className="num col-opt" title={formatInt(tok)}>
                          {tok > 0 ? formatTokens(tok) : <Dash />}
                        </td>
                        <td className="num">{formatCost(r.cost_usd)}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </>
  );
}
