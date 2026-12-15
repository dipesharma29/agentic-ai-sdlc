import { useId, useMemo, useState } from "react";
import type { TimelineItem, TimelineKind } from "../api";
import { agentLabel, formatClock, formatDuration, formatInt, isoTitle, toolLabel } from "../format";
import { Empty } from "./ui";

type Filter = "all" | TimelineKind;

const KINDS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "agent", label: "Agents" },
  { key: "tool", label: "Tools" },
  { key: "model", label: "Models" },
  { key: "decision", label: "Decisions" },
  { key: "error", label: "Errors" },
];

const KIND_TAG: Record<string, string> = {
  agent: "agent",
  tool: "tool",
  model: "model",
  decision: "gate",
  error: "error",
  run: "run",
};

export interface TimelineRow extends TimelineItem {
  count: number;
}

function tokensIn(s: string | null): number | null {
  if (!s) return null;
  const m = /(\d[\d,]*)\s*tokens/i.exec(s);
  if (!m) return null;
  const n = Number(m[1].replace(/,/g, ""));
  return Number.isFinite(n) ? n : null;
}

/** Collapse consecutive model calls by the same agent into one row. */
export function collapseModelCalls(items: TimelineItem[]): TimelineRow[] {
  const out: (TimelineRow & { tokens: number | null; allTokens: boolean })[] = [];
  for (const it of items) {
    const prev = out[out.length - 1];
    const tok = tokensIn(it.title) ?? tokensIn(it.detail);
    if (it.kind === "model" && prev && prev.kind === "model" && prev.agent === it.agent) {
      prev.count += 1;
      prev.duration_ms = (prev.duration_ms ?? 0) + (it.duration_ms ?? 0) || null;
      prev.allTokens = prev.allTokens && tok != null;
      prev.tokens = (prev.tokens ?? 0) + (tok ?? 0);
      prev.title = `${prev.count} model calls${prev.allTokens ? `, ${formatInt(prev.tokens)} tokens` : ""}`;
      prev.detail = it.detail ?? prev.detail;
      continue;
    }
    out.push({ ...it, count: 1, tokens: tok, allTokens: tok != null });
  }
  return out.map(({ tokens: _t, allTokens: _a, ...row }) => row);
}

const GATE_NAME: Record<string, string> = { story: "Story", pr: "PR" };

/** "{"path": "app"}" -> "path: app". Anything that is not a JSON object stays as it is. */
export function humanDetail(detail: string | null): string | null {
  if (!detail) return detail;
  const t = detail.trim();
  if (!t.startsWith("{")) return detail;
  // the trail cuts long values, so the JSON may have lost its end: read the pairs it still has
  if (!t.endsWith("}")) return looseDetail(t) ?? detail;
  try {
    const obj = JSON.parse(t) as unknown;
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) return detail;
    const parts = Object.entries(obj as Record<string, unknown>).map(
      ([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`,
    );
    return parts.length ? parts.join(", ") : null;
  } catch {
    return detail;
  }
}

/** `{"a": "x", "b": 2, "c": "long…` -> "a: x, b: 2, c: long…"; null when nothing is readable. */
function looseDetail(t: string): string | null {
  const parts: string[] = [];
  const re = /"([\w-]+)"\s*:\s*("((?:[^"\\]|\\.)*)"?|[^,}]+)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(t))) {
    const raw = m[3] !== undefined ? m[3].replace(/\\n/g, " ").replace(/\\(.)/g, "$1") : m[2].trim();
    parts.push(`${m[1]}: ${raw}`);
  }
  return parts.length ? parts.join(", ") : null;
}

/**
 * Name things the way the user sees them (DESIGN.md "Timeline rows"): agent and tool
 * identifiers become words, and a human decision reads "Story approved by you" or
 * "PR sent back: <comment>".
 */
export function humanise(item: TimelineItem): TimelineItem {
  const { kind, agent, title } = item;
  if (kind === "agent" && agent && title.startsWith(`${agent} `)) {
    return { ...item, title: `${agentLabel(agent)}${title.slice(agent.length)}` };
  }
  if (kind === "tool") {
    return { ...item, title: /\s/.test(title) ? title : toolLabel(title), detail: humanDetail(item.detail) };
  }
  if (kind === "error") {
    const m = /^(\S+) failed$/.exec(title);
    const t = m ? `${toolLabel(m[1])} failed` : title.charAt(0).toUpperCase() + title.slice(1);
    return { ...item, title: t };
  }
  if (kind === "decision") {
    const m = /^Human: (\w+) gate$/.exec(title);
    if (!m) return item;
    const gate = GATE_NAME[m[1]] ?? m[1];
    const comment = (item.detail ?? "").trim();
    switch (item.status) {
      case "approved":
        return { ...item, title: `${gate} approved by you` };
      case "approved_edited":
        return { ...item, title: `${gate} edited and approved by you` };
      case "sent_back":
        return { ...item, title: comment ? `${gate} sent back: ${comment}` : `${gate} sent back by you`, detail: null };
      case "rejected":
        return { ...item, title: `${gate} rejected by you; the run stopped` };
      default:
        return item;
    }
  }
  return item;
}

function Detail({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 180 || text.split("\n").length > 2;
  return (
    <>
      <div className={`tl-detail${long && !open ? " clamped" : ""}`}>{text}</div>
      {long ? (
        <button type="button" className="link-btn" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? "Show less" : "Show more"}
        </button>
      ) : null}
    </>
  );
}

export function Timeline({ items }: { items: TimelineItem[] }) {
  const id = useId();
  const [agent, setAgent] = useState("all");
  const [kind, setKind] = useState<Filter>("all");
  const agents = useMemo(
    () => Array.from(new Set(items.map((i) => i.agent).filter((a): a is string => !!a))),
    [items],
  );
  const rows = useMemo(() => {
    const filtered = items.filter(
      (i) => (agent === "all" || i.agent === agent) && (kind === "all" || i.kind === kind),
    );
    return collapseModelCalls(filtered.map(humanise));
  }, [items, agent, kind]);

  if (items.length === 0) {
    return <Empty sentence="Nothing has happened yet." next="Events appear here as the team works." />;
  }

  return (
    <div>
      <div className="filters">
        <label htmlFor={`${id}-agent`}>
          Agent
          <select id={`${id}-agent`} className="select" value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="all">All agents</option>
            {agents.map((a) => (
              <option key={a} value={a}>
                {agentLabel(a)}
              </option>
            ))}
          </select>
        </label>
        <div className="segmented" role="group" aria-label="Kind">
          {KINDS.map((k) => (
            <button key={k.key} type="button" aria-pressed={kind === k.key} onClick={() => setKind(k.key)}>
              {k.label}
            </button>
          ))}
        </div>
      </div>
      {rows.length === 0 ? (
        <Empty sentence="No events match these filters." next="Choose All to see every event." />
      ) : (
        <ol className="timeline" aria-label="Timeline">
          {rows.map((r) => (
            <li key={r.seq} className={`tl-row ${r.kind}`}>
              <time className="tl-time" dateTime={isoTitle(r.ts)} title={isoTitle(r.ts)}>
                {formatClock(r.ts)}
              </time>
              <span className="tl-agent" title={r.agent ?? undefined}>
                {r.agent ? agentLabel(r.agent) : "-"}
              </span>
              <span className="tl-kind">{KIND_TAG[r.kind] ?? r.kind}</span>
              <div className="tl-title">
                <div className="t">{r.title}</div>
                {r.detail ? <Detail text={r.detail} /> : null}
              </div>
              <span className="tl-dur">{r.duration_ms != null ? formatDuration(r.duration_ms) : ""}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
