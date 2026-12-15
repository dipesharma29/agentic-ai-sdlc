# AI DLC demo script

About 20 minutes of demo plus questions. It uses only what is built and merged: the agent
team and the console from pull request #11. Everything runs on your PC: the team in
Docker, Gemini on Vertex AI, and the demo repository on GitHub.

---

## What exists today, and what is in progress

Demo only what is built. Mention what is in progress, but do not show it.

### Built and merged (main, up to pull request #11)

**The agent team** has six agents on Google ADK, using Gemini on Vertex AI: Orchestrator,
Code Analysis, Architecture, Coding, Testing and Code Review.

- **Two human gates.**
  - Story review: approve, edit and approve, send back with a comment, or reject. Up to
    2 rounds.
  - PR review: approve and open the PR, send back to Coding with a reason, or reject. Up
    to 3 build rounds.
- **Hybrid code search:** keywords, plus search by meaning using Gemini embeddings.
- **Architecture agent:** writes an ADR and updates the architecture document when the
  design changes.
- **Feedback store:** saves every human decision and comment. Past comments become
  lessons for the next run.
- **Audit log for every run:** agents, tool calls, model calls, per-test results and human
  decisions, with secrets removed.
- **The approved story is saved in the target repository** as `docs/stories/<run>.md`.
  This was seen working on 11 December in clinic-api-aisdlc PR #7.
- **Guardrails enforced in code:**
  - protected files;
  - the agents work on their own branch only, and have no merge tool;
  - tests run without the agents' secrets;
  - no PR without the reviewer's approval.
- **The demo target, clinic-api:** a FastAPI service with tests, lint, CI, an architecture
  document and ADRs.

**The console** (http://localhost:8090) is our own replacement for the ADK screen. Its
sidebar has four pages:

- **Runs:** a New task box, and a table of runs. Runs waiting for you say "Needs you".
- **Run page,** opened from a run:
  - a header with the status, the run id, the time, the estimated cost and the PR link;
  - the Pipeline stepper: Orchestrator, Code analysis, Story review (you), Architecture,
    Coding, Testing, Code review, PR review (you);
  - the review panel when a gate is open;
  - the Timeline, Tests, Usage, Stories and Changes tabs.
- **Stories:** every story, grouped by run, with every version.
- **Feedback:** every decision made at a review, with its comment and a link to the run.
- **Usage:** runs, tokens and estimated cost, per day, model and agent, plus the top runs
  by cost.

### In progress (branch `feat/dashboard`, not merged, not shown today)

A main dashboard in the style of ADK's own screen:
- a prompt box;
- a live graph of the agents and their tools lighting up as they work;
- tokens and cost climbing on the side;
- click a node for its details;
- the agents' messages, shown like a chat;
- replay of a finished run.

### Planned next

- Stop a running run safely, and set its changes aside without losing them.
- Several stories in parallel, each in its own session and branch.
- A second language, for example Java.
- Deployment on GCP: Cloud Run or Agent Engine, Firestore for feedback, and Cloud Logging
  for the audit log.

---

## 0. Before the meeting (10 minutes)

1. Start Docker Desktop.
2. Open http://localhost:8090. The bottom of the sidebar should say **ADK up** and
   `dipesharma29/clinic-api-aisdlc`.
3. If the console does not load (for example after Docker restarted), start the two
   containers again. This keeps their settings, including the stable demo build:
   ```powershell
   docker start mvp-dev-team-1 mvp-console-1
   ```
4. Check that the clinic-api copy the team works on is clean:
   ```powershell
   git -C "D:\Projects_Dipesh\Project_Plans\Agentic AI SDLC\mvp\workspace\clinic-api" status --short
   ```
   No output means it is clean.
5. Keep two browser tabs open:
   1. The console at http://localhost:8090, on the Runs page.
   2. https://github.com/dipesharma29/clinic-api-aisdlc/pulls
6. Set browser zoom to 100%, close other tabs, and mute notifications.
7. Keep the task text from section 2 in a note, ready to paste.

---

## 1. Opening (1 minute)

On the **Runs** page.

> "Last time you asked for four things before this meeting:
> - a better way to find the code to change;
> - a human approving a user story before any code is written;
> - saving human feedback so the system learns from it;
> - architecture documents for bigger changes.
>
> You also asked for traceability (which tests ran, what passed and failed) and a bigger
> use case than a bug fix, such as building an API. All of that is built.
>
> This is our own console. It replaces the default ADK screen. I'll run a real task end
> to end and then show where every step is recorded."

---

## 2. Start the task (2 minutes)

> "The team works on clinic-api, a real FastAPI service for a vet clinic, with tests,
> lint and CI on GitHub. This is the bigger use case: adding a feature to an API."

Paste the task into **New task**, and press **Start run** (or Ctrl+Enter):

```
Staff need a list of the clinic's vets with their specialities, and an appointment can
only be booked with a vet on that list.
```

The console opens the run page.

---

## 3. Explain the team with the Pipeline stepper (3 minutes, while it runs)

Point at the **Pipeline** stepper at the top of the run page, left to right.

> "These are the six agents and the two points where a human decides. The agents are
> circles; the two squares marked 'you' are the human reviews."

1. **Orchestrator:** "It reads the repository, makes a plan, and creates its own branch
   named `agent/...`. It never works on main."
2. **Code analysis:** "It finds where the change belongs, using two kinds of search
   together: keywords, and search by meaning using Gemini embeddings. On our own test
   set, the right code was in the top five results 94% of the time, against 81% with
   keywords alone. Then it writes a user story. It cannot change any file."
3. **Story review (you):** "The run stops here. Nothing is coded until a person agrees
   to the story."
4. **Architecture:** "It decides whether the change affects the design. If it does, it
   writes a decision record, an ADR, and updates the architecture document. It can only
   write those documents."
5. **Coding, Testing, Code review:** "Coding makes the change and runs the tests.
   Testing can add new tests but never edit existing ones. Code review checks the change
   against the story and approves it or sends it back, up to three rounds."
6. **PR review (you):** "Only after a person approves does the team push the branch and
   open a pull request. A human always merges."

While it runs, open the **Timeline** tab:

> "Each line appears live: which agent is working, every tool it calls, and every model
> call with its tokens. You can filter by agent, or by kind: agents, tools, models,
> decisions, errors."

Then the key point:

> "Every rule is enforced in code, not in a prompt:
> - an agent cannot edit the tests, the CI config or its own settings;
> - it cannot work outside its own branch, and it has no merge tool;
> - Code review cannot approve while tests or lint fail;
> - no PR opens unless Code review approved in this run.
>
> A model can talk itself past a prompt, not past code."

If there is time to fill, talk about models:

> "Five agents run on Gemini 3.5 Flash Lite, the cheapest model. Only Code review runs on
> Flash, because review is where quality matters most. When we compared the two models on
> the same task, both made the tests pass, but Flash Lite twice deleted a record that
> needed fixing instead. Tests alone don't catch that, and that's one reason the human
> reviews exist."

---

## 4. Story review: the first human approval (3 minutes)

The header shows **Needs you: story**, and the stepper shows **Story review (you) —
Waiting for you**. The panel **Story review: waiting for you** opens, with **Round 1 of
2**.

> "Here is the user story the agent wrote: who wants it, what, and why. Then testable
> acceptance criteria, and what is out of scope. 'Round 1 of 2' means we cap the
> revisions, so it can't loop forever."

Read one acceptance criterion aloud. Then type in the **Comment** box:

```
Also return the vets sorted by name.
```

Click **Send back**. The panel says "Sent back. It goes back to the agent with your
comment."

> "My comment goes back to Code analysis, which revises the story. The comment is also
> saved to the feedback store, with the run, the repository and the models used. On the
> next run for this repository, past comments are given to the agents as lessons. That's
> the learning-from-feedback loop you asked for."

When the revised story comes back in the panel, point at the new criterion, then click
**Approve**. (The round label may still say "Round 1 of 2": the agent revises within the
same round. Don't comment on the number.)

> "Now this story is the requirement of record. It's also saved as a file in the
> repository, so it ships in the pull request."

Optional, to show every version: open the run's **Stories** tab. Version 1 is marked sent
back, with your comment, and version 2 is approved.

---

## 5. Architecture and the build (4 minutes, while it runs)

Watch the stepper move to **Architecture**, then **Coding**, **Testing** and **Code
review**.

> "Adding an endpoint changes the design, so the Architecture agent writes an ADR and
> updates the architecture document. Code can't let it touch anything else."

Open the **Tests** tab:

> "This is the traceability you asked for. Every test run is listed with the total,
> passed, failed and skipped, and a failing test is named with its message. If Coding
> breaks a test or lint, it sees exactly which one and fixes it on its next step."

Open the **Usage** tab:

> "Tokens and estimated cost per agent and model, from list prices. The same task on 11 December cost about
> 60 cents for the whole run."

---

## 6. PR review: the second human approval (3 minutes)

The header shows **Needs you**. The panel **PR review: waiting for you** opens.

> "This is the second human approval. It shows the pull request title and description,
> the branch, and the diff."

Open a file or two in the diff: the new vets router, the booking validation, the new
tests, the ADR and the story file.

> "I have three choices:
> - **Approve and open PR**;
> - **Send back to Coding**, with a reason. The reason goes to Coding for another round
>   and is saved too;
> - **Reject**, which stops the run."

Click **Approve and open PR**. When the PR link appears in the run header, open it:

> "The pull request is open on GitHub and CI is running. A human merges it; the agents
> never merge. The PR contains the code, the tests, the ADR, the updated architecture
> document and the approved story."

---

## 7. Traceability across all runs (2 minutes)

Use the sidebar:

- **Stories:** "Every story the team proposed, grouped by run, with every version and
  verdict."
- **Feedback:** "Every decision made at a review: the time, which review, the verdict,
  the comment, and the run. This is what the system learns from."
- **Usage:** "Runs, tokens and estimated cost, per day, model and agent, and the most
  expensive runs."

> "Behind all of this is an audit log for every run: every agent, tool call, model call,
> test result and human decision, with secrets removed before anything is written."

---

## 8. Honest limits, and what's next (2 minutes)

> "In rehearsals, the AI reviewer approved things a person caught: once a data-loss bug,
> once a test that could never fail. So the two human reviews are doing real work, and
> we'll keep them until the reviewer earns trust. Fully autonomous is the goal, as you
> said, but not yet."

Next steps, from "What exists today" above:
1. **A main dashboard like ADK's:** a live graph of agents and tools, tokens on the side,
   and replay. This is in progress.
2. **Stopping a run safely**, and setting its changes aside.
3. **Several stories in parallel**, like several developers working at once.
4. **A second language.**
5. **Deployment on GCP.**

Close with a question:

> "Which use case should we take next: building a new application, enhancing an
> existing one, or migrating a legacy system?"

---

## If something goes wrong

| What happens | What to do |
|---|---|
| A step is slow, or a 429 "resource exhausted" error | Keep talking. Every model call retries on its own, up to 4 times. |
| The run fails | Open its **Timeline** tab, filter by **Errors**, and walk through what happened. It still shows the traceability. |
| You can't wait for a step | On **Runs**, open run `s-3de8bed4`. It is the same task, run on 11 December from story to PR. Its Stories, Tests, Usage and Changes tabs show every step, and it opened clinic-api-aisdlc PR #7 (closed without merging) with the ADR and the story file. |
| GitHub or the PR fails | Show clinic-api-aisdlc PR #7 from that earlier run. |
| The sidebar says ADK down | Run `docker start mvp-dev-team-1 mvp-console-1` and wait about 20 seconds. Meanwhile, show Stories, Feedback and Usage. |

---

## Likely questions

**"How does the search work? Is it RAG?"**
It's hybrid: keyword search (BM25) and search by meaning with Gemini embeddings,
combined. On our own 16-question test set, the right code was in the top five results
94% of the time, against 81% with keyword search alone. The test set is small and we
wrote it, so it shows the approach works; it is not a benchmark. For large repositories,
the next step is a managed vector store on GCP.

**"Does it actually learn from feedback?"**
Every decision and comment is stored, and given to the next run on the same repository
as lessons. We haven't yet compared runs with and without lessons, so I can't claim a
measured improvement yet.

**"What stops it from doing something dangerous?"**
Code, not prompts:
- protected paths, so it cannot edit tests, CI or its own settings;
- its own branch only, and no merge tool;
- tests run without the agents' secrets;
- no PR without Code review's approval and a human's;
- an audit log with secrets removed.

**"What does it cost?"**
About 60 cents for the full vets task on 11 December, at list prices, mostly on Flash
Lite. Usage shows the
estimate for every run. The project has spent only a few dollars on Gemini so far.

**"Why sequential, not parallel?"**
One story is a chain: you can't code before the analysis, or test before the code.
Parallelism comes from several stories at once, each in its own session and branch. That
is planned.

**"Does it work for Java or other languages?"**
The design doesn't depend on the language: each repository declares its own test
command and protected paths in `.agent.json`. Only Python has been run so far. A second
language is next.

**"Why Google ADK and GCP?"**
ADK gives us human approval steps, resumable runs, and sequential and loop agents out of
the box. It runs on Vertex AI with Gemini only, which fits an all-GCP enterprise setup.
