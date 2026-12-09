# What is next

Ordered by what unblocks the most. Current status lives in [STATE.md](STATE.md).

**Next demo:** Saturday 12 December 2026. The agreed action items come from the
6 December meeting.

---

## 0. Milestone for 12 December

**Done, on `feat/mvp-layout` (not yet pushed or merged):**

- [x] Reviewer merge: Code Review opens the PR; only Code Review runs on Flash.
- [x] Tool hardening:
  - tests run without the agents' secrets;
  - the token is kept out of the command line;
  - search covers every file;
  - `read_file` pages through long files;
  - diffs keep their start;
  - branches start from a fresh `origin/<base>`.
- [x] Human-in-the-loop after analysis: a user story approved, edited, sent back or
      rejected; checked live.
- [x] Feedback store: every decision saved (SQLite, Firestore-shaped, JSONL export);
      past comments loaded as lessons.
- [x] Hybrid code search (`semantic_search`), measured: recall@5 0.94 against 0.81.
- [x] `poc/` renamed `mvp/`; the single-agent apps removed. Merged as pull request #7.
- [x] Architecture agent, after the story gate. It writes an ADR and the architecture doc
      only under `doc_paths`, with `write_doc`. Wired and unit-tested; **not yet run live**,
      because `doc_paths` reaches the agents' clone only once this branch is merged.
- [x] Audit trail: an ADK plugin writes every agent, tool call, model call and decision to
      `mvp/runs/<session>.jsonl`, redacted; `run_report.py` renders it. Checked live.
- [x] Per-test results from an optional `test_report` (JUnit XML). Unit-tested; it runs
      live with the API repo.

**Still to do:**

- [x] Pull request #8 (Architecture agent, audit trail, per-test results) merged.
- [x] **The API use case.** `clinic-api` (FastAPI, pytest, ruff, CI, architecture doc and
      ADRs) is on GitHub as `dipesharma29/clinic-api-aisdlc`; the team runs on it with
      `docker-compose.clinic.yml`.
- [x] One live run with architectural impact, end to end: the team wrote ADR 0003 under
      `doc_paths` and nowhere else, and its pull request
      ([clinic-api-aisdlc#1](https://github.com/dipesharma29/clinic-api-aisdlc/pull/1)) was
      merged by a human.
- [ ] Push `feat/day4-clinic-api` and open its pull request; a human reviews and merges.
- [x] **Rehearsals**, each PR closed unmerged: "cancel an appointment" (found a data-loss
      bug, fixed in clinic-api #4); a fix sent back once at the story gate; and the demo
      task, "a list of vets", approved with an edited story. Results in STATE.md.
- [x] Old GitHub tokens revoked; one fine-grained token for both repositories.
- [ ] Write a short demo script.
- [ ] Record the best run as a fallback video.
- [ ] Final dry run on Friday.

---

## 1. Decide what the agents do about work outside the task

Seen again on 7 December, *with* an approved story that ruled it out: the Coding agent
fixed an unrelated failing test, and Code Review approved it. Pick one, and then enforce it
in code rather than in a prompt:

- [ ] **Narrow.** Fix what the story names, and report other failures without touching
      them.
      - Safer to review.
      - It leaves a red suite, so `approve_changes` must compare against the baseline
        failures rather than require all green.
- [ ] **Broad.** Reach green and list everything changed.
      - Fewer repeat runs.
      - Wider diffs, and more for a human to check.

A code-level option for Narrow:
- record the files Code Analysis expects to change, as part of the approved story;
- have `approve_changes` refuse a diff that touches other files unless the reviewer names
  why.

## 2. A second language

The design's central claim, still untested.

- [ ] Point `TARGET_REPO` at the spring-petclinic fork.
- [ ] Give that repository an `.agent.json` with `["./mvnw", "-q", "test"]`, and
      `test_env: ["JAVA_HOME"]`.
- [ ] Add a JDK to `mvp/Dockerfile`; the file already notes where.
- [ ] Re-run the search eval on it: this is the large repository the hybrid index is for.

---

## Known issues

- [x] **Old GitHub tokens revoked** (8 December 2026). One fine-grained token, limited to
      `agentic-ai-sdlc` and `clinic-api-aisdlc` with Contents and Pull requests.
- [ ] **The web UI can answer a gate only with approve or reject.** A comment or an edited
      story needs `call_agent.py` with `AGENT_USER=user`. The web UI also has no guard
      against answering an already-answered gate, which replays the run: refresh the page
      after a gate instead of clicking a stale button.
- [ ] **The agents' clone can drift.** On 7 December its local `main` was 7 commits ahead
      and 12 behind `origin/main`, after the remote history was rewritten. Runs now branch
      from a freshly fetched `origin/<base>`, so this no longer matters for new work. To
      tidy the clone, run `git checkout main; git reset --hard origin/main` inside it.
- [ ] **The agent list shows extra entries.** `adk web` scans `/app/mvp` and finds the
      copies inside the clone, offered as `workspace.agentic-ai-sdlc.*` next to
      `dev_team`. Always choose the plain `dev_team`. Moving `workspace/` out of `mvp/`
      would stop it.
- [ ] **Failed runs restart, they do not resume.** If a run fails part-way, sending again
      in the same session starts from the Orchestrator. That is safe now (verdicts are
      cleared, a branch is guaranteed), but it can leave a second `agent/*` branch in the
      clone.
- [ ] **`commit_and_open_pr` has no retry** if the push succeeds and the pull-request call
      fails. It reports `pushed: true` so no work is lost, but a human has to finish by
      hand.
- [ ] **`dev_team` is built on deprecated ADK classes.** `SequentialAgent` and `LoopAgent`
      are deprecated in 2.15 in favour of `Workflow`. Migrate later, re-checking that both
      gates still resume rather than restart.
- [ ] **The target repo's test dependencies live in the agents' image.** A Python or Java
      target needs its toolchain in `mvp/Dockerfile`. The GCP track below replaces this
      with a sandboxed runner.
- [ ] **`docs/POC_Fix_Agent_Design.md` is a design record**, written before the POC was
      built. It describes intent at that point, not the current shape.

---

## Deliberately not doing yet

| Idea | Why not |
|---|---|
| Jira in the loop | Not yet asked for in the MVP |
| Cloud Run or Agent Engine | Local Docker is enough to prove the idea. Planned as the GCP track below |
| Letting an agent merge | Never. The human gate is the point of the design |

---

## After the MVP: the GCP enterprise track

Sketched for the roadmap; each needs its own plan.

| Need | Proposed |
|---|---|
| Deployment | Vertex AI Agent Engine, or Cloud Run |
| Guaranteed model capacity | Vertex AI Provisioned Throughput, so a demo or a release does not depend on shared capacity |
| Secrets | Secret Manager and Workload Identity, replacing `.env` and the key file |
| Persistence | A managed session service replacing the local SQLite under `.adk/`, and Firestore for the feedback store (an adapter, plus an import of `python -m feedback.export`) |
| Observability | ADK's OpenTelemetry into Cloud Trace; tool calls as Cloud Logging audit records |
| Isolated execution | `run_tests` in a sandboxed Cloud Run job, not an in-process subprocess |
| Per-agent permissions | One ADK `BasePlugin` `before_tool_callback`, replacing per-agent tool lists |
| Structured state | ADK `state_schema` on the shared state keys |
