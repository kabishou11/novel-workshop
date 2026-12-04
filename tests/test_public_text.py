"""公开文本自查。规则见 ``tests/public_text.py``。"""

import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401  (把 src 放进 sys.path)
from .public_text import (
    FORBIDDEN_TERMS,
    LOCAL_PATH_PATTERNS,
    PRIVATE_TERMS,
    REPO,
    example_label_violations,
    scan,
    toy_limit_violations,
)


class PublicTextCase(unittest.TestCase):
    def test_no_forbidden_terms_private_marks_secrets_or_local_paths(self):
        self.assertEqual(scan(), [])

    def test_scanner_detects_violations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.md").write_text(
                f"这里出现了{FORBIDDEN_TERMS[0]}这个词，还有{PRIVATE_TERMS[0]}，路径 {LOCAL_PATH_PATTERNS[0]}someone/x。\n",
                encoding="utf-8",
            )
            (root / "b.py").write_text("token = 'ghp_" + "a" * 30 + "'\n", encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 4)
        # 子串不算：main、detail 这类普通英文单词不触发
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "c.md").write_text("The main branch keeps every detail in an email.", encoding="utf-8")
            self.assertEqual(scan(Path(tmp)), [])

    def test_examples_are_labelled(self):
        self.assertEqual(example_label_violations(), [])
        labelled = [path for path in (REPO / "examples").rglob("*") if path.is_file() and path.suffix in {".md", ".json"}]
        self.assertGreaterEqual(len(labelled), 15)

    def test_toy_limit_is_always_flagged(self):
        self.assertEqual(toy_limit_violations(), [])

    def test_repo_sample_has_no_run_artifacts(self):
        sample = REPO / "examples" / "sample-book"
        self.assertFalse((sample / "state.json").exists())
        self.assertFalse((sample / "chapters").exists())
        self.assertFalse((sample / "drafts").exists())


if __name__ == "__main__":
    unittest.main()
