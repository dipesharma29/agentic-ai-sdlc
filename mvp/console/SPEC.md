# AI DLC Console: spec

The one place to run the dev team, answer its two human gates with feedback, read its
stories, and see what every run did and cost. Replaces the ADK web UI for demos.
Built for the Saturday 12 December 2026 demo; it must work end to end on that day.

## Review gates v2 (15 December)

`mvp/REVIEW_GATES_SPEC.md` section 2 wins over this file where they differ. In short:
- Gate tools: `submit_stories` (story, several stories), `submit_architecture`
  (architecture review, new), `commit_and_open_pr` (pr). Old trails with `submit_story`
  still read as before: one story, S1.
- `stages` adds `design_gate` ("Architecture review (you)") after `architecture`. A gate
  that later agents ran past with no answer is `skipped` (older runs had no design review).
- Status `waiting_design` for an open architecture review.
- The gate object has `story` (with `feature_summary`, `stories`, `plain_language_warnings`),
  `architecture` (with `diagram`: the app's architecture, or null) and `pr` (with `tests`:
  `latest`, `fresh`, `new_test_files`; and
  `dropped`: `[{id, title}]`, the stories dropped at the story review), plus `tool`.
- The run detail has `design`: the latest design submitted in the task (`round`,
  `design_impact`, `summary`, `files`, `docs_diff`, `diagram`, `verdict`), or null.
- Story and design rounds count gate openings (pending results). An older
  `submit_story` trail keeps its old count (Code Analysis turns).
- Answers: `POST /api/runs/{id}/answer` (`/gate` still works) with `action`
  `decide` (with `decisions`), `approve` or `reject` at the story gate; `approve`,
  `send_back` or `reject` at the architecture and PR gates. The single-story gate of older
  runs keeps approve, edit, send_back and reject.
- `stories` versions and `/api/stories` rows carry `stories` (each with its verdict);
  `decisions` rows at the stories gate carry `stories`. `/api/feedback?gate=architecture`.

## Decisions already made (by the project owner)

- Full console: start a task, watch it live, answer both gates, telemetry, stories, feedback.
- Stack: FastAPI backend (Python 3.12) + React 18 + Vite + TypeScript frontend.
- Look: light, calm developer tool (Linear / Vercel / GitHub / Langfuse family). Not "AI
  slop": no gradient hero, no glowing dots, no midnight-blue + orange, no grid of identical
  rounded cards with icons. Dense, readable tables. One restrained accent. Monospace for
  ids, code, file paths. Must read well on a projector.
- Cost: estimated as tokens x list price from `mvp/console/prices.json`, labelled "estimate".
  No paid GCP service (no billing export, no Looker).
- PR gate: rejecting with a reason sends the work back to Coding AND saves the reason.
- Stories: shown in the console (every version) and written as a file into the target repo.
- Delivery: branch `feat/console`, PR on dipesharma29/agentic-ai-sdlc. Commits never carry
  Claude co-author or "Generated with" lines.

## Layout

```
mvp/console/
  SPEC.md            this file
  DESIGN.md          design system (written by the design step; the frontend follows it)
  prices.json        {"models": {"gemini-3.5-flash-lite": {"input_per_m": 0.30, "output_per_m": 2.50}, ...}, "currency": "USD", "as_of": "2026-12"}
  __init__.py
  server.py          FastAPI app: /api/* plus the built frontend from web/dist at /
  adk_client.py      talks to ADK's REST API (stdlib urllib or httpx)
  runs.py            reads mvp/runs/*.jsonl -> run summaries, timeline, tests, tokens, cost, stories
  feedback_view.py   reads the feedback store (mvp/feedback, SqliteFeedbackStore.all())
  web/               React + Vite + TS app (npm), builds to web/dist
mvp/tests/test_console_*.py   backend tests, unittest, no network, fixtures in temp dirs
```

`fastapi`, `uvicorn` and `httpx` already ship in the image (google-adk pins them). Add no
new Python dependency. Frontend dependencies: keep few (react, react-dom, react-router-dom;
one small chart lib only if needed, prefer hand-drawn SVG bars; no UI kit that imposes a
look).

## Running

- docker-compose.yml gets a second service `console` (same image, `working_dir /app/mvp`,
  command `uvicorn console.server:app --host 0.0.0.0 --port 8090`), env
  `ADK_URL=http://dev-team:8000`, same volume and env_file. Host ports become configurable:
  `${ADK_PORT:-8000}:8000` and `${CONSOLE_PORT:-8090}:8090` (port 8000 is taken on the
  owner's PC; they run ADK_PORT=8080).
- The Dockerfile builds the frontend in a `node:22-slim` stage and copies `web/dist` into
  the image at `/opt/console-web`; server.py serves `CONSOLE_WEB_DIR` (default: that path,
  falling back to `mvp/console/web/dist` when it exists). Because the project is mounted at
  /app, the built assets must live outside /app.
- Dev: `npm run dev` in web/ with a Vite proxy of `/api` to `http://localhost:8090`.

## Data sources (read-only, except the ADK calls)

1. Audit trail `mvp/runs/<session_id>.jsonl` (path from `AUDIT_DIR`, default mvp/runs).
   One JSON object per line, ordered by `seq`, each with `ts` (ISO), `event`, `session`.
   Events: `run_start{task, invocation}`, `run_end`, `run_error{error}`,
   `agent_start{agent}`, `agent_end{agent, duration_ms}`, `agent_error{agent,error}`,
   `model_call{agent, model, prompt_tokens, output_tokens, total_tokens}`, `model_error`,
   `tool_call{agent, tool, args}`, `tool_result{agent, tool, status, duration_ms, result}`,
   `tool_error`, `human_decision{agent, gate: "story"|"pr", confirmed, payload{comment, edited_story}}`.
   - Story versions: every `tool_call` of `submit_story` (args `user_story`,
     `acceptance_criteria` list, `out_of_scope`) is a proposed version; the following
     `human_decision` with gate story is its verdict: confirmed -> approved (edited if
     payload.edited_story), not confirmed with comment -> sent back, else rejected.
   - Tests: `tool_result` of `run_tests`: `result.status` and, when present,
     `result.tests{total, passed, failed, skipped, failures:[{test, message}]}`.
   - PR: `tool_result` of `commit_and_open_pr`: `result.pr_url`, `result.branch`,
     `result.committed_locally`.
   - Token counts may be masked strings in older trails: count only ints.
   Read the real format from `mvp/dev_team/audit.py`, `mvp/dev_team/audit_log.py`,
   `mvp/run_report.py` and `mvp/tests/test_audit_log.py`; reuse run_report helpers where
   sensible.
2. Feedback store: `feedback.store.SqliteFeedbackStore(...).all()` (path `FEEDBACK_DB`,
   default mvp/data/feedback.db). Decision fields: id, repo, stage ("story"|"pr"),
   decision ("approved"|"changes_requested"|"rejected"), comment, story, run_id,
   agent_models, commit, created_at. A missing db means an empty list, not an error.
3. ADK REST API at `ADK_URL` (default http://localhost:8000), app `dev_team`, user
   `CONSOLE_USER` (default "console"). See `mvp/call_agent.py`, the reference client:
   - create session: `POST /apps/dev_team/users/{user}/sessions/{id}` body `{}`
   - get session: `GET /apps/dev_team/users/{user}/sessions/{id}` (has `events`, `state`)
   - list sessions: `GET /apps/dev_team/users/{user}/sessions`
   - run: `POST /run_sse` body `{app_name, user_id, session_id, new_message:{role:"user", parts}}`
     streams `data: {...}` events. The run lasts only while this request is open.
   - pending gate: the latest `functionCall` named `adk_request_confirmation` with no
     matching `functionResponse` id (see `pending_approval` in call_agent.py). Its
     `args.originalFunctionCall.name` is `submit_story` (story gate) or
     `commit_and_open_pr` (PR gate); `args.toolConfirmation.hint` holds the story text.
   - answer: a run_sse whose part is `{"functionResponse": {"id", "name":
     "adk_request_confirmation", "response": {"confirmed": bool, "payload": {"comment",
     "edited_story"}}}}`. Never answer a gate twice (it replays the run).
   Sessions started in the ADK web UI belong to user "user"; the console also looks there
   (`ADK_USERS`, default "console,user,dipesh").

## Runs are driven by the backend

The browser never holds the ADK stream. `POST /api/runs` creates a session and starts a
background task (asyncio task or thread) that consumes `/run_sse` to its end; the same for
a gate answer. Closing the browser does not stop a run. The backend keeps an in-memory map
of session -> {driving: bool, last_error}. The UI polls (every 2 s while a run is active).

## Status of a run

- `running`: the backend is driving it, or the trail's last run_start has no run_end yet
  and no gate is pending.
- `waiting_story` / `waiting_pr`: ADK reports a pending confirmation of that gate.
- `pr_opened` (pr_url present), `committed` (committed_locally), `stopped` (story or PR
  rejected with no comment, or sent back in the last round of its loop), `failed` (run_error, or a model/agent error ending the run),
  `expired` (a gate nobody answered for more than `GATE_TTL_HOURS`, default 24: it can
  no longer be answered), `finished` otherwise.

## API (JSON; errors are `{"detail": "..."}` with a 4xx/5xx code)

- `GET /api/health` -> `{adk: "up"|"down", adk_url, target_repo, github_repo, audit_dir, feedback_db}`
  (target/github from env TARGET_REPO / GITHUB_REPO, basename only for paths).
- `GET /api/runs` -> `[{id, task, status, started_at, ended_at, duration_ms, tokens{prompt,
  output}, cost_usd, pr_url, current_agent, tests{passed, failed, total}|null, gate|null}]`
  newest first. One entry per trail file, merged with sessions known to ADK.
- `POST /api/runs` body `{task}` -> `{id}` (201). Empty task -> 422. 409 while another
  run is open: one this console is driving, or one at a gate ADK can resume that has not
  expired. Every run works in the same clone, so only one may hold it.
- `GET /api/runs/{id}` -> the summary fields plus:
  - `stages`: the fixed pipeline `orchestrator, code_analysis, story_gate, architecture,
    coding, testing, code_review, pr_gate`, each `{key, label, state:
    "pending"|"active"|"done"|"waiting"|"skipped"|"failed", rounds, duration_ms}`.
  - `gate`: null or `{kind: "story"|"pr", call_id, story: {user_story, acceptance_criteria,
    out_of_scope, text}|null, pr: {title, body}|null, round, max_rounds, can_send_back}`.
    `round` is the story round (story gate, max 3) or the PR review round (PR gate, max 3:
    1 + the human's PR send-backs so far; Code Review's own rounds do not count) under
    way, null if unknown; `can_send_back` is false in the last round, where a send-back
    has no round left and the dev team treats it as a rejection.
  - `timeline`: `[{seq, ts, agent, kind: "agent"|"tool"|"model"|"decision"|"error"|"run",
    title, detail, status, duration_ms}]` (model calls summarised, not one row each, is fine).
  - `tests`: every run_tests result `[{ts, agent, status, total, passed, failed, skipped,
    failures:[{test, message}]}]`.
  - `usage`: `{by_agent:[{agent, model, prompt, output, cost_usd, duration_ms, turns}],
    by_model:[{model, prompt, output, cost_usd}], total:{prompt, output, cost_usd}}`.
  - `stories`: `[{version, proposed_at, user_story, acceptance_criteria, out_of_scope,
    verdict: "approved"|"approved_edited"|"sent_back"|"rejected"|"pending", comment,
    final_text}]`.
  - `decisions`: the human decisions of this run, `[{ts, gate, verdict, comment}]`.
  - `changes`: last `show_changes` result `{branch, new_files, diff}` if any.
  404 if neither a trail nor an ADK session exists.
- `POST /api/runs/{id}/gate` body `{action: "approve"|"edit"|"send_back"|"reject",
  comment?, edited_story?}`:
  - story gate: approve -> confirmed; edit -> confirmed + edited_story (required);
    send_back -> not confirmed + comment (required); reject -> not confirmed, no comment.
  - PR gate: approve -> confirmed; send_back -> not confirmed + comment (required: goes to
    Coding); reject -> not confirmed, no comment (stops); edit -> 422.
  - send_back when `can_send_back` is false -> 422 (no round left: approve, edit or reject).
  - 409 if no gate is pending, the call_id changed, or the gate expired; 202 on success
    (run continues in the background).
- `GET /api/stories` -> every story across runs `[{run_id, task, version, verdict,
  user_story, acceptance_criteria, out_of_scope, comment, proposed_at}]`, newest first.
- `GET /api/feedback` -> feedback store decisions, newest first, plus `?gate=story|pr`.
  Each row has `lesson` (the human's switch) and `used_as_lesson` (later runs read it: a
  send-back or rejection with a comment, switched on). An approval is never a lesson.
- `PATCH /api/feedback/{id}` with `{"lesson": true|false}` switches one decision on or off
  as a lesson and returns the row; 422 for any other body, 404 for an unknown id. Nothing
  is deleted. The Feedback page shows a Lesson column with this switch.
- `GET /api/usage` -> `{total:{runs, prompt, output, cost_usd}, by_day:[{day, runs,
  cost_usd, tokens}], by_model:[...], by_agent:[...], runs:[{id, task, started_at,
  cost_usd, tokens}]}`.
- `GET /api/prices` -> prices.json.

Unknown model names cost 0 and are flagged `priced: false`.

## Frontend pages

Left sidebar navigation (Runs, Stories, Feedback, Usage), product name "AI DLC", a small
status line at the bottom (ADK up/down, target repo).

1. Runs: a "New task" textarea at the top (submit with Ctrl+Enter), then a table of runs:
   status, task (truncated), current stage, tests, tokens, cost, started, duration, PR.
   Rows waiting at a gate are visibly marked "Needs you".
2. Run detail `/runs/:id`: task, status, PR link; the pipeline as a horizontal stepper with
   the gates visibly human; when a gate is open, a prominent gate panel:
   - story gate: the story (user story, criteria list, out of scope), buttons Approve,
     Edit and approve (opens an editable textarea prefilled), Send back (requires a
     comment), Reject (stop the run; confirm first). A comment box is always visible.
   - PR gate: the change summary (branch, files, diff collapsed by file), the PR title/body,
     Approve and open PR, Send back to Coding (requires a reason), Reject.
   Then tabs or sections: Timeline (filterable by agent), Tests (each run_tests with
   failing test names), Usage (per agent tokens + cost, total), Stories (all versions with
   verdict and comment, diff between versions is a nice-to-have), Changes (diff).
3. Stories: all stories across runs, grouped by run, latest version prominent.
4. Feedback: table of decisions (time, gate, verdict, comment, run link, repo).
5. Usage: totals (runs, tokens, estimated cost), cost per day and per model/agent as simple
   bars, top runs by cost. "Estimated from list prices" note with the as_of date.

Empty, loading and error states are designed, not blank. Keyboard reachable, visible focus,
WCAG AA contrast. Dates in local time, durations human (2m 14s), costs `$0.0312`.

## Agent changes (mvp/dev_team)

1. PR gate send back: when the human rejects `commit_and_open_pr` with a non-empty
   comment, store it as state `pr_feedback`, set the review verdict to changes requested,
   record the decision in the feedback store (already done by record_pr_decision, keep
   it), and let the build loop run another Coding -> Testing -> Code Review round with the
   feedback in the Coding, Testing and Code Review prompts (`{pr_feedback?}`). With no
   comment the run stops as today. Raise MAX_REVIEW_ROUNDS from 2 to 3 so a PR send-back
   in round 2 still gets a round. A new run clears `pr_feedback` (gates.start_run).
   Watch the LoopAgent resume behaviour described in review_tools.end_loop_if_approved.
2. Story file: when a story is approved (as is or edited), gates.submit_story writes it
   to the target repo as `docs/stories/<session_id>.md` (story, criteria, out of scope,
   approval time, run id) so commit_and_open_pr commits it with the change. Code does
   this, not an agent tool. A write failure never breaks the gate. Add `docs/stories/*.md`
   to what Code Review expects to see in the diff (prompt). Keep `.agent.json` rules: the
   agents still cannot write there themselves.
3. Unit tests for both, in the existing style (mvp/tests, stdlib, no ADK needed where the
   logic can live in gate_logic.py).
