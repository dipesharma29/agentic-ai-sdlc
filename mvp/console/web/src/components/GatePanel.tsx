import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { ApiError, api, type Changes, type Gate, type GateAction, type GateAnswer } from "../api";
import { ACTION_LABELS, NO_ROUND_LEFT_MESSAGE, buildGateAnswer, canSendBack, roundLabel, sentMessage } from "../gate";
import { DiffView } from "./DiffView";

export interface GatePanelProps {
  runId: string;
  gate: Gate;
  changes: Changes | null;
  /** Called after a successful answer; the parent reloads the run. */
  onAnswered: () => void;
  /** Called on 409: the gate was already answered or changed. */
  onConflict: (message: string) => void;
  /**
   * When set, the gate is shown read-only with this sentence: answers cannot be sent
   * (ADK is down, or the gate is known only from the audit trail).
   */
  disabledReason?: string | null;
  /** Injected for tests. */
  submit?: (runId: string, answer: GateAnswer) => Promise<unknown>;
}

export const CONFLICT_MESSAGE = "This gate was already answered or changed. Refreshed.";
export const ADK_DOWN_MESSAGE =
  "The dev team service is not reachable, so answers cannot be sent. Your comment is kept.";
export const TRAIL_ONLY_MESSAGE =
  "The dev team service has no open session for this run, so this gate can only be read here. Answers are disabled.";
export const REJECT_CONFIRM = "Stop this run?";
export const REJECT_CONFIRM_WITH_COMMENT = "Stop this run? Your comment will not be saved; use Send back to keep it.";
export const REJECT_CONFIRM_NO_SEND_BACK = "Stop this run? Your comment will not be saved.";

/** The sentence to show when the answer could not be sent. */
export function submitErrorText(e: unknown): string {
  if (e instanceof ApiError && (e.status === 502 || e.status === 503 || e.status === 504)) return ADK_DOWN_MESSAGE;
  // 422: the server refused the answer and says why in plain words (e.g. no round left).
  if (e instanceof ApiError && e.status === 422 && e.message.trim()) return e.message.trim();
  const msg = e instanceof Error ? e.message : String(e);
  return `Could not send the answer: ${msg}`;
}

export function GatePanel({
  runId,
  gate,
  changes,
  onAnswered,
  onConflict,
  disabledReason = null,
  submit = api.answerGate,
}: GatePanelProps) {
  const id = useId();
  const [comment, setComment] = useState("");
  const [editing, setEditing] = useState(false);
  const [edited, setEdited] = useState("");
  const [confirmReject, setConfirmReject] = useState(false);
  const [sending, setSending] = useState<GateAction | null>(null);
  const [sent, setSent] = useState<GateAction | null>(null);
  const [commentError, setCommentError] = useState<string | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const commentRef = useRef<HTMLTextAreaElement>(null);
  const editRef = useRef<HTMLTextAreaElement>(null);
  const rejectRef = useRef<HTMLButtonElement>(null);
  const labels = ACTION_LABELS[gate.kind];
  const locked = disabledReason != null;
  const sendBackAllowed = canSendBack(gate);
  const round = roundLabel(gate);

  // Warn before leaving with an unsent comment or edited story.
  const dirty = sent === null && (comment.trim() !== "" || (editing && edited.trim() !== ""));
  useEffect(() => {
    if (!dirty) return;
    const onLeave = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onLeave);
    return () => window.removeEventListener("beforeunload", onLeave);
  }, [dirty]);
  const title = gate.kind === "story" ? "Story review: waiting for you" : "PR review: waiting for you";

  if (sent) {
    return (
      <p className="gate-sent" role="status">
        {sentMessage(gate.kind, sent)}
      </p>
    );
  }

  const send = async (action: GateAction) => {
    setSubmitError(null);
    setCommentError(null);
    setEditError(null);
    if (locked) return;
    const v = buildGateAnswer(gate.kind, action, { comment, editedStory: edited, callId: gate.call_id ?? undefined });
    if (!v.ok) {
      if (v.field === "comment") {
        setCommentError(v.message);
        commentRef.current?.focus();
      } else if (v.field === "edited_story") {
        setEditError(v.message);
        editRef.current?.focus();
      } else {
        setSubmitError(v.message);
      }
      return;
    }
    setSending(action);
    try {
      await submit(runId, v.answer);
      setSent(action);
      onAnswered();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        onConflict(CONFLICT_MESSAGE);
        return;
      }
      setSubmitError(submitErrorText(e));
    } finally {
      setSending(null);
    }
  };

  const busy = sending !== null || locked;
  const btnLabel = (a: GateAction, idle: string) => (sending === a ? "Sending…" : idle);
  const commentHelpId = `${id}-comment-help`;
  const commentErrId = `${id}-comment-err`;

  const startEdit = () => {
    setEdited(gate.story?.text || storyToText(gate));
    setEditError(null);
    setCommentError(null);
    setSubmitError(null);
    setEditing(true);
    setConfirmReject(false);
    requestAnimationFrame(() => editRef.current?.focus());
  };

  const cancelReject = () => {
    setConfirmReject(false);
    requestAnimationFrame(() => rejectRef.current?.focus());
  };

  const onConfirmKey = (e: KeyboardEvent<HTMLSpanElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      cancelReject();
    }
  };

  return (
    <section className={`gate${locked ? " gate-locked" : ""}`} aria-labelledby={`${id}-title`}>
      <header className="gate-head">
        <h2 id={`${id}-title`}>{title}</h2>
        <span className="hint">
          {round ? <span className="gate-round">{round}</span> : null}
          Your answer goes back to the team
        </span>
      </header>
      <div className="gate-body">
        <div className="gate-main">
          {gate.kind === "story" ? (
            editing ? (
              <div className="field prose">
                <label className="label" htmlFor={`${id}-edit`}>
                  Edited story
                </label>
                <textarea
                  id={`${id}-edit`}
                  ref={editRef}
                  className="textarea tall"
                  rows={10}
                  value={edited}
                  onChange={(e) => {
                    setEdited(e.target.value);
                    if (editError) setEditError(null);
                  }}
                  aria-invalid={editError ? true : undefined}
                  aria-describedby={editError ? `${id}-edit-err` : undefined}
                />
                {editError ? (
                  <p id={`${id}-edit-err`} className="field-error" role="alert">
                    {editError}
                  </p>
                ) : null}
              </div>
            ) : (
              <StoryBlock gate={gate} />
            )
          ) : (
            <PrBlock gate={gate} changes={changes} />
          )}
        </div>

        <div className="gate-side">
          {locked ? (
            <p className="gate-locked-note" role="status">
              {disabledReason}
            </p>
          ) : null}
          {!sendBackAllowed ? (
            <p className="gate-round-note" role="note">
              {NO_ROUND_LEFT_MESSAGE}
            </p>
          ) : null}
          <div className="field">
            <label className="label" htmlFor={`${id}-comment`}>
              Comment
            </label>
            <textarea
              id={`${id}-comment`}
              ref={commentRef}
              className="textarea"
              rows={3}
              value={comment}
              placeholder={
                !sendBackAllowed
                  ? "Feedback for the record (optional)…"
                  : gate.kind === "story"
                    ? "What should change in the story…"
                    : "What should Coding change…"
              }
              onChange={(e) => {
                setComment(e.target.value);
                if (commentError) setCommentError(null);
              }}
              aria-invalid={commentError ? true : undefined}
              aria-describedby={commentError ? `${commentErrId} ${commentHelpId}` : commentHelpId}
            />
            {commentError ? (
              <p id={commentErrId} className="field-error" role="alert">
                {commentError}
              </p>
            ) : null}
            <p id={commentHelpId} className="helper">
              {sendBackAllowed ? "Required to send back. Saved as feedback." : "Saved as feedback when you approve."}
            </p>
          </div>

          <div className="gate-actions">
            {editing ? (
              <>
                <button type="button" className="btn btn-lg btn-primary" disabled={busy} onClick={() => void send("edit")}>
                  {btnLabel("edit", "Save and approve")}
                </button>
                <button type="button" className="btn btn-lg btn-ghost" disabled={sending !== null} onClick={() => setEditing(false)}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="btn btn-lg btn-primary"
                  disabled={busy}
                  onClick={() => void send("approve")}
                >
                  {btnLabel("approve", labels.approve!)}
                </button>
                {gate.kind === "story" ? (
                  <button type="button" className="btn btn-lg btn-secondary" disabled={busy} onClick={startEdit}>
                    {labels.edit}
                  </button>
                ) : null}
                {sendBackAllowed ? (
                  <button
                    type="button"
                    className="btn btn-lg btn-secondary"
                    disabled={busy}
                    onClick={() => void send("send_back")}
                  >
                    {btnLabel("send_back", labels.send_back!)}
                  </button>
                ) : null}
                {confirmReject ? (
                  <span className="push confirm-row" onKeyDown={onConfirmKey}>
                    <span className="confirm-text">
                      {!comment.trim()
                        ? REJECT_CONFIRM
                        : sendBackAllowed
                          ? REJECT_CONFIRM_WITH_COMMENT
                          : REJECT_CONFIRM_NO_SEND_BACK}
                    </span>
                    <span className="confirm-btns">
                      <button
                        type="button"
                        className="btn btn-lg btn-danger"
                        disabled={busy}
                        onClick={() => void send("reject")}
                      >
                        {btnLabel("reject", "Reject and stop")}
                      </button>
                      <button
                        type="button"
                        className="btn btn-lg btn-ghost"
                        disabled={sending !== null}
                        onClick={cancelReject}
                        autoFocus
                      >
                        Cancel
                      </button>
                    </span>
                  </span>
                ) : (
                  <span className="push">
                    <button
                      ref={rejectRef}
                      type="button"
                      className="btn btn-lg btn-danger-ghost"
                      disabled={busy}
                      onClick={() => {
                        setCommentError(null);
                        setSubmitError(null);
                        setConfirmReject(true);
                      }}
                    >
                      {labels.reject}
                    </button>
                  </span>
                )}
              </>
            )}
          </div>
          {submitError ? (
            <p className="field-error" role="alert">
              {submitError}
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function storyToText(gate: Gate): string {
  const s = gate.story;
  if (!s) return "";
  const lines = [s.user_story, "", "Acceptance criteria:"];
  s.acceptance_criteria.forEach((c, i) => lines.push(`${i + 1}. ${c}`));
  if (s.out_of_scope) lines.push("", `Out of scope: ${s.out_of_scope}`);
  return lines.join("\n");
}

export function StoryBody({
  user_story,
  acceptance_criteria,
  out_of_scope,
  fallback,
}: {
  user_story: string;
  acceptance_criteria: string[];
  out_of_scope: string;
  fallback?: string;
}) {
  if (!user_story && acceptance_criteria.length === 0 && fallback) {
    return <p className="story-text prose">{fallback}</p>;
  }
  return (
    <div className="story-block">
      <div className="part">
        <h3>User story</h3>
        <p className="story-text">{user_story || "-"}</p>
      </div>
      {acceptance_criteria.length > 0 ? (
        <div className="part">
          <h3>Acceptance criteria</h3>
          <ol className="criteria">
            {acceptance_criteria.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ol>
        </div>
      ) : null}
      {out_of_scope ? (
        <div className="part">
          <h3>Out of scope</h3>
          <p style={{ whiteSpace: "pre-wrap" }}>{out_of_scope}</p>
        </div>
      ) : null}
    </div>
  );
}

function StoryBlock({ gate }: { gate: Gate }) {
  const s = gate.story;
  if (!s) return <p className="note">The story text is not available. Check the Timeline tab.</p>;
  return (
    <StoryBody
      user_story={s.user_story}
      acceptance_criteria={s.acceptance_criteria ?? []}
      out_of_scope={s.out_of_scope}
      fallback={s.text}
    />
  );
}

function PrBlock({ gate, changes }: { gate: Gate; changes: Changes | null }) {
  const [more, setMore] = useState(false);
  const body = gate.pr?.body ?? "";
  const long = body.split("\n").length > 12 || body.length > 1200;
  return (
    <div style={{ display: "grid", gap: 20 }}>
      {gate.pr ? (
        <div className="prose" style={{ display: "grid", gap: 8 }}>
          <p className="pr-title">{gate.pr.title}</p>
          {body ? (
            <>
              <p className={`pr-body${long && !more ? " clamped" : ""}`}>{body}</p>
              {long ? (
                <button type="button" className="link-btn" style={{ justifySelf: "start" }} onClick={() => setMore((m) => !m)} aria-expanded={more}>
                  {more ? "Show less" : "Show more"}
                </button>
              ) : null}
            </>
          ) : null}
        </div>
      ) : null}
      {changes ? (
        <div style={{ display: "grid", gap: 8 }}>
          {changes.branch ? (
            <p className="meta-row" style={{ marginTop: 0 }}>
              <span>
                Branch <code>{changes.branch}</code>
              </span>
            </p>
          ) : null}
          {/* files open when there are 3 or fewer (DESIGN.md, Diff view); the buttons sit beside, not below */}
          <DiffView diff={changes.diff} newFiles={changes.new_files} truncated={changes.truncated} />
        </div>
      ) : (
        <p className="note">No change summary was recorded for this run.</p>
      )}
    </div>
  );
}
