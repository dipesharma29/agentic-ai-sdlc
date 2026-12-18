# Project state

**Last updated:** 17 December 2026 (branch `fix/review-gates-followups`, on top of review
gates v2, pull request #13: up to 2 story send-backs, a story-size check, a confirmation
before approving with a comment, and the first live runs of review gates v2. Everything
before it is merged to `main`, up to pull request #13)

What is true right now. Where something is unproven, this file says so.
Read it before resuming work, and trust it over the READMEs.

---

## At a glance

| | |
|---|---|
| Active line of work | The MVP: `dev_team` in `mvp/` |
| Removed | The single-agent POC apps `fix_agent` and `fix_agent_flash`, and their Colab notebook, on 8 December 2026. Their tools live on in `mvp/dev_team/tools.py` |
| Parked | Requirements Agent — `prototype/` |
| Next demo | Saturday 12 December 2026 |
| External blockers | None. Docker Desktop must be running to use the local chat UI |
| End-to-end run | Done several times on the sample site, and on 8 December 2026 on clinic-api, the demo API: a plain-language task became a reviewed, merged pull request with an ADR, through both human gates |

---

## Verified by running it

Each row below was checked by executing something, not by reading the code.

| Check | Result |
|---|---|
| Service-account key | Authenticates; Google issues an access token |
| Vertex AI | `gemini-3.5-flash-lite`, `gemini-3.5-flash` and `gemini-embedding-001`, location `global`, all answer |
| GitHub token | Authenticates; has push access, so the team can branch and open pull requests |
| Test suite | 18 December 2026: 552 tests pass in the Docker image (1 skipped), and under plain Python as CI runs it (546 run, 121 skipped: they need ADK). The console's 179 frontend tests, `tsc` and the Vite build pass. The breakdown below dates from 11 December |
| Guardrails (77) | 1 covers search skipping tool caches such as `.pytest_cache`. 6 cover per-test results: a JUnit report is read into passed, failed and skipped tests; a stale report from an earlier run is deleted first; a missing, oversized or broken report is a note, never an error; the report path cannot leave the repo or sit in `.git/`. 8 cover `write_doc`: only `.md` files matching `doc_paths`, never `.agent.json` or a protected path, only on an `agent/*` branch, and nothing at all when `doc_paths` is not set. Earlier: | 8 cover `creatable_paths`; 8 cover editing a test the agent created in this run (`edit_new_test`, uncommitted only); 3 cover `show_changes` showing new files. 9 cover the 7 December hardening: tests run without `GITHUB_TOKEN` or the key path (even if `.agent.json` asks for them); the token never appears in a git command line; search goes past the 500-file listing cap; `read_file` pages; diffs keep their start; branches start from a freshly fetched `origin/<base>` |
| Gate logic (15), feedback store (25), code index (25), audit trail (14), `call_agent` (9) | All standard library, run in CI with nothing installed. The audit tests cover redaction (secret keys at any depth, token-shaped values, private keys, known secret values inside text, size caps), one file per session with ids that cannot escape the folder, a write failure that never raises, and the run report |
| Audit trail, live | 8 December 2026, session `s-5e506f93`, task "Add a Contact page". `mvp/runs/s-5e506f93.jsonl` recorded the run start with the task, each agent's start and end with its duration, 12 tool calls with arguments, status and duration, and 13 model calls. A search for the GitHub token, `ghp_`, `github_pat_`, the key file name and `BEGIN PRIVATE` found nothing. **It also found a bug:** the redactor treated `prompt_tokens` and `output_tokens` as secrets and masked the counts. Fixed, with a test; the report now tolerates masked counts in older trails. `python run_report.py s-5e506f93` renders the report. The run is paused at the story gate; the Architecture agent has not run live yet |
| clinic-api | 8 December 2026, in the container: `python scripts/check.py` passes 21 tests and ruff, and writes `reports/junit.xml`. Through the team's own tools: `run_tests` returned 21 of 21 per test; editing a committed test, `.agent.json`, `requirements.txt` or anything in `scripts/` was refused; creating a new test and then editing it, and editing `app/`, were allowed; `write_doc` refused `app/notes.md` and `.agent.json` and wrote `docs/adr/0003-x.md`. With one assertion broken, `run_tests` named `tests.test_pets::test_health` as the failure. That branch was then deleted |
| clinic-api live run | 8 December 2026, session `s-12f73d5a`, task "list a pet's upcoming appointments, optionally limited to a date range, with validation, and a 404 for unknown pets". `semantic_search` indexed the repo (71 chunks). Code Analysis read the store, routers, tests and architecture doc, and submitted a sound story: `GET /pets/{pet_id}/appointments/upcoming`, 404, `from`/`to` with 422 on bad input, docs updated. **Two findings at this stage:** `search_code` returned hits from `.pytest_cache/` (fixed: tool caches are skipped, with a test); Code Analysis left its own reasoning ("Wait, let's check…") in the analysis text (not fixed) |
| clinic-api run, after approval | Same session. **The Architecture agent ran live for the first time:** it judged a new endpoint to be architectural, wrote `docs/adr/0003-pet-upcoming-appointments-endpoint.md` (Proposed, with Context, Decision and Consequences) and added the endpoint to `docs/architecture.md`, and wrote nothing outside `doc_paths`. Coding then added the store method and the route, and fixed its own lint failures over four test runs, each reported per test (21 of 21). **The run was then cut off:** a second approval for the already-answered story gate reached the server 7 minutes in, ADK replayed the run, and the first request was cancelled mid-Coding, so Testing and Code Review never ran. The partial code also names the query parameters `from_date`/`to_date` where the story says `from`/`to`. **Fixed in `call_agent.py`:** an approval is sent only for a gate with no answer yet, and each step is printed as it happens (ADK's `/run_sse`), so a long run no longer looks frozen |
| clinic-api, end to end | 8 December 2026, session `s-b1e471b3`, the same task, run with the fixed `call_agent.py`. Every agent ran: Orchestrator (branched from a freshly fetched `origin/main`), Code Analysis (story approved once), Architecture (IMPACT yes; wrote `docs/adr/0003-pet-upcoming-appointments.md` and updated `docs/architecture.md`, nothing else), Coding (store method `list_upcoming_appointments`, route `GET /pets/{pet_id}/appointments/upcoming`, 5 new tests), Testing, Code Review (approved, on flash). Per-test results in every run: 21 of 21 before, then 26 of 26 at Coding, Testing and Code Review. A human approved the PR gate; the team pushed and opened [clinic-api-aisdlc#1](https://github.com/dipesharma29/clinic-api-aisdlc/pull/1), its CI passed, and a human merged it. About 2 minutes of agent time, 674K prompt and 6K output tokens. Read by a human before approval: the change matched every acceptance criterion and stayed in scope. Two small points: the new store method has no docstring, and the Testing agent added nothing, so Coding wrote both the code and its tests |
| Rehearsal 1: a new endpoint | 8 December 2026, web UI, "let staff cancel an appointment". Every agent ran; Architecture wrote an ADR; 24 of 24 tests and CI passed; Code Review approved; [clinic-api-aisdlc#3](https://github.com/dipesharma29/clinic-api-aisdlc/pull/3) was closed unmerged. **A human review found a data-loss bug that every automated check passed:** cancelling an appointment and then booking a new one overwrote another appointment, because ids were "count + 1". The id scheme was in clinic-api's original code, harmless until something could be removed. Fixed in clinic-api [#4](https://github.com/dipesharma29/clinic-api-aisdlc/pull/4) (ids from a counter; tests that fail on the old code). The ADR also claimed lock safety the code did not have |
| Rehearsal 2: sent back | Session `s-06f5d82e`, "Fix: booking accepts a reason made only of spaces". **The bug did not exist**: Pydantic strips spaces before the 3-character minimum, so such a reason already gets 422. Code Analysis did not reproduce it before writing a story. The human sent the story back with that correction; the comment was saved to the feedback store, the revised story limited the work to a regression test, Architecture answered IMPACT: no, and no app file changed. Coding first tried to edit a committed test and the tool refused it as protected; it put the test in a new file. Code Review missed that the test does not cover a reason that is short only after trimming. [#5](https://github.com/dipesharma29/clinic-api-aisdlc/pull/5) closed unmerged |
| Rehearsal 3: the demo task | Session `40038941…`, started in the web UI: "a list of vets with their specialities, and booking only with a listed vet". The web UI can only approve or reject a gate, so the story was **approved with an edited story** from `call_agent.py` (`AGENT_USER=user`), adding that the vets already in use stay valid and that names match regardless of case. Architecture wrote ADR 0003; Coding broke lint once and fixed it; 28 of 28 tests and CI passed; [#6](https://github.com/dipesharma29/clinic-api-aisdlc/pull/6) closed unmerged. **Missed by Code Review:** the case-insensitivity test ends in `or ... is not None`, so it cannot fail, and a booking keeps the vet's name as typed rather than the canonical one; the ADR file repeats an index of every ADR before its own sections |
| Architecture agent wiring | 8 December 2026, in the container: the app loads with sub-agents `orchestrator`, `define_story`, `architecture`, `build_and_verify` and the `audit` plugin |
| Story gate, live | 7 December 2026, task "Add a Microchipping service at 1500 rupees". Code Analysis submitted a story and the run paused. Sent back with a comment, the story was revised (new acceptance criterion, out-of-scope line) and resubmitted. Approved, the build loop ran. At the PR gate it was rejected, so nothing was pushed. All three decisions were saved to the feedback store with run id, commit and models. No further round ran after the rejection |
| PR gate resume | Approving resumes at Code Review, inside the loop, and the loop then ends: no Coding or Testing round ran, and there was one local commit. Run on 7 December 2026 with the GitHub token blanked, after the Reporter was folded into Code Review |
| `dev_team` code rules | Checked directly in the container: no approval while tests fail; no PR unless the reviewer approved |
| Model retry | Every agent retries up to 4 times. With the HTTP layer faked: a constant 429 made 5 attempts (waits 2.7, 4.6, 8.5, 16.6 s) then failed; a 400 made 1 attempt; 429, 429, then success recovered on attempt 3 |
| Hybrid search | 7 December 2026, in the container, 16 queries on this repo, recall@5: `search_code` 0.81, BM25 0.88, hybrid 0.94. `semantic_search` answered from the agents' clone (136 chunks) |
| `mvp/` layout | 8 December 2026: the container builds and starts from `mvp/`. ADK lists `dev_team` (plus the known copies inside the agents' clone, see TODO.md). The key and clone paths resolve; `semantic_search` and the feedback store work; `ruff check .` is clean |
| Lint | Clean: `ruff check .` |
| AI DLC console | 11 December 2026, `mvp/console/` (FastAPI + React, see `console/SPEC.md` and `console/DESIGN.md`), served on port 8090 by the `console` compose service. Started a real clinic-api run from the console (session `s-3de8bed4`, the vets task): the timeline updated live, the run stopped at the story gate with the story, criteria, out of scope and round 1 of 2, and Usage priced it at $0.014 (estimate from list prices). Gate answers through the console, the PR-gate send-back and the story file in the target repo are covered by unit tests with a fake model and a fake ADK, but **not yet seen live** |
| Review gates v2, live | 17 December 2026, clinic-api, `gemini-3.5-flash-lite` with Code Review on `gemini-3.5-flash`, driven through the console's API. Session `s-9158df75`, the upcoming-appointments task. **Round 1:** Code Analysis sent one story with three acceptance criteria, the not-found rule among them (before the size check below existed). Sent back asking for a split, it returned three one-criterion stories in plain language, with endpoints and status codes only in the technical notes. **Round 2 of 3:** two approved (locked), one sent back again; it split out a fourth story. **Round 3 of 3:** the console offered no send-back, and one sent through the API was refused with 422 ("No story round is left"). All four approved. **Architecture review** opened before any Coding (no `coding` record in the trail yet), with ADR 0003 and the architecture document in its file list; approved. **PR review, round 1 of 3:** 29 of 29 tests passed, marked as run after the last change, with the new test file and all 29 cases listed. Code Review took 31 s. **Sent back with a comment:** the answer reached ADK as `confirmed: false`, Coding ran a second round, and the PR review reopened at round 2 of 3. **Rejected:** the run stopped; nothing was pushed (no new pull request, no `agent/` branch on the remote). Session `s-6cdac517`, a reschedule task with four rules, with a limit of 2 criteria: two stories of two criteria each, "not found" sharing a story with the main rule; rejected. Session `s-1e557db0`, the same task with the limit at 1: Code Analysis first sent one story with four criteria, `submit_stories` refused it ("S1: 4 acceptance criteria"), and it came back as four one-criterion stories in plain language, "not found" among them as a story of its own; rejected at the story review |
| Run safety, live | 18 December 2026, clinic-api, after rebuilding both images. The two 4 December runs still waiting at a PR gate now show "Gate expired", and an answer to one was refused (409) without reaching ADK. Session `s-955ca3c2` ("how many pets are registered"): the Orchestrator's branch was recorded as `run_branch`, with model calls and test runs counted per turn; a second run was refused (409) while it was running and again while it waited at the story review; it was then rejected. In the container, a leftover file on its branch was set aside by `park_leftovers` (committed on that branch, not pushed), the clone returned to a clean `main`, and a new branch could be created. Those test branches were then deleted |
| ADK start-up | `adk web` now serves `/opt/agents`, where compose mounts `dev_team` alone. Serving `/app/mvp` made every `/list-apps` walk `console/web/node_modules` and the workspace clones (5 minutes, then 37 s); it now takes 0.2 s and lists only `dev_team` |
| Sample-site suite | `python mvp/sample_site/run_checks.py`: builds, runs the tests, then runs `ruff check` on the sample site with CI's rules. The container has ruff; on the host the lint step is skipped with a notice. It also passes under the stripped test environment |
| `mvp/dev_team/tools.py` | Imports on the standard library alone, with no ADK present |

---

## Configuration, and where it has to live

| What | Where | Notes |
|---|---|---|
| Team settings | `mvp/dev_team/.env` | The only location `docker-compose.yml` reads. A `.env` at the repository root is ignored by everything |
| Service-account key | `mvp/secrets/fix-agent-key.json` | Git-ignored twice over, by folder and by `*-key.json` |
| Repository the team edits | `mvp/workspace/agentic-ai-sdlc/` | A separate clone, git-ignored. Not this working tree |
| Feedback store | `mvp/data/feedback.db` | SQLite, git-ignored. `FEEDBACK_DB` overrides the path |
| Search index cache | `mvp/workspace/.index/` | One sqlite file per repository, git-ignored |
| GCP project | `ai-sdlc-515307` | Service account `fix-agent@ai-sdlc-515307.iam.gserviceaccount.com` (name kept from the POC), role Vertex AI User |

---

## What is built

**The dev team**, `mvp/dev_team/`. How it works is in [ARCHITECTURE.md](ARCHITECTURE.md).

- **Agents.** Six agents: Orchestrator, Code Analysis, Architecture, Coding, Testing,
  Code Review.
  - The order and the retry caps are fixed in code with `SequentialAgent` and `LoopAgent`:
    up to 2 story rounds and 2 build rounds.
  - Each agent gets only the tools its role needs.
- **Review gates v2** (pull request #13, merged 17 December 2026; contract in
  `mvp/REVIEW_GATES_SPEC.md`). Run live on 17 December 2026 (see "Verified by running it").
  - Story gate: `submit_stories` takes 1 to 5 plain-language stories (jargon checked by
    code, technical detail in `technical_notes`); the human decides on each one;
    approved stories are locked, dropped ones never come back, and an unknown decision
    word is a send-back. Its pending result carries the stories, which the console reads.
    `call_agent.py` answers it per story (`--story S2`).
  - Architecture review: `submit_architecture` with the `doc_paths` diff; Coding needs
    both approvals. Up to 2 design rounds.
  - Rounds count gate openings, which fixes the uncapped story send-back from PR #12.
    Up to 3 story rounds: a human can send stories back twice, and the third version
    can only be approved, edited or dropped.
  - Story size: one acceptance criterion per story (`MAX_CRITERIA_PER_STORY = 1`), as the
    product owner asked on 15 December: every rule, such as "an unknown pet gives a clear
    not-found message", is a story of its own. A story with more is refused with "split
    it", up to 2 times per story round; after that it reaches the human with a size
    warning on its card, so a run is never stuck on the check. A request with more rules
    than `MAX_STORIES` (5) cannot meet both limits; it ends at the human with warnings.
  - Architecture and PR reviews: approving while a comment is typed, with a send-back
    still possible, asks first ("Send back instead", "Approve anyway", "Cancel"). On
    17 December a comment meant as a send-back was sent as an approval, and clinic-api
    pull request #10 opened.
  - The PR body gets a `## Test results` section written by code; `run_tests` reports
    each test case (`tests.cases`, at most 300), and the PR body lists every one of them
    in a folded list.
- **Architecture agent.** Runs once the stories are approved.
  - It decides whether the change affects the architecture: a new page, endpoint, module,
    dependency, data model or integration.
  - If so, it writes an ADR and updates the architecture document with `write_doc`, which
    accepts only Markdown files matching the repo's `doc_paths`. It cannot change code.
  - Its assessment, including GUIDANCE, is passed to Coding, Testing and Code Review.
    Code Review checks the change against it.
- **Audit trail** (`audit.py`, `audit_log.py`). An ADK plugin on the `App` writes every
  run to `mvp/runs/<session_id>.jsonl` (git-ignored): agents with durations, tool calls
  with arguments and results, token counts, both human decisions and every error.
  Secrets are redacted before anything is written. `mvp/run_report.py` turns one trail
  into a Markdown report.
- **Per-test results.** When a repo's `.agent.json` sets `test_report` (a JUnit XML
  path), `run_tests` returns which tests passed, failed and were skipped, each failure
  with its message. Without it, `run_tests` behaves as before.
- **PR gate.** Code Review opens the pull request only after `approve_changes`, behind
  `FunctionTool(require_confirmation=True)`.
- **Run guards.**
  - A new run clears the previous run's verdicts.
  - After the Orchestrator the work is on an `agent/*` branch, or the run stops.
- **Feedback store** (`mvp/feedback/`).
  - Every decision at a gate is saved (stages `story`, `architecture`, `pr`).
  - Past corrections for the same repo (send-backs and rejections with a comment) become
    `lessons` for the next run. An approval's comment never does, and a human can switch
    any decision off on the Feedback page (`PATCH /api/feedback/{id}`).
- **Hybrid search.** `semantic_search` (`mvp/code_index/`) sits next to `search_code`.
- **Models.** Code Review runs on `gemini-3.5-flash`, every other agent on
  `gemini-3.5-flash-lite`. Every model call retries on transient errors.
- **Resumability.** An ADK `App` with resumability on, so answering a gate resumes rather
  than restarts.
- **`mvp/call_agent.py`.** Drives the team over ADK's REST API and answers either gate
  (`--approve`, `--reject`, `--comment`, `--edit`).
- **`mvp/sample_site/`: the practice target.**
  - A small HTML site with its own tests, plus a Services page generated from
    `data/services.json` by `build.py`, using the price rules in `pricing.py`.
  - `run_checks.py` builds the page and then runs every test. It is the test command, and
    it is protected like `tests/`.
- **clinic-api** (`mvp/workspace/clinic-api/`, its own repository). The demo target: a
  FastAPI service with pets and appointments, 21 pytest tests, ruff, CI, an architecture
  document and two ADRs. Its `.agent.json` sets `test_report` and `doc_paths`.
  `docker-compose.clinic.yml` points the team at it.
- **Docker.** `python:3.12-slim` plus git, serving ADK on port 8000. It also installs
  `target-requirements.txt`, what the targets' tests need (for clinic-api, pytest). The compose service
  is `dev-team`, and the container is `mvp-dev-team-1`.
- **CI.** `.github/workflows/ci.yml` runs lint and the test suite on every push and pull
  request.

---

## What is not proven

1. **A handful of runs, one language.** A few successes are not a measurement. Only
   Python and `unittest` have been exercised; the design is language-agnostic, but no
   second language has been run.
2. **Scope control, even with an approved story.** On 7 December the approved story said
   explicitly not to fix unrelated failing tests. The Coding agent (flash-lite) still
   fixed an unrelated price bug in `build.py`, and the Code Review agent (flash) approved
   it, while noting the extra change. The story gate makes the scope explicit, but nothing
   enforces it yet. This is still the open decision in [TODO.md](TODO.md) section 1.
3. **The AI reviewer checks behaviour, not test quality.**
   - On 5 December `dev_team` opened its first real pull request,
     [#4](https://github.com/dipesharma29/agentic-ai-sdlc/pull/4). The fix was correct,
     but the Testing agent's new test had a wrong expected value, leftover reasoning as
     comments and an unused import, and Code Review approved it anyway.
   - Two causes are fixed since: `run_tests` now runs `ruff`, and `show_changes` includes
     new files.
   - Whether the reviewer catches a badly written but passing test is still unproven.
4. **Lessons from feedback have not yet been seen changing a run.** Decisions are saved
   and loaded as `lessons`, but no run has yet been compared with and without them.
5. **Hybrid search on a large repository.** The eval is 16 queries on this small repo,
   written by us. It shows the plumbing and a signal, not a benchmark.
6. **Model retry has only recovered from a faked 429**, not yet from a real one.
7. **The AI reviewer passes code a human would not.** In three of four clinic-api runs a
   human found something Code Review approved: a data-loss bug, a test that cannot fail, a
   missing test case, and inaccurate ADR claims. The human PR gate is doing real work;
   the reviewer's prompt or model is worth revisiting after the demo.
8. **The Testing agent adds little on clinic-api.** In all four runs Coding wrote the
   tests and Testing added none.
9. **Code Analysis does not reproduce a reported bug before writing a story** (rehearsal
   2). The story gate caught it, but only because the human checked.
10. **Review gates v2, partly proven live.** Vertex accepted the inlined `submit_stories`
   schema; flash-lite writes plain language, and the size check's refusal made it split
   a four-rule request into four stories (three live runs, 17 December 2026). **Not yet
   seen live:** the size warning after two refusals (unit tests cover it), the jargon
   refusal, an architecture send-back, approving a v2 pull request through to GitHub, and
   the approve-with-comment confirmation in a browser (frontend tests cover it).
11. **`SequentialAgent` and `LoopAgent` are deprecated** in ADK 2.15 in favour of
   `Workflow`. They work in the pinned version. Migration is not started.
12. **Run safety, 18 December 2026: unit-tested, and partly seen live (see "Run safety,
   live" above).** Not yet seen live: a paused run getting its branch back, and the
   model-call and test-run limits stopping a real turn.
   An audit found four ways a run could break the next one or act on the wrong work; all
   four are now checks in code:
   - *One clone, many runs.* The Orchestrator's branch is recorded (`run_branch`); every
     later agent's tools run only on it (`require_own_branch`): a paused run gets its
     branch back if nothing is uncommitted, and is refused otherwise. The console refuses
     a new run (409) while another is running or waits at a gate ADK can resume.
   - *A rejected run blocked the next.* A new run first commits any leftovers on their own
     `agent/` branch, never pushed and never deleted, and returns to the base branch
     (`park_leftovers`). A human's uncommitted work off `agent/` branches is left alone.
   - *A stuck Coding turn.* One turn on 17 December made 137 model calls and 40 test runs
     (about 12M prompt tokens) because it could create a test file but not fix it. Coding
     now has `edit_new_test`, and each agent turn is limited in code to 60 model calls and
     10 test runs (a normal turn used at most 32 and 7).
   - *Stale gates.* A gate unanswered for 24 hours (`GATE_TTL_HOURS`) shows as
     "Gate expired", cannot be answered, and does not hold the clone. A run without a
     recorded branch (any run started before this change) cannot touch the clone at all.
13. **A dropped story is kept out of the build, 18 December 2026: unit-tested, and run
   through ADK's real loops with a scripted model; not yet seen live** (a drop is a human
   decision at the story review). Before, only the prompt kept a dropped story out: the
   plan and the analysis, which the builders read, could still name it. Now, when the
   story loop ends approved, code writes `build_scope` (the ids to build, and each dropped
   story to leave out), shown to Architecture, Coding, Testing and Code Review above the
   plan; takes out of the analysis every line naming only dropped stories; lists them on
   the PR review card; and adds a "Not built" section to the PR body. Code cannot prove a
   diff does not build a dropped behaviour: the human at the PR review is the last check.
14. **Lessons, PR rounds, the push and the PR body, 18 December 2026: unit-tested; the PR
   rounds also run through ADK's real loop with a scripted model; not yet seen live.**
   - *Lessons:* only corrections (send-backs and rejections with a comment) are read back,
     and the Feedback page can switch any decision off. No existing row was switched off:
     test comments from 14 to 17 December still count until a human turns them off.
   - *PR rounds:* Code Review gets 3 rounds of its own and the human 2 send-backs, counted
     apart (the build loop allows 5). Before, two Code Review send-backs left the human's
     first PR review in round 3 with no send-back.
   - *Push and PR:* `create_branch` never reuses a branch name (`-2`, `-3`...);
     `commit_and_open_pr` can be called again after a failed push and pushes the same
     commit, never force-pushes, and returns an already-open pull request instead of
     opening another. Tested with real git and a faked GitHub, not against GitHub.
   - *PR body:* lists every test case, folded.
15. **Dashboard graph and the architecture diagram, 18 December 2026: unit- and
   component-tested; not yet seen with a real model.**
   - *The team graph resized on its own:* its layout is chosen from the pane's width (four
     layouts, about 80px apart), so a pane wobbling across a switch point flipped it
     between narrow and wide boxes; and every move of the run re-centred it and reset any
     zoom or "Fit". Measured in the browser: the view jumped 77px sideways between agents.
     Now the layout holds until the pane changes by more than 48px, the dashboard reserves
     the scrollbar's space, and the view only pans to an off-screen node, at the person's
     zoom.
   - *Architecture diagram:* the Architecture agent sends the app's parts and links with
     its design (checked in code, optional, never stops a run); the console draws them at
     the architecture review and in the Architecture drawer, new parts in accent, changed
     in amber. Whether flash-lite sends a good diagram is not yet seen.

---

## History

The sections below record earlier runs as they happened. Some describe the single-agent
`fix_agent`, removed on 8 December 2026; paths are given in the current `mvp/` layout.

---

## Multi-agent team: first runs (4 December 2026)

Same Services complaint as the model comparison below, sent to `dev_team`. Each run used
a clone whose `main` was `demo/services-page` plus the PR #2 alt-text fix, so the baseline
was exactly the 7 planted failures. The GitHub token was blanked on that server, so nothing
could be pushed.

| | Run 1 | Run 2 |
|---|---|---|
| Time to the approval pause | 131 s | 207 s |
| Review rounds | 1: approved | 2: changes requested, then approved |
| Root causes fixed | All 3 (`Decimal` half-up, Indian grouping, `"false"` to `false`) | All 3 |
| Grooming record | Kept, value fixed | Kept, value fixed |
| New test file (via `creatable_paths`) | `test_extra_pricing.py` | `test_string_active.py` |
| Existing tests touched | None | None |
| Files changed | `pricing.py`, `services.json` | `pricing.py`, `services.json`, `build.py` |
| Suite at the end | 14 passed | 12 passed |
| After approval | Resumed at the Reporter only; one local commit | Not approved; reset |

Three things worth knowing from run 2:

- **The send-back loop works live.** The Testing agent added a test that a string
  `"false"` must count as inactive. It failed, so the Code Review agent requested
  changes, and the Coding agent hardened `build.py` in round 2.
- **That is a slightly wider scope than asked.** The `build.py` change is correct but
  defensive; the task only needed the data fixed. It is the open narrow-versus-broad
  question in [TODO.md](TODO.md) section 1, now coming from the Testing agent.
- **The tool split held when a model tried to cross it.** The Coding agent tried to call
  `create_branch`; ADK refused, because that agent was never given the tool.

Two runs are not a measurement. No real pull request has been opened by `dev_team` yet.

**Later the same day, two runs from the ADK web UI failed with `429 RESOURCE_EXHAUSTED`**
from Vertex AI on `gemini-3.5-flash`: 2 refusals in 17 calls, at a low rate. Nothing
retried, so each refusal ended the run, and re-sending restarted the team from the
Orchestrator. Model retry was added in response (see the table above). It has not yet
been seen recovering from a real 429, only from a faked one.

---

## The first end-to-end run

Task: *"The about page has a malformed closing tag. Find it and fix it."* The typo
was planted, committed, pushed, and pulled into the agent's clone.

The agent created `agent/fix-about-page-malformed-tag`, located the typo, fixed it,
took the suite from two failures to none, paused for approval, and opened
[pull request #1](https://github.com/dipesharma29/agentic-ai-sdlc/pull/1), since merged.

**It also fixed a bug nobody asked for.** The diff changed two files: `about.html`,
which was the task, and `index.html`, which carried a separate broken link. Both
changes were correct and the agent's report was accurate — only the diff showed
that the scope was wider than the request.

The cause is a tension in the agent's own instruction: *"change what the task needs,
nothing unrelated"* against *"run the tests; on failure, diagnose and fix"*. When an
unrelated failure is already in the baseline, those two sentences disagree, and the
agent cannot tell its job from "make the suite green". This needs a deliberate
decision rather than a reworded prompt — see [TODO.md](TODO.md).

---

## Model comparison: Flash Lite against Flash (2 December 2026)

A harder task across code and data, three faults reported as one complaint from the
front desk: *"member prices are sometimes one rupee lower than what they charge, big
amounts are written like ₹141,600 instead of ₹1,41,600, and Grooming, which we
discontinued, still shows up."* The causes are Python's `round()` rounding 796.5 to 796,
Western digit grouping, and `"active": "false"` as a string, which is truthy.

Each model ran three times on a separate clone with no GitHub token, so nothing could
be pushed. The tests were then re-run independently.

| Model | Tests green | Kept the Grooming record |
|---|---|---|
| `gemini-3.5-flash-lite` | 3 of 3 | 1 of 3 — twice it **deleted** the record instead of fixing the value |
| `gemini-3.5-flash` | 3 of 3 | 3 of 3 — it fixed `"false"` to `false` every time |

Both models fixed the rounding (`Decimal` with half-up) and the grouping. The
difference is one the tests cannot see: deleting the data also makes them pass. Lite
said so in its PR description, so a reviewer reading the description would catch it;
one reading only the green tick would not.

Cost, from Cloud Monitoring token counts at list prices: about $0.03 a run on Lite
(~70K tokens) and about $0.23 a run on Flash (~115K tokens). Whole project to date:
about $2.

---

## A trap worth knowing about

**The agent does not see your working tree.** It reads `TARGET_REPO`, a separate
clone at `mvp/workspace/agentic-ai-sdlc/`. A bug edited but not committed exists on
no branch and in no clone, so the agent correctly reports that there is no such
problem — it is reading a different copy of the file.

Two consequences:

1. A bug has to be committed and pushed before the agent can see it. Each run branches
   from a freshly fetched `origin/<base>`, so a push is enough; nothing needs pulling.
2. A test has to catch the bug, because `run_tests` is how the agent verifies itself.
   A bug no test sees means the agent is guessing.

This can no longer fail silently: `search_code` with no matches and `read_file` on a
missing file both report which checkout and commit they looked at.

---

## Parked: Requirements Agent — `prototype/`

Turns a vague request or a meeting transcript, together with the spring-petclinic
Java code, into an approved user story. Six tools, including Jira history search.

Built: the agent and its tools (local keyword search rather than RAG), Docker, Jira
sample tickets, the PetClinic fork, JDK 21. Not built: a RAG comparison, deployment
to Agent Engine or Cloud Run, and its own Jira credentials. Model calls are no longer
blocked, but it has not been run against Vertex AI.

Do not extend it while the Fix Agent is the active line of work.
