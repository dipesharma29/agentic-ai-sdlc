# Agentic AI SDLC: the MVP on Google Cloud

[![CI](https://github.com/dipesharma29/agentic-ai-sdlc/actions/workflows/ci.yml/badge.svg)](https://github.com/dipesharma29/agentic-ai-sdlc/actions/workflows/ci.yml)

ITMC's AI SDLC framework on Google Cloud, built with the Google Agent Development Kit.

**The dev team.** You send a plain-language task. A team of agents:
1. plans it;
2. finds the code, and writes a user story **for a human to approve**;
3. changes the code, tests it and reviews it;
4. opens a pull request **after a human confirms**.

No agent can merge.

The **Requirements Agent** (turning a meeting transcript into an approved user story)
came first and is parked. See [Parked: Requirements Agent](#parked-requirements-agent).

**Picking the work up again?** Start with [docs/STATE.md](docs/STATE.md), which says what
is true right now, then [AGENTS.md](AGENTS.md) for how to work in this repository.

---

## How the team stays safe

None of these depends on the model behaving well:

- **`.agent.json` decides what the agents may touch.** The root configuration:
  - lets them edit only `mvp/sample_site/`;
  - protects `.agent.json` itself, the sample site's tests, `.github/` and `.git/`;
  - so a task cannot be passed by rewriting the test that was failing.
- **The same file decides how to test.** `test_command` is the only command an agent can
  run:
  - with no shell, and without the agents' credentials in its environment;
  - the agents know nothing about Python, Java or Node: another repository's own file
    tells them what to do.
- **Each agent gets only the tools its role needs.** Whoever writes code never approves
  it, and only Code Review can reach GitHub.
- **Two human gates:**
  - no code changes until a person approves the user story;
  - nothing leaves the machine until a person confirms the pull request.

Each limit is enforced in code, in `mvp/dev_team/`. The guardrail tests in `mvp/tests/`
attempt each forbidden action and assert the refusal:

```powershell
python -m unittest discover -s mvp/tests -q
```

---

## Where things are

| Path | What |
|---|---|
| [`docs/STATE.md`](docs/STATE.md) | What is built, what is verified, what is not. Read first |
| [`AGENTS.md`](AGENTS.md) | Rules and commands for anyone, human or AI, working here |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | How the team works, and why it is shaped that way |
| [`docs/TODO.md`](docs/TODO.md) | What is next, in order |
| [`docs/TESTING_THE_AGENT.md`](docs/TESTING_THE_AGENT.md) | How to plant a bug and test the team yourself |
| [`mvp/`](mvp/README.md) | The MVP: agents, tools, gates, code search, feedback store, tests, Docker |
| `mvp/sample_site/` | The practice target the agents may edit |
| `.agent.json` | Per-repository rules: how to test, what may be edited, what is protected |
| `.github/workflows/ci.yml` | Lint and the tests on every push and pull request |
| [`docs/POC_Fix_Agent_Design.md`](docs/POC_Fix_Agent_Design.md) | The original design record, from the single-agent POC |
| `prototype/` | Parked: the Requirements Agent |

Some paths are git-ignored and will not be in a fresh clone:
- `mvp/workspace/`: the clone the agents work in;
- `mvp/secrets/`: the service-account key;
- `mvp/data/`: the feedback store;
- `sources/`.

---

## Running it

ADK runs inside Docker. On the development machine used here, Windows Smart App Control
blocks the compiled Python packages ADK depends on; Linux containers are not affected.

Full instructions, including both gates, are in [`mvp/README.md`](mvp/README.md). The
short version, from `mvp/`:

```powershell
Copy-Item dev_team\.env.example dev_team\.env
```

```powershell
git clone https://github.com/dipesharma29/agentic-ai-sdlc.git workspace\agentic-ai-sdlc
```

```powershell
docker compose up --build
```

Then the chat UI at http://localhost:8000, choosing `dev_team`, or over the API:

```powershell
python call_agent.py "Add a Microchipping service at 1500 rupees to the Services page."
```

```powershell
python call_agent.py --approve <session_id>
```

---

## Infrastructure

- **GCP project:** `ai-sdlc-515307`. Verified by actual calls: the service-account key
  authenticates, Vertex AI answers, and `gemini-3.5-flash-lite`, `gemini-3.5-flash` and
  `gemini-embedding-001` all respond.
- **Service account:** `fix-agent@ai-sdlc-515307.iam.gserviceaccount.com`, role Vertex AI
  User:
  - it keeps the name it was created with;
  - its key belongs at `mvp/secrets/fix-agent-key.json`, which is git-ignored;
  - get it from the project owner, and never commit or paste it.
- **Jira:** project KAN on `itmcsystems-team-r6zdxryt.atlassian.net`. Sample tickets only;
  not wired into the team.

---

## Status

What is verified, and what is not, is in [docs/STATE.md](docs/STATE.md); that file is
kept honest on purpose.

In short: tasks have gone end to end, from plain language to a reviewed pull request,
with both human gates working live. What is not yet proven:
- many runs;
- a second language;
- scope control: the team still sometimes fixes more than it was asked to.

---

## Parked: Requirements Agent

A vague request or a meeting transcript, together with existing Java code
(spring-petclinic), becomes a user story that says where the change belongs. A human
approves the story before it is saved. The dev team's story gate now covers the same
need inside the delivery flow.

- **Built:** the agent and its tools (local keyword search), the Docker setup, Jira
  sample tickets, the PetClinic fork, JDK 21.
- **Not built:** deployment, and its own Jira credentials.
- **Not yet run** against Vertex AI.

To run it, from `prototype/`, run `docker compose up --build`, then open
http://localhost:8000 and choose `requirements_agent`. It uses port 8000 too, so stop the
MVP container first.
