"""命令行：从源码运行的入口、退出码、--book 的两种写法、一键演示。

全部通过子进程调用真实的入口；不需要 dsh、网络或密钥。
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from . import support

ENV = dict(os.environ, PYTHONPATH=str(support.SRC), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
for name in ("NOVEL_WORKSHOP_MODEL_BASE_URL", "NOVEL_WORKSHOP_MODEL_API_KEY", "NOVEL_WORKSHOP_MODEL_NAME"):
    ENV.pop(name, None)


def run_cli(*args, env=None, stdin=""):
    """返回 ``(退出码, 标准输出, 标准错误)``。"""
    finished = subprocess.run(
        [sys.executable, "-m", "novel_workshop", *args], input=stdin, capture_output=True, text=True,
        env=env or ENV, cwd=str(support.REPO), timeout=300,
    )
    return finished.returncode, finished.stdout, finished.stderr


class CliBasicsCase(unittest.TestCase):
    def test_version_and_help(self):
        code, out, _ = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertIn("novel-workshop", out)
        code, out, _ = run_cli("--help")
        self.assertEqual(code, 0)
        for command in ("init", "status", "run", "submit", "review", "lock", "send-back", "withdraw", "unlock", "export", "check", "roles", "skills", "doctor", "demo"):
            self.assertIn(command, out)

    def test_without_command_prints_help_and_exits_2(self):
        code, out, _ = run_cli()
        self.assertEqual(code, 2)
        self.assertIn("usage", out)

    def test_init_creates_book_from_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "my-book"
            code, out, err = run_cli("--book", str(target), "init", "--title", "测试书", "--protagonist", "某人", "--genre", "xuanhuan")
            self.assertEqual(code, 0, err)
            config = json.loads((target / "book.json").read_text(encoding="utf-8"))
            self.assertEqual((config["title"], config["protagonist"], config["genre"]), ("测试书", "某人", "xuanhuan"))
            self.assertEqual(config["chapter"]["min_chars"], 2000)
            self.assertEqual(len(list((target / "ledger").glob("*.md"))), 11)
            self.assertTrue((target / "chapters").is_dir())
            code, out, _ = run_cli("--book", str(target), "status")
            self.assertEqual(code, 0)
            self.assertIn("还没有章节大纲", out)
            code, _, err = run_cli("--book", str(target), "init", "--title", "再来")
            self.assertEqual(code, 2)
            self.assertIn("不是空的", err)

    def test_book_option_before_or_after_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = support.copy_sample(Path(tmp) / "book")
            code, _, _ = run_cli("--book", str(target), "status")
            self.assertEqual(code, 0)
            code, _, _ = run_cli("status", "--book", str(target))
            self.assertEqual(code, 0)
            code, _, err = run_cli("status")
            self.assertEqual(code, 2)
            self.assertIn("--book", err)

    def test_missing_book_directory_is_a_clean_error(self):
        code, _, err = run_cli("--book", "/path/to/nowhere", "status")
        self.assertEqual(code, 2)
        self.assertIn("书目录不存在", err)


class CliFlowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = support.copy_sample(Path(self.tmp.name) / "book")

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_review_lock_status(self):
        code, out, err = run_cli("--book", str(self.book), "run", "--chapter", "1")
        self.assertEqual(code, 0, err)
        self.assertIn("已停在待审", out)
        self.assertIn("--confirm 锁定第1章", out)
        code, _, err = run_cli("--book", str(self.book), "lock", "--chapter", "1", "--confirm", "锁定第2章")
        self.assertEqual(code, 2)
        self.assertIn("确认语与章节不符", err)
        code, _, err = run_cli("--book", str(self.book), "lock", "--chapter", "1", stdin="")
        self.assertEqual(code, 2)  # 不是交互终端、也没给确认语：拒绝
        code, out, err = run_cli("--book", str(self.book), "review", "--chapter", "1", "--json")
        self.assertEqual(code, 0, err)
        view = json.loads(out)
        self.assertEqual((view["state"], view["edited_after_review"]), ("pending_review", False))
        code, out, err = run_cli("--book", str(self.book), "lock", "--chapter", "1", "--confirm", "锁定第1章")
        self.assertEqual(code, 0, err)
        self.assertIn("账本已更新", out)
        code, out, _ = run_cli("--book", str(self.book), "status")
        self.assertEqual(code, 0)
        self.assertIn("已锁定", out)
        code, _, err = run_cli("--book", str(self.book), "run", "--chapter", "3")
        self.assertEqual(code, 2)
        self.assertIn("上一章", err)

    def test_run_json_report(self):
        code, out, err = run_cli("--book", str(self.book), "run", "--chapter", "1", "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["state"], "pending_review")
        self.assertEqual([r["verdict"] for r in report["rounds"]], ["REVISE", "ACCEPT"])
        self.assertEqual(report["backend"], "local")
        self.assertTrue((self.book / "chapters" / "001.md").exists())

    def test_export_only_locked(self):
        run_cli("--book", str(self.book), "run", "--chapter", "1")
        run_cli("--book", str(self.book), "lock", "--chapter", "1", "--confirm", "锁定第1章")
        run_cli("--book", str(self.book), "run", "--chapter", "2")
        code, out, err = run_cli("--book", str(self.book), "export")
        self.assertEqual(code, 0, err)
        text = (self.book / "正文.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("第1章 青溪渡"))
        self.assertNotIn("第2章", text)

    def test_check_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dirty = Path(tmp) / "dirty.md"
            dirty.write_text("他顿时愣住了。\n", encoding="utf-8")
            code, out, err = run_cli("check", "--file", str(dirty))
            self.assertEqual(code, 2)
            self.assertIn("禁忌词", out)
            clean = Path(tmp) / "clean.md"
            clean.write_text("他把铜铃系回腰间。\n", encoding="utf-8")
            code, out, err = run_cli("check", "--file", str(clean))
            self.assertEqual(code, 0)
        code, out, _ = run_cli("--book", str(self.book), "run", "--chapter", "1")
        code, out, _ = run_cli("--book", str(self.book), "check", "--chapter", "1")
        self.assertEqual(code, 0)
        self.assertIn("合计：阻断 0 条", out)


class CliInformationCase(unittest.TestCase):
    def test_roles_skills_doctor(self):
        code, out, err = run_cli("roles")
        self.assertEqual(code, 0, err)
        for name in ("主笔", "攻击方", "防御方", "文风校验", "裁决"):
            self.assertIn(f"【{name}】", out)
        for label in ("责任边界", "输入", "输出", "停止条件", "不得"):
            self.assertIn(label, out)
        code, out, _ = run_cli("skills")
        self.assertEqual(code, 0)
        self.assertIn("xianxia", out)
        self.assertIn("xuanhuan", out)
        code, out, _ = run_cli("skills", "xianxia")
        self.assertEqual(code, 0)
        self.assertIn("# 仙侠", out)
        code, out, err = run_cli("doctor")
        self.assertEqual(code, 0, err)
        self.assertIn("数据目录：正常", out)
        self.assertIn("后端 local", out)
        self.assertIn("未配置", out)

    def test_model_backend_needs_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = support.copy_sample(Path(tmp) / "book")
            code, _, err = run_cli("--book", str(target), "run", "--chapter", "1", "--backend", "model")
            self.assertEqual(code, 2)
            self.assertIn("NOVEL_WORKSHOP_MODEL_BASE_URL", err)
            self.assertFalse((target / "state.json").exists())  # 后端不可用：不动状态

    def test_dsh_backend_is_not_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = support.copy_sample(Path(tmp) / "book")
            empty_path = Path(tmp) / "empty-bin"
            empty_path.mkdir()
            env = dict(ENV, PATH=str(empty_path))  # 确保找不到 dsh
            code, _, err = run_cli("--book", str(target), "run", "--chapter", "1", "--backend", "dsh", env=env)
            self.assertEqual(code, 2)
            self.assertIn("没有找到 dsh", err)
            self.assertIn("不需要", err)
            self.assertFalse((target / "state.json").exists())
            code, out, _ = run_cli("--book", str(target), "run", "--chapter", "1", env=env)
            self.assertEqual(code, 0)  # 默认后端照常可用

    def test_unknown_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = support.copy_sample(Path(tmp) / "book")
            code, _, err = run_cli("--book", str(target), "run", "--chapter", "1", "--backend", "nope")
            self.assertEqual(code, 2)


class DemoCase(unittest.TestCase):
    def test_both_scenarios_and_deterministic_digest(self):
        digests = {}
        for scenario in ("accept", "escalate"):
            code, out, err = run_cli("demo", "--scenario", scenario)
            self.assertEqual(code, 0, err)
            self.assertIn("示例，非正典", out)
            self.assertIn("每一步的退出码都与预期一致", out)
            self.assertIn("请勿沿用", out)
            code, out, err = run_cli("demo", "--scenario", scenario, "--json")
            self.assertEqual(code, 0, err)
            receipt = json.loads(out)
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["scenario"], scenario)
            self.assertEqual(len(receipt["steps"]), {"accept": 6, "escalate": 9}[scenario])
            digests[scenario] = receipt["digest"]
        self.assertNotEqual(digests["accept"], digests["escalate"])
        code, out, _ = run_cli("demo", "--json")
        self.assertEqual(json.loads(out)["digest"], digests["accept"])  # 两次运行逐字节一致

    def test_escalate_scenario_checks_exit_codes(self):
        code, out, err = run_cli("demo", "--scenario", "escalate")
        self.assertEqual(code, 0, err)
        self.assertIn("ESCALATE", out)
        self.assertIn("不能直接锁定", out)
        self.assertIn("已退回第 2 章重写", out)
        self.assertIn("第 2 章   已锁定", out)

    def test_temp_copy_is_cleaned_unless_kept(self):
        def copy_dir(output):
            for line in output.splitlines():
                if line.startswith("已把示例书复制到："):
                    return Path(line.split("：", 1)[1].strip())
            raise AssertionError("输出里没有副本目录")

        code, out, err = run_cli("demo")
        self.assertEqual(code, 0, err)
        self.assertFalse(copy_dir(out).exists())
        self.assertIn("临时副本已清理", out)
        code, out, err = run_cli("demo", "--keep")
        self.assertEqual(code, 0, err)
        kept = copy_dir(out)
        self.assertTrue((kept / "sample-book" / "state.json").exists())
        self.assertIn("演示副本保留在", out)
        shutil.rmtree(kept)

    def test_existing_workdir_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "sample-book").mkdir()
            code, _, err = run_cli("demo", "--workdir", tmp)
            self.assertEqual(code, 2)
            self.assertIn("演示目录已存在", err)


if __name__ == "__main__":
    unittest.main()
