"""一键演示：在示例书的临时副本上走一遍「一章攻防、人工确认、锁定」。

不碰仓库里的示例书原件。两个场景：

- ``accept``：第 1 章第 1 轮因禁忌词被打回，第 2 轮修订后进入待审；不带确认语锁定被拒；
  带确认语锁定成功并落账；上一章未锁定时开第 3 章被拒；第 2 章进入待审。
- ``escalate``：在副本的第 2 章大纲里故意注入一条「信息越权」的节拍。本地替身主笔修不了它，
  两轮用尽后带着问题清单进入待审；锁定被拒；作者退回、恢复大纲后重跑通过，再锁定。

每一步的退出码都按预期核对，不符即报错。结尾给出回执：各章状态与正文摘要值。

不带 ``workdir`` 时，副本放在临时目录里，演示成功后即清理；中途失败时保留，便于排查。
想留下产物，用 ``--workdir`` 指定目录，或加 ``keep=True``。
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .book import Book
from .cli import EXIT_OK, main, pad
from .workshop import ROLE_LABELS
from .errors import WorkshopError
from .resources import PROGRAM_NAME, examples_dir
from .state_machine import STATE_LABELS, BookState

SCENARIOS = ("accept", "escalate")

#: 演示「信息越权」用的节拍：说出了受限知识里尚未解锁的事实。
LEAK_BEAT = "渡伯忽然开口，说自己姓沈，三十年前那场沉船的幸存者只剩他一个。"
SEND_BACK_REASON = "渡伯不能在这里自述身世：删去越权的节拍"


def _inject_leak(path: Path) -> None:
    """在「## 节拍」末尾追加一条越权的节拍。"""
    lines = path.read_text(encoding="utf-8").split("\n")
    section = next(i for i, line in enumerate(lines) if line.strip().startswith("## 节拍"))
    end = next((i for i in range(section + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    beats = [i for i in range(section + 1, end) if re.match(r"^\s*\d+[.、)]", lines[i])]
    if not beats:
        raise WorkshopError("示例书第 2 章大纲里找不到节拍，无法注入演示用的越权节拍")
    last = beats[-1]
    number = int(re.match(r"^\s*(\d+)", lines[last]).group(1)) + 1
    lines.insert(last + 1, f"{number}. {LEAK_BEAT}")
    path.write_text("\n".join(lines), encoding="utf-8")


def _round_summary(report: Dict[str, Any]) -> List[str]:
    rounds = report["rounds"]
    chain = " → ".join(f"第 {r['index']} 轮 {r['verdict']}" for r in rounds)
    lines = [f"  攻防 {chain}"]
    for record in rounds:
        found = [f"{ROLE_LABELS[key]}：{len(items)} 条" for key, items in record["issues"].items() if items]
        lines.append(f"    第 {record['index']} 轮（{record['chars']} 字）" + ("；".join(found) if found else "三方清单均无问题"))
        for key, items in record["issues"].items():
            for item in items:
                if item["severity"] == "blocking":
                    lines.append(f"      - [阻断] {item['category']}：{item['message']}")
    verdict = report["verdict"]
    lines.append(f"  结果：{verdict}；{report['reason']}")
    lines.append(f"  状态：{report['state']}；正文 {report['chars']} 字写入 {report['chapter_file']}；人工核对清单 {len(report['checklist'])} 行")
    return lines


def run_demo(
    workdir: Optional[str] = None, scenario: str = "accept", json_only: bool = False, keep: bool = False
) -> Dict[str, Any]:
    if scenario not in SCENARIOS:
        raise WorkshopError(f"未知演示场景：{scenario}；可选 {'、'.join(SCENARIOS)}")
    created = workdir is None
    root = Path(tempfile.mkdtemp(prefix="novel-workshop-demo-")) if created else Path(workdir)
    try:
        return _run(root, created, scenario, json_only, keep)
    except Exception:
        if created:
            print(f"演示中途失败，副本保留在：{root}", file=sys.stderr)
        raise


def _run(root: Path, created: bool, scenario: str, json_only: bool, keep: bool) -> Dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    book_dir = root / "sample-book"
    if book_dir.exists():
        raise WorkshopError(f"演示目录已存在：{book_dir}；请换一个 --workdir，或先移走旧副本")
    shutil.copytree(examples_dir() / "sample-book", book_dir)
    second_outline = book_dir / "outline" / "chapters" / "002.md"
    original = second_outline.read_text(encoding="utf-8")
    if scenario == "escalate":
        _inject_leak(second_outline)

    sink = io.StringIO()
    stream = sink if json_only else sys.stdout
    steps: List[Dict[str, Any]] = []

    def run_step(argv: List[str], expect: int, show: str) -> str:
        """在进程内调用命令行，核对退出码。``show``：full / brief / stderr / silent。"""
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(["--book", str(book_dir)] + argv)
        text, errors = stdout.getvalue(), stderr.getvalue()
        steps.append({"argv": argv, "exit_code": code, "output": text, "stderr": errors})
        stream.write(f"\n$ {PROGRAM_NAME} --book <示例书副本> {' '.join(argv)}\n")
        stream.write(f"[退出码 {code}]\n")
        if show == "full":
            stream.write(text)
        elif show == "stderr":
            stream.write("\n".join("  " + line for line in errors.strip().split("\n")) + "\n")
        elif show == "silent":
            pass
        if code != expect:
            raise WorkshopError(
                f"演示步骤与预期不符：{' '.join(argv)} 期望退出码 {expect}，实际 {code}\n{text}\n{errors}"
            )
        return text

    stream.write(f"{PROGRAM_NAME} 演示 · 场景 {scenario}\n")
    stream.write("示例书及其全部人名、地名、情节均为示例，非正典。\n")
    stream.write("示例书的单章字数下限只有 150 字，是为演示设的；正式书请勿沿用这个玩具级下限。\n")
    stream.write(f"已把示例书复制到：{root}\n")

    run_step(["run", "--chapter", "1"], EXIT_OK, "full")
    stream.write("\n（下面尝试不带确认语锁定——应当被拒绝）\n")
    run_step(["lock", "--chapter", "1"], 2, "stderr")
    run_step(["lock", "--chapter", "1", "--confirm", "锁定第1章"], EXIT_OK, "full")

    if scenario == "accept":
        second = json.loads(run_step(["run", "--chapter", "2", "--json"], EXIT_OK, "silent"))
        stream.write("\n".join(_round_summary(second)) + "\n")
        stream.write("\n（第 2 章还在待审：此时开第 3 章应当被拒绝——默认逐章串行）\n")
        run_step(["run", "--chapter", "3"], 2, "stderr")
    else:
        second = json.loads(run_step(["run", "--chapter", "2", "--json"], EXIT_OK, "silent"))
        stream.write("\n（副本的第 2 章大纲被故意注入了一条信息越权的节拍）\n")
        stream.write("\n".join(_round_summary(second)) + "\n")
        stream.write("\n（带着未决的阻断项锁定——应当被拒绝）\n")
        run_step(["lock", "--chapter", "2", "--confirm", "锁定第2章"], 2, "stderr")
        run_step(["send-back", "--chapter", "2", "--reason", SEND_BACK_REASON], EXIT_OK, "full")
        second_outline.write_text(original, encoding="utf-8")
        stream.write("\n（已恢复第 2 章大纲的原稿，重新走攻防）\n")
        second = json.loads(run_step(["run", "--chapter", "2", "--json"], EXIT_OK, "silent"))
        stream.write("\n".join(_round_summary(second)) + "\n")
        run_step(["lock", "--chapter", "2", "--confirm", "锁定第2章"], EXIT_OK, "full")

    run_step(["status"], EXIT_OK, "full")

    book, state = Book(book_dir), BookState.load(book_dir)
    chapters: Dict[str, Any] = {}
    combined = hashlib.sha256()
    for number in sorted(state.chapters):
        record = state.record(number)
        digest = book.chapter_sha256(number) if book.chapter_path(number).exists() else ""
        chapters[str(number)] = {"state": record.state.value, "state_label": STATE_LABELS[record.state],
                                 "title": record.title, "sha256": digest}
        combined.update(f"{number}:{record.state.value}:{digest}\n".encode("utf-8"))
    receipt = {
        "ok": True,
        "scenario": scenario,
        "workdir": str(root),
        "steps": [{"argv": s["argv"], "exit_code": s["exit_code"]} for s in steps],
        "chapters": chapters,
        "digest": combined.hexdigest(),
        "transcript": sink.getvalue(),
    }
    if created and not keep:
        shutil.rmtree(root, ignore_errors=True)
        receipt["cleaned_up"] = True
    else:
        receipt["cleaned_up"] = False
    if json_only:
        print(json.dumps({k: v for k, v in receipt.items() if k != "transcript"}, ensure_ascii=False, indent=2))
    else:
        stream.write("\n【回执】演示产物均为示例，非正典\n")
        for number, info in chapters.items():
            stream.write(f"  {pad('第 ' + number + ' 章', 10)}{pad(info['state_label'], 10)}摘要值 {info['sha256'][:16]}…\n")
        stream.write(f"  汇总摘要值 {receipt['digest']}\n")
        stream.write("演示结束：每一步的退出码都与预期一致。\n")
        stream.write("临时副本已清理；想保留演示产物，请加 --keep 或用 --workdir 指定目录。\n" if receipt["cleaned_up"]
                     else f"演示副本保留在：{root}\n")
    return receipt
