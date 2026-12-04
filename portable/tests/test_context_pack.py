"""Real first-chapter fixture plus intentionally adversarial continuity cases."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import workbench as w


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.books = self.root / "books"
        self.books.mkdir()
        self.slug = "claim-your-city"
        self.base = self.books / self.slug
        shutil.copytree(w.ROOT / "books" / self.slug, self.base)

    def read(self):
        return w.Book.read(self.root, self.slug)

    def pack(self, budget=4500, working=True):
        return w.render(self.read(), 2, budget, working)

    def add_fact(self, key, at, text, path, quote, visibility="public", who=None):
        row = dict(key=key, at=at, text=text, kind="state", visibility=visibility,
                   who=who or [], tags=["药箱"], source=dict(path=path, quote=quote))
        with (self.base / "memory.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False)+"\n")

    def scene(self, **changes):
        p = self.base / "scenes/002.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data.update(changes)
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_real_pack_includes_rules_and_chinese_matching(self):
        out = self.pack()
        self.assertIn("rule.no-people", out)
        self.assertIn("state.medicine", out)
        self.assertIn("hook.home", out)
        self.assertIn("上章接缝", out)
        self.assertNotIn("plan.origin", out)
        self.assertNotIn("拓城会", out)

    def test_draft_excluded_without_opt_in(self):
        with self.assertRaisesRegex(ValueError, "必需记忆"):
            self.pack(working=False)
        self.scene(required_keys=["rule.no-people"])
        out = self.pack(working=False)
        self.assertNotIn("state.fee", out)
        self.assertNotIn("上章接缝", out)

    def test_pov_does_not_read_other_pov_or_scene_tail(self):
        self.scene(pov="周杏", required_keys=[])
        out = self.pack()
        self.assertNotIn("know.signature", out)
        self.assertNotIn("上章接缝", out)

    def test_pov_required_fails_closed(self):
        self.scene(pov="周杏", required_keys=["know.signature"])
        with self.assertRaisesRegex(ValueError, "know.signature"):
            self.pack()

    def test_budget_hard_limit_and_determinism(self):
        out = self.pack(1050)
        self.assertLessEqual(len(out), 1050)
        self.assertEqual(out, self.pack(1050))
        self.assertIn("state.fee", out)
        with self.assertRaisesRegex(ValueError, "预算"):
            self.pack(120)

    def test_future_fact_is_not_retrievable(self):
        src = self.base/"chapters/003.md"
        src.write_text("机器可查的未来证据。", encoding="utf-8")
        p = self.base/"chapters.json"
        rows = json.loads(p.read_text(encoding="utf-8"))
        rows.append(dict(chapter=3,path="chapters/003.md",status="approved",pov="周砚"))
        p.write_text(json.dumps(rows), encoding="utf-8")
        self.add_fact("state.future", 3, "将来用到的药箱", "chapters/003.md", "未来证据")
        self.assertNotIn("state.future", self.pack())

    def test_earlier_value_is_superseded(self):
        phrase = "早期设定仅用于回归测试。"
        canon = self.base/"canon.md"
        with canon.open("a", encoding="utf-8") as f:
            f.write(phrase)
        self.add_fact("state.door",0,"已失效早期条目","canon.md",phrase)
        self.assertNotIn("已失效早期条目", self.pack())
        self.assertIn("state.door @ 1", self.pack())

    def test_source_drift_fails(self):
        src = self.base/"chapters/001.md"
        src.write_text(src.read_text(encoding="utf-8").replace("刘婆婆在喝药。","他在晒灯笼。"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"原文证据"):
            self.read()

    def test_duplicate_key_version_blocked(self):
        self.add_fact("state.fee",1,"冲突","chapters/001.md","我出半个月")
        with self.assertRaisesRegex(ValueError,"重复"):
            self.read()

    def test_new_book_isolated_and_no_overwrite(self):
        b = w.new_book(self.root, "new-book", "第二本")
        self.assertEqual([],w.Book.read(self.root,"new-book").records)
        self.assertFalse((b/"chapters/001.md").exists())
        with self.assertRaises(FileExistsError):
            w.new_book(self.root, "new-book", "不可覆盖")
        with self.assertRaises(ValueError):
            w.Book.read(self.root,"../claim-your-city")

    def test_symlink_to_other_book_is_rejected(self):
        w.new_book(self.root, "new-book", "第二本")
        (self.base/"memory.jsonl").unlink()
        (self.base/"memory.jsonl").symlink_to(self.books/"new-book"/"memory.jsonl")
        with self.assertRaisesRegex(ValueError, "超出书籍范围"):
            self.read()

    def test_proposal_has_evidence_and_never_writes_memory(self):
        fn = "drafts/002.json"
        draft = "drafts/002.md"
        (self.base/draft).write_text("把药箱单记一笔。", encoding="utf-8")
        row = dict(key="state.box", at=2, kind="state", text="药箱争议登记",visibility="public",
                   source=dict(path=draft,quote="把药箱单记一笔。"))
        p=self.base/fn
        p.write_text(json.dumps(dict(chapter=2,draft=draft,records=[row])),encoding="utf-8")
        original = (self.base/"memory.jsonl").read_bytes()
        self.assertEqual(1,w.check_proposal(self.read(),2,fn))
        self.assertEqual(original,(self.base/"memory.jsonl").read_bytes())
        row["source"]["quote"]="假引文"
        p.write_text(json.dumps(dict(chapter=2,draft=draft,records=[row])),encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不在该草稿"):
            w.check_proposal(self.read(),2,fn)

    def test_locked_chapter_cannot_be_proposed_away(self):
        p = self.base/"chapters.json"
        rows = json.loads(p.read_text(encoding="utf-8"))
        rows[0]["status"] = "published"
        p.write_text(json.dumps(rows),encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "已审章节"):
            w.check_proposal(self.read(),1,"drafts/anything.json")

    def test_paraphrase_lint_is_not_semantics(self):
        # Lint checks exact reference presence, not whether an interpretation is justified.
        self.add_fact("state.test",1,"作者必须判断该推断","chapters/001.md","我出半个月")
        self.assertEqual(13,len(self.read().records))

if __name__ == "__main__":
    unittest.main()
