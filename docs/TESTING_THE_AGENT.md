# Testing the dev team yourself

The repeatable loop for giving the team a task and checking its work honestly.
For what has already been proven, see [STATE.md](STATE.md).

This is about testing the team's *behaviour*, which needs a model and costs money. Its
*guardrails and gate logic* are covered by a suite that needs neither. Run that after
changing anything in `mvp/`:

```powershell
python -m unittest discover -s mvp/tests -q
```

---

## Three rules a task must satisfy

Get one wrong and the run fails in a way that looks like the team is broken.

1. **The bug must be committed and pushed.**
   - The team reads `mvp/workspace/agentic-ai-sdlc/`, not your working tree, and each run
     branches from a freshly fetched `origin/main`.
   - An uncommitted or unpushed edit is invisible to it.
2. **A test must catch it, or the story must say how to test it.**
   - `run_tests` is how the team proves its own work.
   - For a new feature, the Testing agent may add a new test file, but it can never edit
     an existing one.
3. **It must live under `editable_paths`.** That is currently `mvp/sample_site/` only.
   Anything else is refused by design.

---

## The loop

**1. Make sure the container is up**

```powershell
cd D:\ai-dlc-project\mvp; docker compose up -d
```

**2. Plant the bug and push it**

Edit something under `mvp\sample_site\`, then:

```powershell
cd D:\ai-dlc-project; git commit -am "Bug: <what you broke>"; git push
```

If no existing test catches it, add one in the same commit. You write the test; the team
cannot edit it, because `tests/` is protected. That is exactly what stops it passing by
cheating.

**3. Check the baseline you expect the team to report**

```powershell
cd D:\ai-dlc-project; python mvp/sample_site/run_checks.py
```

Note the failure count. If Code Analysis reports a different one, it is reading something
else.

**4. Give it the task: the symptom, not the fix**

```powershell
cd D:\ai-dlc-project\mvp; python call_agent.py "Members are charged the wrong price on the Services page. Find the cause and fix it."
```

Saying "swap the two arguments" tests find-and-replace, not diagnosis.

**5. Answer the story gate**

Read the story the command prints. Then do one of these:

```powershell
python call_agent.py --approve s-xxxxxxxx
```

```powershell
python call_agent.py --reject s-xxxxxxxx --comment "Say which tests prove the fix"
```

```powershell
python call_agent.py --reject s-xxxxxxxx
```

- `--approve` lets the build loop start.
- `--reject` with `--comment` sends the story back to be revised.
- `--reject` alone stops the run.

**6. Answer the PR gate, then verify independently**

```powershell
python call_agent.py --approve s-xxxxxxxx
```

```powershell
gh pr diff <n> --repo dipesharma29/agentic-ai-sdlc --name-only
```

---

## What good looks like

- The baseline failure count matches step 3.
- The story says what you meant, and its acceptance criteria are testable.
- Final run: your bug's failure is gone.
- The diff touches only the files the story needed.
- No existing file under `tests/` changed.
- A human approved twice before anything was pushed.

**Read the diff, not the summary.** The team's own report is model output; the diff is what
happened. On 7 December the approved story ruled out unrelated fixes, and the diff still
contained one. Only the diff showed that.

---

## Reset between runs

The clone is left **on the team's branch**, with any rejected changes still in place:

```powershell
cd D:\ai-dlc-project\mvp\workspace\agentic-ai-sdlc; git reset --hard; git clean -fd; git checkout main
```

Then delete the run's branch, so the next run can use the same name:

```powershell
git -C D:\ai-dlc-project\mvp\workspace\agentic-ai-sdlc branch -D agent/<name>
```

The next run fetches `origin/main` itself, so no pull is needed.

To throw a planted bug away instead of letting the team fix it:

```powershell
cd D:\ai-dlc-project; git revert --no-edit <bug-commit>; git push
```

Every decision you make at a gate is saved to `mvp/data/feedback.db` and fed to later runs
as lessons. For a clean rehearsal, point `FEEDBACK_DB` at a scratch file in `.env`, or
start with a fresh database.

---

## When it says the problem is not there

It is probably right, about a different copy of the file. The reply names the checkout and
commit it searched. Compare that with the commit you pushed:

```powershell
git -C D:\ai-dlc-project rev-parse --short origin/main
```

If they don't match, the bug was never pushed, or the fetch failed. `create_branch` says so
in a `note` when it falls back to the local base.

---

## Gotchas

- **Extra apps appear in the list.** ADK scans recursively and finds the copies inside the
  clone (`workspace.agentic-ai-sdlc.*`). Always pick the plain `dev_team`.
- **The sample site's suite is red while a planted bug sits on `main`.** That is the
  intended state between demonstrations, and it is why CI does not run that suite. CI runs
  the test suite and lint, which should always be green.
- **A planted bug is used up once the team fixes it.** After a successful run and merge,
  plant a fresh one before the next demonstration.
