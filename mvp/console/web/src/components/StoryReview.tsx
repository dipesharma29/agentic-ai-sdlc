// Story review: one decision per story (REVIEW_GATES_SPEC section 3, "Story review panel").
import { useId, useRef, useState, type KeyboardEvent } from "react";
import { ApiError, type Gate, type GateAnswer, type Story, type StoryChoice } from "../api";
import {
  CHOICE_LABELS,
  GATE_TITLE,
  allDropped,
  buildStoryAnswer,
  canSendBack,
  draftFor,
  isLegacyStoryGate,
  otherWarnings,
  roundLabel,
  sentMessage,
  storiesOf,
  storyChoices,
  storySentMessage,
  tallyLine,
  tallyStories,
  warningsFor,
  type StoryDraft,
  type StoryFieldError,
} from "../gate";
import { useLeaveWarning } from "../hooks";
import { CONFLICT_MESSAGE, submitErrorText } from "./GatePanel";
import { Chevron } from "./ui";

export const STORY_NO_ROUND_LEFT_MESSAGE =
  "No revision round is left, so stories cannot be sent back. Approve, edit or drop each one.";
export const REJECT_ALL_CONFIRM = "Stop this run? Every story is rejected.";

export interface StoryReviewProps {
  runId: string;
  gate: Gate;
  onAnswered: () => void;
  onConflict: (message: string) => void;
  disabledReason: string | null;
  submit: (runId: string, answer: GateAnswer) => Promise<unknown>;
}

export function StoryReview({ runId, gate, onAnswered, onConflict, disabledReason, submit }: StoryReviewProps) {
  const id = useId();
  const stories = storiesOf(gate.story);
  const warnings = gate.story?.plain_language_warnings ?? [];
  const sizeWarnings = gate.story?.size_warnings ?? [];
  const sendBackAllowed = canSendBack(gate);
  const legacy = isLegacyStoryGate(gate);
  const round = roundLabel(gate);
  const locked = disabledReason != null;

  const [drafts, setDrafts] = useState<Record<string, StoryDraft>>(() =>
    Object.fromEntries(stories.filter((s) => !s.locked).map((s) => [s.id, draftFor(s)])),
  );
  const [comment, setComment] = useState("");
  const [errors, setErrors] = useState<Record<string, StoryFieldError>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [sending, setSending] = useState<"decide" | "reject" | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [confirmReject, setConfirmReject] = useState(false);
  const fieldRefs = useRef<Record<string, HTMLTextAreaElement | null>>({});
  const rejectRef = useRef<HTMLButtonElement>(null);

  const draftOf = (s: Story): StoryDraft => drafts[s.id] ?? draftFor(s);
  const tally = tallyStories(stories, drafts);
  const noneLeft = allDropped(tally);

  const dirty =
    sent === null &&
    (comment.trim() !== "" ||
      stories.some((s) => {
        const d = drafts[s.id];
        return !!d && (d.comment.trim() !== "" || (d.choice === "edit" && d.edited.trim() !== s.user_story.trim()));
      }));
  useLeaveWarning(dirty);

  if (sent) {
    return (
      <p className="gate-sent" role="status">
        {sent}
      </p>
    );
  }

  const update = (s: Story, patch: Partial<StoryDraft>) => {
    setDrafts((prev) => ({ ...prev, [s.id]: { ...(prev[s.id] ?? draftFor(s)), ...patch } }));
    if (errors[s.id]) {
      setErrors((prev) => {
        const next = { ...prev };
        delete next[s.id];
        return next;
      });
    }
    setFormError(null);
    setSubmitError(null);
  };

  const choose = (s: Story, choice: StoryChoice) => {
    update(s, { choice });
    setConfirmReject(false);
    if (choice === "edit" || choice === "send_back") {
      requestAnimationFrame(() => fieldRefs.current[`${s.id}-${choice === "edit" ? "edited" : "comment"}`]?.focus());
    }
  };

  const post = async (kind: "decide" | "reject", answer: GateAnswer, note: string) => {
    setSending(kind);
    try {
      await submit(runId, answer);
      setSent(note);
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

  const submitDecisions = () => {
    setSubmitError(null);
    setFormError(null);
    if (locked) return;
    const v = buildStoryAnswer(stories, drafts, {
      comment,
      callId: gate.call_id ?? undefined,
      canSendBack: sendBackAllowed,
      legacy,
    });
    if (!v.ok) {
      setErrors(v.errors);
      setFormError(v.message);
      const first = stories.find((s) => v.errors[s.id]);
      if (first) fieldRefs.current[`${first.id}-${v.errors[first.id].field}`]?.focus();
      return;
    }
    void post("decide", v.answer, storySentMessage(tally));
  };

  const rejectAll = () => {
    if (locked) return;
    const answer: GateAnswer = gate.call_id ? { action: "reject", call_id: gate.call_id } : { action: "reject" };
    void post("reject", answer, sentMessage("story", "reject"));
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

  const busy = sending !== null || locked;
  const loose = otherWarnings(stories, warnings);
  const summaryText = gate.story?.feature_summary?.trim() ?? "";

  return (
    <section className={`gate gate-stories${locked ? " gate-locked" : ""}`} aria-labelledby={`${id}-title`}>
      <header className="gate-head">
        <h2 id={`${id}-title`}>{GATE_TITLE.story}</h2>
        <span className="hint">
          {round ? <span className="gate-round">{round}</span> : null}
          Decide on each story
        </span>
      </header>
      <div className="gate-body">
        <div className="gate-main">
          {summaryText ? (
            <div className="feature-summary prose">
              <h3>Feature</h3>
              <p>{summaryText}</p>
            </div>
          ) : null}
          {loose.length > 0 ? (
            <p className="plain-note">Plain-language check: {loose.join(", ")}</p>
          ) : null}
          {stories.length === 0 ? (
            <p className="note">The story text is not available. Check the Timeline tab.</p>
          ) : (
            <ol className="story-cards" aria-label={`${stories.length} ${stories.length === 1 ? "story" : "stories"}`}>
              {stories.map((s) => (
                <StoryCard
                  key={s.id}
                  story={s}
                  draft={draftOf(s)}
                  warnings={warningsFor(s.id, warnings)}
                  sizeWarnings={warningsFor(s.id, sizeWarnings)}
                  error={errors[s.id] ?? null}
                  sendBackAllowed={sendBackAllowed}
                  legacy={legacy}
                  disabled={busy}
                  onChoose={(c) => choose(s, c)}
                  onChange={(patch) => update(s, patch)}
                  fieldRef={(key, el) => {
                    fieldRefs.current[`${s.id}-${key}`] = el;
                  }}
                />
              ))}
            </ol>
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
              {STORY_NO_ROUND_LEFT_MESSAGE}
            </p>
          ) : null}
          <p className="story-tally" role="status" aria-live="polite">
            {tallyLine(tally)}
            {tally.edited > 0 ? <span className="note"> ({tally.edited} edited)</span> : null}
          </p>
          {noneLeft ? (
            <p className="helper" id={`${id}-none`}>
              Every story is dropped. To stop the run, use Reject all instead.
            </p>
          ) : null}
          <div className="field">
            <label className="label" htmlFor={`${id}-comment`}>
              Comment on the whole set
            </label>
            <textarea
              id={`${id}-comment`}
              className="textarea"
              rows={2}
              value={comment}
              placeholder="Optional. Saved as feedback…"
              onChange={(e) => setComment(e.target.value)}
            />
          </div>
          <div className="gate-actions">
            <button
              type="button"
              className="btn btn-lg btn-primary"
              disabled={busy || noneLeft || stories.length === 0}
              aria-describedby={noneLeft ? `${id}-none` : undefined}
              onClick={submitDecisions}
            >
              {sending === "decide" ? "Sending…" : "Submit decisions"}
            </button>
            {confirmReject ? (
              <span className="push confirm-row" onKeyDown={onConfirmKey}>
                <span className="confirm-text">{REJECT_ALL_CONFIRM}</span>
                <span className="confirm-btns">
                  <button type="button" className="btn btn-lg btn-danger" disabled={busy} onClick={rejectAll}>
                    {sending === "reject" ? "Sending…" : "Reject all and stop"}
                  </button>
                  <button type="button" className="btn btn-lg btn-ghost" disabled={sending !== null} onClick={cancelReject} autoFocus>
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
                    setSubmitError(null);
                    setConfirmReject(true);
                  }}
                >
                  Reject all
                </button>
              </span>
            )}
          </div>
          {formError ? (
            <p className="field-error" role="alert">
              {formError}
            </p>
          ) : null}
          {Object.keys(errors).length > 0 ? (
            <p className="field-error" role="alert">
              {Object.keys(errors).length === 1 ? "One story needs" : `${Object.keys(errors).length} stories need`} your
              attention above.
            </p>
          ) : null}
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

interface StoryCardProps {
  story: Story;
  draft: StoryDraft;
  warnings: string[];
  /** What the size check found on this story, e.g. "3 acceptance criteria". */
  sizeWarnings: string[];
  error: StoryFieldError | null;
  sendBackAllowed: boolean;
  legacy: boolean;
  disabled: boolean;
  onChoose: (c: StoryChoice) => void;
  onChange: (patch: Partial<StoryDraft>) => void;
  fieldRef: (key: "comment" | "edited", el: HTMLTextAreaElement | null) => void;
}

function StoryCard({
  story: s,
  draft,
  warnings,
  sizeWarnings,
  error,
  sendBackAllowed,
  legacy,
  disabled,
  onChoose,
  onChange,
  fieldRef,
}: StoryCardProps) {
  const id = useId();
  const [showComment, setShowComment] = useState(false);
  const commentRef = useRef<HTMLTextAreaElement | null>(null);
  const choices = storyChoices(legacy, sendBackAllowed);
  const choice = draft.choice === "send_back" && !sendBackAllowed ? "approve" : draft.choice;
  const commentOpen = choice === "send_back" || choice === "drop" || showComment || draft.comment.trim() !== "";
  const name = s.title ? `${s.id}: ${s.title}` : s.id;
  const commentErr = error?.field === "comment" ? error.message : null;
  const editErr = error?.field === "edited" ? error.message : null;

  return (
    <li className={`story-card${s.locked ? " is-locked" : ""} choice-${s.locked ? "locked" : choice}`} aria-labelledby={`${id}-h`}>
      <header className="story-card-head">
        <h3 id={`${id}-h`}>
          <span className="story-id mono">{s.id}</span>
          {s.title ? <span className="story-title">{s.title}</span> : null}
        </h3>
        {s.locked ? <span className="badge badge-success">Approved in an earlier round</span> : null}
        {!s.locked && choice === "drop" ? <span className="badge badge-neutral">Dropped</span> : null}
      </header>

      {choice === "edit" && !s.locked ? (
        <div className="field">
          <label className="label" htmlFor={`${id}-edit`}>
            Edited user story
          </label>
          <textarea
            id={`${id}-edit`}
            ref={(el) => fieldRef("edited", el)}
            className="textarea"
            rows={4}
            value={draft.edited}
            disabled={disabled}
            onChange={(e) => onChange({ edited: e.target.value })}
            aria-invalid={editErr ? true : undefined}
            aria-describedby={editErr ? `${id}-edit-err` : undefined}
          />
          {editErr ? (
            <p id={`${id}-edit-err`} className="field-error" role="alert">
              {editErr}
            </p>
          ) : null}
        </div>
      ) : (
        <p className="story-text">{s.user_story || "-"}</p>
      )}

      {s.acceptance_criteria.length > 0 ? (
        <div className="part">
          <h4>Acceptance criteria</h4>
          <ol className="criteria">
            {s.acceptance_criteria.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ol>
        </div>
      ) : null}
      {s.out_of_scope ? (
        <div className="part">
          <h4>Out of scope</h4>
          <p style={{ whiteSpace: "pre-wrap" }}>{s.out_of_scope}</p>
        </div>
      ) : null}
      {warnings.length > 0 ? (
        <p className="plain-note">Plain-language check: still uses {warnings.join(", ")}</p>
      ) : null}
      {sizeWarnings.length > 0 ? (
        <p className="plain-note">Size check: {sizeWarnings.join(", ")}. Consider sending it back to be split.</p>
      ) : null}
      {s.technical_notes ? (
        <details className="tech-notes">
          <summary>
            <Chevron /> Technical notes (for developers)
          </summary>
          <p className="reveal">{s.technical_notes}</p>
        </details>
      ) : null}

      {s.locked ? null : (
        <div className="story-decide">
          <div className="segmented story-choice" role="group" aria-label={`Decision on ${name}`}>
            {choices.map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={choice === c}
                disabled={disabled}
                onClick={() => onChoose(c)}
              >
                {CHOICE_LABELS[c]}
              </button>
            ))}
          </div>
          {commentOpen ? (
            <div className="field">
              <label className="label" htmlFor={`${id}-comment`}>
                {choice === "send_back" ? `What should change in ${s.id}` : `Comment on ${s.id}`}
              </label>
              <textarea
                id={`${id}-comment`}
                ref={(el) => {
                  commentRef.current = el;
                  fieldRef("comment", el);
                }}
                className="textarea"
                rows={2}
                value={draft.comment}
                disabled={disabled}
                placeholder={choice === "send_back" ? "Required to send back…" : "Optional. Saved as feedback…"}
                onChange={(e) => onChange({ comment: e.target.value })}
                aria-invalid={commentErr ? true : undefined}
                aria-describedby={commentErr ? `${id}-comment-err` : undefined}
              />
              {commentErr ? (
                <p id={`${id}-comment-err`} className="field-error" role="alert">
                  {commentErr}
                </p>
              ) : null}
            </div>
          ) : (
            <button type="button" className="link-btn" disabled={disabled} onClick={() => {
                setShowComment(true);
                requestAnimationFrame(() => commentRef.current?.focus());
              }}
            >
              Add a comment
            </button>
          )}
        </div>
      )}
    </li>
  );
}
