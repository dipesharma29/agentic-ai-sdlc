import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Gate } from "../api";
import { agentLabel, formatClock, isoTitle } from "../format";
import { roundLabel } from "../gate";
import { isAtBottom, onNewItems, type StreamItem } from "../stream";

/** "Story review needs you, round 1 of 2". */
export function gateCardTitle(gate: Gate): string {
  const name = gate.kind === "story" ? "Story review" : gate.kind === "architecture" ? "Architecture review" : "PR review";
  const round = roundLabel(gate);
  return `${name} needs you${round ? `, ${round.charAt(0).toLowerCase()}${round.slice(1)}` : ""}`;
}

/** One line that says what the gate is about. */
export function gateSummary(gate: Gate): string {
  if (gate.kind === "story") {
    const list = gate.story?.stories ?? [];
    if (list.length > 1) {
      const head = gate.story?.feature_summary?.trim();
      const n = `${list.length} stories`;
      return head ? `${n}: ${head}` : `${n}: ${list.map((s) => s.title || s.id).join("; ")}`;
    }
    return list[0]?.user_story || gate.story?.user_story || "The team proposed a user story.";
  }
  if (gate.kind === "architecture") {
    const a = gate.architecture;
    if (!a) return "The Architecture agent wants its design reviewed.";
    return `${a.design_impact ? "Design changes" : "No design impact"}: ${a.summary || "no summary given."}`;
  }
  return gate.pr?.title || "The team wants to open a pull request.";
}

function When({ ts }: { ts: string }) {
  return (
    <time className="st-time" dateTime={isoTitle(ts)} title={isoTitle(ts)}>
      {formatClock(ts)}
    </time>
  );
}

const LONG = 600;

function MessageText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > LONG || text.split("\n").length > 10;
  return (
    <>
      {/* Plain text: line breaks kept by CSS, never parsed as markup. */}
      <p className={`msg-text${long && !open ? " clamped" : ""}`}>{text}</p>
      {long ? (
        <button type="button" className="link-btn" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? "Show less" : "Show more"}
        </button>
      ) : null}
    </>
  );
}

function Row({ item }: { item: StreamItem }) {
  switch (item.kind) {
    case "message":
      return (
        <li className="st-msg">
          <div className="st-head">
            <span className="st-author">{agentLabel(item.agent)}</span>
            <When ts={item.ts} />
          </div>
          <MessageText text={item.text} />
        </li>
      );
    case "agent":
      return (
        <li className="st-agent">
          <span>{item.title}</span>
          <When ts={item.ts} />
        </li>
      );
    case "tool":
      return (
        <li className={`st-line${item.status === "error" ? " bad" : ""}`}>
          <span className="st-kind">tool</span>
          <span className="st-text" title={item.detail ?? undefined}>
            <span className="st-tool">
              {item.title}
              {item.detail ? ":" : ""}
            </span>
            {item.detail ? <span className="st-detail"> {item.detail}</span> : null}
          </span>
          <When ts={item.ts} />
        </li>
      );
    case "tests": {
      const failed = item.failed > 0;
      return (
        <li className={`st-line st-tests${failed ? " bad" : ""}`}>
          <span className="st-kind">tests</span>
          <span className="st-text">
            {item.total == null ? (
              <span>Tests could not run</span>
            ) : (
              <span>
                {item.passed} passed, <span className={failed ? "danger-num" : undefined}>{item.failed} failed</span>, {item.skipped} skipped
              </span>
            )}
            <span className="st-detail"> {agentLabel(item.agent)}</span>
          </span>
          <When ts={item.ts} />
        </li>
      );
    }
    case "decision":
      return (
        <li className="st-decision">
          <span className="st-kind">you</span>
          <span className="st-text">
            {item.title}
            {item.detail ? <span className="st-detail"> {item.detail}</span> : null}
          </span>
          <When ts={item.ts} />
        </li>
      );
    case "error":
      return (
        <li className="st-line bad">
          <span className="st-kind">error</span>
          <span className="st-text" title={item.detail ?? undefined}>
            {item.title}
            {item.detail ? ":" : ""}
            {item.detail ? <span className="st-detail"> {item.detail}</span> : null}
          </span>
          <When ts={item.ts} />
        </li>
      );
  }
}

export interface StreamProps {
  items: StreamItem[];
  /** Shown after the last item: the open gate card. */
  footer?: ReactNode;
  empty?: ReactNode;
  /** Changing this (a new run) jumps to the end and follows again. */
  resetKey?: string;
  /** Announce new items to screen readers (off while replaying: a step a second is noise). */
  announce?: boolean;
}

/**
 * Chat-style activity list. It follows new items while the user is at the bottom; once they
 * scroll up it stays put and a "New activity" button brings them back.
 */
export function Stream({ items, footer, empty, resetKey, announce = true }: StreamProps) {
  const ref = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const count = useRef(0);
  const [unseen, setUnseen] = useState(false);
  const hasFooter = footer != null && footer !== false;
  const total = items.length + (hasFooter ? 1 : 0);

  const toBottom = () => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  };

  useLayoutEffect(() => {
    following.current = true;
    count.current = 0;
    setUnseen(false);
  }, [resetKey]);

  useLayoutEffect(() => {
    const what = onNewItems(following.current, count.current, total);
    count.current = total;
    if (what === "scroll") toBottom();
    else if (what === "notify") setUnseen(true);
  }, [total, items, footer]);

  const onScroll = () => {
    const el = ref.current;
    if (!el) return;
    following.current = isAtBottom(el);
    if (following.current) setUnseen(false);
  };

  return (
    <div className="stream">
      <div
        className="stream-scroll"
        ref={ref}
        onScroll={onScroll}
        role="log"
        aria-label="Activity"
        aria-live={announce ? "polite" : "off"}
        aria-relevant="additions"
        tabIndex={0}
      >
        {items.length === 0 && !hasFooter ? empty : null}
        {items.length > 0 ? (
          <ol className="stream-list">
            {items.map((it) => (
              <Row key={it.key} item={it} />
            ))}
          </ol>
        ) : null}
        {footer}
      </div>
      {unseen ? (
        <button
          type="button"
          className="btn btn-secondary btn-sm stream-new"
          onClick={() => {
            following.current = true;
            setUnseen(false);
            toBottom();
          }}
        >
          New activity
        </button>
      ) : null}
    </div>
  );
}
