"""对照账本的核对：写前清单拦什么、草稿核对报什么、待落账事项是什么。"""

import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401  (把 src 放进 sys.path)
from novel_workshop.audit import audit_draft, digest, last_appearance, plan_changes, post_facts
from novel_workshop.issues import BLOCKING, WARNING
from novel_workshop.ledger import LedgerSet
from novel_workshop.outline import parse_outline

SEVERITY = {"number_check": "warning", "unregistered_place": "warning"}


def restricted(digest_text):
    """只取账本摘录里「受限知识」那一节。"""
    return digest_text.split("【受限知识", 1)[1].split("【", 1)[0]


def outline_for(book_dir, number=2):
    return parse_outline((book_dir / "outline" / "chapters" / f"{number:03d}.md").read_text(encoding="utf-8"), fallback_number=number)


class PlanChangesCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.book_dir = support.copy_sample(self.root / "book")
        self.ledgers = LedgerSet(self.book_dir / "ledger")

    def rewrite(self, number, old, new):
        path = self.book_dir / "outline" / "chapters" / f"{number:03d}.md"
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        return outline_for(self.book_dir, number)

    def blocking_messages(self, outline, number):
        _, issues = plan_changes(outline, number, self.ledgers, SEVERITY)
        return [i.message for i in issues if i.severity == BLOCKING]

    def test_clean_outline_has_no_issues(self):
        facts, issues = plan_changes(outline_for(self.book_dir, 1), 1, self.ledgers, SEVERITY)
        self.assertEqual(issues, [])
        kinds = {(f.ledger, f.kind) for f in facts}
        self.assertIn(("timeline", "新增"), kinds)
        self.assertIn(("foreshadows", "埋设"), kinds)
        self.assertIn(("props", "增减"), kinds)
        self.assertIn(("summaries", "登记"), kinds)
        self.assertIn(("handoff", "新增"), kinds)

    def test_unregistered_or_late_character(self):
        outline = self.rewrite(1, "出场人物：陆青禾、渡伯", "出场人物：陆青禾、渡伯、周砚")
        messages = self.blocking_messages(outline, 1)
        self.assertTrue(any("周砚" in m and "首发章" in m for m in messages))
        outline = self.rewrite(1, "出场人物：陆青禾、渡伯", "出场人物：陆青禾、路人甲")
        self.assertTrue(any("路人甲" in m and "人物志" in m for m in self.blocking_messages(outline, 1)))

    def test_unregistered_place_is_configurable(self):
        outline = self.rewrite(1, "地点：青溪渡", "地点：没登记过的渡口")
        _, issues = plan_changes(outline, 1, self.ledgers, SEVERITY)
        self.assertEqual([i.severity for i in issues if "地名" in i.message], [WARNING])
        _, issues = plan_changes(outline, 1, self.ledgers, dict(SEVERITY, unregistered_place="blocking"))
        self.assertEqual([i.severity for i in issues if "地名" in i.message], [BLOCKING])
        _, issues = plan_changes(outline, 1, self.ledgers, dict(SEVERITY, unregistered_place="off"))
        self.assertEqual([i for i in issues if "地名" in i.message], [])

    def test_foreshadow_rules(self):
        outline = self.rewrite(1, "待回收伏笔：无", "待回收伏笔：F-999")
        self.assertTrue(any("F-999" in m for m in self.blocking_messages(outline, 1)))
        # 第 1 章落账之后 F-001 已在账上
        post_facts(self.ledgers, plan_changes(outline_for(self.book_dir, 1), 1, self.ledgers, SEVERITY)[0])
        # 别的章再用同一个编号：不行
        second = self.rewrite(2, "待埋伏笔：无", "待埋伏笔：F-001：再埋一次")
        self.assertTrue(any("F-001" in m and "已存在" in m for m in self.blocking_messages(second, 2)))
        self.rewrite(2, "待埋伏笔：F-001：再埋一次", "待埋伏笔：无")
        # 本章自己重新提交（解锁改稿之后）：同一个编号是幂等的，不算冲突
        self.rewrite(1, "待回收伏笔：F-999", "待回收伏笔：无")
        outline = self.rewrite(1, "待埋伏笔：F-001：石碑背面的刻痕只在雾天发亮", "待埋伏笔：F-001：换一个内容")
        self.assertEqual(self.blocking_messages(outline, 1), [])
        self.rewrite(1, "待埋伏笔：F-001：换一个内容", "待埋伏笔：无")
        # 已埋设的伏笔可以回收；别的章回收过一次的，不能再回收
        outline = self.rewrite(1, "待回收伏笔：无", "待回收伏笔：F-001")
        self.assertEqual(self.blocking_messages(outline, 1), [])
        post_facts(self.ledgers, plan_changes(outline, 1, self.ledgers, SEVERITY)[0])
        third = self.rewrite(3, "待回收伏笔：F-001", "待回收伏笔：F-001")
        self.assertTrue(any("不能再回收" in m for m in self.blocking_messages(third, 3)))

    def test_missing_time_is_blocking(self):
        outline = self.rewrite(1, "- 时间：开春第三日清晨\n", "")
        self.assertTrue(any("时间" in m for m in self.blocking_messages(outline, 1)))

    def test_item_injury_resource_rank_rules(self):
        extras = (
            "- 物件变动：渡船=交还\n- 伤病变动：陆青禾:左臂=痊愈\n"
            "- 资源变动：铜钱-99文\n- 境界变动：陆青禾=元婴\n- 知识解锁：K-999\n"
        )
        outline = self.rewrite(1, "- 留给下一章", extras + "- 留给下一章")  # 覆盖前面登记为「无」的同名字段
        messages = self.blocking_messages(outline, 1)
        self.assertFalse(any("物件" in m for m in messages))  # 渡船完好，交还是合法的
        self.assertTrue(any("左臂" in m and "痊愈" in m for m in messages))
        self.assertTrue(any("铜钱" in m and "负数" in m for m in messages))
        self.assertTrue(any("元婴" in m and "体系阶梯" in m for m in messages))
        self.assertTrue(any("K-999" in m for m in messages))

    def test_losing_a_lost_item_and_rank_prefix(self):
        self.ledgers.upsert("props", "物件", ["名称"], [{"名称": "旧铜铃", "状态": "遗失", "变动章": ""}])
        outline = self.rewrite(1, "- 物件变动：无", "- 物件变动：旧铜铃=用尽；渡船=交还")
        messages = self.blocking_messages(outline, 1)
        self.assertTrue(any("旧铜铃" in m and "不能再" in m for m in messages))
        self.assertFalse(any("渡船" in m for m in messages))
        outline = self.rewrite(1, "- 境界变动：无", "- 境界变动：周砚=炼气三层")
        self.assertFalse(any("炼气三层" in m for m in self.blocking_messages(outline, 1)))  # 以阶梯名称开头的细分层数算在阶梯内

    def test_posting_writes_every_fact(self):
        outline = outline_for(self.book_dir, 2)
        facts, issues = plan_changes(outline, 2, self.ledgers, SEVERITY)
        self.assertEqual([i.severity for i in issues], [])
        post_facts(self.ledgers, facts)
        knowledge = next(r for r in self.ledgers.rows("knowledge", "受限知识") if r["编号"] == "K-002")
        self.assertEqual((knowledge["解锁章"], knowledge["读者已知"]), ("2", "是"))
        injury = self.ledgers.rows("props", "伤病")[0]
        self.assertEqual((injury["人物"], injury["伤情"], injury["状态"]), ("陆青禾", "右掌", "受伤"))
        self.assertEqual(self.ledgers.rows("timeline", "时间线")[0]["章"], "2")


class AuditDraftCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.book_dir = support.copy_sample(self.root / "book")
        self.ledgers = LedgerSet(self.book_dir / "ledger")
        self.outline = outline_for(self.book_dir, 1)

    def audit(self, draft, outline=None, number=1, severity=SEVERITY):
        return audit_draft(draft, outline or self.outline, number, self.ledgers, severity)

    def test_clean_draft(self):
        self.assertEqual(self.audit("陆青禾走上跳板，付了三文钱。"), [])

    def test_early_appearance(self):
        issues = self.audit("周砚坐在船尾。陆青禾付了三文钱。")
        self.assertEqual([(i.category, i.severity) for i in issues][:1], [("设定矛盾", BLOCKING)])
        self.assertIn("周砚", issues[0].message)

    def test_information_leak_and_unlock_exception(self):
        issues = self.audit("陆青禾听见他说这是试炼铃。")
        self.assertEqual([i.category for i in issues if i.severity == BLOCKING], ["信息越权"])
        self.assertIn("K-002", issues[0].message)
        second = outline_for(self.book_dir, 2)  # 第 2 章的大纲声明了解锁 K-002
        leaks = [i for i in self.audit("周砚说这是试炼铃。", second, 2) if i.category == "信息越权"]
        self.assertEqual(leaks, [])

    def test_number_check_levels(self):
        draft = "陆青禾走了五里地。"
        self.assertEqual([i.severity for i in self.audit(draft)], [WARNING])
        self.assertEqual([i.severity for i in self.audit(draft, severity=dict(SEVERITY, number_check="blocking"))], [BLOCKING])
        self.assertEqual(self.audit(draft, severity=dict(SEVERITY, number_check="off")), [])

    def test_last_appearance_and_digest(self):
        self.assertIsNone(last_appearance(self.ledgers, "陆青禾", 1))
        self.ledgers.append("summaries", "目录", [{"章": "1", "标题": "青溪渡", "出场人物": "陆青禾、渡伯", "摘要": "她到了渡口"}])
        row = last_appearance(self.ledgers, "陆青禾", 3)
        self.assertEqual((row["章"], row["摘要"]), ("1", "她到了渡口"))
        self.assertIsNone(last_appearance(self.ledgers, "周砚", 3))
        text = digest(self.ledgers, ["陆青禾"], 1)
        for section in ("【人物志】", "【体系阶梯】", "【受限知识", "【战力账】", "【时间线"):
            self.assertIn(section, text)
        self.assertIn("K-002", restricted(text))  # 第 1 章尚未解锁的受限知识会列出来
        self.assertNotIn("K-002", restricted(digest(self.ledgers, ["陆青禾"], 2)))  # 第 2 章已到解锁章
        self.assertIn("K-001", restricted(digest(self.ledgers, ["陆青禾"], 2)))


if __name__ == "__main__":
    unittest.main()
