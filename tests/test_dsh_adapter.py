"""可选 dsh 适配层：只用桩程序验证调用与解析；并确认核心不依赖 dsh。

桩程序是一个按参数回放逐行 JSON 事件的脚本，不是真实的 deepseek harness。
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import support
from novel_workshop.agents import build_team
from novel_workshop.agents.adapter_loader import adapter_path, load_dsh_client
from novel_workshop.agents.local import LedgerDefender, MechanicalStylist, RuleJudge
from novel_workshop.errors import BackendError
from novel_workshop.state_machine import ChapterState
from novel_workshop.workshop import Workshop

STUB_SOURCE = '''#!{python}
import json, sys
prompt = sys.stdin.read()
with open({log!r}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"argv": sys.argv[1:], "head": prompt[:60], "mode": {mode!r}}}) + "\\n")
if {mode!r} == "fail":
    sys.stderr.write("stub dsh failed")
    sys.exit(1)
if {mode!r} == "plain":
    sys.stdout.write("plain text answer")
    sys.exit(0)
if {mode!r} == "aborted":
    events = [{{"type": "session", "id": "s1"}}, {{"type": "final", "text": "", "reason": {{"kind": "aborted"}}}}]
elif {mode!r} == "streamed":
    events = [{{"type": "text", "text": "片段一"}}, {{"type": "text", "text": "片段二"}}]
else:
    events = [
        {{"type": "session", "id": "s1"}},
        {{"type": "status", "text": "working"}},
        {{"type": "text", "text": "片段"}},
        {{"type": "final", "text": "最终文本", "reason": {{"kind": "completed"}}}},
    ]
sys.stdout.write("诊断信息，不是 JSON\\n")
for event in events:
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\\n")
'''


def adapter_class():
    """直接按文件路径装载适配层，不经过 PATH 上对 dsh 的检测。"""
    spec = importlib.util.spec_from_file_location("dsh_client_under_test", adapter_path())
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DshHeadlessClient


def write_stub(directory: Path, mode: str) -> Path:
    log = directory / f"{mode}.log"
    path = directory / f"dsh-{mode}"
    path.write_text(
        STUB_SOURCE.format(python=sys.executable, log=str(log), mode=mode), encoding="utf-8"
    )
    path.chmod(0o755)
    return path


class DshAdapterCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, mode):
        return adapter_class()(executable=str(write_stub(self.root, mode)))

    def test_headless_call_and_event_parsing(self):
        client = self.client("ok")
        self.assertEqual(client.complete("系统提示", "用户输入"), "最终文本")
        entry = json.loads((self.root / "ok.log").read_text(encoding="utf-8").strip())
        self.assertEqual(entry["argv"], ["--profile", "headless", "--json"])
        self.assertTrue(entry["head"].startswith("系统提示\n\n---\n\n用户输入"))

    def test_non_zero_exit_and_aborted_task(self):
        with self.assertRaises(BackendError) as caught:
            self.client("fail").complete("s", "u")
        self.assertIn("退出码 1", str(caught.exception))
        with self.assertRaises(BackendError) as caught:
            self.client("aborted").complete("s", "u")
        self.assertIn("没有正常完成", str(caught.exception))

    def test_text_events_and_plain_output(self):
        self.assertEqual(self.client("streamed").complete("s", "u"), "片段一片段二")
        self.assertEqual(self.client("plain").complete("s", "u"), "plain text answer")

    def test_missing_executable(self):
        with self.assertRaises(BackendError) as caught:
            adapter_class()(executable="definitely-missing-dsh-binary")
        self.assertIn("没有找到 dsh", str(caught.exception))
        self.assertIn("不需要", str(caught.exception))

    def test_loader_reports_missing_dsh_without_touching_other_backends(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}):
            with self.assertRaises(BackendError) as caught:
                load_dsh_client()
            self.assertIn("没有找到 dsh", str(caught.exception))
            self.assertEqual(build_team("local").backend, "local")

    def test_team_assembly_keeps_local_rules(self):
        class Null:
            def complete(self, system, user):
                raise AssertionError("这个用例不应调用后端")

        team = build_team("dsh", {}, client=Null())
        self.assertEqual(team.backend, "dsh")
        self.assertIsInstance(team.judge, RuleJudge)
        self.assertIsInstance(team.stylist.mechanical, MechanicalStylist)
        self.assertIsInstance(team.defender.mechanical, LedgerDefender)



class CoreWithoutDshCase(unittest.TestCase):
    def test_core_never_imports_dsh(self):
        class Blocker:
            def find_spec(self, name, path=None, targets=None):
                if name.split(".")[0] in {"dsh", "deepseek_harness", "cordis"}:
                    raise ImportError(f"blocked import: {name}")
                return None

        sys.meta_path.insert(0, Blocker())
        try:
            with tempfile.TemporaryDirectory() as tmp:
                book, state, ledgers = support.open_sample(Path(tmp) / "book")
                report = Workshop(book, build_team("local"), ledgers, state).run(1)
                self.assertEqual(state.state_of(1), ChapterState.PENDING_REVIEW)
                self.assertEqual(len(report.rounds), 2)
            loaded = [name for name in sys.modules if name.split(".")[0] in {"dsh", "deepseek_harness", "cordis"}]
            self.assertEqual(loaded, [])
        finally:
            sys.meta_path.pop(0)
        self.assertFalse(any(name.startswith(("dsh", "deepseek_harness")) for name in sys.modules))

    def test_adapter_is_shipped_as_optional_data(self):
        self.assertTrue(adapter_path().is_file())
        self.assertEqual(adapter_path().parent.name, "deepseek_harness")


if __name__ == "__main__":
    unittest.main()
