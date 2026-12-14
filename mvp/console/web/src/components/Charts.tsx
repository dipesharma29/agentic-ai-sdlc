import { useEffect, useRef, useState } from "react";

export interface BarDatum {
  key: string;
  label: string;
  value: number;
  /** Text shown right of the bar / in the data table. */
  valueText: string;
}

/** Horizontal bars (by model / agent). Sorted descending, one colour, no track. */
export function HBars({ title, data, unitLabel }: { title: string; data: BarDatum[]; unitLabel: string }) {
  const sorted = [...data].sort((a, b) => b.value - a.value);
  const max = Math.max(0, ...sorted.map((d) => d.value));
  const summary =
    sorted.length === 0
      ? `${title}: no data`
      : `${title}. ${sorted.map((d) => `${d.label} ${d.valueText}`).join("; ")}`;
  return (
    <figure>
      {sorted.length === 0 ? (
        <p className="note">No runs in this period</p>
      ) : (
        <ul className="hbars" role="img" aria-label={summary}>
          {sorted.map((d) => {
            const pct = max > 0 ? d.value / max : 0;
            return (
              <li key={d.key} className="hbar">
                <span className="k" title={d.label}>
                  {d.label}
                </span>
                <span className="track">
                  <svg
                    className="bar-svg"
                    aria-hidden="true"
                    height="12"
                    style={{ width: `calc((100% - 13rem) * ${pct.toFixed(4)})`, minWidth: d.value > 0 ? 2 : 0, flex: "none" }}
                  >
                    <rect width="100%" height="12" rx="2" fill="var(--accent)" />
                  </svg>
                  <span className="v">{d.valueText}</span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <DataTable caption={title} unitLabel={unitLabel} rows={sorted.map((d) => [d.label, d.valueText])} />
    </figure>
  );
}

function DataTable({ caption, unitLabel, rows }: { caption: string; unitLabel: string; rows: string[][] }) {
  return (
    <table className="sr-only">
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">{unitLabel}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r[0]}>
            <th scope="row">{r[0]}</th>
            <td>{r[1]}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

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

/** Vertical bars (cost per day). 160px plot, 3 gridlines, y labels left, x labels below. */
export function VBars({
  title,
  data,
  formatValue,
}: {
  title: string;
  data: BarDatum[];
  formatValue: (v: number) => string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>(640);
  const H = 160;
  const top = 8;
  const bottom = 24;
  const left = 64;
  const right = 8;
  const plotW = Math.max(40, width - left - right);
  const max = Math.max(0, ...data.map((d) => d.value));
  const slot = data.length > 0 ? plotW / data.length : plotW;
  const barW = Math.max(2, Math.min(24, slot - 8));
  const y = (v: number) => top + H - (max > 0 ? (v / max) * H : 0);
  const totalH = top + H + bottom;
  // show at most ~12 x labels
  const every = Math.max(1, Math.ceil(data.length / 12));
  const summary =
    data.length === 0 || max === 0
      ? `${title}: no runs in this period`
      : `${title}. ${data.map((d) => `${d.label} ${d.valueText}`).join("; ")}`;

  return (
    <figure>
      <div ref={ref}>
        <svg className="chart-svg" width={width} height={totalH} viewBox={`0 0 ${width} ${totalH}`} role="img" aria-label={summary}>
          <title>{title}</title>
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line
                x1={left}
                x2={left + plotW}
                y1={top + H - f * H}
                y2={top + H - f * H}
                stroke={f === 0 ? "var(--border)" : "var(--border-subtle)"}
                strokeWidth="1"
                shapeRendering="crispEdges"
              />
              <text x={left - 8} y={top + H - f * H} dy="0.32em" textAnchor="end" fontSize="12" fill="var(--text-3)">
                {formatValue(max * f)}
              </text>
            </g>
          ))}
          {max === 0 ? (
            <text x={left + 8} y={top + H / 2} fontSize="13" fill="var(--text-3)">
              No runs in this period
            </text>
          ) : (
            data.map((d, i) => {
              const cx = left + slot * i + slot / 2;
              const yy = y(d.value);
              const h = top + H - yy;
              return (
                <g key={d.key}>
                  {h > 0 ? (
                    <path
                      d={roundedTopBar(cx - barW / 2, yy, barW, h, Math.min(2, h))}
                      fill="var(--accent)"
                    >
                      <title>{`${d.label}: ${d.valueText}`}</title>
                    </path>
                  ) : null}
                </g>
              );
            })
          )}
          {data.map((d, i) =>
            i % every === 0 ? (
              <text
                key={d.key}
                x={left + slot * i + slot / 2}
                y={top + H + 16}
                textAnchor="middle"
                fontSize="12"
                fill="var(--text-3)"
              >
                {d.label}
              </text>
            ) : null,
          )}
        </svg>
      </div>
      <DataTable caption={title} unitLabel="Value" rows={data.map((d) => [d.label, d.valueText])} />
    </figure>
  );
}

function roundedTopBar(x: number, y: number, w: number, h: number, r: number): string {
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}
