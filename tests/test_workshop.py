"""一章攻防的编排：烟雾、轮次上限、写前清单拦截、串行规则、作者动作。

全部使用本地替身角色：不装 dsh，不联网，不需要任何密钥。
"""

import json
import tempfile
import unittest
from pathlib import Path

from . import support
from novel_workshop.agents import ACCEPT, ESCALATE, REVISE, FINAL_CONTEXT_LABELS, AgentTeam, ScriptedDrafter, local_team
from novel_workshop.checks import count_chars
from novel_workshop.errors import BackendError, ConfirmationError, IllegalTransition, PreflightError
from novel_workshop.state_machine import AuthorConfirmation, ChapterState
from novel_workshop.workshop import Workshop

HAND_WRITTEN = "\n\n".join([
    "陆青禾上了船。渡伯终于起身撑篙。",
    "船离岸时撞了一下石阶，她伸手去扶船舷，掌心被木刺划开一道口子。",
    "船尾坐着一个背药篓的少年，自称也是上山投师的。",
    "他说，铃响第三声之前必须下船，否则渡伯会把船撑回南岸。",
    "陆青禾捏了捏铜铃，铃没有响。她看了看掌心的血，又看了看越来越远的渡口。",
    "第三声之前，必须下船。她把这句话在心里默念了一遍。",
])


class RecordingDrafter:
    """记下交给主笔的每一个写作任务，其余照常。"""

    name = "记录主笔"

    def __init__(self, inner):
        self.inner = inner
        self.tasks = []

    def draft(self, task):
        self.tasks.append(task)
        return self.inner.draft(task)


def team_with_drafter(drafter, base):
    return AgentTeam(base.backend, drafter, base.attacker, base.defender, base.stylist, base.judge)


class WorkshopSmokeCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.book, self.state, self.ledgers = support.open_sample(self.root / "book")
        self.team = local_team()
        self.workshop = Workshop(self.book, self.team, self.ledgers, self.state)

    def lock(self, number):
        return self.workshop.lock(number, AuthorConfirmation(number, f"锁定第{number}章"))

    def test_one_chapter_attack_defense_without_dsh(self):
        report = self.workshop.run(1)
        # 第 1 轮因禁忌词被打回，第 2 轮修订后没有阻断项
        self.assertEqual([r.verdict.decision for r in report.rounds], [REVISE, ACCEPT])
        self.assertEqual(report.rounds[0].verdict.blocking_issues[0].category, "禁忌词")
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING_REVIEW)
        self.assertEqual(self.state.locked_chapters(), [])  # 编排层绝不锁定
        body = self.book.read_chapter(1).body
        self.assertNotIn("不由得", body)
        self.assertEqual(self.book.read_chapter(1).title, "青溪渡")
        self.assertTrue((self.book.drafts_dir / "001" / "run-1" / "round-01" / "report.json").exists())
        self.assertTrue((self.book.drafts_dir / "001" / "run-1" / "round-02" / "draft.md").exists())
        # 交付时必须打印的两张清单
        checklist = "\n".join(report.checklist)
        for fragment in ("人工核对清单", "连贯性", "信息层次", "锁定后将写入账本", "--confirm 锁定第1章"):
            self.assertIn(fragment, checklist)
        self.assertTrue(report.preflight[0].startswith("【写前清单】第 1 章"))
        self.assertIn("动笔前最后上下文", "".join(report.preflight))
        # 报告可序列化，摘要值与章文件一致
        payload = json.loads(json.dumps(report.to_dict(), ensure_ascii=False))
        self.assertEqual(payload["sha256"], self.book.chapter_sha256(1))
        self.assertEqual(payload["verdict"], ACCEPT)

    def test_round_cap_escalates_with_open_issues(self):
        leaky = "陆青禾走上跳板。" * 20 + "她听见有人提起试炼铃。"
        workshop = Workshop(self.book, team_with_drafter(ScriptedDrafter([leaky]), self.team), self.ledgers, self.state)
        report = workshop.run(1, max_rounds=3)
        self.assertEqual(len(report.rounds), 3)  # 到上限即停，不会无限循环
        self.assertEqual([r.verdict.decision for r in report.rounds], [REVISE, REVISE, ESCALATE])
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING_REVIEW)
        self.assertTrue(any(i.category == "信息越权" and i.is_blocking for i in report.open_issues))
        self.assertTrue(any(line.startswith("  - [阻断]") for line in report.checklist))
        with self.assertRaises(ConfirmationError):
            workshop.lock(1, AuthorConfirmation(1, "锁定第1章"))
        result = workshop.lock(1, AuthorConfirmation(1, "锁定第1章"), accept_issues=True)
        self.assertEqual(result.accepted_issues, 1)
        self.assertEqual(self.state.state_of(1), ChapterState.LOCKED)

    def test_preflight_aborts_before_touching_state(self):
        self.workshop.run(1)
        self.lock(1)
        path = self.book.outline_path(2)
        path.write_text(
            path.read_text(encoding="utf-8").replace("出场人物：陆青禾、渡伯、周砚", "出场人物：陆青禾、渡伯、周砚、陌生人"),
            encoding="utf-8",
        )
        with self.assertRaises(PreflightError) as caught:
            self.workshop.run(2)
        self.assertIn("陌生人", str(caught.exception))
        self.assertEqual(self.state.state_of(2), ChapterState.PENDING)
        self.assertFalse(self.book.chapter_path(2).exists())

    def test_serial_rule_and_explicit_exception(self):
        with self.assertRaises(IllegalTransition) as caught:
            self.workshop.run(2)
        self.assertIn("上一章", str(caught.exception))
        self.assertEqual(self.state.state_of(2), ChapterState.PENDING)
        recorder = RecordingDrafter(self.team.drafter)
        Workshop(self.book, team_with_drafter(recorder, self.team), self.ledgers, self.state).run(2, allow_previous_unlocked=True)
        self.assertEqual(self.state.state_of(2), ChapterState.PENDING_REVIEW)
        self.assertFalse(recorder.tasks[0].previous_locked)
        self.assertIn("非默认参数", recorder.tasks[0].render_context())
        self.assertTrue(any("非默认参数" in row["说明"] for row in self.ledgers.rows("decisions", "决策")))

    def test_one_chapter_in_flight_at_a_time(self):
        self.workshop.run(1)
        self.workshop.send_back(1, "再改改")
        with self.assertRaises(IllegalTransition):
            self.workshop.run(2, allow_previous_unlocked=True)

    def test_context_ends_with_prose_not_tables(self):
        self.workshop.run(1)
        self.lock(1)
        recorder = RecordingDrafter(self.team.drafter)
        Workshop(self.book, team_with_drafter(recorder, self.team), self.ledgers, self.state).run(2)
        task = recorder.tasks[0]
        labels = [label for label, _ in task.context_parts()]
        self.assertEqual(tuple(labels[-2:]), FINAL_CONTEXT_LABELS)  # 最后两项固定：文风范例、上一章结尾原文
        self.assertTrue(task.style_sample.startswith("雨停在四更天"))
        self.assertEqual(task.previous_ending.strip(), self.book.read_chapter(1).body.strip())
        self.assertTrue(task.previous_locked)
        self.assertIn("陆青禾：上次出场在第 1 章", task.render_context())
        self.assertTrue(task.skill_text.startswith("# 仙侠"))
        self.assertEqual((task.round_index, task.max_rounds, task.min_chars), (1, 2, 150))

    def test_empty_draft_leaves_chapter_in_progress(self):
        class Empty:
            name = "空稿主笔"

            def draft(self, task):
                return "   "

        workshop = Workshop(self.book, team_with_drafter(Empty(), self.team), self.ledgers, self.state)
        with self.assertRaises(BackendError):
            workshop.run(1)
        self.assertEqual(self.state.state_of(1), ChapterState.IN_PROGRESS)
        self.assertFalse(self.book.chapter_path(1).exists())


class AuthorActionsCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.book, self.state, self.ledgers = support.open_sample(self.root / "book")
        self.workshop = Workshop(self.book, local_team(), self.ledgers, self.state)

    def lock(self, number, **kwargs):
        return self.workshop.lock(number, AuthorConfirmation(number, f"锁定第{number}章"), **kwargs)

    def decisions(self):
        return self.ledgers.rows("decisions", "决策")

    def test_lock_posts_to_ledgers_once(self):
        self.workshop.run(1)
        with self.assertRaises(ConfirmationError):
            self.workshop.lock(1, None)
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING_REVIEW)
        result = self.lock(1)
        self.assertEqual(self.state.state_of(1), ChapterState.LOCKED)
        self.assertEqual(self.ledgers.rows("timeline", "时间线")[0]["章"], "1")
        self.assertEqual(self.ledgers.rows("foreshadows", "伏笔")[0]["编号"], "F-001")
        self.assertEqual(self.ledgers.rows("props", "资源")[0]["数量"], "9")
        summary = self.ledgers.rows("summaries", "目录")[0]
        self.assertEqual((summary["状态"], summary["字数"]), ("已锁定", str(result.chars)))
        self.assertEqual(result.chars, count_chars(self.book.read_chapter(1).body, "visible"))
        self.assertEqual([row["决策"] for row in self.decisions()], ["锁定本章"])
        with self.assertRaises(IllegalTransition):
            self.workshop.run(1)
        with self.assertRaises(IllegalTransition):
            self.lock(1)

    def test_edits_after_review_need_explicit_acceptance(self):
        self.workshop.run(1)
        path = self.book.chapter_path(1)
        path.write_text(path.read_text(encoding="utf-8").replace("青溪渡的跳板", "青溪渡的旧跳板"), encoding="utf-8")
        with self.assertRaises(ConfirmationError):
            self.lock(1)
        self.assertTrue(self.workshop.review_view(1)["edited_after_review"])
        result = self.lock(1, accept_edits=True)
        self.assertTrue(result.edited_after_review)
        self.assertTrue(any("待审后有改动" in row["说明"] for row in self.decisions()))

        self.workshop.run(2)
        path = self.book.chapter_path(2)
        path.write_text(path.read_text(encoding="utf-8").replace("渡船离岸", "渡船顿时离岸"), encoding="utf-8")
        with self.assertRaises(ConfirmationError):
            self.lock(2, accept_edits=True)  # 改动引入了禁忌词：机械复核不过
        result = self.lock(2, accept_edits=True, accept_issues=True)
        self.assertTrue(any(i.category == "禁忌词" for i in result.rechecked))
        self.assertTrue(any("接受" in row["说明"] for row in self.decisions()))

    def test_send_back_feeds_reason_into_next_round(self):
        self.workshop.run(1)
        with self.assertRaises(IllegalTransition):
            self.workshop.withdraw(1, "待审的章不能直接撤回")
        self.workshop.send_back(1, "渡伯的话太少")
        self.assertEqual(self.state.state_of(1), ChapterState.IN_PROGRESS)
        recorder = RecordingDrafter(local_team().drafter)
        Workshop(self.book, team_with_drafter(recorder, local_team()), self.ledgers, self.state).run(1)
        self.assertIn("渡伯的话太少", recorder.tasks[0].author_note)
        self.assertEqual([h["action"] for h in self.state.history], ["start", "submit", "send_back", "resume", "submit"])
        self.assertTrue((self.book.drafts_dir / "001" / "run-2" / "round-01" / "draft.md").exists())
        self.assertEqual(self.state.record(1).title, "青溪渡")
        self.workshop.send_back(1, "还是不对")
        self.workshop.withdraw(1, "换个写法")
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING)

    def test_submit_existing_hand_written_chapter(self):
        self.workshop.run(1)
        self.lock(1)
        self.workshop.run(2)
        self.lock(2)
        self.book.write_chapter(3, "上山", "陆青禾跳上浅滩。")
        report = self.workshop.submit_existing(3)  # 待写的章直接提交：start 之后一轮攻防
        self.assertEqual([h["action"] for h in self.state.history][-2:], ["start", "submit"])
        self.assertEqual(report.verdict.decision, ESCALATE)  # 字数不足是阻断项：带清单进入待审
        self.assertTrue(any(i.category == "字数" for i in report.verdict.blocking_issues))
        self.book.write_chapter(3, "上山", HAND_WRITTEN)
        self.workshop.send_back(3, "补足字数")
        report = self.workshop.submit_existing(3)
        self.assertEqual(report.verdict.decision, ACCEPT)
        self.assertEqual(report.title, "上山")

    def test_unlock_reports_later_locked_chapters(self):
        self.workshop.run(1)
        self.lock(1)
        self.workshop.run(2)
        self.lock(2)
        with self.assertRaises(ConfirmationError):
            self.workshop.unlock(1, AuthorConfirmation(1, "解锁第1章"), "")
        later = self.workshop.unlock(1, AuthorConfirmation(1, "解锁第1章"), "发现硬伤")
        self.assertEqual(later, [2])
        self.assertEqual(self.state.state_of(1), ChapterState.IN_PROGRESS)
        self.assertTrue(any("第 2 章仍是锁定状态" in row["说明"] for row in self.decisions()))
        # 解锁不回滚账本；修订后由作者重新提交、重新锁定
        self.book.write_chapter(1, "青溪渡", HAND_WRITTEN)
        self.assertEqual(self.workshop.submit_existing(1).verdict.decision, ACCEPT)

    def test_export_contains_only_locked_chapters_in_order(self):
        self.assertEqual(self.workshop.export_locked(), "")
        self.workshop.run(1)
        self.lock(1)
        self.workshop.run(2)
        text = self.workshop.export_locked()
        self.assertTrue(text.startswith("第1章 青溪渡\n"))
        self.assertNotIn("第2章", text)

    def test_next_hint(self):
        self.assertIn("下一章：第 1 章", self.workshop.next_hint())
        self.workshop.run(1)
        self.assertIn("第 1 章待审", self.workshop.next_hint())
        self.lock(1)
        self.workshop.run(2)
        self.assertIn("第 2 章待审", self.workshop.next_hint())
        self.lock(2)
        self.workshop.run(3)
        self.assertIn("第 3 章待审", self.workshop.next_hint())
        self.lock(3)
        self.assertIn("都已处理", self.workshop.next_hint())


if __name__ == "__main__":
    unittest.main()
