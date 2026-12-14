"""Tests for the approved-story file, docs/stories/<session_id>.md in the target repo.

The formatting lives in mvp/dev_team/gate_logic.py and is tested with nothing installed,
loaded from its path like test_gate_logic.py does. The write itself happens in
gates.submit_story, which needs ADK; those tests skip cleanly when it is missing (CI) and
run in the Docker image.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib
import importlib.util
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

MVP = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("gate_logic_story_file",
                                               MVP / "dev_team" / "gate_logic.py")
logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logic)

HAS_ADK = importlib.util.find_spec("google") is not None and \
    importlib.util.find_spec("google.adk") is not None

STORY = "As a clerk, I want paging, so that long lists load fast."
CRITERIA = ["Given 100 rows, When I open the list, Then I see 20", "Given page 2, Then rows 21-40"]
WHEN = datetime(2026, 12, 11, 15, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def story_file(**overrides) -> str:
    fields = {"session_id": "s-1", "run_id": "e-42", "approved_at": WHEN, "edited_story": ""}
    fields.update(overrides)
    story = {"user_story": STORY, "acceptance_criteria": CRITERIA, "out_of_scope": ["the price rules"]}
    return logic.format_story_file(story, **fields)


class StoryFilePath(unittest.TestCase):

    def test_named_after_the_session(self):
        self.assertEqual(logic.story_file_path("abc-123"), "docs/stories/abc-123.md")

    def test_a_session_id_can_never_leave_docs_stories(self):
        for sid in ("../../etc/passwd", "a/b\\c", "..", "", None, "x y"):
            path = logic.story_file_path(sid)
            name = path.removeprefix("docs/stories/")
            self.assertTrue(path.startswith("docs/stories/") and path.endswith(".md"), path)
            self.assertNotIn("/", name, sid)
            self.assertNotIn("\\", name, sid)
            self.assertFalse(name.startswith("."), sid)


class FormatStoryFile(unittest.TestCase):

    def test_holds_story_criteria_scope_time_and_ids(self):
        text = story_file()
        self.assertIn("As a clerk, I want paging", text)
        for criterion in CRITERIA:
            self.assertIn(f"- {criterion}", text)
        self.assertIn("- the price rules", text)
        self.assertIn("- Approved at: 2026-12-11T09:34:05Z", text)  # UTC, not local
        self.assertIn("- Run id: e-42", text)
        self.assertIn("- Session id: s-1", text)
        self.assertIn("- Edited by the human: no", text)
        self.assertNotIn("edited by the human)", text)

    def test_an_edited_story_is_the_story_of_record_and_the_proposal_is_kept(self):
        text = story_file(edited_story="USER STORY: As an admin, I want paging everywhere")
        self.assertIn("- Edited by the human: yes", text)
        edit_at = text.index("## Approved story (edited by the human)")
        proposal_at = text.index("## As proposed by Code Analysis")
        self.assertLess(edit_at, proposal_at)
        self.assertIn("As an admin, I want paging everywhere", text[edit_at:proposal_at])
        self.assertIn("### Acceptance criteria", text[proposal_at:])

    def test_an_edit_with_a_code_fence_stays_inside_its_block(self):
        text = story_file(edited_story="Use ```fmt``` here")
        self.assertIn("~~~~text\nUse ```fmt``` here\n~~~~", text)

    def test_missing_fields_never_raise(self):
        text = logic.format_story_file({"user_story": None}, session_id="s", run_id="r",
                                       approved_at=datetime(2026, 1, 1, tzinfo=UTC))
        self.assertIn("not given", text)
        self.assertIn("- none given", text)
        self.assertIn("- nothing stated", text)


@unittest.skipUnless(HAS_ADK, "google-adk is not installed (runs in the Docker image)")
class SubmitStoryWritesTheFile(unittest.TestCase):
    """gates.submit_story writes the file on approval, and a failed write never breaks it."""

    @classmethod
    def setUpClass(cls):
        if str(MVP) not in sys.path:
            sys.path.insert(0, str(MVP))
        cls.gates = importlib.import_module("dev_team.gates")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        g = self.gates
        self.recorded = []
        for patch in (mock.patch.object(g.tools, "REPO", self.repo),
                      mock.patch.object(g.tools, "_current_branch", return_value="agent/paging"),
                      mock.patch.object(g, "_record", side_effect=self._record)):
            patch.start()
            self.addCleanup(patch.stop)

    def _record(self, *args):
        self.recorded.append(args)
        return True

    def answer(self, confirmed: bool, payload: dict, session_id: str = "sess-1") -> tuple[dict, dict]:
        state: dict = {}
        ctx = SimpleNamespace(
            tool_confirmation=SimpleNamespace(confirmed=confirmed, payload=payload),
            state=state, session=SimpleNamespace(id=session_id), invocation_id="e-7")
        return self.gates.submit_story(STORY, CRITERIA, "the price rules", tool_context=ctx), state

    def test_approval_writes_the_story_into_the_target_repo(self):
        result, state = self.answer(True, {"comment": "", "edited_story": ""})
        self.assertEqual(result["status"], logic.APPROVED)
        self.assertEqual(result["story_file"], {"status": "written", "path": "docs/stories/sess-1.md"})
        text = (self.repo / "docs" / "stories" / "sess-1.md").read_text(encoding="utf-8")
        self.assertIn("As a clerk, I want paging", text)
        self.assertIn("- Run id: e-7", text)
        self.assertIn("- Edited by the human: no", text)
        self.assertEqual(state[logic.STORY_VERDICT], logic.APPROVED)

    def test_an_edited_approval_writes_the_edit(self):
        result, _ = self.answer(True, {"edited_story": "As an admin, I want paging"})
        self.assertEqual(result["story_file"]["status"], "written")
        text = (self.repo / "docs/stories/sess-1.md").read_text(encoding="utf-8")
        self.assertIn("- Edited by the human: yes", text)
        self.assertIn("As an admin, I want paging", text)

    def test_send_back_and_reject_write_nothing(self):
        for payload in ({"comment": "Add sorting too"}, {"comment": ""}):
            result, _ = self.answer(False, payload)
            self.assertNotIn("story_file", result)
        self.assertFalse((self.repo / "docs").exists())

    def test_a_failed_write_is_reported_and_the_story_is_still_approved(self):
        (self.repo / "docs").write_text("a file where the folder should be", encoding="utf-8")
        with self.assertLogs(self.gates.log, "ERROR"):
            result, state = self.answer(True, {})
        self.assertEqual(result["status"], logic.APPROVED)
        self.assertEqual(result["story_file"]["status"], "error")
        self.assertEqual(state["approved_story"], result["story"])
        self.assertEqual(len(self.recorded), 1)

    def test_nothing_is_written_off_an_agent_branch(self):
        with mock.patch.object(self.gates.tools, "_current_branch", return_value="main"):
            result, _ = self.answer(True, {})
        self.assertEqual(result["story_file"]["status"], "skipped")
        self.assertFalse((self.repo / "docs").exists())


if __name__ == "__main__":
    unittest.main()
