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
| `Dockerfile`, `docker-compose.yml` | Runs ADK on Linux, serving port 8000 |
| `workspace/agentic-ai-sdlc/` | The separate clone the agents work in. Git-ignored |
| `data/feedback.db` | The feedback store. Git-ignored |
| `secrets/` | The service-account key. Git-ignored |

## The target repository

For now the team works on this repository and opens pull requests here. The root
`.agent.json` limits what that means:
- it may edit only `mvp/sample_site/`, and may not touch that folder's tests;
- the only command it can run is the sample site's test command.

To point it at another project, set `TARGET_REPO` and `GITHUB_REPO`, and give that
project its own `.agent.json`.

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

The run pauses at the story gate. Approve it, send it back with a comment, or approve an
edited story:

```powershell
python call_agent.py --approve <session_id>
```

```powershell
python call_agent.py --reject <session_id> --comment "Also show the member price"
```

```powershell
python call_agent.py --approve <session_id> --edit "As a clerk, I want ..."
```

It pauses again before the pull request; `--approve` or `--reject` answers that too.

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
