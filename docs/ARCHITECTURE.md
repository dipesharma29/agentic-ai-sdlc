# ARCHITECTURE

How the Fix Agent is put together, and why each piece is shaped the way it is.
For current status see [STATE.md](STATE.md); for working rules see [AGENTS.md](../AGENTS.md).

---

## 1. The shape

```
  you ──POST /run──► ADK server (Docker, :8000)
                          │
                          ▼
                     fix_agent  ── Gemini on Vertex AI
                          │
                          ▼  (9 tools, all guarded)
          poc/workspace/agentic-ai-sdlc   ← a separate clone
                          │
         branch agent/* → edit → run tests → show diff
                          │
                   [ HUMAN CONFIRMS ]
                          │
                          ▼
              push + open PR ──► a human reviews and merges
```

**One agent.** Not a planner plus a coder plus a tester. The brief asked for one, and one
is also the honest unit of evaluation: if it fails, the failure has one address.
`fix_agent` stays that way. The multi-agent version, `dev_team`, reuses the same tools and
guardrails and is described in [section 8](#8-the-multi-agent-team-dev_team).

**Two processes, one repo.** The container edits a *separate clone* at
`poc/workspace/agentic-ai-sdlc/`, not the working tree you have open. The agent cannot
disturb the files you are editing, and its `git status` is its own.

---

## 2. The nine tools

| Tool | Does | Refuses |
|---|---|---|
| `list_files` | repo tree, skipping `.git`, `node_modules`, build dirs | paths outside the repo |
| `search_code` | keyword hits, ranked by how many words match | an empty query |
| `read_file` | first 400 lines, numbered | paths outside the repo |
| `edit_file` | one exact find-and-replace | matches ≠ 1; protected or non-editable paths; no `agent/` branch |
| `create_file` | a new file | overwriting an existing file; same path rules |
| `edit_new_test` | `edit_file`, limited to a test file created in this run | anything not matching `creatable_paths`, or already in `HEAD` |
| `run_tests` | **only** the repo's `test_command` | anything else; times out at 300s |
| `create_branch` | `agent/<slug>` from `BASE_BRANCH` | a dirty working tree |
| `show_changes` | the uncommitted diff | — |
| `commit_and_open_pr` | commit, push, open PR | not on `agent/*`; nothing to commit |

Every one returns a dict and never raises. The model reads `message` and corrects itself;
an exception would just end the turn.

---

## 3. Where the authority sits

The model chooses *what* to do. It cannot widen *what is possible*. Five limits, all in
`poc/fix_agent/tools.py`:

1. **Containment.** `_inside_repo` resolves the path and refuses anything that is not under
   `REPO`. `.resolve()` first, so `..` and symlinks are collapsed before the check.
2. **Editable paths.** If `.agent.json` sets `editable_paths`, everything else is read-only.
   The root config sets `poc/sample_site/`, so the agent can read this whole repo and change
   almost none of it.
3. **Protected paths.** `.agent.json` itself, the sandbox's `tests/`, `.github/`, `.git/`.
   `.git/` is `HARD_PROTECTED` in code, regardless of config, and nothing can relax it.
   **Creatable paths** are the one exception for the rest: `create_file` may add a *new*
   file matching a `creatable_paths` glob inside a protected folder, so a feature can add
   tests, while `edit_file` still refuses every existing test. Globs are anchored and `*`
   does not cross a `/`. A file that already exists is never covered by `create_file`.
   Once created, that file may be edited while it is **not in `HEAD`**, so an agent can fix
   a lint error in a test it wrote itself. A committed test can never be edited.
4. **Exact, unique edits.** `old_text` must appear exactly once. A model quoting from memory
   is refused rather than guessed at, and an ambiguous anchor cannot silently hit the wrong
   line.
5. **Branch discipline.** No edit happens unless the branch starts with `agent/`, and there
   is no merge tool at all.

**One command exists.** `run_tests` executes the list in `test_command` with
`subprocess.run` — a list, so no shell, so nothing to inject into. It is the only command
the agent can cause to run.

Each of those six is covered by `poc/tests/test_guardrails.py`, which attempts the
forbidden action and asserts the refusal. That matters more than it sounds: a guardrail
is only load-bearing while it still works, and reading the code is not evidence that it
does. The suite runs in CI on every push.

### The human gate

`commit_and_open_pr` is wrapped in `FunctionTool(..., require_confirmation=True)`. ADK
emits an `adk_request_confirmation` call and stops. Nothing leaves the machine until a
human answers — in the chat UI, or as a `functionResponse` with `{"confirmed": true}`
from `call_agent.py --approve`.

That is the only outward-facing tool, so that is the only gate needed.

---

## 4. Why `.agent.json`

The tools know nothing about any language. Each target repo carries:

```json
{
  "test_command": ["python", "poc/sample_site/run_checks.py"],
  "editable_paths": ["poc/sample_site/"],
  "protected_paths": [".agent.json", "poc/sample_site/.agent.json", "poc/sample_site/tests/",
                      "poc/sample_site/run_checks.py", ".github/", ".git/"],
  "creatable_paths": ["poc/sample_site/tests/test_*.py"]
}
```

`creatable_paths` is optional. The pattern names the test-file convention, so that
framework knowledge lives in the target repo's config and not in the tools.

For Java that becomes `["./mvnw", "-q", "test"]`; for Node, `["npm", "test"]`. The agent
code does not change. This is the whole claim to being language-agnostic, and it is the
reason the design survives pointing at spring-petclinic later.

**Two of these files exist and they are not the same thing:**

- `/.agent.json` — **active**. Used because `TARGET_REPO` is the whole repo clone. It scopes
  the agent to `poc/sample_site/` and runs the sandbox's tests from the repo root.
- `/poc/sample_site/.agent.json` — a **template**, for when the sample site is lifted out
  into its own repo. Nothing reads it today.

**A target repo's `.agent.json` must protect itself.** `test_command` is executed verbatim,
so an agent that can edit that file can run any command. Protect it by name, or put it
outside `editable_paths`. The root config does both.

---

## 5. Decisions worth knowing

**ADK runs in Docker, not a venv.** Windows Smart App Control blocks the compiled packages
ADK needs on this machine. Linux containers are unaffected. The container also gives the
agent a clean `git` and a predictable path layout (`/app` = repo root).

**The agent targets a clone, not the working tree.** Otherwise its `create_branch` would
fight whatever you have checked out, and its "dirty working tree" check would trip on your
edits.

**Edits are find-and-replace, not diffs.** A model-written diff has to be *applied* — fuzzy
matching, offset repair, silent partial application. An exact anchor either matches once or
is refused, and the failure is loud.

**No RAG, no vector store.** `search_code` is keyword ranking over the repo. For a 30-file
sandbox that is not a compromise, and nothing yet shows it failing on a real repo. Add one
when it demonstrably falls short, not before.

**ADK is pinned** (`google-adk==2.15.0`). The confirmation mechanism and the REST shapes
`call_agent.py` depends on are version-sensitive.

---

## 6. Layout

```
.agent.json              active guardrail config (what may be edited, how to test)
poc/
  fix_agent/agent.py     the ADK agent: model, instruction, tool list, human gate
  fix_agent/tools.py     the 9 tools and every guardrail. Stdlib only
  fix_agent/.env         settings — the only file compose reads (git-ignored)
  fix_agent_flash/       the same agent on gemini-3.5-flash, for comparison
  dev_team/agent.py      the multi-agent team: five agents, the spine, resumable App
  dev_team/prompts.py    the six instructions
  dev_team/review_tools.py  approve / request changes, and the "no PR without approval" rule
  tests/                 guardrail tests: try the attack, assert the refusal
  sample_site/           practice target: HTML, CSS, its own tests
  notebooks/             the same demonstration in Google Colab
  secrets/               service-account key (git-ignored)
  workspace/             the clone the agent edits (git-ignored)
  call_agent.py          REST client: send a task, approve or reject
  Dockerfile             python:3.12-slim + git + ADK
  docker-compose.yml     mounts the repo at /app, reads fix_agent/.env
.github/workflows/ci.yml       lint and the guardrail suite
pyproject.toml                 lint configuration
docs/POC_Fix_Agent_Design.md   the design record this was built from
prototype/               PARKED: the Requirements Agent
```

---

## 7. Deliberately not built

| Not built | Why not |
|---|---|
| Vector store / RAG | Keyword search has not failed yet |
| Merge capability | A human merges. There is no code path to merge, by design |
| Jira in the Fix Agent loop | Explicitly out of scope for the POC |
| An LLM that chooses the order of agents | The order and retry cap are code (section 8). A model deciding them could not be audited or capped |

Each is reasonable to add once something needs it. Adding them now would be guessing.
A multi-agent team was on this list; it is now built as `dev_team` (section 8), with
`fix_agent` kept as the single-agent baseline.

---

## 8. The multi-agent team (`dev_team`)

```
  Developer task
        │
        ▼
  SequentialAgent "dev_team"  (order fixed in code)
   1. orchestrator    plan + create_branch                  → state "plan"
   2. code_analysis   root causes, baseline tests, read-only → state "analysis"
   3. LoopAgent "build_and_verify", at most 2 rounds
        coding        implements                                 → state "implementation"
        testing       runs suite, adds NEW tests only            → state "test_report"
        code_review   approves or sends back; if approved,  (flash) → state "review"
                      commit_and_open_pr  [HUMAN GATE], then the loop ends
        │
        ▼
  Pull request → a human reviews and merges
```

**Same tools, divided.** Every agent uses the guarded tools in `poc/fix_agent/tools.py`.
What each agent can do is set by the tools it is constructed with:

| Agent | read | `edit_file` | `create_file` | `run_tests` | `show_changes` | `create_branch` | `commit_and_open_pr` |
|---|---|---|---|---|---|---|---|
| orchestrator | ✅ | — | — | — | — | ✅ | — |
| code_analysis | ✅ | — | — | ✅ | — | — | — |
| coding | ✅ | ✅ | ✅ | ✅ | ✅ | — | — |
| testing | ✅ | own new tests only (`edit_new_test`) | ✅ new files only | ✅ | — | — | — |
| code_review | ✅ | — | — | ✅ | ✅ | — | ✅ gated |

So whoever writes code never approves it, the Testing agent cannot weaken an existing test,
and only the Code Review agent can reach GitHub. There was a separate Reporter agent for
the pull request; it was folded into Code Review, which already has the whole picture.

**Two more rules, in code** (`poc/dev_team/review_tools.py`):

- `approve_changes` re-runs the test suite and refuses to approve while it fails.
- A `before_tool_callback` on Code Review blocks `commit_and_open_pr` unless it called
  `approve_changes` successfully in this run. The human gate still applies on top.
- An `after_agent_callback` on Code Review (`end_loop_if_approved`) ends the loop once its
  turn is over, if the verdict is approved. It is not done inside `approve_changes`: the
  agent still has to open the PR, and that call pauses for a human. `LoopAgent` keeps its
  exit flag in a local variable, so an escalation made before the pause is lost on resume,
  and the resumed run would start another Coding round after the PR.

**Shared state.** Each agent writes its handover with `output_key`; later agents read it
through template variables in their instructions (`{plan}`, `{review?}` and so on).

**Why resumability is on.** `dev_team` exposes an ADK `App` with
`ResumabilityConfig(is_resumable=True)`. Without it, answering the human gate would start
the whole sequence again from the Orchestrator. With it, the approval resumes at the
Code Review agent, inside the loop. Resuming at a separate Reporter was checked with a
throwaway spike and on a full run; resuming inside the loop has not been run yet.

**`SequentialAgent` and `LoopAgent` are deprecated** in ADK 2.15 in favour of the graph
`Workflow` API. They still work in the pinned version, which is why they were chosen for
the MVP. Moving to `Workflow` is planned, not urgent: `Workflow` cannot yet sit under an
`LlmAgent`, and the confirmation and resume behaviour would need re-checking.

**Why not wrap the specialists as tools (`AgentTool`)?** Its nested session is thrown away,
so a tool that needs human confirmation can never resume inside it. Sub-agents can.

**Models.** Code Review runs on `REVIEW_MODEL` (default `gemini-3.5-flash`), every other
agent on `TEAM_MODEL` (default `gemini-3.5-flash-lite`), from `fix_agent/.env`.

**Model calls retry.** Vertex AI sometimes refuses a call with `429 RESOURCE_EXHAUSTED`
when shared capacity is busy. Without retry options the client makes exactly one attempt,
so one refusal ends the whole run. Every `dev_team` model therefore retries up to 4 times
(`attempts=5`, which counts the first call), waiting about 2, 4, 8 and 16 seconds, and only
for transient codes: 408, 429, 500, 502, 503, 504. A 400 or 403 fails at once. Retries
cover short blips; for guaranteed capacity Vertex AI offers Provisioned Throughput.
