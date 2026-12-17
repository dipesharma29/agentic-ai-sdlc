import { useEffect, useRef } from "react";
import type { Stage } from "../api";
import { formatDuration } from "../format";

export const PIPELINE: { key: string; label: string; gate?: boolean }[] = [
  { key: "orchestrator", label: "Orchestrator" },
  { key: "code_analysis", label: "Code analysis" },
  { key: "story_gate", label: "Story review (you)", gate: true },
  { key: "architecture", label: "Architecture" },
  { key: "design_gate", label: "Architecture review (you)", gate: true },
  { key: "coding", label: "Coding" },
  { key: "testing", label: "Testing" },
  { key: "code_review", label: "Code review" },
  { key: "pr_gate", label: "PR review (you)", gate: true },
];

const STATE_WORD: Record<string, string> = {
  pending: "not started",
  active: "in progress",
  done: "done",
  waiting: "waiting for you",
  skipped: "skipped",
  failed: "failed",
};

export function isGateStage(key: string): boolean {
  return key === "story_gate" || key === "design_gate" || key === "pr_gate";
}

/** Merge the API stages onto the fixed pipeline so the stepper always shows all 9. */
export function mergeStages(stages: Stage[] | undefined): Stage[] {
  const byKey = new Map((stages ?? []).map((s) => [s.key, s]));
  return PIPELINE.map((p) => {
    const s = byKey.get(p.key);
    return {
      key: p.key,
      label: p.label,
      state: s?.state ?? "pending",
      rounds: s?.rounds ?? 0,
      duration_ms: s?.duration_ms ?? null,
    };
  });
}

function Glyph({ state }: { state: string }) {
  if (state === "done")
    return (
      <svg viewBox="0 0 10 10" aria-hidden="true">
        <path d="M2 5.2 4.1 7.3 8 3" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  if (state === "failed")
    return (
      <svg viewBox="0 0 10 10" aria-hidden="true">
        <path d="M3 3l4 4M7 3 3 7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
    );
  return null;
}

export function Stepper({ stages }: { stages: Stage[] | undefined }) {
  const merged = mergeStages(stages);
  const ref = useRef<HTMLOListElement>(null);
  const currentKey = merged.find((s) => s.state === "waiting" || s.state === "active")?.key;

  useEffect(() => {
    if (!currentKey || !ref.current) return;
    const el = ref.current.querySelector<HTMLElement>(`[data-key="${currentKey}"]`);
    const wrap = ref.current.parentElement;
    if (el && wrap && wrap.scrollWidth > wrap.clientWidth) {
      wrap.scrollLeft = el.offsetLeft - wrap.clientWidth / 2 + el.clientWidth / 2;
    }
  }, [currentKey]);

  return (
    <div className="stepper-wrap">
      <ol className="stepper" ref={ref} aria-label="Pipeline">
        {merged.map((s) => {
          const gate = isGateStage(s.key);
          const current = s.key === currentKey;
          const meta =
            s.state === "waiting"
              ? "Waiting for you"
              : [s.duration_ms ? formatDuration(s.duration_ms) : null, s.rounds > 1 ? `x${s.rounds}` : null]
                  .filter(Boolean)
                  .join("  ");
          return (
            <li
              key={s.key}
              data-key={s.key}
              className={`step ${s.state}${gate ? " is-gate" : ""}`}
              aria-current={current ? "step" : undefined}
            >
              <span className="node">
                <Glyph state={s.state} />
              </span>
              <span className="txt">
                <span className="lbl">{s.label}</span>
                <span className="sr-only">, {STATE_WORD[s.state] ?? s.state}</span>
                <span className="meta" style={{ display: "block" }}>
                  {meta}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function StepperSkeleton() {
  return <Stepper stages={[]} />;
}
