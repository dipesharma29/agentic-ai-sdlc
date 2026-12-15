# ARCHITECTURE

How the dev team is put together, and why each piece is shaped the way it is.
For current status see [STATE.md](STATE.md); for working rules see [AGENTS.md](../AGENTS.md).

---

## 1. The shape

```
  you ──POST /run──► ADK server (Docker, :8000), app "dev_team"
                          │
                          ▼
  SequentialAgent "dev_team"  (order fixed in code)
   1. orchestrator     plan + create_branch (agent/* guaranteed)   → state "plan"
   2. LoopAgent "define_story", at most 2 rounds
        code_analysis  root causes, baseline tests, 1-5 stories    → state "analysis"
                       submit_stories  [HUMAN GATE 1: the stories]
   3. LoopAgent "define_design", at most 2 rounds
        architecture   impact yes/no; if yes, ADR + architecture doc → state "architecture"
                       submit_architecture  [HUMAN GATE 2: the design]
   4. LoopAgent "build_and_verify", at most 3 rounds
        coding         implements                                   → state "implementation"
        testing        runs the suite, adds NEW tests only          → state "test_report"
        code_review    approves or sends back; if approved, (flash) → state "review"
                       commit_and_open_pr  [HUMAN GATE 3: the PR]
                          │
                          ▼
              push + open PR ──► a human reviews and merges

  every human decision at a gate ──► feedback store (SQLite) ──► lessons for the next run
  every agent, tool call, model call and decision ──► audit trail, mvp/runs/<session>.jsonl
```

**Two processes, one repo.** The container edits a *separate clone* at
`mvp/workspace/agentic-ai-sdlc/`, not the working tree you have open. The agents cannot
disturb the files you are editing, and their `git status` is their own.

**The order is code.** `SequentialAgent` and `LoopAgent` fix who runs when and how many
retries there are. No model decides it, so it can be audited and capped.

A single-agent version (`fix_agent`, with all the tools in one agent) was the POC. It was
removed on 8 December 2026; its tools and guardrails live on, unchanged, in
`mvp/dev_team/tools.py`.

---

## 2. Who can do what

Every agent uses the guarded tools in `mvp/dev_team/tools.py`. What each agent can do is
set by the tools it is constructed with, not by its instructions:

| Agent | read, search | `edit_file` | `create_file` | `run_tests` | `show_changes` | `create_branch` | gate tool |
|---|---|---|---|---|---|---|---|
| orchestrator | ✅ | — | — | — | — | ✅ | — |
| code_analysis | ✅ | — | — | ✅ | — | — | `submit_stories` |
| architecture | ✅ | — | `write_doc`: Markdown under `doc_paths` only | — | — | — | `submit_architecture` |
| coding | ✅ | ✅ | ✅ | ✅ | ✅ | — | — |
| testing | ✅ | own new tests only (`edit_new_test`) | ✅ new files only | ✅ | — | — | — |
| code_review | ✅ | — | — | ✅ | ✅ | — | `commit_and_open_pr` |

So:
- whoever writes code never approves it;
- the Testing agent cannot weaken an existing test;
- only Code Review can reach GitHub;
- the Architecture agent can write documents, never code.

"Read, search" is `list_files`, `search_code`, `semantic_search` and `read_file`. A
Reporter agent once opened the pull request; it was folded into Code Review, which already
has the whole picture.

---

## 3. The tools

| Tool | Does | Refuses |
|---|---|---|
| `list_files` | repo tree, skipping `.git`, `node_modules`, build dirs; 500 at a time, with `truncated` | paths outside the repo |
| `search_code` | exact keyword hits across **every** file, ranked by how many words match | an empty query |
| `semantic_search` | code by meaning: hybrid BM25 + embeddings (section 6) | an empty query; any failure returns an error pointing to `search_code` |
| `read_file` | 400 numbered lines at a time; `offset` and `next_offset` page through longer files | paths outside the repo |
| `edit_file` | one exact find-and-replace | matches ≠ 1; protected or non-editable paths; no `agent/` branch |
| `create_file` | a new file | overwriting an existing file; same path rules |
| `edit_new_test` | `edit_file`, limited to a test file created in this run | anything not matching `creatable_paths`, or already in `HEAD` |
| `run_tests` | **only** the repo's `test_command`, with an allow-listed environment; with `test_report`, also which tests passed, failed and were skipped | anything else; times out at 300s |
| `write_doc` | create or replace a Markdown document | anything not `.md`, not matching `doc_paths`, protected, or off an `agent/` branch; everything when `doc_paths` is unset |
| `create_branch` | `agent/<slug>` from a freshly fetched `origin/<BASE_BRANCH>` | a dirty working tree |
| `show_changes` | files, stat and the diff, head first, including new files, with a `truncated` flag | — |
| `commit_and_open_pr` | commit, push, open PR | not on `agent/*`; nothing to commit |

Every one returns a dict and never raises. The model reads `message` and corrects itself;
an exception would just end the turn.

---

## 4. Where the authority sits

The model chooses *what* to do. It cannot widen *what is possible*. In
`mvp/dev_team/tools.py`:

1. **Containment.** `_inside_repo` resolves the path and refuses anything that is not under
   `REPO`. `.resolve()` comes first, so `..` and symlinks are collapsed before the check.
2. **Editable paths.** If `.agent.json` sets `editable_paths`, everything else is read-only.
   The root config sets `mvp/sample_site/`, so the agents can read this whole repo and
   change almost none of it.
3. **Protected paths.** `.agent.json` itself, the sandbox's `tests/`, `.github/`, `.git/`.
   - `.git/` is `HARD_PROTECTED` in code, regardless of config, and nothing can relax it.
   - **Creatable paths** are the one exception: `create_file` may add a *new* file matching
     a `creatable_paths` glob inside a protected folder, so a feature can add tests.
     `edit_file` still refuses every existing test.
   - Globs are anchored, and `*` does not cross a `/`.
   - A created file may be edited while it is **not in `HEAD`**, so an agent can fix a lint
     error in a test it wrote. A committed test can never be edited.
4. **Exact, unique edits.** `old_text` must appear exactly once. A model quoting from memory
   is refused rather than guessed at.
5. **Branch discipline.** No edit happens unless the branch starts with `agent/`, and there
   is no merge tool at all.
6. **One command, no secrets.** `run_tests` executes the list in `test_command` with
   `subprocess.run`: a list, so no shell, so nothing to inject into.
   - It runs with an allow-listed environment, so the target repo's own code never sees
     `GITHUB_TOKEN` or the key path.
   - A repo can allow more variables with `test_env` (e.g. `JAVA_HOME`); secrets stay
     refused even then.
7. **The token stays out of sight.** `git push` and `fetch` get the token as an HTTP header
   through `GIT_CONFIG_*` environment variables, never in a command line or a URL.

In `mvp/dev_team/gates.py` and `review_tools.py`:

8. **No code change without approved stories and an approved design.** Architecture
   needs the stories approved; Coding, Testing and Code Review need both
   (`blocked_reason(state, needs_story=True, needs_design=True)`). An Architecture turn
   that ends without `submit_architecture` blocks the run.
9. **No approval while tests fail.** `approve_changes` re-runs the suite and refuses.
10. **No PR without approval.** A `before_tool_callback` on Code Review blocks
    `commit_and_open_pr` unless `approve_changes` succeeded in this run.
11. **A run starts clean.** The Orchestrator clears the previous run's verdicts when a run
    starts, and it never runs on a resume. After it, the work is on an `agent/` branch, or
    the run stops.

Each limit is covered by a test in `mvp/tests/` that attempts the forbidden action and
asserts the refusal. The gate decisions themselves live in `gate_logic.py`, standard
library only, so CI tests them without ADK. A guardrail is only load-bearing while it
still works, and reading the code is not evidence that it does.

---

## 5. The human gates and the feedback store

The contract for gates 1 and 2 is `mvp/REVIEW_GATES_SPEC.md`. In short:

**Gate 1, the stories.**
- Code Analysis calls `submit_stories(feature_summary, stories)`: 1 to 5 small stories,
  each with id, title, user story, acceptance criteria, out of scope and technical notes.
- Code checks the count, and the plain language (`gate_logic.jargon`) of everything but
  the technical notes. Twice per round it refuses technical wording; then it accepts the
  stories and shows the findings to the human as warnings.
- The human decides on each story: approve, edit, send back with a comment, or drop; or
  rejects the whole set, which stops the run. No decision means approve.
- Approved stories are locked: a later round puts them back as approved. Any send-back
  with a round left asks Code Analysis to revise those ids; in the last round it is a drop.
  No approved story stops the run.
- Approved, the numbered stories become `approved_story` and are written to
  `docs/stories/<session>.md`.

**Gate 2, the design.**
- The Architecture agent always calls `submit_architecture(design_impact, summary)`. Code
  adds the diff of the `doc_paths` files against the base branch (new files in full,
  capped at 20,000 characters).
- Approve; send back with a comment (the agent revises with `design_feedback`); or reject.
  A send-back in the last round is a rejection.

**Rounds count gate openings**, not agent turns: a send-back is often revised inside the
same turn, and counting turns left it in round 1 for ever.

**Gate 3, the pull request.**
- `commit_and_open_pr` is wrapped in `FunctionTool(..., require_confirmation=True)`. ADK
  emits `adk_request_confirmation` and stops. Nothing leaves the machine until a human
  answers.
- An `after_tool_callback` records the answer; a send-back with a reason starts another
  build round.
- The PR body ends with a `## Test results` section written by code from the last
  `run_tests` result of the run, not by the model.

The gates are answered in the console, in the chat UI, or with `call_agent.py --approve | --reject`, which
can add `--comment` and `--edit`.

**The feedback store** (`mvp/feedback/`):
- Every decision at a gate is saved (stage `story`, one row per story; `architecture`;
  `pr`): repo, stage, verdict, comment, story, run id,
  commit and models.
- It is a local SQLite file (`mvp/data/feedback.db`, git-ignored) behind a `FeedbackStore`
  interface.
- Each row is shaped as a Firestore document, with an `id`, indexed fields and one JSON
  `data` column. `python -m feedback.export` writes JSONL, so moving to Firestore is an
  adapter plus an import, not a rewrite.

**Lessons.**
- When a run starts, the most relevant past comments for the same repository are loaded
  into state `lessons`.
- The Orchestrator and Code Analysis read them.
- This is retrieval of past human decisions, not model training.

**Why resumability is on.**
- `dev_team` exposes an ADK `App` with `ResumabilityConfig(is_resumable=True)`. Answering
  a gate resumes at the agent that paused, inside its loop, instead of restarting from the
  Orchestrator.
- Each loop is ended by an `after_agent_callback` (`end_story_loop`, `end_design_loop`,
  `end_loop_if_approved`), not by the tool. The agent's turn continues after the pause, and
  `LoopAgent` forgets an escalation made before a pause.

---

## 6. Code search

Agents have two search tools, because they answer different questions:

- `search_code` finds **exact words**, for identifiers and strings.
- `semantic_search` finds **meaning**, for questions like "where is the member discount
  applied".

`semantic_search` runs on `mvp/code_index/`:

1. **Chunking.**
   - Python is split with `ast` into functions and classes.
   - Other text is split into 60-line windows with a 10-line overlap.
2. **Two rankings.**
   - BM25 over identifier-aware tokens (`camelCase` and `snake_case` are split).
   - Cosine similarity to `gemini-embedding-001` vectors.
3. **Fusion.** Reciprocal Rank Fusion (k = 60) combines them.
4. **Cache.** One sqlite file per repository under `mvp/workspace/.index/`.
   - It holds a chunk snapshot per commit, and one vector per chunk hash.
   - Unchanged code is never embedded twice, and uncommitted edits are rescanned.

**Measured, not assumed:** `docker exec mvp-dev-team-1 python -m code_index.eval` gives
recall@5 over a fixed query set (results in STATE.md).

---

## 7. Why `.agent.json`

The tools know nothing about any language. Each target repo carries:

```json
{
  "test_command": ["python", "mvp/sample_site/run_checks.py"],
  "editable_paths": ["mvp/sample_site/"],
  "protected_paths": [".agent.json", "mvp/sample_site/.agent.json", "mvp/sample_site/tests/",
                      "mvp/sample_site/run_checks.py", ".github/", ".git/"],
  "creatable_paths": ["mvp/sample_site/tests/test_*.py"]
}
```

- `creatable_paths`, `test_env`, `test_report` and `doc_paths` are optional. The root
  config also sets `doc_paths` to the sample site's `docs/architecture.md` and
  `docs/adr/*.md`.
- `test_report` is the JUnit XML file the test command writes (pytest
  `--junitxml`, Maven Surefire, jest-junit). JUnit XML is the one report format every
  major test runner can produce, so per-test results stay language-agnostic. The path must
  be inside the repo and outside `.git/`; a stale report is deleted before each run.
- `doc_paths` is where the Architecture agent may write. Keep it to documents.
- For Java, `test_command` becomes `["./mvnw", "-q", "test"]`; for Node, `["npm", "test"]`.
  The agent code does not change. This is the whole claim to being language-agnostic.

**A second target, `clinic-api`**, is a FastAPI service with its own repository (a clone
at `mvp/workspace/clinic-api/`). Its `.agent.json` sets `test_report` and `doc_paths`, so it
exercises every key above. Nothing in the tools knows it is Python or FastAPI.

**This repo holds two of these files, and they are not the same thing:**

- `/.agent.json` is **active**. It is used because `TARGET_REPO` is the whole repo clone,
  and it scopes the agents to `mvp/sample_site/`.
- `/mvp/sample_site/.agent.json` is a **template**, for when the sample site is lifted out
  into its own repo. Nothing reads it today.

**A target repo's `.agent.json` must protect itself.** `test_command` is executed verbatim,
so an agent that can edit that file can run any command. Protect it by name, or put it
outside `editable_paths`. The root config does both.

---

## 8. Decisions worth knowing

**ADK runs in Docker, not a venv.** Windows Smart App Control blocks the compiled packages
ADK needs on this machine; Linux containers are unaffected. The container also gives a
clean `git` and a predictable layout (`/app` is the repo root).

**The agents target a clone, not the working tree.** Otherwise `create_branch` would fight
whatever you have checked out. Branching from a freshly fetched `origin/<base>` also keeps
that clone from going stale.

**Edits are find-and-replace, not diffs.** A model-written diff has to be *applied*: fuzzy
matching, offset repair, silent partial application. An exact anchor either matches once
or is refused, and the failure is loud.

**Hybrid search, measured first.** Semantic search was added only once it was measured
against the keyword search it complements. Keyword search stays, because an exact name is
still best found exactly.

**Why not wrap the specialists as tools (`AgentTool`)?** Its nested session is thrown away,
so a tool that needs human confirmation can never resume inside it. Sub-agents can.

**`SequentialAgent` and `LoopAgent` are deprecated** in ADK 2.15 in favour of the graph
`Workflow` API. They still work in the pinned version (`google-adk==2.15.0`), which is why
they were chosen. Moving to `Workflow` is planned, not urgent: `Workflow` cannot yet sit
under an `LlmAgent`, and both gates' pause-and-resume would need re-checking.

**Architecture before code.** Once the story is approved, the Architecture agent decides
whether the change affects the architecture and records why. When it does, the ADR and
the updated architecture document go on the same branch as the code, so the PR carries
both and the reviewer checks the code against them. When it does not, it says so and
writes nothing.

**The audit trail is a plugin, not a prompt.** `AuditPlugin` is registered on the ADK
`App`, so it sees every agent, tool and model call without any agent knowing it exists.
- It only observes: every callback returns `None`, so it cannot change a run.
- It redacts before writing: keys that name secrets, token-shaped values, private keys,
  the exact `GITHUB_TOKEN` and key path, and it caps long values.
- A write failure is printed once and the run goes on.
- One JSONL file per session in `mvp/runs/` (git-ignored; `AUDIT_DIR` overrides it). JSON
  Lines suits a log shipper later, such as Cloud Logging, without a format change.

**Models.**
- Code Review runs on `REVIEW_MODEL` (default `gemini-3.5-flash`).
- Every other agent runs on `TEAM_MODEL` (default `gemini-3.5-flash-lite`).
- Both are set in `mvp/dev_team/.env`. Flash-lite is cheaper but has taken shortcuts that
  Flash caught (STATE.md), so the judge runs on the stronger model.

**Model calls retry.** Vertex AI sometimes refuses a call with `429 RESOURCE_EXHAUSTED`
when shared capacity is busy, so every model retries:
- up to 4 times (`attempts=5`, which counts the first call), waiting about 2, 4, 8 and 16
  seconds;
- only for transient codes: 408, 429, 500, 502, 503, 504. A 400 or 403 fails at once.

---

## 9. Layout

```
.agent.json                 active guardrail config (what may be edited, how to test)
mvp/
  dev_team/agent.py         the agents, the order, both gates, the resumable App
  dev_team/prompts.py       the six instructions
  dev_team/tools.py         the guarded tools and every path/command limit. Stdlib only
  dev_team/gates.py         run guards, the story and design gates, recording decisions (ADK side)
  dev_team/gate_logic.py    the gate decisions themselves. Stdlib only, tested in CI
  dev_team/review_tools.py  approve / request changes, and "no PR without approval"
  dev_team/search_tools.py  semantic_search, the hybrid index as a tool
  dev_team/audit.py         AuditPlugin: what the audit trail records (ADK side)
  dev_team/audit_log.py     how it is stored and redacted. Stdlib only, tested in CI
  dev_team/.env             settings, read by compose (git-ignored; .env.example is committed)
  code_index/               chunker, BM25, embeddings, RRF, cache, eval
  feedback/                 the feedback store and its JSONL export
  tests/                    guardrail and logic tests: try the attack, assert the refusal
  sample_site/              practice target: HTML, CSS, its own tests
  call_agent.py             REST client: send a task, answer either gate
  run_report.py             one run's audit trail as a Markdown report
  Dockerfile                python:3.12-slim + git + ADK + the targets' test dependencies
  requirements.txt          the team: ADK and ruff
  target-requirements.txt   what the target repos' test commands need (clinic-api: pytest)
  docker-compose.yml        service dev-team; mounts the repo at /app
  docker-compose.clinic.yml override: point the team at workspace/clinic-api
  secrets/  data/  workspace/  runs/   key, feedback DB, the agents' clone, audit trails
                            (all git-ignored)
.github/workflows/ci.yml    lint and the test suite
pyproject.toml              lint configuration
docs/POC_Fix_Agent_Design.md  the original design record, from the single-agent POC
prototype/                  PARKED: the Requirements Agent
```

---

## 10. Deliberately not built

| Not built | Why not |
|---|---|
| Merge capability | A human merges. There is no code path to merge, by design |
| An LLM that chooses the order of agents | The order and retry caps are code. A model deciding them could not be audited or capped |
| Jira in the loop | Out of scope for the MVP so far |
| Firestore for feedback | SQLite is enough for one machine; the store is shaped for Firestore and exports to it |
| Cloud deployment, sandboxed test runs | Planned as the GCP track in TODO.md |

Each is reasonable to add once something needs it. Adding them now would be guessing.
