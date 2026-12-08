# Project state

**Last updated:** 4 December 2026 (branch `feat/multi-agent-team`, built on `demo/services-page`)

What is true right now. Where something is unproven, this file says so.
Read it before resuming work, and trust it over the READMEs.

---

## At a glance

| | |
|---|---|
| Active line of work | Fix Agent and the multi-agent `dev_team` — `poc/` |
| Parked | Requirements Agent — `prototype/` |
| Target date | MVP approximately 20 days from 25 November 2026 |
| External blockers | None. Docker Desktop must be running to use the local chat UI |
| End-to-end run | Done. A plain-language task reached a reviewed, merged pull request |

---

## Verified by running it

Each row below was checked by executing something, not by reading the code.

| Check | Result |
|---|---|
| Service-account key | Authenticates; Google issues an access token |
| Vertex AI | `gemini-3.5-flash-lite`, location `global`, returned a completion |
| GitHub token | Authenticates; has push access, so the agent can branch and open pull requests |
| Guardrail suite | 62 tests, all passing — `python -m unittest discover -s poc/tests -q`. 8 cover `creatable_paths`; 8 cover editing a test the agent created in this run (`edit_new_test`, uncommitted only); 3 cover `show_changes` showing new files; 9 cover the 7 December hardening: tests run without `GITHUB_TOKEN` or the key path (even if `.agent.json` asks for them), the token never in a git command line, search past the 500-file listing cap, `read_file` paging, head-first diffs, and branching from a freshly fetched `origin/<base>` |
| `dev_team` human gate | Approving resumes at Code Review, inside the loop, and the loop then ends: after the approval only `code_review` (plus the loop and team wrappers) wrote events, no Coding or Testing round ran, and there was one local commit. Run on 7 December 2026 with the GitHub token blanked, on the planted member-price bug, after the Reporter was folded into Code Review. The same resume was checked earlier with a separate Reporter |
| `dev_team` code rules | Checked directly in the container: no approval while tests fail; no PR unless the reviewer approved |
| `dev_team` model retry | All agents (6 at the time; now 5) retry up to 4 times. With the HTTP layer faked: a constant 429 made 5 attempts (waits 2.7, 4.6, 8.5, 16.6 s) then failed; a 400 made 1 attempt; 429, 429, then success recovered on attempt 3 |
| `dev_team` end to end | Services bugs fixed, suite green, paused for approval, committed on approval. GitHub token blanked, so nothing was pushed. See "Multi-agent team: first runs" |
| Lint | Clean — `ruff check .` |
| Sample-site suite | `python poc/sample_site/run_checks.py`: builds, runs the tests, then runs `ruff check` on the sample site with CI's rules (skipped, with a notice, where ruff is not installed; the container has it). On `main`, 2 failures from the planted member-price bug, and lint OK. Checked on the host; a throwaway test file with unsorted and unused imports made it exit 1 with the ruff errors |
| `poc/fix_agent/tools.py` | Imports on the standard library alone, with no ADK present |
| `poc/docker-compose.yml` | Valid |

An earlier version of the README said billing was not linked and that model calls
would fail. That was true when written and is no longer true; the Vertex AI call
above is the evidence.

---

## Configuration, and where it has to live

| What | Where | Notes |
|---|---|---|
| Agent settings | `poc/fix_agent/.env` | The only location `docker-compose.yml` reads. A `.env` at the repository root is ignored by everything |
| Service-account key | `poc/secrets/fix-agent-key.json` | Git-ignored twice over, by folder and by `*-key.json` |
| Repository the agent edits | `poc/workspace/agentic-ai-sdlc/` | A separate clone, git-ignored. Not this working tree |
| GCP project | `ai-sdlc-515307` | Service account `fix-agent@ai-sdlc-515307.iam.gserviceaccount.com`, role Vertex AI User |

---

## What is built

**Fix Agent** — `poc/fix_agent/`

- `agent.py`: one ADK agent with nine tools and no sub-agents. `commit_and_open_pr`
  is wrapped in `FunctionTool(..., require_confirmation=True)`, so the framework
  pauses for a human before anything is pushed.
- `tools.py`: the nine tools and every guardrail, enforced in code. Standard
  library only, so the container needs nothing beyond ADK itself.
- `poc/tests/test_guardrails.py`: 42 tests, each of which attempts something the
  agent must not be able to do and asserts the refusal — path traversal, editing
  outside the allowed paths, touching protected files, editing without a branch,
  ambiguous replacements, running anything other than the configured test command,
  and the `creatable_paths` limits (new test files only, never `.git/`, never an
  existing file, `*` never crossing a folder).

**Dev team** — `poc/dev_team/`

- Five agents on the Fix Agent's own tools: Orchestrator, Code Analysis, Coding, Testing,
  Code Review. The order and a two-round retry cap are fixed in code with
  `SequentialAgent` and `LoopAgent`. Each agent gets only the tools its role needs; see
  [ARCHITECTURE.md section 8](ARCHITECTURE.md#8-the-multi-agent-team-dev_team).
- Code Review also opens the pull request (the separate Reporter agent was removed). It
  calls `commit_and_open_pr` only after `approve_changes`, behind the same human gate, and
  a callback ends the loop after its turn. Run end to end on 7 December 2026 (member-price
  bug, token blanked): approved in round 1, paused, resumed at Code Review, committed, and
  no further round ran. One run only, on a one-line fix.
- Code Review runs on `gemini-3.5-flash`, every other agent on `gemini-3.5-flash-lite`
  (Coding was already on flash-lite; Orchestrator, Code Analysis and Testing moved to it).
- An ADK `App` with resumability on, so the human gate resumes rather than restarts.
- Reach it with `AGENT_APP=dev_team` in `call_agent.py`, or pick `dev_team` in ADK web.
- `poc/call_agent.py`: drives the agent over ADK's REST API, including the
  approval round trip.
- `poc/fix_agent_flash/`: the same agent (instruction, tools, guardrails) on
  `gemini-3.5-flash`. It appears next to `fix_agent` in the ADK web dropdown.
  `call_agent.py` reaches it with `AGENT_APP=fix_agent_flash`; `AGENT_URL` points at
  another ADK server.
- `poc/sample_site/`: the practice target. A small HTML site with its own tests, plus a
  Services and prices page generated from `data/services.json` by `build.py`, using the
  price rules in `pricing.py`. `run_checks.py` builds the page and then runs every test;
  it is the test command, and it is protected like `tests/`. `services.html` is
  generated and git-ignored.
- `poc/notebooks/fix_agent_colab.ipynb`: the same demonstration in Google Colab,
  with no local install.
- Docker: `python:3.12-slim` plus git, serving ADK on port 8000.
- CI: `.github/workflows/ci.yml` runs lint and the guardrail suite on every push
  and pull request.

---

## What is not proven

1. **One task, one language, one run.** A single success is not a measurement.
2. **Scope control.** The one live run fixed more than it was asked to; see below.
3. **Only Python and `unittest` have been exercised.** The design is
   language-agnostic and the mechanism supports it, but no second language has
   been run.
4. **`search_code` reads every file in the repository on each call.** Fine for a
   thirty-file sandbox, untested on anything large.
5. **The Colab notebook has not been run to completion.** Every code cell
   compiles and the ADK call shapes were checked against version 2.15.0, but the
   notebook has not yet been taken through a full run in Colab by a second person.
   It covers `fix_agent` only, not `dev_team`.
6. **The Code Review agent sending work back has not been seen live.** The rule is
   built and checked directly, but in the runs so far the reviewer approved on the
   first round.
7. **The AI reviewer checks behaviour, not test quality.** On 5 December
   `dev_team` opened its first real pull request,
   [#4](https://github.com/dipesharma29/agentic-ai-sdlc/pull/4), from the Services
   complaint. The fix was correct and Grooming was kept. But the Testing agent's new
   `test_pricing_extra.py` holds a wrong expected value that is overridden by a special
   case, its own "Wait, let's verify" reasoning as comments, and an unused import that
   fails `ruff`. The Code Review agent approved it anyway. #4 was closed unmerged when the
   Services bugs were replaced by a new demo bug. Two causes are fixed since: the sample
   site's `test_command` now runs `ruff`, so lint errors fail `run_tests` before approval;
   and `show_changes` now lists new files and includes them in the diff (before, a new
   test file was committed without ever appearing in the diff the reviewer reads). Whether
   the reviewer catches a badly written but passing test is still unproven.
8. **`SequentialAgent` and `LoopAgent` are deprecated** in ADK 2.15 in favour of
   `Workflow`. They work in the pinned version. Migration is not started.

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
clone at `poc/workspace/agentic-ai-sdlc/`. A bug edited but not committed exists on
no branch and in no clone, so the agent correctly reports that there is no such
problem — it is reading a different copy of the file.

Two consequences:

1. A bug has to be committed and pulled into the clone before the agent can see it.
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
