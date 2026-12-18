import { useId, useRef, useState, type KeyboardEvent } from "react";
import { ApiError, api, type Changes, type Gate, type GateAction, type GateAnswer, type PrTests, type DroppedStory } from "../api";
import {
  ACTION_LABELS,
  GATE_TITLE,
  NO_ROUND_LEFT_MESSAGE,
  approveConfirmText,
  approveNeedsConfirm,
  buildGateAnswer,
  canSendBack,
  roundLabel,
  sentMessage,
} from "../gate";
import { parseDiff } from "../diff";
import { useLeaveWarning } from "../hooks";
import { DiffView } from "./DiffView";
import { ArchitectureDiagram } from "./ArchitectureDiagram";
import { FailureMessage } from "./Panels";
import { StoryReview } from "./StoryReview";
import { Chevron } from "./ui";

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

export function GatePanel(props: GatePanelProps) {
  const { runId, gate, onAnswered, onConflict, disabledReason = null, submit = api.answerGate } = props;
  if (gate.kind === "story") {
    return (
      <StoryReview
        runId={runId}
        gate={gate}
        onAnswered={onAnswered}
        onConflict={onConflict}
        disabledReason={disabledReason}
        submit={submit}
      />
    );
  }
  return <AnswerPanel {...props} />;
}

/** The architecture and PR reviews: one answer for the whole gate. */
function AnswerPanel({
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
  const [confirmReject, setConfirmReject] = useState(false);
  // Approve with a comment typed asks first: the comment may have been meant as a send-back.
  const [confirmApprove, setConfirmApprove] = useState(false);
  const [sending, setSending] = useState<GateAction | null>(null);
  const [sent, setSent] = useState<GateAction | null>(null);
  const [commentError, setCommentError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const commentRef = useRef<HTMLTextAreaElement>(null);
  const rejectRef = useRef<HTMLButtonElement>(null);
  const approveRef = useRef<HTMLButtonElement>(null);
  const labels = ACTION_LABELS[gate.kind];
  const locked = disabledReason != null;
  const sendBackAllowed = canSendBack(gate);
  const round = roundLabel(gate);

  // Warn before leaving with an unsent comment.
  useLeaveWarning(sent === null && comment.trim() !== "");
  const title = GATE_TITLE[gate.kind];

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
    if (locked) return;
    const v = buildGateAnswer(gate.kind, action, { comment, callId: gate.call_id ?? undefined });
    if (!v.ok) {
      if (v.field === "comment") {
        setCommentError(v.message);
        commentRef.current?.focus();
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

  const cancelReject = () => {
    setConfirmReject(false);
    requestAnimationFrame(() => rejectRef.current?.focus());
  };

  const cancelApprove = () => {
    setConfirmApprove(false);
    requestAnimationFrame(() => approveRef.current?.focus());
  };

  const onApprove = () => {
    setCommentError(null);
    setSubmitError(null);
    if (approveNeedsConfirm(gate, comment)) {
      setConfirmReject(false);
      setConfirmApprove(true);
      return;
    }
    void send("approve");
  };

  const onConfirmKey = (e: KeyboardEvent<HTMLSpanElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (confirmApprove) cancelApprove();
      else cancelReject();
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
          {gate.kind === "architecture" ? <ArchitectureBlock gate={gate} /> : <PrBlock gate={gate} changes={changes} />}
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
                  : gate.kind === "architecture"
                    ? "What should change in the design…"
                    : "What should Coding change…"
              }
              onChange={(e) => {
                setComment(e.target.value);
                if (commentError) setCommentError(null);
                // The question was about the comment as it was; ask again on the next Approve.
                if (confirmApprove) setConfirmApprove(false);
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
            {confirmApprove ? (
              <span className="confirm-row" role="group" aria-label="Confirm approval" onKeyDown={onConfirmKey}>
                <span className="confirm-text">{approveConfirmText(gate.kind)}</span>
                <span className="confirm-btns">
                  <button
                    type="button"
                    className="btn btn-lg btn-primary"
                    disabled={busy}
                    onClick={() => void send("send_back")}
                    autoFocus
                  >
                    {btnLabel("send_back", "Send back instead")}
                  </button>
                  <button type="button" className="btn btn-lg btn-secondary" disabled={busy} onClick={() => void send("approve")}>
                    {btnLabel("approve", "Approve anyway")}
                  </button>
                  <button type="button" className="btn btn-lg btn-ghost" disabled={sending !== null} onClick={cancelApprove}>
                    Cancel
                  </button>
                </span>
              </span>
            ) : (
            <>
                <button
                  ref={approveRef}
                  type="button"
                  className="btn btn-lg btn-primary"
                  disabled={busy}
                  onClick={onApprove}
                >
                  {btnLabel("approve", labels.approve!)}
                </button>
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

function PrBlock({ gate, changes }: { gate: Gate; changes: Changes | null }) {
  const [more, setMore] = useState(false);
  const body = gate.pr?.body ?? "";
  const long = body.split("\n").length > 12 || body.length > 1200;
  return (
    <div className="pr-block">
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
        <div className="pr-changes">
          {changes.branch ? (
            <p className="meta-row" style={{ marginTop: 0 }}>
              <span>
                Branch <code>{changes.branch}</code>
              </span>
            </p>
          ) : null}
          <DroppedBlock dropped={gate.pr?.dropped} />
          {gate.pr?.tests !== undefined ? <TestsBlock tests={gate.pr.tests ?? null} /> : null}
          {/* files open when there are 3 or fewer (DESIGN.md, Diff view); the buttons sit beside, not below */}
          <DiffView diff={changes.diff} newFiles={changes.new_files} truncated={changes.truncated} />
        </div>
      ) : (
        <>
          <DroppedBlock dropped={gate.pr?.dropped} />
          {gate.pr?.tests !== undefined ? <TestsBlock tests={gate.pr.tests ?? null} /> : null}
          <p className="note">No change summary was recorded for this run.</p>
        </>
      )}
    </div>
  );
}

/** Stories dropped at the story review, beside the change, so the reviewer can check none
 * of them was built (REVIEW_GATES_SPEC "PR review panel"). Nothing when none was dropped. */
export function DroppedBlock({ dropped }: { dropped?: DroppedStory[] }) {
  if (!dropped || dropped.length === 0) return null;
  return (
    <section className="pr-tests pr-dropped" aria-label="Dropped stories">
      <h3>Dropped at the story review</h3>
      <p className="note">These should not be in this change.</p>
      <ul className="file-list">
        {dropped.map((d) => (
          <li key={d.id}>
            <span className="mono">{d.id}</span> {d.title || "Untitled"}
          </li>
        ))}
      </ul>
    </section>
  );
}

const OUTCOME_WORD: Record<string, string> = { passed: "Passed", failed: "Failed", skipped: "Skipped" };

/** The latest test results at the PR review (REVIEW_GATES_SPEC "PR review panel"). */
export function TestsBlock({ tests }: { tests: PrTests | null }) {
  const latest = tests?.latest ?? null;
  const newFiles = tests?.new_test_files ?? [];
  const cases = latest?.cases ?? [];
  return (
    <section className="pr-tests" aria-label="Tests">
      <h3>Tests</h3>
      {!latest ? (
        <p className="note">No tests ran in this run.</p>
      ) : (
        <>
          {latest.total != null ? (
            <p className="sum">
              {latest.passed ?? 0} passed,{" "}
              <span className={(latest.failed ?? 0) > 0 ? "danger-num" : undefined}>{latest.failed ?? 0} failed</span>,{" "}
              {latest.skipped ?? 0} skipped
            </p>
          ) : (
            <p className="sum">Status: {latest.status || "unknown"}</p>
          )}
          {tests?.fresh === false ? (
            <p className="tests-stale">Code changed after the last test run</p>
          ) : (
            <p className="note">Ran after the last change</p>
          )}
          {latest.failures.length > 0 ? (
            <ul className="failures">
              {latest.failures.map((f, i) => (
                <li key={i}>
                  <div className="name">{f.test}</div>
                  {f.message ? <FailureMessage text={f.message} /> : null}
                </li>
              ))}
            </ul>
          ) : null}
        </>
      )}
      {newFiles.length > 0 ? (
        <div className="part">
          <h4>New test files</h4>
          <ul className="file-list">
            {newFiles.map((f) => (
              <li key={f} className="mono">
                {f}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {cases.length > 0 ? (
        <details className="earlier test-cases">
          <summary>
            <Chevron /> All {cases.length} test {cases.length === 1 ? "case" : "cases"}
          </summary>
          <ul className="case-list reveal">
            {cases.map((c, i) => (
              <li key={`${c.test}-${i}`} className={`case-${c.outcome}`}>
                <span className="case-outcome">{OUTCOME_WORD[c.outcome] ?? c.outcome}</span>
                <span className="mono case-name">{c.test}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}

/** The architecture review: impact, summary, files and the document diff. */
function ArchitectureBlock({ gate }: { gate: Gate }) {
  const a = gate.architecture;
  if (!a) return <p className="note">The design summary is not available. Check the Timeline tab.</p>;
  const diff = a.docs_diff ?? "";
  const parsed = parseDiff(diff).length > 0;
  return (
    <div className="arch-block">
      <p>
        <span className="badge badge-neutral">{a.design_impact ? "Design changes" : "No design impact"}</span>
      </p>
      <div className="part prose">
        <h3>Summary</h3>
        <p className="story-text">{a.summary || "-"}</p>
      </div>
      {a.diagram !== undefined ? (
        <div className="part">
          <h3>Architecture after this change</h3>
          <ArchitectureDiagram diagram={a.diagram} />
        </div>
      ) : null}
      <div className="part">
        <h3>Files changed</h3>
        {a.files.length > 0 ? (
          <ul className="file-list">
            {a.files.map((f) => (
              <li key={f} className="mono">
                {f}
              </li>
            ))}
          </ul>
        ) : (
          <p className="note">No documents changed.</p>
        )}
      </div>
      {diff.trim() ? (
        <div className="part">
          <h3>Document changes</h3>
          {parsed ? <DiffView diff={diff} /> : <pre className="codeblock">{diff}</pre>}
        </div>
      ) : null}
    </div>
  );
}
