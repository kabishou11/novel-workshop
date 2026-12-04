"""小说家技能与书模板：内容边界、格式、与代码约定的一致性。"""

import unittest
from pathlib import Path

from . import support  # noqa: F401  (把 src 放进 sys.path)
from novel_workshop.book import DEFAULT_CONFIG, load_config
from novel_workshop.errors import BookError
from novel_workshop.ledger import LEDGERS, TABLES, LedgerSet
from novel_workshop.skills import list_skills, load_skill
from novel_workshop.skills import skills_dir

import re

SKILLS = skills_dir()
TEMPLATE = Path(support.REPO) / "templates" / "book"


class SkillsCase(unittest.TestCase):
    def test_two_genres_with_frontmatter(self):
        skills = {skill.key: skill for skill in list_skills()}
        self.assertEqual(set(skills), {"xianxia", "xuanhuan"})
        self.assertEqual({skill.name for skill in skills.values()}, {"仙侠", "玄幻"})
        for skill in skills.values():
            text = skill.path.read_text(encoding="utf-8")
            front = text.split("---", 2)[1]
            keys = {line.split(":", 1)[0].strip() for line in front.strip().splitlines()}
            self.assertEqual(keys, {"name", "description"})
            self.assertTrue(skill.description.strip())
            for section in ("体系", "信息", "节奏", "开篇", "常见失误"):
                self.assertIn(section, skill.body)

    def test_skills_carry_methods_only(self):
        for path in SKILLS.glob("*/SKILL.md"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"《[^》]+》", text), f"{path.name} 里出现了书名号")
            self.assertNotIn("http", text)
            self.assertNotIn("原文", text.replace("不含任何作品的情节与原文", ""))

    def test_unknown_skill(self):
        with self.assertRaises(BookError):
            load_skill("no-such-genre")


class TemplateCase(unittest.TestCase):
    def test_config_merges_with_defaults(self):
        config = load_config(TEMPLATE)
        self.assertEqual(config["chapter"]["max_rounds"], DEFAULT_CONFIG["chapter"]["max_rounds"])
        self.assertEqual(config["chapter"]["min_chars"], 2000)
        self.assertNotIn("_notes", config)
        self.assertTrue(config["checks"]["banned_words"])

    def test_every_machine_table_exists_in_template(self):
        ledgers = LedgerSet(TEMPLATE / "ledger")
        for ledger, tables in TABLES.items():
            for table in tables:
                self.assertEqual(ledgers.rows(ledger, table), [], f"{LEDGERS[ledger][0]} 的「{tables[table]}」应为空表且可读")
        self.assertEqual(len(list((TEMPLATE / "ledger").glob("*.md"))), 11)
        self.assertTrue((TEMPLATE / "outline" / "README.md").is_file())
        self.assertTrue((TEMPLATE / "outline" / "premise.md").is_file())


if __name__ == "__main__":
    unittest.main()
