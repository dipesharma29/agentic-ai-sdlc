"""The dev team's run guards and its first two human gates: the stories and the design.

Everything here is enforced in code, not asked for in a prompt:
- a new run starts with no verdicts left over from an earlier run in the same session;
- after the Orchestrator, the work is on an agent/ branch, or the run stops;
- Code Analysis proposes 1 to 5 small stories with submit_stories, in plain language
  (checked by code); a human approves, edits, sends back or drops each one, or rejects
  the whole set; approved stories are locked for later rounds;
- the Architecture agent submits its design with submit_architecture, with the document
  diff collected by code; a human approves it, sends it back, or rejects it;
- rounds are counted per gate opening; a send-back in the last round has no round left;
- no code is changed unless both the stories and the design were approved;
- the approved stories are written to the target repo as docs/stories/<session_id>.md, so
  the pull request carries them;
- a human who rejects the pull request with a reason sends the work back to Coding for
  another round; with no reason, or with no send-back left (the human's send-backs are
  counted apart from Code Review's rounds), the run stops;
- every human decision is saved to the feedback store, and past corrections for the same
  repository (send-backs and rejections with a comment, not switched off by a human on the
  console's Feedback page) are given to the next run as lessons.

The decisions themselves live in gate_logic.py (standard library only, tested in CI).
"""

import functools
import logging
import os
from datetime import UTC, datetime

from google.adk.agents.callback_context import CallbackContext
from google.adk.models import LlmRequest, LlmResponse
from google.adk.tools import FunctionTool, ToolContext
from google.adk.tools.base_tool import BaseTool
from google.genai import types
from pydantic import BaseModel, Field

from feedback.store import Decision, SqliteFeedbackStore

from . import gate_logic as logic
from . import tools

log = logging.getLogger(__name__)
LESSONS_PER_RUN = 5


@functools.cache
def _feedback_store() -> SqliteFeedbackStore:
    """One SQLite store per process, at FEEDBACK_DB (default mvp/data/feedback.db)."""
    return SqliteFeedbackStore()


def _repo() -> str:
    """The repository the decisions are about: GITHUB_REPO, else the clone's folder name."""
    return os.getenv("GITHUB_REPO") or tools.REPO.name


def _record(stage: str, decision: str, comment: str, story: str, run_id: str) -> bool:
    """Save one human decision. A failure is logged and reported, never raised: losing a
    feedback row must not lose the run."""
    head = tools._git("rev-parse", "--short", "HEAD").stdout.strip()
    try:
        _feedback_store().record(Decision(
            repo=_repo(), stage=stage, decision=decision, comment=comment, story=story,
            run_id=run_id, commit=head,
            agent_models={"team": os.getenv("TEAM_MODEL", "gemini-3.5-flash-lite"),
                          "review": os.getenv("REVIEW_MODEL", "gemini-3.5-flash")}))
        return True
    except Exception:  # noqa: BLE001 - any store failure; the run goes on
        log.exception("Could not record the %s decision", stage)
        return False


# ---------- run guards ----------

def start_run(callback_context: CallbackContext) -> None:
    """before_agent_callback for the Orchestrator: clear the previous run's state and load
    lessons from past human decisions on this repository.

    The Orchestrator runs only at the start of a run, never when a paused run resumes, so
    this never clears an approval the resumed run still needs.
    """
    state = callback_context.state
    # An earlier run that ended without a pull request left its files uncommitted on its
    # branch; without this, create_branch refuses and the whole run is skipped.
    leftovers = tools.park_leftovers(
        f"left uncommitted by an earlier run; set aside when run {callback_context.invocation_id} started")
    if leftovers.get("status") not in ("clean", None):
        log.warning("Clone leftovers at run start: %s", leftovers)
    for key in logic.RUN_KEYS:
        if state.get(key) is not None:
            state[key] = None
    task = ""
    if callback_context.user_content and callback_context.user_content.parts:
        task = " ".join(p.text or "" for p in callback_context.user_content.parts)
    try:
        past = _feedback_store().recent(_repo(), task, LESSONS_PER_RUN, lessons_only=True)
    except Exception:  # noqa: BLE001 - no lessons is better than no run
        log.exception("Could not read past feedback")
        past = []
    state["lessons"] = logic.format_lessons(past) or "none yet"


def ensure_branch(callback_context: CallbackContext) -> None:
    """after_agent_callback for the Orchestrator: make sure the work is on an agent/ branch.

    The prompt asks the Orchestrator to create one; this does not rely on it. If it did
    not, a branch is created here, and if that fails the run is stopped.
    """
    branch = tools._current_branch()
    if not branch.startswith(tools.BRANCH_PREFIX):
        created = tools.create_branch(f"task-{callback_context.invocation_id[-8:]}")
        if created.get("status") != "success":
            callback_context.state["run_blocked"] = (
                f"No agent/ branch (on '{branch}'), and creating one failed: "
                f"{created.get('message')}. A human must clean up the clone.")
            return None
        branch = created["branch"]
    # From here on, every agent of this run works only on this branch (require_own_branch).
    callback_context.state[logic.RUN_BRANCH] = branch
    return None


def _skip(agent: str, reason: str) -> types.Content:
    return types.Content(role="model", parts=[types.Part(text=f"{agent} did not run. {reason}")])


def require_story_approved(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for the Architecture agent. Returning content skips the agent:
    no design work unless a human approved the stories."""
    reason = logic.blocked_reason(callback_context.state.to_dict(), needs_story=True)
    return _skip(callback_context.agent_name, reason) if reason else None


def require_approved(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for Testing and Code Review (and, through start_build_round,
    Coding): no code is changed unless a human approved both the stories and the design."""
    reason = logic.blocked_reason(callback_context.state.to_dict(), needs_story=True,
                                  needs_design=True)
    return _skip(callback_context.agent_name, reason) if reason else None


def start_build_round(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for the Coding agent, the first of each build round.

    Applies require_approved, then counts the round (gate_logic.next_build_round). A round
    after a human's PR send-back is the human's, and lifts the hold that send-back put on
    approval; any other is a Code Review round, and one beyond MAX_REVIEW_ROUNDS stops the
    run (run_blocked) and ends the loop, so Testing and Code Review are skipped too.
    """
    skipped = require_approved(callback_context)
    if skipped is not None:
        return skipped
    state = callback_context.state
    updates, allowed = logic.next_build_round(state.to_dict())
    for key, value in updates.items():
        state[key] = value
    if allowed:
        return None
    callback_context.actions.escalate = True
    return _skip(callback_context.agent_name, updates["run_blocked"])


def require_not_blocked(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for Code Analysis: skip it if the run was stopped."""
    reason = logic.blocked_reason(callback_context.state.to_dict(), needs_story=False)
    return _skip(callback_context.agent_name, reason) if reason else None


def require_own_branch(tool: BaseTool, args: dict, tool_context: ToolContext) -> dict | None:
    """before_tool_callback for every agent after the Orchestrator: the run touches the clone
    only on its own branch (state run_branch).

    All runs share one clone. A run paused at a gate can find another run's branch checked
    out when it resumes: if nothing is uncommitted, its own branch is checked out again and
    the tool runs; otherwise the tool is refused, so one run never reads, changes, tests or
    pushes another run's work. A run with no recorded branch (started before this check)
    is refused everything. Returning a dict skips the tool and hands the dict to the model.
    """
    run_branch = tool_context.state.get(logic.RUN_BRANCH)
    action, why = logic.branch_action(run_branch, tools._current_branch(), tools.is_clean())
    if action == "switch":
        switched = tools.switch_branch(run_branch)
        if switched.get("status") == "success":
            return None
        why = f"Could not check out this run's branch '{run_branch}': {switched.get('message')}"
    if action == "ok":
        return None
    return {"status": "error", "message": why}


def limit_test_runs(tool: BaseTool, args: dict, tool_context: ToolContext) -> dict | None:
    """before_tool_callback: at most MAX_TEST_RUNS_PER_TURN run_tests calls per agent turn.
    A refused call is reported to the model, which then has to stop and report."""
    if tool.name != "run_tests":
        return None
    state = tool_context.state
    counts, allowed = logic.count_turn(state.get(logic.TEST_RUNS),
                                       logic.turn_key(tool_context.agent_name, state.to_dict()),
                                       logic.MAX_TEST_RUNS_PER_TURN)
    if not allowed:
        return {"status": "error",
                "message": f"Test-run limit reached: {logic.MAX_TEST_RUNS_PER_TURN} runs in "
                           "this turn. Do not run the tests again. Stop, and report what still "
                           "fails and why, so the reviewer and the human can decide."}
    state[logic.TEST_RUNS] = counts
    return None


def limit_model_calls(callback_context: CallbackContext,
                      llm_request: LlmRequest) -> LlmResponse | None:
    """before_model_callback for every agent: at most MAX_MODEL_CALLS_PER_TURN model calls
    per agent turn. Past the limit no call is made: the agent's turn ends with a reply that
    says why, and the run goes on to the next agent and the human gates."""
    state = callback_context.state
    counts, allowed = logic.count_turn(state.get(logic.MODEL_CALLS),
                                       logic.turn_key(callback_context.agent_name, state.to_dict()),
                                       logic.MAX_MODEL_CALLS_PER_TURN)
    if allowed:
        state[logic.MODEL_CALLS] = counts
        return None
    log.warning("%s reached the model-call limit (%s)", callback_context.agent_name,
                logic.MAX_MODEL_CALLS_PER_TURN)
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(
        text=f"Stopped: {callback_context.agent_name} reached the limit of "
             f"{logic.MAX_MODEL_CALLS_PER_TURN} model calls in one turn. The work so far is "
             "on the branch; the next agents and the human review decide what happens.")]))


def remember_tests(tool: BaseTool, args: dict, tool_context: ToolContext,
                   tool_response: dict) -> None:
    """after_tool_callback: keep the last run_tests result of the run (state last_tests),
    for the PR body's test section. Never changes the result."""
    if tool.name == "run_tests" and isinstance(tool_response, dict):
        tool_context.state[logic.LAST_TESTS] = tool_response


# ---------- gate 1: the stories ----------

class Story(BaseModel):
    """One small, independent user story, in plain business language."""

    id: str = Field(default="", description='"S1", "S2", ... Filled in if left empty.')
    title: str = Field(description="A few plain words.")
    user_story: str = Field(description='"As a <role>, I want <capability>, so that <benefit>".')
    acceptance_criteria: list[str] = Field(
        description="Testable criteria in plain language, one per item.")
    out_of_scope: str = Field(default="", description="What this story does not cover.")
    technical_notes: str = Field(
        default="", description="For developers only: files, endpoints, status codes.")


def _inline_refs(schema, defs=None):
    """A JSON schema with every "$ref" to "$defs" written in place, so the model sees each
    story's properties directly in the array's items."""
    if isinstance(schema, dict):
        defs = schema.get("$defs", defs) or {}
        if "$ref" in schema:
            target = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
            return _inline_refs({**target, **{k: v for k, v in schema.items() if k != "$ref"}},
                                defs)
        return {k: _inline_refs(v, defs) for k, v in schema.items() if k != "$defs"}
    if isinstance(schema, list):
        return [_inline_refs(v, defs) for v in schema]
    return schema


class InlineSchemaTool(FunctionTool):
    """A FunctionTool whose declaration has no "$ref": nested models are written in place."""

    def _get_declaration(self):
        declaration = super()._get_declaration()
        if declaration is not None and declaration.parameters_json_schema:
            declaration.parameters_json_schema = _inline_refs(declaration.parameters_json_schema)
        return declaration


def _story_label(story: dict) -> str:
    return f"{story['id']}: {story['title'] or 'untitled'}\n" + logic.format_story(
        story["user_story"], story["acceptance_criteria"], story["out_of_scope"])


def _refuse_stories(state, too_big: list[str], findings: list[str]) -> dict | None:
    """The error that sends the stories back to the agent before a human sees them, or None.

    A story too big to accept on its own, or technical wording, is refused a limited number
    of times per story round (gate_logic.MAX_SPLIT_REFUSALS, MAX_JARGON_REFUSALS). After
    that the stories go through and the human sees the findings as warnings, so a run can
    never be stuck on a check. Size comes first: splitting rewrites the stories anyway.
    """
    splits = state.get(logic.SPLIT_REFUSALS) or 0
    if too_big and splits < logic.MAX_SPLIT_REFUSALS:
        state[logic.SPLIT_REFUSALS] = splits + 1
        return {"status": "error", "too_big": too_big,
                "message": "Each story must be small enough for a product owner to accept on "
                           f"its own, with {logic.criteria_limit()}. Split these into separate "
                           "stories, each with its own id, so that every rule is a story: "
                           f"{'; '.join(too_big)}. A rule such as 'a pet that does not exist "
                           "gives a clear not-found message' is a story of its own. Then call "
                           "submit_stories again."}
    refusals = state.get(logic.JARGON_REFUSALS) or 0
    if findings and refusals < logic.MAX_JARGON_REFUSALS:
        state[logic.JARGON_REFUSALS] = refusals + 1
        return {"status": "error", "plain_language_problems": findings,
                "message": "A product owner must be able to read these stories. Rewrite the "
                           "title, user story, acceptance criteria and out of scope without "
                           "these technical terms; put technical detail in technical_notes. "
                           "Then call submit_stories again."}
    return None


def submit_stories(feature_summary: str, stories: list[Story], tool_context: ToolContext) -> dict:
    """Submit the user stories for human review. Call it once, after your analysis. The run
    pauses until a person decides on each story: approve, edit, send back with a comment,
    or drop; or rejects the whole set.

    Args:
        feature_summary: one or two plain sentences on what the stories add up to.
        stories: 1 to 5 small, independent stories, in plain business language, each with
            one acceptance criterion (a story with more is refused: split it). Files,
            endpoints and status codes go only in technical_notes.
    """
    state = tool_context.state
    confirmation = tool_context.tool_confirmation
    verdict = state.get(logic.STORY_VERDICT)
    if confirmation is None and verdict in (logic.REJECTED, logic.APPROVED):
        # A decided gate must never reopen in the same run.
        return {"status": "error", "message": f"The stories were already {verdict}. Do not "
                                              "submit stories again; end your turn."}
    locked = [s for s in state.get(logic.APPROVED_STORIES) or []
              if s.get("id") in (state.get(logic.STORY_IDS_LOCKED) or [])]
    # A story the human dropped never comes back in this run, whatever the agent sends.
    kept, ignored = logic.without_dropped(logic.normalize_stories(stories),
                                          state.get(logic.STORY_IDS_DROPPED))
    items = logic.apply_locks(kept, locked)
    problem = logic.check_stories(items)
    if problem:
        return {"status": "error", "message": problem + " Then call submit_stories again."}
    findings = logic.stories_jargon(items)
    too_big = logic.stories_too_big(items)
    if confirmation is None:
        refused = _refuse_stories(state, too_big, findings)
        if refused:
            return refused
        state[logic.JARGON_REFUSALS] = 0
        state[logic.SPLIT_REFUSALS] = 0
        story_round = (state.get(logic.STORY_ROUND) or 0) + 1
        tool_context.request_confirmation(
            hint=("Decide on each story before any code is changed: approve, edit, send back "
                  "with a comment, or drop it. Rejecting the whole set stops the run.\n\n"
                  + logic.format_stories(feature_summary, items)),
            payload={"feature_summary": feature_summary, "stories": items,
                     "plain_language_warnings": findings, "size_warnings": too_big,
                     "comment": "", "decisions": []})
        state[logic.STORY_ROUND] = story_round
        state[logic.STORY_ASKED] = True
        # The stories exactly as the human sees them (with "locked"): the console reads them.
        result = {"status": "pending", "message": "Waiting for a human to review the stories.",
                  "story_round": story_round, "feature_summary": feature_summary,
                  "stories": items, "plain_language_warnings": findings,
                  "size_warnings": too_big}
        if ignored:
            result["dropped_ignored"] = ignored
        return result

    state[logic.STORY_ASKED] = None
    out = logic.stories_outcome(confirmation.confirmed, confirmation.payload, items,
                                state.get(logic.STORY_ROUND))
    verdict = out["verdict"]
    by_id = {s["id"]: s for s in items}
    recorded = _record_stories(confirmation.confirmed, out, by_id, feature_summary,
                               tool_context.invocation_id)
    state[logic.STORY_VERDICT] = verdict
    state[logic.APPROVED_STORIES] = out["approved"]
    state[logic.STORY_IDS_LOCKED] = [s["id"] for s in out["approved"]]
    state[logic.STORY_IDS_DROPPED] = sorted(
        {*(state.get(logic.STORY_IDS_DROPPED) or []), *out["dropped"]})
    state[logic.DROPPED_STORIES] = logic.add_dropped(state.get(logic.DROPPED_STORIES),
                                                     out["dropped"], by_id)
    result = {"status": verdict, "comment": out["comment"],
              "approved": [s["id"] for s in out["approved"]], "sent_back": out["sent_back"],
              "dropped": out["dropped"], "decisions": out["decisions"],
              "feedback_recorded": recorded}
    if verdict == logic.CHANGES_REQUESTED:
        asks = "; ".join(f"{b['id']}: {b['comment'] or 'no comment'}" for b in out["sent_back"])
        state["story_feedback"] = asks
        result["message"] = (
            f"Sent back. Revise only these stories, keeping their ids: {asks}. "
            + (f"Approved and locked (send unchanged or leave out): {', '.join(result['approved'])}. "
               if result["approved"] else "")
            + (f"Dropped (do not send again): {', '.join(out['dropped'])}. "
               if out["dropped"] else "")
            + "Then call submit_stories again.")
    elif verdict == logic.APPROVED:
        state["story_feedback"] = out["comment"] or None
        state["approved_story"] = logic.format_stories(feature_summary, out["approved"])
        result["story"] = state["approved_story"]
        result["message"] = ("Approved. These stories are now the requirement of record: "
                             + ", ".join(result["approved"]) + ".")
        result["story_file"] = _write_story_file(
            logic.format_story_file(feature_summary, out["approved"],
                                    session_id=tool_context.session.id,
                                    run_id=tool_context.invocation_id,
                                    approved_at=datetime.now(UTC)),
            tool_context.session.id)
    else:
        state["story_feedback"] = out["comment"] or None
        result["message"] = ("Rejected: " + (out["comment"] or "the human rejected the stories")
                             + ". Stop: no code will be changed in this run. Do not call "
                             "submit_stories again. Reply with one line saying the stories "
                             "were not approved and the run stops, and end your turn.")
    return result


_STORE_DECISION = {"approve": logic.APPROVED, "edit": logic.APPROVED,
                   "send_back": logic.CHANGES_REQUESTED, "drop": logic.REJECTED}


def _record_stories(confirmed: bool, out: dict, by_id: dict, feature_summary: str,
                    run_id: str) -> bool:
    """One feedback row per story decision; a whole-set rejection is one row with no story
    id. Locked stories were recorded when first approved. True only if every row was saved."""
    if not confirmed:
        text = logic.format_stories(feature_summary, list(by_id.values()))
        return _record("story", logic.REJECTED, out["comment"], text, run_id)
    saved = True
    for d in out["decisions"]:
        story = next((s for s in out["approved"] if s["id"] == d["id"]), by_id[d["id"]])
        saved &= _record("story", _STORE_DECISION[d["decision"]], d["comment"] or out["comment"],
                         _story_label(story), run_id)
    return saved


def _write_story_file(text: str, session_id: str) -> dict:
    """Write the approved story into the target repo, where commit_and_open_pr commits it
    with the change. Code does this, not an agent: no agent tool can write docs/stories.

    Never raises. A failure is reported in the tool result and logged; the gate goes on,
    because losing the file must not lose an approved run.
    """
    rel = logic.story_file_path(session_id)
    try:
        branch = tools._current_branch()
        if not branch.startswith(tools.BRANCH_PREFIX):
            # Never dirty the clone's base branch; ensure_branch normally prevents this.
            return {"status": "skipped", "path": rel,
                    "message": f"Not on an agent/ branch (on '{branch}'), so not written."}
        target = tools.REPO / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as e:
        log.exception("Could not write the story file %s", rel)
        return {"status": "error", "path": rel, "message": f"{type(e).__name__}: {e}"}
    return {"status": "written", "path": rel}


def end_story_loop(callback_context: CallbackContext) -> None:
    """after_agent_callback for Code Analysis: end the story loop unless the human asked
    for a revision. Like end_loop_if_approved, it acts after the agent's turn, because the
    turn pauses for a human in the middle.

    When the stories were approved it also writes the build scope, and takes out of the
    analysis every line about a dropped story only: the analysis is the agent's reply,
    which the builders read, and a model can keep a story the human dropped in it."""
    state = callback_context.state
    if state.get(logic.STORY_VERDICT) == logic.APPROVED:
        approved = state.get(logic.APPROVED_STORIES) or []
        dropped = state.get(logic.DROPPED_STORIES) or []
        state[logic.BUILD_SCOPE] = logic.format_build_scope(approved, dropped)
        analysis, removed = logic.without_dropped_lines(
            state.get("analysis"), [d["id"] for d in dropped], [s["id"] for s in approved])
        if removed:
            state["analysis"] = analysis
            log.info("Took %d line(s) about dropped stories out of the analysis.", removed)
    if state.get(logic.STORY_VERDICT) != logic.CHANGES_REQUESTED:
        callback_context.actions.escalate = True
        # ADK only emits the callback's event (and so the escalation) when state changed.
        state["story_loop_done"] = True


# ---------- gate 2: the design ----------

def start_design_round(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for the Architecture agent: applies require_story_approved.

    A new turn after a send-back clears the old verdict (the comment stays in
    design_feedback), so a turn that ends without submitting is caught by
    end_design_loop. A turn resumed with the human's answer (design_asked) is left alone.
    """
    skipped = require_story_approved(callback_context)
    state = callback_context.state
    if skipped is None and not state.get(logic.DESIGN_ASKED) and \
            state.get(logic.DESIGN_VERDICT) == logic.CHANGES_REQUESTED:
        state[logic.DESIGN_VERDICT] = None
    return skipped


class DiagramPart(BaseModel):
    """One part of the application, as the architecture diagram shows it."""

    id: str = Field(description='A short id used by links, e.g. "pets_router".')
    name: str = Field(description='What a reader calls it, e.g. "Pets router".')
    kind: str = Field(default="", description="One word: client, service, module, store, "
                                              "database, queue or external.")
    status: str = Field(default="existing", description='What this change does to it: "new", '
                                                        '"changed" or "existing".')


class DiagramLink(BaseModel):
    """One connection between two parts: a call, a request or data passing along it."""

    source: str = Field(description="The id of the part it starts at.")
    target: str = Field(description="The id of the part it goes to.")
    label: str = Field(default="", description="A few words: what passes along it.")


class Diagram(BaseModel):
    """The application's architecture after the change, for the reviewer."""

    parts: list[DiagramPart] = Field(description="The application's parts, 2 to 20.")
    links: list[DiagramLink] = Field(default_factory=list,
                                     description="How requests and data flow between the parts.")


def submit_architecture(design_impact: bool, summary: str, tool_context: ToolContext,
                        diagram: Diagram | None = None) -> dict:
    """Submit your design for human review, once your documents are written (or you chose
    to write none). Always call it, even with no design impact. The run pauses until a
    person approves it, sends it back with a comment, or rejects it.

    Args:
        design_impact: true if the change affects the architecture and you wrote documents.
        summary: what changes in the design and why, or why there is no design impact, in
            a few plain sentences.
        diagram: the application's architecture after the change, drawn for the reviewer:
            its main parts (2 to 20), each marked new, changed or existing, and the links
            requests and data follow between them. Always send it.
    """
    state = tool_context.state
    confirmation = tool_context.tool_confirmation
    verdict = state.get(logic.DESIGN_VERDICT)
    if confirmation is None and verdict in (logic.REJECTED, logic.APPROVED):
        return {"status": "error", "message": f"The design was already {verdict}. Do not "
                                              "submit it again; end your turn."}
    docs = _docs_changes()
    drawn, diagram_warnings = logic.normalize_diagram(diagram)
    if confirmation is None:
        design_round = (state.get(logic.DESIGN_ROUND) or 0) + 1
        tool_context.request_confirmation(
            hint=("Review the design before any code is written: approve it, send it back "
                  "with a comment, or reject it with no comment to stop the run.\n\n"
                  + str(summary or "").strip()),
            payload={"design_impact": bool(design_impact), "summary": summary,
                     "files": docs["files"], "docs_diff": docs["docs_diff"],
                     "diagram": drawn, "comment": ""})
        state[logic.DESIGN_ROUND] = design_round
        state[logic.DESIGN_ASKED] = True
        result = {"status": "pending", "message": "Waiting for a human to review the design.",
                  "design_round": design_round, "files": docs["files"],
                  "docs_diff": docs["docs_diff"], "diagram": drawn}
        if diagram_warnings:
            result["diagram_warnings"] = diagram_warnings
        if docs.get("note"):
            result["note"] = docs["note"]
        return result

    state[logic.DESIGN_ASKED] = None
    asked, comment = logic.pr_outcome(confirmation.confirmed, confirmation.payload)
    verdict, comment = logic.design_outcome(confirmation.confirmed, confirmation.payload,
                                            state.get(logic.DESIGN_ROUND))
    recorded = _record("architecture", verdict, comment, str(state.get("approved_story") or ""),
                       tool_context.invocation_id)
    state[logic.DESIGN_VERDICT] = verdict
    state[logic.DESIGN_FEEDBACK] = comment or None
    messages = {
        logic.APPROVED: "Approved. This design is now the design of record.",
        logic.CHANGES_REQUESTED: "Sent back. Revise the design and the documents to address "
                                 "the comment, then call submit_architecture again.",
        logic.REJECTED: "Rejected. Stop: no code will be changed in this run. Do not call "
                        "submit_architecture again; end your turn.",
    }
    if verdict != asked:
        messages[logic.REJECTED] = (
            "A human sent this design back, but this was the last design round "
            f"({logic.MAX_DESIGN_ROUNDS} of {logic.MAX_DESIGN_ROUNDS}), so no revision round "
            "is left and the run stops: no code will be changed in this run. Do not call "
            "submit_architecture again. Reply with one line saying the design was not "
            "approved, and end your turn.")
    if verdict == logic.APPROVED:
        state[logic.APPROVED_DESIGN] = summary
    return {"status": verdict, "message": messages[verdict], "comment": comment,
            "design_impact": bool(design_impact), "files": docs["files"],
            "feedback_recorded": recorded}


def _docs_changes() -> dict:
    """tools.docs_changes, never raising: a gate must open even if git fails."""
    try:
        return tools.docs_changes()
    except Exception as e:  # noqa: BLE001 - any failure; the human still reviews the summary
        log.exception("Could not collect the document changes")
        return {"files": [], "docs_diff": "", "note": f"Could not collect the document "
                                                      f"changes: {type(e).__name__}"}


def end_design_loop(callback_context: CallbackContext) -> None:
    """after_agent_callback for the Architecture agent: end the design loop unless the
    human sent the design back, and block the run if the turn never submitted a design
    (gate_logic.design_turn_end)."""
    state = callback_context.state
    end, blocked = logic.design_turn_end(state.to_dict())
    if blocked:
        state["run_blocked"] = blocked
    if end:
        callback_context.actions.escalate = True
        state["design_loop_done"] = True


# ---------- gate 3: record the pull-request decision ----------

def record_pr_decision(tool: BaseTool, args: dict, tool_context: ToolContext,
                       tool_response: dict) -> None:
    """after_tool_callback for Code Review: save the human's answer at the PR gate, and
    send the work back to Coding when the human rejected it with a reason.

    The gate itself stays FunctionTool(require_confirmation=True) in agent.py. An approval
    or a plain rejection is only recorded; the tool's result is left alone and the loop
    ends as before. A send-back sets the review verdict to changes requested and stores
    the reason as pr_feedback (see gate_logic.pr_state_updates), so end_loop_if_approved
    does not end the loop and the LoopAgent runs another round with the reason in the
    Coding, Testing and Code Review prompts. The tool's result is then replaced, so the
    reviewer knows to end its turn instead of approving again.
    """
    confirmation = tool_context.tool_confirmation
    if tool.name != "commit_and_open_pr" or confirmation is None:
        return None
    asked, comment = logic.pr_outcome(confirmation.confirmed, confirmation.payload)
    # The human's send-backs are counted on their own (Code Review's rounds never use them
    # up); past the limit a send-back is a rejection, so the run stops instead of claiming
    # the team goes on.
    send_backs = tool_context.state.get(logic.PR_SEND_BACKS)
    send_backs = send_backs if isinstance(send_backs, int) else 0
    verdict, comment = logic.pr_send_back_outcome(asked, comment, send_backs)
    recorded = _record("pr", verdict, comment, str(tool_context.state.get("approved_story") or ""),
                       tool_context.invocation_id)
    if verdict != asked:
        return {"status": logic.REJECTED, "comment": comment, "feedback_recorded": recorded,
                "message": "A human sent this pull request back, but no send-back was left "
                           f"({logic.MAX_PR_SEND_BACKS} of {logic.MAX_PR_SEND_BACKS} used), so "
                           "the run stops. Nothing was committed or pushed. Reply with one line "
                           "saying the pull request was not opened, and end your turn."}
    updates = logic.pr_state_updates(verdict, comment)
    if not updates:
        return None
    for key, value in updates.items():
        tool_context.state[key] = value
    tool_context.state[logic.PR_SEND_BACKS] = send_backs + 1
    return {"status": logic.CHANGES_REQUESTED, "comment": comment, "feedback_recorded": recorded,
            "message": "A human sent this pull request back with the comment above. Nothing was "
                       "committed or pushed. The Coding agent addresses the comment in the next "
                       "round. Do not approve or call commit_and_open_pr again now: reply with "
                       "one line saying the change was sent back, and end your turn."}
