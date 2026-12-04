"""账本：机器表的查找、追加、更新，以及锁定后的落账。"""

import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401  (把 src 放进 sys.path)
from novel_workshop.audit import Fact, plan_changes, post_facts
from novel_workshop.errors import BookError
from novel_workshop.ledger import LEDGERS, LedgerSet, find_table, read_section
from novel_workshop.outline import parse_outline

TEXT = """# 伏笔账

说明文字。

## 伏笔账

| 编号 | 埋设章 | 内容 | 状态 | 回收章 |
|---|---|---|---|---|
| F-001 | 1 | 石碑的刻痕 | 已埋设 |  |

## 变动记录

- 一行说明，含竖线也无所谓：甲｜乙

## 其它

| 甲 | 乙 |
|---|---|
| 1 | 2 |
"""


class TableCase(unittest.TestCase):
    def test_find_table_skips_same_name_title(self):
        table = find_table(TEXT, "伏笔账")
        self.assertIsNotNone(table)
        self.assertEqual(table.columns, ["编号", "埋设章", "内容", "状态", "回收章"])
        self.assertEqual(table.rows[0]["编号"], "F-001")
        self.assertIsNone(find_table(TEXT, "不存在"))
        self.assertEqual(len(find_table(TEXT, "其它").rows), 1)

    def test_read_section_excludes_tables(self):
        self.assertIn("一行说明", read_section(TEXT, "变动记录"))
        self.assertEqual(read_section(TEXT, "其它"), "")  # 只有表格的小节，读出来是空的
        self.assertEqual(read_section(TEXT, "不存在"), "")


class LedgerFileCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "05-伏笔账.md"
        self.path.write_text(TEXT, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_append_and_upsert(self):
        from novel_workshop.ledger import append_rows, upsert_rows

        append_rows(self.path, "伏笔账", [{"编号": "F-002", "埋设章": "2", "内容": "船上的药篓", "状态": "已埋设"}])
        upsert_rows(self.path, "伏笔账", ["编号"], [{"编号": "F-001", "状态": "已回收", "回收章": "9"}])
        table = find_table(self.path.read_text(encoding="utf-8"), "伏笔账")
        self.assertEqual([r["编号"] for r in table.rows], ["F-001", "F-002"])
        self.assertEqual((table.rows[0]["状态"], table.rows[0]["回收章"]), ("已回收", "9"))
        self.assertEqual(table.rows[1]["内容"], "船上的药篓")
        # 表外的文字原样保留
        self.assertIn("- 一行说明，含竖线也无所谓：甲｜乙", self.path.read_text(encoding="utf-8"))

    def test_unknown_column_and_missing_table(self):
        from novel_workshop.ledger import append_rows

        with self.assertRaises(BookError):
            append_rows(self.path, "伏笔账", [{"没有这列": "x"}])
        with self.assertRaises(BookError):
            append_rows(self.path, "不存在的表", [{"编号": "x"}])

    def test_cells_are_sanitised(self):
        from novel_workshop.ledger import append_rows

        append_rows(self.path, "伏笔账", [{"编号": "F-003", "内容": "带|竖线\n换行", "状态": "已埋设"}])
        table = find_table(self.path.read_text(encoding="utf-8"), "伏笔账")
        row = table.rows[-1]
        self.assertEqual(row["内容"], "带／竖线 换行")
        self.assertEqual(len(table.columns), 5)


class PostFactsCase(unittest.TestCase):
    def test_posting_on_sample_book(self):
        book_dir = Path(tempfile.mkdtemp()) / "book"
        support.copy_sample(book_dir)
        ledgers = LedgerSet(book_dir / "ledger")
        outline = parse_outline((book_dir / "outline" / "chapters" / "001.md").read_text(encoding="utf-8"), fallback_number=1)
        facts, issues = plan_changes(outline, 1, ledgers)
        self.assertEqual([i.severity for i in issues], [])
        receipts = post_facts(ledgers, facts)
        self.assertEqual(len(receipts), len(facts))
        self.assertEqual(ledgers.rows("timeline", "时间线")[0]["故事内时间"], "开春第三日清晨")
        self.assertEqual(ledgers.rows("foreshadows", "伏笔")[0]["编号"], "F-001")
        self.assertEqual(ledgers.rows("props", "资源")[0]["数量"], "9")
        self.assertEqual(ledgers.rows("summaries", "目录")[0]["状态"], "已锁定")
        self.assertEqual(len(ledgers.rows("handoff", "交接")), 1)

        # 再次落账是幂等的：不产生重复行
        post_facts(ledgers, facts)
        self.assertEqual(len(ledgers.rows("timeline", "时间线")), 1)
        self.assertEqual(len(ledgers.rows("foreshadows", "伏笔")), 1)

    def test_author_edited_summary_is_kept(self):
        book_dir = Path(tempfile.mkdtemp()) / "book"
        support.copy_sample(book_dir)
        ledgers = LedgerSet(book_dir / "ledger")
        outline = parse_outline((book_dir / "outline" / "chapters" / "001.md").read_text(encoding="utf-8"), fallback_number=1)
        facts, _ = plan_changes(outline, 1, ledgers)
        post_facts(ledgers, facts)
        from novel_workshop.ledger import upsert_rows

        upsert_rows(ledgers.path("summaries"), "章节目录", ["章"], [{"章": "1", "摘要": "作者改写过的摘要"}])
        facts, _ = plan_changes(outline, 1, ledgers)
        post_facts(ledgers, facts)
        self.assertEqual(ledgers.rows("summaries", "目录")[0]["摘要"], "作者改写过的摘要")

    def test_ledger_set_helpers(self):
        book_dir = Path(tempfile.mkdtemp()) / "book"
        support.copy_sample(book_dir)
        ledgers = LedgerSet(book_dir / "ledger")
        self.assertEqual(len(LEDGERS), 11)
        self.assertTrue(all(ledgers.exists(key) for key in LEDGERS))
        ledgers.record_decision(3, "锁定本章", "测试")
        row = ledgers.rows("decisions", "决策")[-1]
        self.assertEqual((row["章"], row["决策"]), ("3", "锁定本章"))
        with self.assertRaises(BookError):
            ledgers.rows("decisions", "不存在的表")
        self.assertEqual(ledgers.section("style", "文风范例").startswith("雨停在四更天"), True)
        self.assertEqual(Fact("timeline", "时间线", "新增", {"章": "1"}, "x").keys, ())


if __name__ == "__main__":
    unittest.main()
