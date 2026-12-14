// Formatting rules from DESIGN.md section 8. Intl only; never hand-format numbers or dates.

/** Browser locale by default; tests pin one so output is deterministic. */
let locale: string | undefined;
export function setLocale(l: string | undefined): void {
  locale = l;
}

const nf = (opts: Intl.NumberFormatOptions) => new Intl.NumberFormat(locale, opts);
const grouped = { format: (n: number) => nf({ maximumFractionDigits: 0 }).format(n) };

export const DASH = "-";

/** "$0.0312" below $1, "$1.24" from $1. Null/undefined is "-". */
export function formatCost(usd: number | null | undefined): string {
  if (usd == null || !Number.isFinite(usd)) return DASH;
  const digits = Math.abs(usd) < 1 ? 4 : 2;
  return nf({ style: "currency", currency: "USD", currencyDisplay: "narrowSymbol", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(
    usd,
  );
}

/** Cost with the "n/a" rule: zero cost but tokens spent on an unpriced model. */
export function costLabel(
  usd: number | null | undefined,
  tokens: number,
  priced: boolean | undefined,
  model?: string | null,
): { text: string; title?: string } {
  if (priced === false && (usd ?? 0) === 0 && tokens > 0) {
    return { text: "n/a", title: model ? `No price for ${model}` : "No price for this model" };
  }
  return { text: formatCost(usd) };
}

/** "640 ms", "12.4 s", "2m 14s", "1h 03m". */
export function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return DASH;
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) {
    const s = Math.floor(ms / 100) / 10;
    return `${nf({ minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(s)} s`;
  }
  const totalS = Math.floor(ms / 1000);
  if (ms < 3_600_000) {
    const m = Math.floor(totalS / 60);
    const s = totalS % 60;
    return `${m}m ${s}s`;
  }
  const h = Math.floor(totalS / 3600);
  const m = Math.floor((totalS % 3600) / 60);
  return `${h}h ${String(m).padStart(2, "0")}m`;
}

/** Table form: "12,431"; >100k "128.4k"; >1M "1.24M". */
export function formatTokens(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return DASH;
  if (n >= 1_000_000) return `${nf({ maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(n / 1_000_000)}M`;
  if (n > 100_000) return `${nf({ maximumFractionDigits: 1, minimumFractionDigits: 1 }).format(n / 1000)}k`;
  return grouped.format(n);
}

/** Full grouped number (Usage totals, titles). */
export function formatInt(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return DASH;
  return grouped.format(n);
}

function toDate(v: string | Date | null | undefined): Date | null {
  if (v == null) return null;
  const d = v instanceof Date ? v : new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Today "14:32"; this year "8 Dec, 14:32"; older "8 Dec 2025". Local time. */
export function formatDate(v: string | Date | null | undefined, now: Date = new Date()): string {
  const d = toDate(v);
  if (!d) return DASH;
  const time = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
  const sameDay =
    d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  if (sameDay) return time;
  const dayMonth = `${d.getDate()} ${monthShort(d)}`;
  if (d.getFullYear() === now.getFullYear()) return `${dayMonth}, ${time}`;
  return `${dayMonth} ${d.getFullYear()}`;
}

function monthShort(d: Date): string {
  return new Intl.DateTimeFormat("en-GB", { month: "short" }).format(d);
}

/** "8 Dec": chart axis labels. Accepts "2026-12-08" (treated as a local day). */
export function formatDay(day: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  const d = m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : toDate(day);
  if (!d) return day;
  return `${d.getDate()} ${monthShort(d)}`;
}

/** Timeline: "14:32:07". */
export function formatClock(v: string | Date | null | undefined): string {
  const d = toDate(v);
  if (!d) return DASH;
  return new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(d);
}

/** "3m ago". */
export function formatAgo(v: string | Date | null | undefined, now: Date = new Date()): string {
  const d = toDate(v);
  if (!d) return DASH;
  const s = Math.max(0, Math.round((now.getTime() - d.getTime()) / 1000));
  if (s < 60) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

export function isoTitle(v: string | null | undefined): string | undefined {
  const d = toDate(v);
  return d ? d.toISOString() : undefined;
}

/** First 8 significant characters: the "s-" session prefix does not count. */
export function shortId(id: string): string {
  return id.replace(/^s-/, "").slice(0, 8);
}

/** Tool names as a person reads them: "list_files" -> "List files". */
export function toolLabel(tool: string | null | undefined): string {
  if (!tool) return DASH;
  const s = tool.replace(/[_-]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Live duration for running rows: from started_at to now. */
export function liveDuration(
  started_at: string | null,
  duration_ms: number | null,
  running: boolean,
  now: Date = new Date(),
): number | null {
  if (running && started_at) {
    const d = toDate(started_at);
    if (d) return Math.max(0, now.getTime() - d.getTime());
  }
  return duration_ms;
}

/** "PR #123" from a GitHub PR url; otherwise "PR". */
export function prLabel(url: string): string {
  const m = /\/pull\/(\d+)/.exec(url);
  return m ? `PR #${m[1]}` : "PR";
}

/** Human agent names: "code_review" -> "Code review". */
export function agentLabel(agent: string | null | undefined): string {
  if (!agent) return DASH;
  const s = agent.replace(/_agent$/, "").replace(/[_-]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}
