"""命令行入口。

退出码：0 成功；2 用法错误、状态机拒绝、写前清单未通过或缺作者确认；1 其它未预期错误。
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import __version__
from .agents import BACKENDS, BACKEND_LABELS, ROLE_CARDS, ROLE_ORDER, build_team
from .agents.base import DraftTask
from .audit import audit_draft
from .book import DEFAULT_CONFIG, Book
from .checks import count_chars
from .errors import WorkshopError
from .issues import Issue, format_all
from .ledger import LEDGERS, LedgerSet
from .outline import ChapterOutline
from .resources import PROGRAM_NAME, data_home, template_dir
from .skills import list_skills, load_skill
from .state_machine import STATE_LABELS, AuthorConfirmation, BookState, confirmation_phrase
from .workshop import ROLE_LABELS, RunReport, Workshop

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REJECTED = 2

ROUND_LABELS = {"ACCEPT": "进入待审", "REVISE": "打回重写", "ESCALATE": "带未决问题进入待审"}


# ---- 输出小工具 -------------------------------------------------------------


def display_width(text: str) -> int:
    """终端显示宽度：全角字符算两列。"""
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def pad(text: str, width: int) -> str:
    return text + " " * max(0, width - display_width(text))


def print_lines(lines: Iterable[str]) -> None:
    for line in lines:
        print(line)


def print_issues(issues: List[Issue], indent: str = "    ") -> None:
    if not issues:
        print(f"{indent}无")
        return
    for line in format_all(issues, indent):
        print(line)


# ---- 报告打印 ---------------------------------------------------------------


def print_run_report(report: RunReport, full_checklist: bool = True) -> None:
    print_lines(report.preflight)
    print()
    print(f"【攻防】第 {report.chapter} 章「{report.title}」· 后端 {report.backend}")
    for record in report.rounds:
        decision = record.verdict.decision
        print(f"  第 {record.index} 轮：{decision}（{ROUND_LABELS[decision]}）—— {record.verdict.reason}")
        metrics = record.metrics
        print(
            f"    字数 {metrics.get('chars', 0)}（下限 {metrics.get('min_chars', 0)}）；"
            f"{metrics.get('paragraphs', 0)} 段，平均 {metrics.get('avg_paragraph', 0)} 字，"
            f"最长 {metrics.get('longest_paragraph', 0)} 字，对话段占比 {metrics.get('dialogue_ratio', 0)}"
        )
        for key in ("attacker", "defender", "stylist"):
            print(f"    {ROLE_LABELS[key]}：")
            print_issues(record.issues.get(key, []), "      ")
        print(f"    过程留痕：drafts/{report.chapter:03d}/run-{report.run_number}/round-{record.index:02d}/")
    print()
    print(
        f"【状态】in_progress → pending_review；正文已写入 chapters/{report.chapter:03d}.md"
        f"（摘要值 {report.sha256[:12]}…）"
    )
    print("已停在待审。本章尚未锁定：锁定只能由你来做；工具不会自动锁定，也不会开下一章。")
    print()
    if full_checklist:
        print_lines(report.checklist)
    else:
        print(f"【人工核对清单】共 {len(report.checklist)} 行：{PROGRAM_NAME} --book <书目录> review --chapter {report.chapter}")


def status_rows(book: Book, state: BookState) -> List[Dict[str, Any]]:
    rows = []
    for number in sorted(set(book.outline_numbers()) | set(state.chapters)):
        record = state.record(number)
        title = record.title
        if not title and book.outline_path(number).exists():
            try:
                title = book.read_outline(number).title
            except WorkshopError:
                title = ""
        chars = None
        if book.chapter_path(number).exists():
            try:
                chars = count_chars(book.read_chapter(number).body, str(book.get("chapter.count_method", "visible")))
            except WorkshopError:
                chars = None
        blocking = sum(1 for i in record.open_issues if i.get("severity") == "blocking")
        rows.append({
            "chapter": number, "title": title, "state": record.state.value, "state_label": STATE_LABELS[record.state],
            "chars": chars, "rounds": record.rounds, "blocking": blocking, "warnings": len(record.open_issues) - blocking,
        })
    return rows


def print_status(book: Book, workshop: Workshop) -> None:
    rows = status_rows(book, workshop.state)
    print(f"《{book.title}》  主角 {'、'.join(book.protagonist_names)}  体裁 {book.get('genre') or '未指定'}")
    if not rows:
        print("（outline/chapters/ 下还没有章节大纲）")
    else:
        header, widths = ("章", "标题", "状态", "字数", "轮次", "未决"), (4, 16, 10, 6, 6, 12)
        print("  ".join(pad(cell, width) for cell, width in zip(header, widths)).rstrip())
        for row in rows:
            cells = (
                str(row["chapter"]), row["title"] or "（无大纲）", row["state_label"],
                "—" if row["chars"] is None else str(row["chars"]),
                str(row["rounds"]) if row["rounds"] else "—",
                "—" if not (row["blocking"] or row["warnings"]) else f"阻断 {row['blocking']}／提醒 {row['warnings']}",
            )
            print("  ".join(pad(cell, width) for cell, width in zip(cells, widths)).rstrip())
    print()
    print(f"下一步：{workshop.next_hint()}")


# ---- 命令 -------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    target = _require_book(args)
    genre = None if args.genre in (None, "none") else args.genre
    if genre:
        load_skill(genre)
    book = Book.create(
        target, template_dir=template_dir(), title=args.title, protagonist=args.protagonist,
        genre=genre, min_chars=args.min_chars, overwrite=args.overwrite,
    )
    print(f"已新建书目录：{target}")
    print(
        f"  书名《{book.title}》  主角 {book.config['protagonist'] or '（未填）'}  体裁 {genre or '未指定'}"
        f"  单章字数下限 {book.get('chapter.min_chars')} 字"
    )
    print("接下来：")
    print("  1. 填账本：ledger/ 下十一本账。至少先写人物志、体系与战力账、世界观与势力、读者已知与角色知识、文风审稿规范（含文风范例）。")
    print("  2. 写第 1 章大纲：outline/chapters/001.md（格式见 outline/README.md）。")
    print(f"  3. {PROGRAM_NAME} --book <书目录> run --chapter 1")
    return EXIT_OK


def _require_book(args: argparse.Namespace) -> Path:
    if not args.book:
        raise WorkshopError(f"缺少 --book 书目录。用法：{PROGRAM_NAME} --book <书目录> {args.command} …")
    return Path(args.book)


def _open_workshop(args: argparse.Namespace) -> Workshop:
    book = Book(_require_book(args))
    return Workshop(book, build_team(getattr(args, "backend", "local"), book.config))


def _print_run(report: RunReport, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print_run_report(report)


def cmd_run(args: argparse.Namespace) -> int:
    report = _open_workshop(args).run(args.chapter, allow_previous_unlocked=args.allow_previous_unlocked, max_rounds=args.max_rounds)
    _print_run(report, args.json)
    return EXIT_OK


def cmd_submit(args: argparse.Namespace) -> int:
    report = _open_workshop(args).submit_existing(args.chapter, allow_previous_unlocked=args.allow_previous_unlocked)
    _print_run(report, args.json)
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    workshop = _open_workshop(args)
    if args.json:
        payload = {"book": workshop.book.title, "chapters": status_rows(workshop.book, workshop.state), "next": workshop.next_hint()}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_status(workshop.book, workshop)
    return EXIT_OK


def cmd_review(args: argparse.Namespace) -> int:
    workshop = _open_workshop(args)
    view = workshop.review_view(args.chapter)
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
        return EXIT_OK
    print(f"【待审】第 {args.chapter} 章「{view['title']}」  {view['chars']} 字  攻防 {view['rounds']} 轮  摘要值 {view['sha256'][:12]}…")
    if view["edited_after_review"]:
        print("[!] 正文在进入待审之后被改动过：锁定时需要 --accept-edits，或先重新 submit")
    print("流转：")
    for event in view["history"]:
        note = f"（{event['note']}）" if event.get("note") else ""
        print(f"  - {event['at']}  {event['action']}  {event['from']} → {event['to']}{note}")
    print()
    print_lines(view["checklist"])
    if args.draft:
        print()
        print(f"─── 正文（chapters/{args.chapter:03d}.md）───")
        print(workshop.book.read_chapter(args.chapter).body)
    return EXIT_OK


def _confirmation(args: argparse.Namespace, action: str) -> Optional[AuthorConfirmation]:
    """作者给了与章号逐一对应的确认语才返回确认；交互终端里可以当场输入。"""
    phrase = confirmation_phrase(action, args.chapter)
    statement = args.confirm
    if statement is None and sys.stdin.isatty():
        statement = input(f"请原样输入「{phrase}」以确认：").strip()
    if statement is None:
        return None
    return AuthorConfirmation(chapter=args.chapter, statement=statement.strip())


def cmd_lock(args: argparse.Namespace) -> int:
    result = _open_workshop(args).lock(
        args.chapter, _confirmation(args, "lock"), accept_edits=args.accept_edits, accept_issues=args.accept_issues
    )
    print(f"已锁定第 {result.chapter} 章「{result.title}」（{result.chars} 字；摘要值 {result.sha256[:12]}…）")
    if result.edited_after_review:
        print("注意：正文在待审后被改动过，以当前文件为准。改动后的机械复核：")
        print_issues(result.rechecked)
    if result.accepted_issues:
        print(f"注意：你接受了 {result.accepted_issues} 条未决的阻断项，已记入作者决策日志。")
    print("账本已更新：")
    for receipt in result.receipts:
        print(f"  - {receipt}")
    return EXIT_OK


def cmd_send_back(args: argparse.Namespace) -> int:
    _open_workshop(args).send_back(args.chapter, args.reason)
    print(f"已退回第 {args.chapter} 章重写。理由会进入下一轮的写作上下文。")
    print(f"下一步：修订大纲或账本，然后 {PROGRAM_NAME} --book <书目录> run --chapter {args.chapter}")
    return EXIT_OK


def cmd_withdraw(args: argparse.Namespace) -> int:
    _open_workshop(args).withdraw(args.chapter, args.reason)
    print(f"已撤回第 {args.chapter} 章的当前稿，回到待写。")
    return EXIT_OK


def cmd_unlock(args: argparse.Namespace) -> int:
    later = _open_workshop(args).unlock(args.chapter, _confirmation(args, "unlock"), args.reason)
    print(f"已解锁第 {args.chapter} 章，回到写作中。账本不会自动回滚。")
    if later:
        print(f"[!] 其后第 {'、'.join(str(n) for n in later)} 章仍是锁定状态，请逐章复核是否受牵连。")
    print("下一步：修改正文后用 submit 重新走一轮攻防，再由你确认锁定。")
    return EXIT_OK


def cmd_export(args: argparse.Namespace) -> int:
    workshop = _open_workshop(args)
    text = workshop.export_locked()
    if not text:
        print("没有已锁定的章，未生成正文。")
        return EXIT_OK
    target = Path(args.out) if args.out else workshop.book.root / "正文.md"
    target.write_text(text, encoding="utf-8")
    print(f"已导出 {len(workshop.state.locked_chapters())} 章已锁定正文：{workshop.book.relative(target)}")
    return EXIT_OK


def cmd_check(args: argparse.Namespace) -> int:
    """只做校验，不动状态：机械校验，外加（给了章号时）对照账本的核对。"""
    book = Book(args.book) if args.book else None
    config = book.config if book else copy.deepcopy(DEFAULT_CONFIG)
    if not book:
        config["chapter"]["min_chars"] = 0
    if args.file:
        body, label = Path(args.file).read_text(encoding="utf-8"), Path(args.file).name
        outline = ChapterOutline(number=args.chapter or 0, title="", fields={}, beats=[], summary="", raw="")
    elif book and args.chapter is not None:
        text = book.read_chapter(args.chapter)
        body, label = text.body, text.heading
        outline = book.read_outline(args.chapter)
    else:
        print("check 需要 --book 与 --chapter，或 --file", file=sys.stderr)
        return EXIT_REJECTED
    task = DraftTask(
        chapter=outline.number, outline=outline, round_index=1, max_rounds=1,
        min_chars=int(config["chapter"]["min_chars"]), count_method=str(config["chapter"]["count_method"]),
        banned_words=[str(w) for w in config["checks"]["banned_words"]], protagonist=[str(config["protagonist"])] if config["protagonist"] else [],
        severity_options={"number_check": config["checks"]["number_check"], "unregistered_place": config["checks"]["unregistered_place"]},
    )
    team = build_team("local", config)
    issues = list(team.stylist.review(body, task).issues)
    if book and not args.file:
        issues += audit_draft(body, outline, args.chapter, LedgerSet(book.ledger_dir), task.severity_options)
    order = {"blocking": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: (order[i.severity], i.category))
    print(f"【校验】{label}  {count_chars(body, task.count_method)} 字（下限 {task.min_chars}）")
    print_issues(issues, "  ")
    hard = sum(1 for i in issues if i.is_blocking)
    print(f"合计：阻断 {hard} 条，提醒与备注 {len(issues) - hard} 条")
    return EXIT_OK if not hard else EXIT_REJECTED


def cmd_roles(args: argparse.Namespace) -> int:
    for key in ROLE_ORDER:
        card = ROLE_CARDS[key]
        print(f"【{card.name}】（{key}）")
        for label, text in (("责任边界", card.boundary), ("输入", card.inputs), ("输出", card.outputs), ("停止条件", card.stop), ("不得", card.must_not)):
            print(f"  {label}：{text}")
        print()
    return EXIT_OK


def cmd_skills(args: argparse.Namespace) -> int:
    if args.key:
        print(load_skill(args.key).render())
        return EXIT_OK
    for skill in list_skills():
        print(f"{skill.key}  {skill.name}  {skill.description}")
    print()
    print("新增体裁：在 skills/ 下建一个目录，放一份 SKILL.md（开头写 name 与 description 两行元信息），再把 book.json 的 genre 指向它。")
    return EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    print(f"{PROGRAM_NAME} {__version__}  Python {sys.version.split()[0]}")
    try:
        data_home()
        print("数据目录：正常（templates/、skills/ 可用）")
    except WorkshopError as exc:
        print(f"数据目录：缺失——{exc}")
    try:
        print("技能：" + "、".join(f"{s.key}（{s.name}）" for s in list_skills()))
    except WorkshopError as exc:
        print(f"技能：缺失——{exc}")
    for backend in BACKENDS:
        if backend == "local":
            detail = "可用；不需要网络或密钥"
        elif backend == "model":
            names = ("NOVEL_WORKSHOP_MODEL_BASE_URL", "NOVEL_WORKSHOP_MODEL_NAME")
            detail = "已配置" if all(os.environ.get(name) for name in names) else "未配置（需要环境变量 " + "、".join(names) + "）"
        else:
            found = shutil.which("dsh") is not None
            detail = "未检测到 dsh 可执行文件；不需要它" if not found else "检测到 dsh 可执行文件；适配层未在真实 dsh 上验证过"
        print(f"后端 {backend}（{BACKEND_LABELS[backend]}）：{detail}")
    if args.book:
        book = Book(args.book)
        ledgers = LedgerSet(book.ledger_dir)
        missing = [LEDGERS[key][0] for key in LEDGERS if not ledgers.path(key).exists()]
        print(f"书目录《{book.title}》：账本 " + ("十一本齐全" if not missing else "缺 " + "、".join(missing)))
    return EXIT_OK


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import run_demo  # 延迟导入：demo 要调用本模块的 main

    receipt = run_demo(args.workdir, args.scenario, json_only=args.json, keep=args.keep)
    return EXIT_OK if receipt["ok"] else EXIT_ERROR


# ---- 解析器 -----------------------------------------------------------------

GENRES = ("xuanhuan", "xianxia")


def _add_backend_arguments(parser: argparse.ArgumentParser, with_rounds: bool) -> None:
    parser.add_argument("--backend", choices=BACKENDS, default="local", help="角色后端（默认 local：不调用外部服务）")
    if with_rounds:
        parser.add_argument("--max-rounds", type=int, default=None, help="覆盖 book.json 里的单章攻防轮次上限（1 到 5）")
    parser.add_argument("--allow-previous-unlocked", action="store_true", help="非默认参数：上一章未锁定也开工，会记入作者决策日志")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出报告")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description="多智能体中文小说产出工坊：逐章确认、攻防校验与账本状态机。默认逐章串行，一章一确认，确认后锁定。",
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    parser.add_argument("--book", default=None, metavar="书目录", help="书目录；写在子命令之前或之后都可以")
    sub = parser.add_subparsers(dest="command", metavar="命令")

    p = sub.add_parser("init", help="新建书目录（复制模板）")
    p.add_argument("--title", required=True, help="书名")
    p.add_argument("--protagonist", default="", help="主角姓名（开篇校验用）")
    p.add_argument("--genre", choices=GENRES + ("none",), default="none", help="体裁技能；none 表示未指定")
    p.add_argument("--min-chars", type=int, default=None, help="单章字数下限（默认 2000）")
    p.add_argument("--overwrite", action="store_true", help="允许并入非空目录")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("status", help="各章状态与下一步")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("run", help="对一章走攻防：起草、攻击、防御、文风校验、裁决，至多 N 轮，停在待审")
    p.add_argument("--chapter", type=int, required=True)
    _add_backend_arguments(p, with_rounds=True)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("submit", help="不重新起草：对现有章文件跑一轮攻防后提交待审")
    p.add_argument("--chapter", type=int, required=True)
    _add_backend_arguments(p, with_rounds=False)
    p.set_defaults(func=cmd_submit)

    p = sub.add_parser("review", help="查看待审的章：未决问题、待落账事项、人工核对清单")
    p.add_argument("--chapter", type=int, required=True)
    p.add_argument("--draft", action="store_true", help="同时打印正文")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("lock", help="锁定待审的章（只有作者能做；逐章确认）")
    p.add_argument("--chapter", type=int, required=True)
    p.add_argument("--confirm", metavar="确认语", default=None, help="形如「锁定第3章」，须与章号一致")
    p.add_argument("--accept-edits", action="store_true", help="正文在待审后被改动时，确认以当前文件为准")
    p.add_argument("--accept-issues", action="store_true", help="明确接受仍未决的阻断项")
    p.set_defaults(func=cmd_lock)

    for name, func, text in (
        ("send-back", cmd_send_back, "待审 → 写作中：退回重写，理由进入下一轮上下文"),
        ("withdraw", cmd_withdraw, "写作中 → 待写：撤回当前稿"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--chapter", type=int, required=True)
        p.add_argument("--reason", required=True, help="书面理由（必填）")
        p.set_defaults(func=func)

    p = sub.add_parser("unlock", help="已锁定 → 写作中：改锁定章（逐章确认并写明原因）")
    p.add_argument("--chapter", type=int, required=True)
    p.add_argument("--confirm", metavar="确认语", default=None, help="形如「解锁第3章」，须与章号一致")
    p.add_argument("--reason", required=True, help="书面理由（必填）")
    p.set_defaults(func=cmd_unlock)

    p = sub.add_parser("export", help="把已锁定的章按顺序合成一份正文")
    p.add_argument("--out", default=None, help="输出文件（默认 书目录/正文.md）")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("check", help="只做校验，不动状态")
    p.add_argument("--chapter", type=int, default=None)
    p.add_argument("--file", default=None, help="校验任意文本文件（只做机械校验）")
    p.set_defaults(func=cmd_check)

    sub.add_parser("roles", help="打印五个角色的责任边界、输入、输出、停止条件").set_defaults(func=cmd_roles)

    p = sub.add_parser("skills", help="列出或查看小说家技能")
    p.add_argument("key", nargs="?", default=None)
    p.set_defaults(func=cmd_skills)

    p = sub.add_parser("doctor", help="环境自检：数据目录、技能、各后端是否可用")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("demo", help="在示例书的临时副本上演示一章攻防、人工确认与锁定")
    p.add_argument("--workdir", default=None, help="演示目录（默认新建临时目录，成功后清理）")
    p.add_argument("--keep", action="store_true", help="演示成功后保留临时副本")
    p.add_argument("--scenario", choices=("accept", "escalate"), default="accept",
                   help="accept：修订后通过；escalate：轮次用尽后带问题清单进入待审，再退回修订")
    p.add_argument("--json", action="store_true", help="只输出演示回执")
    p.set_defaults(func=cmd_demo)
    return parser


def hoist_book(argv: List[str]) -> List[str]:
    """把写在子命令之后的 ``--book`` 挪到最前面，两种写法都接受。"""
    book: Optional[str] = None
    rest: List[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--book" and index + 1 < len(argv):
            book, index = argv[index + 1], index + 2
            continue
        if token.startswith("--book="):
            book, index = token.split("=", 1)[1], index + 1
            continue
        rest.append(token)
        index += 1
    return (["--book", book] if book is not None else []) + rest


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):  # pragma: no cover - 被重定向到不支持的对象时忽略
                pass
    parser = build_parser()
    args = parser.parse_args(hoist_book(list(sys.argv[1:] if argv is None else argv)))
    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_REJECTED
    try:
        return args.func(args)
    except WorkshopError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_REJECTED
    except KeyboardInterrupt:
        print("已中断。", file=sys.stderr)
        return 130
