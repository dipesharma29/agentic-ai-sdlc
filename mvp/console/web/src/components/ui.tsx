import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { runBadge, verdictBadge, feedbackBadge, type BadgeSpec } from "../status";
import { DASH, formatDate, isoTitle, shortId } from "../format";

export function Badge({ spec }: { spec: BadgeSpec }) {
  return <span className={`badge badge-${spec.family}`}>{spec.label}</span>;
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge spec={runBadge(status)} />;
}

export function VerdictBadge({ verdict }: { verdict: string }) {
  return <Badge spec={verdictBadge(verdict)} />;
}

export function FeedbackBadge({ decision }: { decision: string }) {
  return <Badge spec={feedbackBadge(decision)} />;
}

export function Dash() {
  return <span className="empty-cell">{DASH}</span>;
}

export function Time({ value, now }: { value: string | null | undefined; now?: Date }) {
  if (!value) return <Dash />;
  const iso = isoTitle(value);
  return (
    <time dateTime={iso} title={iso}>
      {formatDate(value, now)}
    </time>
  );
}

export function PageHeader({
  title,
  sub,
  actions,
}: {
  title: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="title-row">
        <h1>{title}</h1>
        {actions}
      </div>
      {sub ? <p className="page-sub">{sub}</p> : null}
    </header>
  );
}

export function ErrorBox({ title, error, onRetry }: { title: string; error: Error; onRetry?: () => void }) {
  return (
    <div className="error-box" role="alert">
      <div>
        <p className="t">{title}</p>
        <p className="d">{error.message || "Unknown error."}</p>
      </div>
      {onRetry ? (
        <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function Empty({ sentence, next, inTable }: { sentence: string; next?: string; inTable?: boolean }) {
  return (
    <div className={`empty${inTable ? " in-table" : ""}`}>
      <p className="s">{sentence}</p>
      {next ? <p className="n">{next}</p> : null}
    </div>
  );
}

const SK_WIDTHS = ["60%", "30%", "40%"];

/** Skeleton rows for a data table: `cols` cells per row, 40px rows. */
export function SkeletonRows({ rows = 6, cols }: { rows?: number; cols: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, r) => (
        <tr key={r} aria-hidden="true">
          {Array.from({ length: cols }, (_, c) => (
            <td key={c}>
              <span className="sk" style={{ width: SK_WIDTHS[(r + c) % 3] }} />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

export function SkeletonLines({ rows = 6 }: { rows?: number }) {
  return (
    <div aria-hidden="true">
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} style={{ display: "flex", gap: 12, alignItems: "center", height: 36 }}>
          <span className="sk" style={{ width: 64 }} />
          <span className="sk" style={{ width: 120 }} />
          <span className="sk" style={{ width: SK_WIDTHS[r % 3] }} />
        </div>
      ))}
    </div>
  );
}

export function Chevron() {
  return (
    <svg className="chev" viewBox="0 0 10 10" aria-hidden="true">
      <path d="M3.5 1.5 7 5l-3.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

/* ---------- Toast + copyable id ---------- */

const ToastCtx = createContext<(msg: string) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const show = useCallback((m: string) => {
    setMsg(m);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setMsg(null), 2000);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      <div aria-live="polite" role="status">
        {msg ? <div className="toast">{msg}</div> : null}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}

export function CopyId({ id, what = "run id" }: { id: string; what?: string }) {
  const toast = useToast();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(id);
      toast(`Copied ${what}`);
    } catch {
      toast(`Could not copy the ${what}`);
    }
  };
  return (
    <button type="button" className="id-btn" translate="no" title={`${id} (click to copy)`} onClick={copy} aria-label={`Copy ${what} ${id}`}>
      {shortId(id)}
    </button>
  );
}
