#!/usr/bin/env python3
"""一键自测。

    python3 scripts/selftest.py            # 四个步骤，只打印结论
    python3 scripts/selftest.py --verbose  # 同时打印每一步的完整输出

步骤：
  1. 测试集：标准库 unittest，不需要 pytest
  2. 命令行烟雾：init -> status -> run（一章攻防）-> lock（不带确认语，应被拒绝）-> lock -> status
  3. 不依赖 dsh：在屏蔽了 dsh 相关导入的进程里，再跑一遍一章攻防
  4. 公开文本自查：禁词、专属词、密钥样式、本机路径、示例标注、玩具级字数下限的提醒

任何一步失败，即以非零退出码结束并指明是哪一步。不需要网络、密钥或 dsh。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
PYTHON = sys.executable

FORBIDDEN_ENV = ("NOVEL_WORKSHOP_MODEL_BASE_URL", "NOVEL_WORKSHOP_MODEL_API_KEY", "NOVEL_WORKSHOP_MODEL_NAME",
                 "NOVEL_WORKSHOP_DATA_HOME")

NO_DSH_SMOKE = r"""
import shutil, sys, tempfile
from pathlib import Path

class Blocker:
    def find_spec(self, name, path=None, targets=None):
        if name.split(".")[0] in {"dsh", "deepseek_harness", "cordis"}:
            raise ImportError("blocked: " + name)
        return None

sys.meta_path.insert(0, Blocker())
from novel_workshop.agents import build_team
from novel_workshop.ledger import LedgerSet
from novel_workshop.resources import examples_dir
from novel_workshop.book import Book
from novel_workshop.state_machine import AuthorConfirmation, BookState
from novel_workshop.workshop import Workshop

with tempfile.TemporaryDirectory() as tmp:
    book_dir = Path(tmp) / "sample-book"
    shutil.copytree(examples_dir() / "sample-book", book_dir)
    book, state, ledgers = Book(book_dir), BookState.load(book_dir), LedgerSet(book_dir / "ledger")
    report = Workshop(book, build_team("local"), ledgers, state).run(1)
    assert state.state_of(1).value == "pending_review", state.state_of(1)
    Workshop(book, build_team("local"), ledgers, state).lock(1, AuthorConfirmation(1, "锁定第1章"))
    assert state.state_of(1).value == "locked", state.state_of(1)
    print("OK", [r.verdict.decision for r in report.rounds], state.state_of(1).value)
"""


def environment() -> dict:
    env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    for name in FORBIDDEN_ENV:
        env.pop(name, None)
    return env


class Step:
    def __init__(self, title: str):
        self.title = title
        self.log: List[str] = []
        self.ok = False
        self.summary = ""


def run(command: List[str], env: Optional[dict] = None, stdin: str = "", timeout: float = 600) -> Tuple[int, str]:
    finished = subprocess.run(command, input=stdin, capture_output=True, text=True, env=env or environment(),
                              cwd=str(REPO), timeout=timeout)
    return finished.returncode, (finished.stdout + finished.stderr)


def step_tests(step: Step) -> None:
    code, output = run([PYTHON, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"])
    step.log.append(output)
    tail = [line for line in output.strip().splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
    step.summary = "；".join(tail[-2:]) or "见日志"
    step.ok = code == 0 and output.rstrip().endswith("OK")


def step_cli_smoke(step: Step) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fresh = root / "new-book"
        sample = root / "sample-book"
        shutil.copytree(REPO / "examples" / "sample-book", sample)
        cli = [PYTHON, "-m", "novel_workshop"]
        commands = [
            ("新建书目录", cli + ["--book", str(fresh), "init", "--title", "自测书", "--protagonist", "自测主角", "--genre", "xianxia"], 0),
            ("查看状态", cli + ["--book", str(fresh), "status"], 0),
            ("一章攻防", cli + ["--book", str(sample), "run", "--chapter", "1"], 0),
            ("不带确认语锁定（应被拒绝）", cli + ["--book", str(sample), "lock", "--chapter", "1"], 2),
            ("带确认语锁定", cli + ["--book", str(sample), "lock", "--chapter", "1", "--confirm", "锁定第1章"], 0),
            ("锁定后的状态", cli + ["--book", str(sample), "status"], 0),
            ("一键演示", cli + ["demo", "--scenario", "escalate"], 0),
        ]
        codes: List[str] = []
        for label, command, expected in commands:
            code, output = run(command, stdin="")
            step.log.append(f"\n$ {' '.join(command[2:])}\n[退出码 {code}]\n{output}")
            codes.append(str(code))
            if code != expected:
                step.summary = f"「{label}」期望退出码 {expected}，实际 {code}"
                return
            if label == "一章攻防" and "已停在待审" not in output:
                step.summary = "「一章攻防」的输出里没有停在待审的说明"
                return
            if label == "锁定后的状态" and "已锁定" not in output:
                step.summary = "锁定后状态表里没有出现「已锁定」"
                return
        step.summary = f"{len(commands)} 条命令的退出码依次为 {' '.join(codes)}"
        step.ok = True


def step_without_dsh(step: Step) -> None:
    code, output = run([PYTHON, "-c", NO_DSH_SMOKE])
    step.log.append(output)
    step.summary = output.strip().splitlines()[-1] if output.strip() else "没有输出"
    step.ok = code == 0 and step.summary.startswith("OK")


def step_public_text(step: Step) -> None:
    sys.path.insert(0, str(REPO))
    try:
        from tests.public_text import example_label_violations, scan, toy_limit_violations
    finally:
        sys.path.pop(0)
    violations = scan(REPO) + example_label_violations(REPO) + toy_limit_violations(REPO)
    step.log.extend(violations)
    step.summary = f"{len(violations)} 处违规"
    step.ok = not violations


STEPS: List[Tuple[str, Callable[[Step], None]]] = [
    ("测试集", step_tests),
    ("命令行烟雾", step_cli_smoke),
    ("不依赖 dsh 的一章攻防", step_without_dsh),
    ("公开文本自查", step_public_text),
]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="novel-workshop 一键自测")
    parser.add_argument("--verbose", action="store_true", help="打印每一步的完整输出")
    args = parser.parse_args(argv)
    print(f"novel-workshop 自测  Python {sys.version.split()[0]}")
    failed: List[str] = []
    for index, (title, action) in enumerate(STEPS, start=1):
        step = Step(title)
        started = time.time()
        try:
            action(step)
        except Exception as exc:  # noqa: BLE001 - 自测的职责是报告，不是抛栈
            step.summary = f"异常：{exc}"
        seconds = time.time() - started
        print(f"[{index}/{len(STEPS)}] {title}：{'通过' if step.ok else '失败'}（{step.summary}；{seconds:.1f} 秒）")
        if args.verbose or not step.ok:
            for line in "".join(step.log).strip().splitlines()[-(None if args.verbose else 40):]:
                print("    " + line)
        if not step.ok:
            failed.append(f"第 {index} 步「{title}」：{step.summary}")
    print("全部通过。" if not failed else "未通过：" + "；".join(failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
