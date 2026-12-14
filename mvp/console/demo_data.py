"""Realistic demo data for the console, with no model and no ADK: four audit trails and a
feedback store.

    python -m console.demo_data /tmp/console-demo        # from mvp/
    AUDIT_DIR=/tmp/console-demo/runs FEEDBACK_DB=/tmp/console-demo/feedback.db \\
        uvicorn console.server:app --port 8090

The runs, against the clinic-api demo target:
- s-demo0001: finished with a pull request; the story was approved with an edit, round 1's
  tests failed, round 2 passed, the review approved and a human approved the PR;
- s-demo0002: waiting at the story gate, after an earlier version was sent back;
- s-demo0003: waiting at the PR gate;
- s-demo0004: failed, a model error ended it during Coding. Its model calls carry no reply
  text, like a trail written before audit.py recorded it, so the console falls back to the
  ADK session for the dashboard's messages.

Agent, tool and model names are those of dev_team/agent.py. Standard library only, apart
from feedback.store (also standard library).
"""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from feedback.store import Decision, SqliteFeedbackStore

TRAIL_FORMAT = 2  # dev_team/audit_log.TRAIL_FORMAT; a test checks they match
LITE, FLASH = "gemini-3.5-flash-lite", "gemini-3.5-flash-001"
REPO = "dipesharma29/clinic-api-aisdlc"
ROUTER, PAGING_TEST = "app/routers/appointments.py", "tests/test_appointments_paging.py"
EDIT = {"old": "...", "new": "..."}
APPROVED = {"status": "approved", "message": "Approved."}
OVERLOADED = "ServerError: 503 UNAVAILABLE. The model is overloaded. Please try again later."


class Trail:
    """Builds one session's records with a moving clock."""

    def __init__(self, session: str, start: datetime, legacy: bool = False):
        """legacy: written like a trail from before model_call records carried text (no
        trail_format on run_start)."""
        self.session, self.now, self.records, self.legacy = session, start, [], legacy

    def add(self, event: str, seconds: float = 1.0, **fields) -> dict:
        self.now += timedelta(seconds=seconds)
        if event == "run_start" and not self.legacy:
            fields = {**fields, "trail_format": TRAIL_FORMAT}
        record = {"ts": self.now.isoformat(timespec="milliseconds"), "seq": len(self.records) + 1,
                  "event": event, "session": self.session, **fields}
        self.records.append(record)
        return record

    def agent(self, name: str, seconds: float, steps) -> None:
        """agent_start, the steps (callables that add records), agent_end with its time."""
        started = self.now
        self.add("agent_start", 0.2, agent=name)
        for step in steps:
            step()
        self.now = max(self.now, started + timedelta(seconds=seconds))
        self.add("agent_end", 0.1, agent=name, duration_ms=round((self.now - started).total_seconds() * 1000))

    def model(self, agent: str, prompt: int, output: int, model: str = LITE, text: str = "") -> None:
        """A model call of four seconds; text is the reply's text, as dev_team/audit.py records
        it (omitted when the reply was only function calls)."""
        self.add("model_call", 4, agent=agent, model=model, prompt_tokens=prompt,
                 output_tokens=output, total_tokens=prompt + output, **({"text": text} if text else {}))

    def tool(self, agent: str, tool: str, args: dict, result: dict, seconds: float = 0.4) -> None:
        self.add("tool_call", 0.05, agent=agent, tool=tool, args=args)
        status = result.get("status") or ("error" if "error" in result else None)
        self.add("tool_result", seconds, agent=agent, tool=tool, status=status,
                 duration_ms=round(seconds * 1000), result=result)

    def write(self, folder: Path) -> Path:
        path = folder / f"{self.session}.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.records),
                        encoding="utf-8")
        return path


def _tests(status: str, total: int, failed: int, failures=(), seconds: float = 6.2) -> dict:
    return {"status": status, "exit_code": 0 if status == "passed" else 1,
            "output": f"{total - failed} passed, {failed} failed in {seconds}s",
            "tests": {"total": total, "passed": total - failed, "failed": failed, "skipped": 0,
                      "failures": [{"test": t, "message": m} for t, m in failures]}}


STORY_1 = {
    "user_story": "As a clinic receptionist, I want to list appointments a page at a time, so that "
                  "the schedule loads quickly on busy days.",
    "acceptance_criteria": [
        "Given 120 appointments, when I GET /appointments?limit=50, then I receive 50 items and a "
        "next_offset of 50",
        "Given no limit, when I GET /appointments, then at most 100 items are returned",
        "Given limit=0 or limit=500, when I GET /appointments, then the API answers 422",
    ],
    "out_of_scope": "Changing the appointment model; paging other endpoints",
}
EDITED_1 = ("USER STORY: As a clinic receptionist, I want to list appointments a page at a time, so that "
            "the schedule loads quickly on busy days.\nACCEPTANCE CRITERIA:\n"
            "- Given 120 appointments, when I GET /appointments?limit=50, then I receive 50 items and a "
            "next_offset of 50\n"
            "- Given no limit, when I GET /appointments, then at most 100 items are returned\n"
            "- Given limit=0 or limit=500, when I GET /appointments, then the API answers 422\n"
            "- Given offset beyond the end, when I GET /appointments, then the list is empty, not an error\n"
            "OUT OF SCOPE: Changing the appointment model; paging other endpoints")

DIFF_1 = """diff --git a/app/routers/appointments.py b/app/routers/appointments.py
index 3b1c2d4..8f9e0a1 100644
--- a/app/routers/appointments.py
+++ b/app/routers/appointments.py
@@ -12,9 +12,15 @@ router = APIRouter(prefix="/appointments", tags=["appointments"])
-@router.get("", response_model=list[Appointment])
-def list_appointments(db: Session = Depends(get_db)):
-    return db.query(AppointmentRow).order_by(AppointmentRow.starts_at).all()
+@router.get("", response_model=AppointmentPage)
+def list_appointments(limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0),
+                      db: Session = Depends(get_db)):
+    rows = (db.query(AppointmentRow).order_by(AppointmentRow.starts_at)
+            .offset(offset).limit(limit + 1).all())
+    more = len(rows) > limit
+    return AppointmentPage(items=rows[:limit], next_offset=offset + limit if more else None)
diff --git a/tests/test_appointments_paging.py b/tests/test_appointments_paging.py
new file mode 100644
--- /dev/null
+++ b/tests/test_appointments_paging.py
@@ -0,0 +1,14 @@
+def test_first_page_has_next_offset(client, many_appointments):
+    page = client.get("/appointments?limit=50").json()
+    assert len(page["items"]) == 50 and page["next_offset"] == 50
"""


def finished_run(start: datetime) -> Trail:
    """Story approved with an edit; tests fail in round 1, pass in round 2; PR opened."""
    t = Trail("s-demo0001", start)
    t.add("run_start", 0, invocation="e-7f1a", task="Add paging to GET /appointments: limit and offset, "
                                                     "default 100, max 200.")
    t.add("agent_start", 0.1, agent="dev_team")
    t.agent("orchestrator", 21, [
        lambda: t.model("orchestrator", 6200, 410),
        lambda: t.tool("orchestrator", "list_files", {"path": "app"},
                       {"status": "success", "files": ["app/main.py", "app/routers/appointments.py"]}),
        lambda: t.tool("orchestrator", "create_branch", {"name": "agent/appointments-paging"},
                       {"status": "success", "branch": "agent/appointments-paging"}),
        lambda: t.model("orchestrator", 7100, 380, text=(
            "Plan: add limit and offset query parameters to GET /appointments (default 100, max 200), "
            "return a page with next_offset, and cover it with tests. Branch "
            "agent/appointments-paging created.")),
    ])
    t.add("agent_start", 0.1, agent="define_story")
    t.agent("code_analysis", 48, [
        lambda: t.model("code_analysis", 9800, 520),
        lambda: t.tool("code_analysis", "semantic_search", {"query": "list appointments endpoint"},
                       {"status": "success", "matches": 4}),
        lambda: t.tool("code_analysis", "read_file", {"path": "app/routers/appointments.py"},
                       {"status": "success", "lines": 41}),
        lambda: t.tool("code_analysis", "run_tests", {}, _tests("passed", 18, 0), seconds=6.1),
        lambda: t.model("code_analysis", 14800, 940, text=(
            "GET /appointments returns every row with no limit (app/routers/appointments.py, line 14). "
            "The 18 existing tests pass. I propose a paged response and submit the story for review.")),
        lambda: t.tool("code_analysis", "submit_story", STORY_1,
                       {"status": "pending", "message": "Waiting for a human to review the story."}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=48300)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=70100)
    t.add("run_end", 0.1, invocation="e-7f1a")
    # The human edits the story and approves it, four minutes later.
    t.add("run_start", 240, invocation="e-8a02", task="")
    t.add("agent_start", 0.1, agent="dev_team")
    t.add("agent_start", 0.1, agent="define_story")
    t.agent("code_analysis", 6, [
        lambda: t.tool("code_analysis", "submit_story", STORY_1,
                       {"status": "approved", "message": "Approved.", "story": EDITED_1}),
        lambda: t.add("human_decision", 0.05, agent="code_analysis", gate="story", confirmed=True,
                      payload={"comment": "Added the empty-page case.", "edited_story": EDITED_1}),
        lambda: t.model("code_analysis", 15600, 120,
                        text="The story is approved, with the empty-page case added."),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=6400)
    t.agent("architecture", 19, [
        lambda: t.model("architecture", 8400, 310),
        lambda: t.tool("architecture", "read_file", {"path": "docs/architecture.md"},
                       {"status": "success", "lines": 88}),
        lambda: t.model("architecture", 11200, 260, text=(
            "No architecture change: paging is local to one router and adds no dependency. "
            "No decision record needed.")),
    ])
    t.add("agent_start", 0.1, agent="build_and_verify")
    # Round 1: the paging test fails on the last page.
    t.agent("coding", 64, [
        lambda: t.model("coding", 12400, 1350),
        lambda: t.tool("coding", "edit_file", {"path": ROUTER, **EDIT},
                       {"status": "success", "path": "app/routers/appointments.py"}),
        lambda: t.tool("coding", "edit_file", {"path": "app/schemas.py", "old": "...", "new": "..."},
                       {"status": "success", "path": "app/schemas.py"}),
        lambda: t.tool("coding", "run_tests", {}, _tests("passed", 18, 0), seconds=6.4),
        lambda: t.model("coding", 16900, 600, text=(
            "Added limit and offset to list_appointments and an AppointmentPage schema. "
            "All 18 tests pass.")),
    ])
    t.agent("testing", 52, [
        lambda: t.model("testing", 13100, 1580),
        lambda: t.tool("testing", "create_file", {"path": PAGING_TEST, "content": "..."},
                       {"status": "success", "path": "tests/test_appointments_paging.py"}),
        lambda: t.tool("testing", "run_tests", {}, _tests(
            "failed", 22, 1, [("tests/test_appointments_paging.py::test_offset_past_end_is_empty",
                               "AssertionError: assert 422 == 200")]), seconds=7.0),
        lambda: t.model("testing", 15800, 420, text=(
            "Added tests/test_appointments_paging.py with 4 tests. One fails: an offset past the end "
            "answers 422 instead of an empty page.")),
    ])
    t.agent("code_review", 41, [
        lambda: t.model("code_review", 18200, 640, model=FLASH),
        lambda: t.tool("code_review", "show_changes", {}, {
            "status": "success", "branch": "agent/appointments-paging",
            "new_files": ["tests/test_appointments_paging.py"],
            "files": ["app/routers/appointments.py", "app/schemas.py", "tests/test_appointments_paging.py"],
            "stat": " 3 files changed, 31 insertions(+), 3 deletions(-)", "diff": DIFF_1,
            "truncated": False}),
        lambda: t.tool("code_review", "request_changes",
                       {"reason": "An offset past the end must return an empty page, not 422."},
                       {"status": "changes_requested"}),
        lambda: t.model("code_review", 19400, 180, model=FLASH, text=(
            "Changes requested: an offset past the end must return an empty page, as the story says.")),
    ])
    # Round 2: fixed.
    t.agent("coding", 38, [
        lambda: t.model("coding", 21500, 720),
        lambda: t.tool("coding", "edit_file", {"path": ROUTER, **EDIT},
                       {"status": "success", "path": "app/routers/appointments.py"}),
        lambda: t.tool("coding", "run_tests", {}, _tests("passed", 22, 0), seconds=6.9),
    ])
    t.agent("testing", 22, [
        lambda: t.model("testing", 17600, 300),
        lambda: t.tool("testing", "run_tests", {}, _tests("passed", 22, 0), seconds=6.8),
    ])
    t.agent("code_review", 47, [
        lambda: t.model("code_review", 23900, 520, model=FLASH),
        lambda: t.tool("code_review", "show_changes", {}, {
            "status": "success", "branch": "agent/appointments-paging",
            "new_files": ["tests/test_appointments_paging.py", "docs/stories/s-demo0001.md"],
            "files": ["app/routers/appointments.py", "app/schemas.py", "tests/test_appointments_paging.py",
                      "docs/stories/s-demo0001.md"],
            "stat": " 4 files changed, 52 insertions(+), 3 deletions(-)", "diff": DIFF_1,
            "truncated": False}),
        lambda: t.tool("code_review", "approve_changes", {"summary": "Paging matches every criterion."},
                       {"status": "approved", "tests": _tests("passed", 22, 0)["tests"]}, seconds=7.2),
        lambda: t.tool("code_review", "commit_and_open_pr",
                       {"title": "Page GET /appointments with limit and offset",
                        "body": "Implements the approved story s-demo0001."},
                       {"error": "This tool call requires confirmation, please approve or reject."}),
    ])
    t.add("agent_end", 0.1, agent="build_and_verify", duration_ms=270000)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=300000)
    t.add("run_end", 0.1, invocation="e-8a02")
    # The human approves the PR.
    t.add("run_start", 95, invocation="e-9b13", task="")
    t.add("agent_start", 0.1, agent="dev_team")
    t.add("agent_start", 0.1, agent="build_and_verify")
    t.agent("code_review", 9, [
        lambda: t.tool("code_review", "commit_and_open_pr",
                       {"title": "Page GET /appointments with limit and offset",
                        "body": "Implements the approved story s-demo0001."},
                       {"status": "success", "branch": "agent/appointments-paging",
                        "pr_url": f"https://github.com/{REPO}/pull/14"}, seconds=4.8),
        lambda: t.add("human_decision", 0.05, agent="code_review", gate="pr", confirmed=True,
                      payload={"comment": "", "edited_story": ""}),
        lambda: t.model("code_review", 24800, 90, model=FLASH,
                        text=f"Pull request opened: https://github.com/{REPO}/pull/14"),
    ])
    t.add("agent_end", 0.1, agent="build_and_verify", duration_ms=9300)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=9500)
    t.add("run_end", 0.1, invocation="e-9b13")
    return t


STORY_2A = {
    "user_story": "As a vet, I want to cancel an appointment, so that the slot frees up.",
    "acceptance_criteria": ["Given an appointment, when I DELETE /appointments/{id}, then it is removed"],
    "out_of_scope": "Notifications",
}
STORY_2B = {
    "user_story": "As a vet, I want to cancel an appointment with a reason, so that the slot frees up "
                  "and the clinic keeps a record of why.",
    "acceptance_criteria": [
        "Given a booked appointment, when I POST /appointments/{id}/cancel with a reason, then its status "
        "becomes cancelled and the reason is stored",
        "Given a cancelled appointment, when I cancel it again, then the API answers 409",
        "Given an unknown id, when I cancel it, then the API answers 404",
    ],
    "out_of_scope": "Notifications to the owner; deleting appointment rows",
}


def story_gate_run(start: datetime) -> Trail:
    """Version 1 sent back with a comment; version 2 waiting for a human."""
    t = Trail("s-demo0002", start)
    t.add("run_start", 0, invocation="e-1c20", task="Let vets cancel an appointment.")
    t.add("agent_start", 0.1, agent="dev_team")
    t.agent("orchestrator", 18, [
        lambda: t.model("orchestrator", 5900, 350),
        lambda: t.tool("orchestrator", "create_branch", {"name": "agent/cancel-appointment"},
                       {"status": "success", "branch": "agent/cancel-appointment"}),
    ])
    t.add("agent_start", 0.1, agent="define_story")
    t.agent("code_analysis", 39, [
        lambda: t.model("code_analysis", 10200, 610),
        lambda: t.tool("code_analysis", "search_code", {"query": "appointments"},
                       {"status": "success", "matches": 9}),
        lambda: t.tool("code_analysis", "submit_story", STORY_2A,
                       {"status": "pending", "message": "Waiting for a human to review the story."}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=39200)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=58000)
    t.add("run_end", 0.1, invocation="e-1c20")
    t.add("run_start", 180, invocation="e-2d31", task="")
    t.add("agent_start", 0.1, agent="dev_team")
    t.add("agent_start", 0.1, agent="define_story")
    t.agent("code_analysis", 44, [
        lambda: t.tool("code_analysis", "submit_story", STORY_2A,
                       {"status": "changes_requested", "message": "Sent back."}),
        lambda: t.add("human_decision", 0.05, agent="code_analysis", gate="story", confirmed=False,
                      payload={"comment": "Keep the row: mark it cancelled with a reason, and say what "
                                          "happens when it is cancelled twice.", "edited_story": ""}),
        lambda: t.model("code_analysis", 14100, 880, text=(
            "Revising the story: keep the row, mark it cancelled with a reason, and answer 409 "
            "when it is cancelled twice.")),
        lambda: t.tool("code_analysis", "read_file", {"path": "app/models.py"},
                       {"status": "success", "lines": 64}),
        lambda: t.tool("code_analysis", "submit_story", STORY_2B,
                       {"status": "pending", "message": "Waiting for a human to review the story."}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=44500)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=44900)
    t.add("run_end", 0.1, invocation="e-2d31")
    return t


def pr_gate_run(start: datetime) -> Trail:
    """Everything done, Code Review approved, waiting for a human at the PR gate."""
    t = Trail("s-demo0003", start)
    t.add("run_start", 0, invocation="e-3e40", task="The pets list should sort by name, case-insensitive.")
    t.add("agent_start", 0.1, agent="dev_team")
    t.agent("orchestrator", 15, [lambda: t.model(
        "orchestrator", 5400, 300,
        text="Plan: sort GET /pets by lower(name). Branch agent/pets-sort-by-name created.")])
    t.add("agent_start", 0.1, agent="define_story")
    story = {"user_story": "As a receptionist, I want pets listed by name regardless of case, so that I "
                           "find a pet quickly.",
             "acceptance_criteria": ["Given pets 'bella', 'Alfie' and 'Coco', when I GET /pets, then they "
                                     "come back as Alfie, bella, Coco"],
             "out_of_scope": "Sorting by other fields"}
    t.agent("code_analysis", 31, [
        lambda: t.model("code_analysis", 9100, 470),
        lambda: t.tool("code_analysis", "submit_story", story,
                       {"status": "pending", "message": "Waiting for a human to review the story."}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=31000)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=47000)
    t.add("run_end", 0.1, invocation="e-3e40")
    t.add("run_start", 60, invocation="e-4f51", task="")
    t.add("agent_start", 0.1, agent="dev_team")
    t.add("agent_start", 0.1, agent="define_story")
    t.agent("code_analysis", 4, [
        lambda: t.tool("code_analysis", "submit_story", story, APPROVED),
        lambda: t.add("human_decision", 0.05, agent="code_analysis", gate="story", confirmed=True,
                      payload={"comment": "", "edited_story": ""}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=4100)
    t.agent("architecture", 12, [lambda: t.model("architecture", 7800, 140)])
    t.add("agent_start", 0.1, agent="build_and_verify")
    t.agent("coding", 33, [
        lambda: t.model("coding", 11800, 520),
        lambda: t.tool("coding", "edit_file", {"path": "app/routers/pets.py", "old": "...", "new": "..."},
                       {"status": "success", "path": "app/routers/pets.py"}),
        lambda: t.tool("coding", "run_tests", {}, _tests("passed", 18, 0)),
    ])
    t.agent("testing", 29, [
        lambda: t.model("testing", 12300, 690),
        lambda: t.tool("testing", "create_file", {"path": "tests/test_pets_sorting.py", "content": "..."},
                       {"status": "success", "path": "tests/test_pets_sorting.py"}),
        lambda: t.tool("testing", "run_tests", {}, _tests("passed", 19, 0)),
    ])
    t.agent("code_review", 36, [
        lambda: t.model("code_review", 16100, 410, model=FLASH, text=(
            "The diff sorts by lower(name) and adds a test for mixed case. Tests pass: 19 of 19. "
            "Approving, then asking a human to open the PR.")),
        lambda: t.tool("code_review", "show_changes", {}, {
            "status": "success", "branch": "agent/pets-sort-by-name",
            "new_files": ["tests/test_pets_sorting.py", "docs/stories/s-demo0003.md"],
            "files": ["app/routers/pets.py", "tests/test_pets_sorting.py", "docs/stories/s-demo0003.md"],
            "stat": " 3 files changed, 24 insertions(+), 1 deletion(-)",
            "diff": "diff --git a/app/routers/pets.py b/app/routers/pets.py\n--- a/app/routers/pets.py\n"
                    "+++ b/app/routers/pets.py\n@@ -9,3 +9,3 @@\n-    return db.query(PetRow).all()\n"
                    "+    return db.query(PetRow).order_by(func.lower(PetRow.name)).all()\n",
            "truncated": False}),
        lambda: t.tool("code_review", "approve_changes", {"summary": "Sorted case-insensitively, tested."},
                       {"status": "approved"}, seconds=6.5),
        lambda: t.tool("code_review", "commit_and_open_pr",
                       {"title": "Sort the pets list by name, ignoring case",
                        "body": "Implements story s-demo0003.\n\n- order_by lower(name)\n- new test file"},
                       {"error": "This tool call requires confirmation, please approve or reject."}),
    ])
    t.add("agent_end", 0.1, agent="build_and_verify", duration_ms=101000)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=118000)
    t.add("run_end", 0.1, invocation="e-4f51")
    return t


def failed_run(start: datetime) -> Trail:
    """A model error ends the run during Coding. One older trail's tokens are masked."""
    t = Trail("s-demo0004", start, legacy=True)
    t.add("run_start", 0, invocation="e-5a60", task="Add an owner phone number to the pet record.")
    t.add("agent_start", 0.1, agent="dev_team")
    t.agent("orchestrator", 14, [
        lambda: t.add("model_call", 4, agent="orchestrator", model=LITE, prompt_tokens="***",
                      output_tokens="***", total_tokens="***"),
    ])
    t.add("agent_start", 0.1, agent="define_story")
    story = {"user_story": "As a receptionist, I want to store an owner's phone number, so that I can call "
                           "them about their pet.",
             "acceptance_criteria": ["Given a pet, when I PATCH its owner_phone, then GET returns it"],
             "out_of_scope": "SMS"}
    t.agent("code_analysis", 30, [
        lambda: t.model("code_analysis", 8800, 450),
        lambda: t.tool("code_analysis", "submit_story", story, {"status": "pending", "message": "Waiting."}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=30000)
    t.add("agent_end", 0.1, agent="dev_team", duration_ms=45000)
    t.add("run_end", 0.1, invocation="e-5a60")
    t.add("run_start", 120, invocation="e-6b71", task="")
    t.add("agent_start", 0.1, agent="dev_team")
    t.add("agent_start", 0.1, agent="define_story")
    t.agent("code_analysis", 3, [
        lambda: t.tool("code_analysis", "submit_story", story, APPROVED),
        lambda: t.add("human_decision", 0.05, agent="code_analysis", gate="story", confirmed=True,
                      payload={"comment": "", "edited_story": ""}),
    ])
    t.add("agent_end", 0.1, agent="define_story", duration_ms=3000)
    t.agent("architecture", 10, [lambda: t.model("architecture", 7200, 200)])
    t.add("agent_start", 0.1, agent="build_and_verify")
    t.add("agent_start", 0.1, agent="coding")
    t.model("coding", 11500, 640)
    t.tool("coding", "edit_file", {"path": "app/models.py", "old": "...", "new": "..."},
           {"status": "error", "message": "old text not found in app/models.py"})
    t.add("model_error", 31, agent="coding",
          error=OVERLOADED)
    t.add("agent_error", 0.1, agent="coding",
          error=OVERLOADED)
    t.add("run_error", 0.1, error=OVERLOADED)
    return t


def decisions(now: datetime) -> list[Decision]:
    """Feedback-store rows matching the trails, plus older ones so the table has history.

    run_id is the ADK invocation id of the run that answered the gate, as gates.py stores
    it: each one below is the invocation of a run_start in the trails above, so the console
    maps it to its session (feedback_view.sessions_by_invocation). e-0a01 and e-0a02 are
    older than any kept trail, so the console shows them without a run link, as it would
    for a deleted trail."""
    def at(delta: timedelta) -> str:
        return (now - delta).isoformat()
    models = {"team": LITE, "review": "gemini-3.5-flash"}
    return [
        Decision(REPO, "story", "approved", "Fine as proposed.", "USER STORY: As a clerk, I want ...",
                 "e-0a01", models, created_at=at(timedelta(days=5, hours=2))),
        Decision(REPO, "pr", "rejected", "Not now: the release is frozen.", "", "e-0a02", models,
                 created_at=at(timedelta(days=4, hours=6))),
        Decision(REPO, "story", "approved", "Added the empty-page case.", EDITED_1, "e-8a02", models,
                 created_at=at(timedelta(days=2, hours=3))),
        Decision(REPO, "pr", "approved", "", EDITED_1, "e-9b13", models,
                 created_at=at(timedelta(days=2, hours=2))),
        Decision(REPO, "story", "approved", "", "USER STORY: As a receptionist, I want to store ...",
                 "e-6b71",
                 models, created_at=at(timedelta(days=1, hours=1))),
        Decision(REPO, "story", "changes_requested",
                 "Keep the row: mark it cancelled with a reason, and say what happens when it is "
                 "cancelled twice.",
                 "USER STORY: As a vet, I want to cancel an appointment ...", "e-2d31", models,
                 created_at=at(timedelta(hours=1, minutes=10))),
        Decision(REPO, "story", "approved", "", "USER STORY: As a receptionist, I want pets listed ...",
                 "e-4f51", models, created_at=at(timedelta(minutes=40))),
    ]


def build(folder: str | Path, now: datetime | None = None) -> dict:
    """Write the demo trails to <folder>/runs and the store to <folder>/feedback.db.

    Returns:
        {"audit_dir": ..., "feedback_db": ..., "runs": [session ids]}. An existing store
        is replaced, so running it twice gives the same data.
    """
    now = now or datetime.now(UTC)
    root = Path(folder)
    runs_dir = root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    trails = [finished_run(now - timedelta(days=2, hours=2, minutes=10)),
              story_gate_run(now - timedelta(hours=1, minutes=16)),
              pr_gate_run(now - timedelta(minutes=48)),
              failed_run(now - timedelta(days=1, hours=1, minutes=5))]
    for trail in trails:
        trail.write(runs_dir)
    db = root / "feedback.db"
    for suffix in ("", "-wal", "-shm"):
        Path(f"{db}{suffix}").unlink(missing_ok=True)
    store = SqliteFeedbackStore(db)
    for d in decisions(now):
        store.record(d)
    return {"audit_dir": str(runs_dir), "feedback_db": str(db), "runs": [t.session for t in trails]}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python -m console.demo_data <folder>", file=sys.stderr)
        return 2
    out = build(argv[0])
    print(f"Wrote {len(out['runs'])} runs to {out['audit_dir']} and the feedback store {out['feedback_db']}.")
    print(f"Serve them with: AUDIT_DIR={out['audit_dir']} FEEDBACK_DB={out['feedback_db']} "
          "uvicorn console.server:app --port 8090")
    return 0


if __name__ == "__main__":
    sys.exit(main())
