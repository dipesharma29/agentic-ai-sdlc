# AI SDLC MVP: the dev team

A team of agents takes a plain-language task and turns it into a pull request for a human
to review:

1. **Orchestrator** plans the work and opens an `agent/*` branch.
2. **Code Analysis** finds the cause, then proposes a user story. **A human approves it**,
   edits it, sends it back with a comment, or rejects it.
3. **Architecture** decides whether the change affects the architecture. If it does, it
   writes a decision record and updates the architecture document. It cannot touch code.
4. **Coding**, **Testing** and **Code Review** take turns, for at most two rounds.
5. Code Review approves the change and **a human confirms** before the pull request is
   opened. No agent can merge.

Every run leaves an audit trail in `runs/<session_id>.jsonl`, with secrets redacted.
`python run_report.py <session_id>` turns it into a readable report: each agent's time and
tokens, the human decisions, the test results and a timeline.

How it works and why: [../docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
What is verified right now: [../docs/STATE.md](../docs/STATE.md).

| Path | What |
|---|---|
| `dev_team/` | The agents (`agent.py`), their instructions (`prompts.py`), the guarded tools (`tools.py`), the human gates (`gates.py`, `review_tools.py`), code search (`search_tools.py`) and the audit trail (`audit.py`, `audit_log.py`) |
| `code_index/` | Hybrid code search: BM25 keyword ranking plus Vertex AI embeddings |
| `feedback/` | The local store of every human decision at either gate (SQLite, Firestore-shaped) |
| `tests/` | Guardrail and logic tests. They need nothing installed |
| `sample_site/` | The practice target: a small HTML site with its own tests and `.agent.json` |
| `call_agent.py` | Sends a task over ADK's REST API, and answers either gate |
| `run_report.py` | Turns one run's audit trail into a Markdown report |
| `runs/` | Audit trails, one JSONL file per session. Git-ignored |
| `target-requirements.txt` | What the target repos' test commands need, installed in the image |
| `docker-compose.clinic.yml` | Points the team at clinic-api instead of the sample site |
| `Dockerfile`, `docker-compose.yml` | Runs ADK on Linux, serving port 8000 |
| `workspace/agentic-ai-sdlc/` | The separate clone the agents work in. Git-ignored |
| `data/feedback.db` | The feedback store. Git-ignored |
| `secrets/` | The service-account key. Git-ignored |

## The target repository

There are two targets. Each is a separate clone under `workspace/`, with its own
`.agent.json`.

**The sample site** (the default, `docker compose up`). The team works on a clone of this
repository. The root `.agent.json` lets it edit only `mvp/sample_site/`, never that
folder's tests, and run only the sample site's test command.

**clinic-api**, the demo API (`workspace/clinic-api/`). A FastAPI service for a vet clinic,
with pets and appointments, a pytest suite and an architecture document with ADRs. Its
`.agent.json`:
- lets the team edit `app/` and add new test files, but not change existing tests, the
  check script, CI, the dependency files or the config itself;
- makes the test command `python scripts/check.py` (pytest, then ruff), with a JUnit
  report, so every run shows which tests passed and failed;
- lets the Architecture agent write `docs/architecture.md` and `docs/adr/*.md`.

Switch to it with the override file, and back with a plain `up`:

```powershell
docker compose -f docker-compose.yml -f docker-compose.clinic.yml up -d --build
```

Its test dependencies are in `target-requirements.txt`, which the image installs, because
`run_tests` runs a target's test command inside the container.

To point the team at any other project, set `TARGET_REPO` and `GITHUB_REPO`, give that
project its own `.agent.json`, and add what its tests need to the image.

## Tests

These need nothing installed. `dev_team/tools.py` runs on the standard library alone, and
the suites load it, and the gate logic, directly rather than through ADK. From the
repository root:

```powershell
python -m unittest discover -s mvp/tests -q
```

CI runs the same suite, plus `ruff check .`, on every push and pull request. It does not
run the sample site's own tests: a bug is deliberately planted there before a
demonstration, so a red result is the expected state.

## Running the team

ADK runs inside Docker. On the development machine used here, Windows Smart App Control
blocks the compiled Python packages ADK depends on; Linux containers are not affected.

1. Copy `dev_team/.env.example` to `dev_team/.env` and add your own `GITHUB_TOKEN`.
2. Put the key for the service account `fix-agent@ai-sdlc-515307.iam.gserviceaccount.com`
   (role: Vertex AI User) at `secrets/fix-agent-key.json`. The account keeps its original
   name. Get the key from the project owner, and never commit or paste it.
3. Clone the repository the team will work on, and start the container. From `mvp/`:

```powershell
git clone https://github.com/dipesharma29/agentic-ai-sdlc.git workspace\agentic-ai-sdlc
```

```powershell
docker compose up --build
```

Then either the chat UI at http://localhost:8000, choosing `dev_team`, or the API:

```powershell
python call_agent.py "Add a Microchipping service at 1500 rupees to the Services page."
```

The run pauses at the story gate. Approve every story, send them back with a comment
(add `--story S2` to send back only one), or approve one story with edited text:

```powershell
python call_agent.py --approve <session_id>
```

```powershell
python call_agent.py --reject <session_id> --comment "Also show the member price"
```

```powershell
python call_agent.py --approve <session_id> --story S2 --edit "As a clerk, I want ..."
```

`--story` can be left out of `--edit` when only one story is open. `--reject` alone rejects
every story and stops the run. To decide each story differently, use the console.

It pauses again at the architecture review and before the pull request; `--approve`,
`--reject --comment` (send back) and `--reject` (stop) answer those too.

For a long or quoted comment or story, put it in a UTF-8 file and use `--comment-file` or
`--edit-file`: Windows PowerShell 5.1 splits arguments that contain double quotes.

The web UI can only approve or reject a gate. To send a story back with a comment, or
approve an edited story, for a run started in the web UI, answer from here with the web
UI's user and session id:

```powershell
$env:AGENT_USER = "user"; python call_agent.py --approve <session_id> --edit-file story.txt
```

After answering a gate, refresh the web UI page. Its old buttons stay on screen, and
clicking one answers the gate a second time, which makes ADK replay the run.

Under the hood: `POST /apps/dev_team/users/<user>/sessions/<id>` creates a session,
`POST /run` sends the task, and each gate is answered with a `functionResponse` to
`adk_request_confirmation` carrying `{"confirmed": ..., "payload": {...}}`.

Restart the container after editing `.env`:

```powershell
docker compose up -d --force-recreate
```

## Practising on the sample site

[../docs/TESTING_THE_AGENT.md](../docs/TESTING_THE_AGENT.md) has the full loop: how to
plant a bug the team can actually see, what to check afterwards, and how to reset between
runs. Two rules catch most mistakes:
- the bug has to be committed and pushed, so a fresh branch from `origin/main` contains it;
- a test has to catch it, because `run_tests` is how the agents prove their own work.

## Console

The AI DLC console (`console/`, contract in [console/SPEC.md](console/SPEC.md)) is the one
place to start a task, watch it, answer both gates (approve, edit, send back with a
comment, reject), read every story version, and see each run's tests, tokens and
estimated cost. It runs as a second compose service from the same image:

```powershell
$env:ADK_PORT = "8080"; $env:CONSOLE_PORT = "8090"   # 8000 is often taken
docker compose up -d --build                          # then open http://localhost:8090
```

The backend (`console/server.py`, FastAPI) drives each run itself, so closing the browser
never stops one, and it never answers a gate twice. It reads the audit trails
(`AUDIT_DIR`), the feedback store (`FEEDBACK_DB`) and ADK at `ADK_URL`
(`http://dev-team:8000` in compose). Costs are tokens times the list prices in
`console/prices.json`: an estimate, not a bill.

To work on the UI without a model or ADK, generate demo runs (one with a PR, one at each
gate, one failed) and point the backend at them:

```powershell
docker compose run --rm --no-deps -p 8090:8090 dev-team sh -c "python -m console.demo_data /tmp/demo && AUDIT_DIR=/tmp/demo/runs FEEDBACK_DB=/tmp/demo/feedback.db uvicorn console.server:app --host 0.0.0.0 --port 8090"
```

The frontend lives in `console/web` (`npm ci`, `npm run dev`, which proxies `/api` to port
8090). The image builds it and serves it from `/opt/console-web`.
