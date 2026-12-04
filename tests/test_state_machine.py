"""章节状态机：合法跳转、串行规则、作者确认。"""

import json
import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401  (把 src 放进 sys.path)
from novel_workshop.errors import BookError, ConfirmationError, IllegalTransition
from novel_workshop.state_machine import AuthorConfirmation, BookState, ChapterState, confirmation_phrase


class StateMachineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = BookState.load(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def reviewed(self, chapter, issues=None):
        self.state.start(chapter, title=f"第{chapter}章稿")
        self.state.submit_for_review(chapter, sha256=f"sha{chapter}", round_index=1, issues=issues or [])

    def test_happy_path(self):
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING)
        self.state.start(1)
        self.assertEqual(self.state.state_of(1), ChapterState.IN_PROGRESS)
        self.state.submit_for_review(1, sha256="abc", round_index=2)
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING_REVIEW)
        self.assertEqual(self.state.record(1).reviewed_sha256, "abc")
        self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="abc")
        self.assertEqual(self.state.state_of(1), ChapterState.LOCKED)
        self.assertEqual(self.state.locked_chapters(), [1])

    def test_illegal_transitions(self):
        with self.assertRaises(IllegalTransition):
            self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="")
        with self.assertRaises(IllegalTransition):
            self.state.submit_for_review(1, sha256="x", round_index=1)
        self.state.start(1)
        with self.assertRaises(IllegalTransition):
            self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="x")
        with self.assertRaises(IllegalTransition):
            self.state.start(1)  # 已在写作中：不能作为新章再次开工
        self.state.withdraw(1, "重写")
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING)
        self.state.start(1)
        self.state.submit_for_review(1, sha256="x", round_index=1)
        self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="x")
        with self.assertRaises(IllegalTransition):
            self.state.start(1)
        with self.assertRaises(IllegalTransition):
            self.state.send_back(1, "改一下")
        with self.assertRaises(IllegalTransition):
            self.state.submit_for_review(1, sha256="y", round_index=1)

    def test_lock_requires_matching_confirmation(self):
        self.reviewed(1)
        with self.assertRaises(ConfirmationError):
            self.state.lock(1, None, current_sha256="sha1")
        with self.assertRaises(ConfirmationError):
            self.state.lock(1, AuthorConfirmation(2, "锁定第2章"), current_sha256="sha1")
        with self.assertRaises(ConfirmationError):
            self.state.lock(1, AuthorConfirmation(1, "锁定"), current_sha256="sha1")
        self.state.lock(1, AuthorConfirmation(1, confirmation_phrase("lock", 1)), current_sha256="sha1")

    def test_one_phrase_cannot_lock_two_chapters(self):
        self.reviewed(1)
        self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha1")
        self.state.start(2)
        self.state.submit_for_review(2, sha256="sha2", round_index=1)
        with self.assertRaises(ConfirmationError):
            self.state.lock(2, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha2")
        self.state.lock(2, AuthorConfirmation(2, "锁定第2章"), current_sha256="sha2")

    def test_lock_detects_edited_text(self):
        self.reviewed(1)
        with self.assertRaises(ConfirmationError):
            self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="changed")
        result = self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="changed", accept_edits=True)
        self.assertTrue(result["edited_after_review"])
        self.assertEqual(self.state.state_of(1), ChapterState.LOCKED)
        self.assertIn("正文在待审后有改动", self.state.history[-1]["note"])

    def test_lock_with_open_blocking_issues_needs_explicit_acceptance(self):
        from novel_workshop.issues import BLOCKING, Issue

        issues = [Issue("信息越权", BLOCKING, "越权"), Issue("数字", "warning", "未登记")]
        self.reviewed(1, issues)
        with self.assertRaises(ConfirmationError):
            self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha1")
        result = self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha1", accept_issues=True)
        self.assertEqual(result["accepted_issues"], 1)
        record = self.state.record(1)
        self.assertEqual(len(record.accepted_issues), 1)
        self.assertEqual([i["severity"] for i in record.open_issues], ["warning"])

    def test_serial_rule(self):
        ok, reason = self.state.can_start(2)
        self.assertFalse(ok)
        self.assertIn("上一章", reason)
        ok, reason = self.state.can_start(2, allow_unlocked_previous=True)
        self.assertTrue(ok)
        self.state.start(2, allow_unlocked_previous=True)
        self.assertIn("非默认参数", self.state.history[-1]["note"])

    def test_only_one_chapter_in_flight(self):
        self.state.start(1)
        self.state.submit_for_review(1, sha256="a", round_index=1)
        self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="a")
        self.state.start(2)
        self.state.submit_for_review(2, sha256="b", round_index=1)
        ok, reason = self.state.can_start(3)
        self.assertFalse(ok)
        self.assertIn("上一章", reason)

    def test_author_actions_need_reasons(self):
        self.reviewed(1)
        with self.assertRaises(ConfirmationError):
            self.state.send_back(1, "   ")
        self.state.send_back(1, "节奏太慢")
        self.assertEqual(self.state.send_back_reason(1), "节奏太慢")
        self.assertEqual(self.state.state_of(1), ChapterState.IN_PROGRESS)
        with self.assertRaises(ConfirmationError):
            self.state.withdraw(1, "")
        self.state.withdraw(1, "换一个写法")
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING)
        self.assertEqual(self.state.record(1).reviewed_sha256, "")

    def test_unlock_needs_confirmation_and_reason(self):
        self.reviewed(1)
        self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha1")
        with self.assertRaises(ConfirmationError):
            self.state.unlock(1, AuthorConfirmation(1, "锁定第1章"), "发现硬伤")
        with self.assertRaises(ConfirmationError):
            self.state.unlock(1, AuthorConfirmation(1, "解锁第1章"), "")
        self.state.unlock(1, AuthorConfirmation(1, confirmation_phrase("unlock", 1)), "发现硬伤")
        self.assertEqual(self.state.state_of(1), ChapterState.IN_PROGRESS)
        self.assertIn("发现硬伤", self.state.send_back_reason(1))

    def test_orchestrator_cannot_perform_author_actions(self):
        self.reviewed(1)
        with self.assertRaises(IllegalTransition):
            self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha1", actor="workshop")
        with self.assertRaises(IllegalTransition):
            self.state.send_back(1, "理由", actor="workshop")

    def test_persistence_and_corruption(self):
        self.reviewed(1)
        self.state.lock(1, AuthorConfirmation(1, "锁定第1章"), current_sha256="sha1")
        reloaded = BookState.load(Path(self.tmp.name))
        self.assertEqual(reloaded.state_of(1), ChapterState.LOCKED)
        self.assertEqual(reloaded.record(1).title, "第1章稿")
        self.assertEqual(len(reloaded.history), 3)
        self.assertEqual(reloaded.history[-1]["action"], "lock")
        self.state.path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(BookError):
            BookState.load(Path(self.tmp.name))

    def test_resume_and_begin_run(self):
        self.state.start(1)
        self.state.note_resume(1)
        self.assertEqual(self.state.history[-1]["action"], "resume")
        self.assertEqual(self.state.begin_run(1), 1)
        self.assertEqual(self.state.begin_run(1), 2)
        with self.assertRaises(IllegalTransition):
            self.state.note_resume(5)

    def test_state_file_is_utf8_json(self):
        self.state.start(1)
        data = json.loads(self.state.path.read_text(encoding="utf-8"))
        self.assertEqual(data["chapters"]["1"]["state"], "in_progress")
        self.assertEqual(data["version"], 1)


if __name__ == "__main__":
    unittest.main()
