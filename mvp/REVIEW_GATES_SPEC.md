# Review gates v2: several plain-language stories, an architecture review, tests at the PR review

This is the contract between the agent team (`mvp/dev_team`) and the console
(`mvp/console`), from the 15 December review with Prachi. Where it differs from older
documents, this one wins. A proof-of-concept draft is due on Friday 18 December.

What changes:
1. **Several small stories.** Code Analysis splits a request into 1 to 5 small,
   independent user stories. At one story review, the human decides on each story
   separately. The accepted stories are built together on one branch and land in one pull
   request.
2. **Plain language.** Stories and acceptance criteria are written for a business user (the
   product owner): no HTTP verbs, status codes, file names or code words. Technical detail
   goes in a separate "technical notes" field on each story, for developers.
3. **An architecture review, every run.** After the Architecture agent, a human reviews its
   summary and the document changes (or confirms there is no design impact) before any
   code is written.
4. **Tests at the PR review.** The PR review shows the latest test results: counts,
   failures, the tests themselves when the repository reports them, the test files added
   in this run, and whether the code changed after the last test run.

Also fixed here:
- **Rounds are counted per gate opening.** A send-back is revised inside the same agent
  turn, so counting agent turns left the story stuck in round 1 (a known gap from PR #12).
  Round N now means the Nth time that gate opened for a human in this run. A send-back in
  the last round has no round left.

Unchanged:
- The PR review answers: approve and open the PR, send back to Coding with a reason, or
  reject.
- The audit trail format, apart from the additions below.
- The feedback store schema (stage is free text).

---

## 1. The team (`mvp/dev_team`)

```
Orchestrator -> [ Code Analysis + story review ] x up to 3
             -> [ Architecture + architecture review ] x up to 2
             -> [ Coding -> Testing -> Code Review + PR review ] x up to 3
```

`root_agent = SequentialAgent(orchestrator, define_story, define_design, build_and_verify)`.
`define_design = LoopAgent(max_iterations=MAX_DESIGN_ROUNDS, sub_agents=[architect])`.

### Constants (`gate_logic.py`, standard library only)

| Name | Value |
|---|---|
| `MAX_STORY_ROUNDS` | 3: two send-backs, then approve, edit or drop only |
| `MAX_DESIGN_ROUNDS` | 2 |
| `MAX_REVIEW_ROUNDS` | 3: Code Review's own rounds (rounds that do not follow a human send-back); a 4th stops the run |
| `MAX_PR_SEND_BACKS` | 2: a human's send-backs at the PR review, counted apart, so Code Review never uses them up; a 3rd is a rejection |
| `MAX_BUILD_ROUNDS` | 5: the build loop's `max_iterations`, the sum of the two above |
| `MAX_STORIES` | 5 |
| `MAX_JARGON_REFUSALS` | 2, per story round |
| `MAX_CRITERIA_PER_STORY` | 1: every rule is a story of its own, with its own acceptance criterion |
| `MAX_SPLIT_REFUSALS` | 2, per story round; after that a bigger story reaches the human with a size warning |

New state keys, all added to `RUN_KEYS`:
- `design_verdict`, `design_feedback`, `design_round`, `design_asked`, `approved_design`;
- `approved_stories` (a list of story dicts), `story_ids_locked`, `story_ids_dropped`,
  `jargon_refusals`;
- `dropped_stories` (`[{id, title, acceptance_criteria}]`, in the order dropped) and
  `build_scope` (see "Dropped stories are not built" below).

`approved_story` stays: it is the text of every approved story, numbered, which the later
prompts read.

### Gate 1: `submit_stories` (replaces `submit_story`)

```python
def submit_stories(feature_summary: str, stories: list[Story], tool_context: ToolContext) -> dict
```

`Story` is a pydantic model (or a TypedDict) with these fields:
- `id`: "S1", "S2", and so on. It is filled in if missing.
- `title`: a few plain words.
- `user_story`: "As a ..., I want ..., so that ...".
- `acceptance_criteria`: a list of strings.
- `out_of_scope`: a string.
- `technical_notes`: a string.

The generated function declaration **must** give Gemini an array of objects with these
properties. Check this with `FunctionTool(submit_stories)._get_declaration()` in Docker.

Before the gate opens, code checks:
- **Number of stories.** 1 to `MAX_STORIES`. Anything else returns
  `{"status": "error", "message": ...}` so the agent fixes it.
- **Plain language.** `gate_logic.jargon(text) -> list[str]` runs on the title, the user
  story, the acceptance criteria and out of scope. It never runs on `technical_notes`.
  - It flags:
    - the whole uppercase words GET, POST, PUT, PATCH and DELETE;
    - "HTTP", "status code", "endpoint", "JSON", "API", "payload" and "query parameter"
      (case-insensitive). "router" is not flagged: it is also a business word;
    - status codes: a 3-digit number that is a common code (200, 201, 204, 301, 302, 400,
      401, 403, 404, 409, 422, 500, 502, 503) or sits next to a status word (status, code,
      error, response, returns, HTTP); never after a currency sign or before a unit or %;
    - backticks;
    - file names (`\w+\.(py|js|ts|json|md|yaml|yml|toml)`);
    - snake_case and camelCase identifiers, and URL paths such as `/pets/7`.
  - Each finding names the story and the term.
  - Up to `MAX_JARGON_REFUSALS` per round, the tool returns `status: "error"`, lists the
    terms, and asks for plain-language wording. After that it accepts the stories and
    attaches `plain_language_warnings` (the list), so a person sees them.
- **Approved stories are locked.** Stories approved in an earlier round (`story_ids_locked`)
  are put back with their approved text, whatever the agent sent for those ids. If the
  agent left them out, they are added back. A set with only locked stories is refused:
  there is nothing to decide.
- **Dropped stories stay dropped.** Ids a human dropped in this run (`story_ids_dropped`)
  are left out of a later `submit_stories`, whatever the agent sends.
- **Dropped stories are not built.** The plan and the analysis are model text written
  before the human decided, and the builders read both. So when the story loop ends
  approved, `end_story_loop` (code) writes `build_scope`: the approved ids to build, and
  each dropped story (id, title, criterion) to leave out. The Architecture, Coding,
  Testing and Code Review prompts show it above the plan as the record that wins. It also
  takes out of `analysis` every line that names a dropped story and no approved one
  (`without_dropped_lines`); a line that also names an approved story stays. Code cannot
  prove a diff does not build a dropped behaviour, so the PR review shows the dropped
  stories beside the change, and the PR body lists them (below).

The gate opens with `tool_context.request_confirmation(hint=..., payload=...)`:
- `hint`: an instruction line, a blank line, then `gate_logic.format_stories(...)`.
- `payload`: `{"feature_summary": str, "stories": [<story dict + "locked": bool>],
  "plain_language_warnings": [...], "comment": "", "decisions": []}`.
- The tool returns `{"status": "pending", "feature_summary", "stories", ...}` and
  increments `story_round`, the round count: the number of times this gate opened in this
  run. `stories` is the payload's list (story dicts with "locked"); the console reads it
  from the trail.

**The human's answer** (`confirmation.payload`):

```json
{"decisions": [{"id": "S1", "decision": "approve|edit|send_back|drop", "comment": "", "edited": ""}],
 "comment": ""}
```

`gate_logic.stories_outcome(confirmed, payload, stories, story_round, max_rounds)` returns
`{verdict, approved, sent_back, dropped, comment}`:
- `confirmed` false means the whole set is rejected: `REJECTED`, and the run stops.
- A story with no decision counts as approve. This keeps a plain confirmation in the ADK
  web UI meaning "approve all". An unknown decision word is a send-back with a note
  ("unrecognised decision '<x>'"), never an approval.
- `edit` with empty `edited` counts as approve. `edit` replaces that story's `user_story`
  text with `edited`.
- If any story is sent back and a round is left, the verdict is `CHANGES_REQUESTED`:
  - approved stories are locked;
  - dropped stories are removed;
  - the tool's result tells the agent which ids to revise, with each comment, and to call
    `submit_stories` again.
- If any story is sent back in the last round, those stories become dropped.
- After that, no approved story means `REJECTED` ("no story was approved"). Otherwise
  `APPROVED`, and:
  - `approved_stories` and `approved_story` are set;
  - the story file is written.

**Feedback store:** one row per story decision. The stage is `story`, and the `story` field
holds "S1: title" plus the story text. The decisions are `approved`, `changes_requested`
(sent back) and `rejected` (dropped). A whole-set rejection records one row with an empty
story id.

**Story file:** `docs/stories/<session>.md`, as before, written by code. It contains:
- the feature summary;
- each approved story under `## S1: title`, with its acceptance criteria and out of scope;
- each story's `### Technical notes (for developers)`.

An edited story shows the human's text, with the proposal kept below it.

### Gate 2: `submit_architecture` (new, on the Architecture agent)

```python
def submit_architecture(design_impact: bool, summary: str, tool_context: ToolContext) -> dict
```

The agent calls it once it has written (or chosen not to write) its documents.

When the gate opens:
- Code collects the document changes: `git diff` of the repository's `doc_paths` against
  the base branch, plus the full text of new, untracked files there. The diff is capped at
  20,000 characters, and the list of files changed is kept.
- The gate opens with `request_confirmation`:
  - `hint`: an instruction, a blank line, then the summary;
  - `payload`: `{"design_impact": bool, "summary": str, "files": [...], "docs_diff": str,
    "comment": ""}`.
- The tool returns `{"status": "pending", "files": [...], "docs_diff": ...}` and increments
  `design_round`.

The human's answer is `confirmed` plus `payload.comment`:
- approve: `confirmed` true;
- send back: `confirmed` false with a comment, and a round left. The Architecture agent
  revises (the loop runs it again with `design_feedback` in its prompt);
- reject: `confirmed` false, no comment. The run stops.
- A send-back in the last round is a rejection that keeps the comment, as at the other
  gates.

When approved, `approved_design` is set to the summary.

Rules:
- Coding, Testing and Code Review need **both** `story_verdict == approved` **and**
  `design_verdict == approved`. This is `blocked_reason(state, needs_story=True,
  needs_design=True)`.
- If the Architecture agent's turn ends without calling `submit_architecture`, its
  after-agent callback sets `run_blocked = "The Architecture agent did not submit its
  design for review."`.
- The loop ends (escalates) unless the verdict is `changes_requested`, like
  `end_story_loop`.
- Feedback store: stage `architecture`, one row per decision.

### Gate 3: the PR review (unchanged answers)

- `commit_and_open_pr` appends a `## Test results` section to the PR body. It shows the
  last `run_tests` result of the run (counts, failing tests, and every test case with its
  outcome in a folded `<details>` list, capped at 300 lines and 20,000 characters), written
  by code and not by the model.
- `commit_and_open_pr` is safe to call again. It commits only what is uncommitted; with
  nothing uncommitted but commits ahead of the base it pushes those. It never force-pushes:
  a refused push leaves the commit on the local branch and says so. It returns the pull
  request already open for the branch instead of opening a second, and a run remembers the
  pull request it opened (`pr_opened`), so a second call in the run does not reach GitHub.
- `create_branch` never reuses a name: one already used locally or on origin gets `-2`,
  `-3` and so on, so a push cannot clash with an earlier run's branch. If any story was dropped, a `## Not built` section listing them comes first,
  also written by code.
- `approve_changes` still re-runs the tests.

### Audit trail (`audit.py`)

- `human_decision` records:
  - `gate` is one of "story", "architecture" or "pr";
  - for "story", a `stories` field: `[{"id", "decision", "comment"}]`;
  - for "architecture", the `design_impact` and `files` fields.
- `tool_call` and `tool_result` for the new tools follow the existing pattern. The pending
  result of `submit_architecture` carries `files` and `docs_diff`, capped and redacted like
  any other result.
- `run_tests` results keep their current shape. If the repository reports individual test
  cases, they are in `result.tests.cases` as `[{"test", "outcome"}]` (outcome is passed,
  failed or skipped), at most 300.

### Prompts (`prompts.py`)

- **ANALYST:**
  - Split the request into the smallest independent stories a product owner would accept
    one at a time. A rule such as "a pet that doesn't exist gives a clear not-found message"
    is its own story.
  - Write the user story, criteria and out of scope in plain business language; put files,
    endpoints and status codes only in `technical_notes`.
  - Call `submit_stories` once.
  - After a send-back, revise only the ids named, and call it again.
- **ARCHITECT:** always call `submit_architecture`, even with no design impact (then say
  why). After a send-back, revise using `{design_feedback?}`.
- **DEVELOPER and TESTER:** implement and test **every** approved story. Each acceptance
  criterion needs a test.
- **REVIEWER:** check every story's criteria, and that nothing serves a story listed as
  not to build. The PR body has a section per story (S1, S2, and so on) that names its tests.
- **ARCHITECT, DEVELOPER, TESTER and REVIEWER** read `{build_scope?}` above the plan.

---

## 2. Console backend (`mvp/console`)

`GATE_TOOLS = {"submit_stories": "story", "submit_story": "story", "submit_architecture":
"architecture", "commit_and_open_pr": "pr"}`. Old trails with `submit_story` must still
show correctly.

### The gate object (`detail.gate` and `/api/runs` summary)

```json
{
  "kind": "story" | "architecture" | "pr",
  "call_id": "...",
  "round": 1, "max_rounds": 2, "can_send_back": true,
  "story": {
    "feature_summary": "...",
    "stories": [{"id": "S1", "title": "...", "user_story": "...", "acceptance_criteria": ["..."],
                 "out_of_scope": "...", "technical_notes": "...", "locked": false}],
    "plain_language_warnings": ["S2: 'endpoint'"],
    "text": "<full text>",
    "user_story": "...", "acceptance_criteria": [...], "out_of_scope": "..."
  },
  "architecture": {"design_impact": true, "summary": "...", "files": ["docs/adr/0004-....md"],
                   "docs_diff": "...", "diagram": {"parts": [...], "links": [...]} or null},
  "pr": {"title": "...", "body": "...",
         "tests": {"latest": <a tests() entry or null>, "fresh": true,
                   "new_test_files": ["tests/test_x.py"]},
         "dropped": [{"id": "S2", "title": "..."}]}
}
```

- **Story gate:** `story.user_story`, `story.acceptance_criteria` and `story.out_of_scope`
  stay, filled from the first story, for old clients. An old `submit_story` trail becomes
  one story with id "S1" and no technical notes.
- **Rounds:** the round is the number of pending results of that gate's tool since the last
  new task (`story_round`, `design_round` and `build_round` in `runs.py`).
  `can_send_back = round < max_rounds`. Story and design rounds count gate openings.
  Build rounds still count Coding turns.
- **`pr.tests`:**
  - `latest`: the last `run_tests` result since the task started, in the shape `tests()`
    returns, plus `cases` when present.
  - `fresh`: true when no `edit_file`, `create_file` or `edit_new_test` call came after it.
  - `new_test_files`: files created by `create_file` in this task whose path has a "test"
    part (a folder or file name starting with "test").
- **`pr.dropped`:** every story a human dropped at the story review in the current task
  (a last-round send-back counts), each id once, in the order dropped. A whole-set
  rejection is not a drop.

### Answering (`POST /api/runs/{id}/answer`)

The body is `{action, comment?, edited_story?, decisions?}`.

| Gate | Action | Sends |
|---|---|---|
| story | `decide` | `confirmed: true`, `payload {decisions, comment}`. `decisions` is required, one per non-locked story. Each decision is approve, edit, send_back or drop. send_back needs a comment and a round left; edit needs `edited`. |
| story | `approve` | Approves all: `decide` with every story approved. Kept for old clients. |
| story | `reject` | Rejects the whole set: `confirmed: false`, no comment. |
| architecture | `approve` | `confirmed: true`, `payload {comment}`. The comment is optional. |
| architecture | `send_back` | `confirmed: false`, comment required, a round left. |
| architecture | `reject` | `confirmed: false`, no comment. |
| pr | approve, send_back, reject | Unchanged. |

A wrong action for a gate, or a rule broken, gives 422 with a clear `detail`.

### Other backend changes

- **`stages()` / Stepper keys:** orchestrator, code_analysis, story_gate, architecture,
  design_gate ("Architecture review (you)"), coding, testing, code_review, pr_gate.
- **`status()`:** adds `waiting_design`. The Runs list shows "Needs you: architecture".
- **`stories()` / `all_stories()`:** each version has a `stories` list (multi-story), plus
  the per-story decisions from `human_decision.stories`. Old single-story versions become a
  list of one.
- **`decisions()` and the feedback view:** the stage can be "architecture". The
  `/api/feedback?gate=` filter accepts it.
- **`topology.py`:** `define_design` is a loop with `max_iterations` 2, around the
  architect. `submit_architecture` is a tool with `gate: "architecture"`. `submit_stories`
  is the story gate tool. Keep `STATIC_GRAPH` equal to the live walk (its test).
- **`graph_state.loops`:** adds `define_design`.
- **`demo_data.py`:**
  - one demo run with 3 stories (one sent back, then approved in round 2), an architecture
    review, and a PR gate open with tests;
  - another demo run waiting at the architecture review.
  - The old single-story demo runs stay, to prove old trails still work.

---

## 3. Console frontend (`mvp/console/web`)

Follow `DESIGN.md`:
- amber only where a human is needed;
- no new libraries;
- text at least 12px;
- every control reachable by keyboard.

**Story review panel:**
- The feature summary sits on top.
- Then one card per story, showing:
  - its id and title;
  - the user story;
  - the acceptance criteria as a list;
  - out of scope;
  - a collapsed disclosure, "Technical notes (for developers)".
- Locked stories show "Approved in an earlier round" and have no controls.
- Each other story has a segmented choice, Approve / Edit / Send back / Drop:
  - Edit opens a textarea pre-filled with the user story;
  - Send back needs a comment, and is hidden in the last round with the existing "No
    revision round is left" note.
- Plain-language warnings show as a quiet note on the card concerned.
- Footer:
  - a summary line: "3 approved, 1 sent back, 0 dropped";
  - the primary button, "Submit decisions";
  - "Reject all and stop", two-step like today's Reject.
- If every story is dropped, Submit is disabled and the panel says to use "Reject all"
  instead.

**Architecture review panel:**
- A design impact badge: "Design changes" or "No design impact".
- The summary.
- "Architecture after this change": the architecture diagram (below), or "No architecture
  diagram was sent with this design."
- The files changed.
- The docs diff, using `DiffView`.
- A comment box.
- Buttons: "Approve design", "Send back to Architecture" (needs a comment; hidden in the
  last round), and "Reject".

**Architecture diagram.** `submit_architecture` takes an optional `diagram`: the
application's parts (`id`, `name`, one-word `kind`, `status` new, changed or existing) and
the `links` between them (`source`, `target`, `label`). The prompt asks for it every time.
`gate_logic.normalize_diagram` checks it in code: a part without a name, a repeated id, a
link to an unknown part or to itself, and anything past 20 parts or 40 links is dropped
with a warning (`diagram_warnings`); an unknown status is "existing". It is a picture for
the reviewer, never a reason to stop a run, and it needs no language-specific knowledge.
The checked diagram is in the gate's payload and pending result, so the console reads it
from ADK or from the trail. The console draws it with React Flow (no new dependency), in
layers that follow the links, top to bottom: new parts in the accent colour, changed in
amber, each with its word as a badge, a legend, and a "Diagram as text" list. It is
shown between 75% and 100% so every name stays readable: its box is as tall as the diagram
(up to 560px), and a diagram too big for that is dragged, never shrunk further. The view is
computed from the box's size (`diagramViewport`), since React Flow's fitView counts only
measured nodes and these are sized up front; their handles are given up front too. The run
detail's `design` is the latest design of the task (`{round, design_impact, summary, files,
docs_diff, diagram, verdict}`), for the Architecture drawer.

**PR review panel:** a "Tests" block above the diff, showing:
- passed, failed and skipped counts, with failures in the danger colour;
- a freshness line: "Ran after the last change" (neutral) or "Code changed after the last
  test run" (warning);
- the failing tests with their messages;
- the new test files;
- a collapsed list of every test case and its outcome, when present.

If no tests ran, it says so plainly.

Above the tests, a "Dropped at the story review" block lists `pr.dropped` (id and title)
with "These should not be in this change." It is not shown when nothing was dropped.

**Everywhere else:**
- the Stepper and graph show the new design gate as an amber square;
- the Dashboard gate card and drawer handle `architecture`;
- the Runs list shows "Needs you: architecture";
- the Stories page lists every story in each version, with each story's verdict;
- the Feedback page filter gains "Architecture review";
- `api.ts` types and mocks are updated;
- tests cover each new panel and the old single-story gate.

---

## 4. Checks

- Python, in Docker:
  - unit tests for `jargon`, `stories_outcome` (every rule above), the round counting, the
    design gate logic, `blocked_reason` with `needs_design`, the story file and the PR body
    test section;
  - the console parsing of new and old trails, the answer validation, `pr.tests`, and the
    topology;
  - the full suite and `ruff check .`;
  - CI without ADK or fastapi still passes (tests skip cleanly).
- Frontend: vitest, `tsc`, `vite build`.
- A function declaration check for `submit_stories` (an array of objects with properties).
- No live model runs without asking Dipesh first: they cost money.
