# What is next

Ordered by what unblocks the most. Current status lives in [STATE.md](STATE.md).

**Target date:** MVP approximately 20 days from 25 November 2026.

---

## 0. Saturday 5 December demo — 10:30 AM EST / 9:00 PM IST

Promised: a multi-agent team. Also shown: the single-agent flow and the Flash Lite
against Flash comparison (see STATE.md).

**Get the branch onto `main` first.** `demo/services-page` holds the Services page, the
planted Services bugs, `fix_agent_flash` and the `call_agent.py` changes. It is pushed but
not merged.

- [ ] Merge PR #2 (logo alt text), so the only planted failures are the Services ones.
- [ ] Merge `demo/services-page`. `main` then has 7 failing sample-site tests on purpose;
      CI stays green because it does not run that suite.
- [ ] Pull into the agent's clone, and run `python poc/sample_site/run_checks.py` there:
      expect `FAILED (failures=7)`.

**Build the multi-agent team** — built as `poc/dev_team/` on branch `feat/multi-agent-team`

- [x] Orchestrator, Code Analysis, Coding, Testing, Code Review, Reporter, on the Fix
      Agent's own tools. Order and a 2-round retry cap in code (`SequentialAgent`,
      `LoopAgent`). See ARCHITECTURE.md section 8.
- [x] The same human approval before `commit_and_open_pr`, resuming at the Reporter.
- [x] **Decided: tests for a feature.** `creatable_paths` in `.agent.json` lets
      `create_file` add a *new* `tests/test_*.py`; existing tests stay uneditable and
      `.git/` stays out of reach. 8 guardrail tests.
- [ ] Merge `feat/multi-agent-team` after the two merges above (it is built on
      `demo/services-page`).
- [ ] Optional, if time: the contact-form feature (section 2) as a second, shorter run.
      It exercises `creatable_paths` for a feature rather than a bug.

**Demo preparation**

- [x] Rehearsed end to end against the Services bugs with the GitHub token blanked.
- [ ] One run with the token set, so a real pull request is opened, then closed unmerged.
- [ ] Screen-record a good run as a fallback; live model output varies.
- [ ] Reset between rehearsals: close the PR without merging, then in the agent's clone
      `git checkout main; git reset --hard origin/main`, and delete the `agent/*` branch.
- [ ] The Code Review agent sending work back has not happened in a rehearsal yet. If
      it does not happen live, the permission table is still the story.

---

## 1. Decide what the agent does about unrelated failures

The first live run fixed a second, unasked-for bug, because its baseline already
had a failing test and its instruction tells it to reach green. Pick one of these
and make the instruction say only that:

- [ ] **Narrow.** Fix what the task names; report other failures without touching
      them. Safer to review, but it leaves a red suite and complicates the agent's
      own verification.
- [ ] **Broad.** Reach green and list everything changed. Fewer repeat runs, wider
      diffs, more for a human to check.

Either way, the instruction must stop asserting both at once.

## 2. A second task against the same repository

Proves the first run was not a one-line fluke.

- [ ] *"Make the contact form's email field required and only accept valid email
      addresses."*
- [ ] No test covers this yet, so the agent has to write one. That exercises
      `create_file`, which the first run never touched.
- [ ] Watch for the failure that matters: weakening a test to reach green. It is
      blocked by `protected_paths`, and the guardrail suite asserts the refusal, so
      confirm the agent handles the refusal sensibly rather than looping on it.

## 3. A second language

The design's central claim, still untested.

- [ ] Point `TARGET_REPO` at the spring-petclinic fork.
- [ ] Give that repository an `.agent.json` with `["./mvnw", "-q", "test"]`.
- [ ] Add a JDK to `poc/Dockerfile`; the file already notes where.
- [ ] Expect `search_code` to be slow on a large repository. Measure before
      optimising.

## 4. Run the Colab notebook end to end

Every cell compiles and the ADK shapes were checked against 2.15.0, but nobody has
taken it through a complete run in Colab yet.

- [ ] Grant the reviewer **Vertex AI User** on `ai-sdlc-515307` and collaborator
      access on the repository.
- [ ] Confirm a planted bug is live on `main` first, or the notebook has nothing to
      demonstrate against.

---

## Known issues

- [ ] **Rotate the GitHub token.** It was written into a loose file on disk that was
      not covered by `.gitignore`. It never entered a commit — the history has been
      checked — but it should be treated as exposed and replaced.
- [ ] **The agent's clone goes stale.** `create_branch` checks out the base branch
      without fetching, so `poc/workspace/agentic-ai-sdlc` keeps branching from the
      commit it was cloned at. Once pull requests start merging, that drifts, and the
      agent could re-fix something already fixed or raise a conflicting change. Either
      pull before each run, or make `create_branch` fetch first.
- [ ] **The agent list shows extra entries.** `adk web` scans `/app/poc` and finds the
      copies inside the clone, so next to `dev_team`, `fix_agent` and `fix_agent_flash` it
      offers `workspace.agentic-ai-sdlc.*` entries. Always choose the plain names. Moving
      `workspace/` out of `poc/` would stop it.
- [ ] **`fix_agent` and `fix_agent_flash` do not retry model calls.** One
      `429 RESOURCE_EXHAUSTED` from Vertex AI ends their run. `dev_team` retries up to
      4 times; the same `retry_options` would fix these two, but they were left as the
      proven baseline before the demo.
- [ ] **Failed runs restart, they do not resume.** If a `dev_team` run fails part-way,
      sending again in the same session starts from the Orchestrator, which can leave a
      second `agent/*` branch in the clone. Reset the clone before retrying a run.
- [ ] **A reused session can go stale.** ADK web keeps sessions across restarts. If a
      task is sent into an old session after the clone was reset, the Orchestrator may
      trust its history, skip `create_branch`, and every edit is then refused on `main`
      (seen 4 December). The guardrails held, but the run achieved nothing. Two fixes,
      both in `dev_team/agent.py`: make code guarantee an `agent/*` branch after the
      Orchestrator, and clear `review_verdict` at the start of each run so an old approval
      can never satisfy the "no PR without approval" rule. Until then, start a new
      session for every run.
- [ ] **`dev_team` is built on deprecated ADK classes.** `SequentialAgent` and
      `LoopAgent` are deprecated in 2.15 in favour of `Workflow`. Migrate after the
      demo, re-checking that the human gate still resumes rather than restarts.
- [ ] **`commit_and_open_pr` has no retry** if the push succeeds and the pull-request
      call fails. It reports `pushed: true` so no work is lost, but a human has to
      finish by hand.
- [ ] **`docs/POC_Fix_Agent_Design.md` is a design record**, written before the POC
      was built. It describes intent at that point, not the current shape.

---

## Deliberately not doing yet

| Idea | Why not |
|---|---|
| Jira in the loop | Out of scope for the POC |
| RAG or a vector store | Keyword search has not failed yet. Wait until it does |
| Cloud Run or Agent Engine | Local Docker is enough to prove the idea. Planned as the GCP track below |
| Letting the agent merge | Never. The human gate is the point of the design |

---

## After the demo: the GCP enterprise track

Sketched for the roadmap; each needs its own plan.

| Need | Proposed |
|---|---|
| Deployment | Vertex AI Agent Engine, or Cloud Run |
| Guaranteed model capacity | Vertex AI Provisioned Throughput, so a demo or a release does not depend on shared capacity |
| Secrets | Secret Manager and Workload Identity, replacing `.env` and the key file |
| Persistence | A managed session service, replacing the local SQLite under `.adk/` |
| Observability | ADK's OpenTelemetry into Cloud Trace; tool calls as Cloud Logging audit records |
| Isolated execution | `run_tests` in a sandboxed Cloud Run job, not an in-process subprocess |
| Per-agent permissions | One ADK `BasePlugin` `before_tool_callback`, replacing per-agent tool lists |
| Structured state | ADK `state_schema` on the shared state keys |
