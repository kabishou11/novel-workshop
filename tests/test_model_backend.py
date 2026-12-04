"""可选模型后端：只用本机桩服务验证请求格式、响应解析与一轮完整的攻防。不访问外网。"""

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from . import support
from novel_workshop.agents import build_team
from novel_workshop.agents.model import ENV_API_KEY, ENV_BASE_URL, ENV_MODEL, HttpChatClient, clean_prose, parse_issues
from novel_workshop.errors import BackendError
from novel_workshop.issues import BLOCKING, WARNING
from novel_workshop.state_machine import AuthorConfirmation, ChapterState
from novel_workshop.workshop import Workshop

PROSE = "\n".join([
    "陆青禾把布鞋提在手里，赤脚走上青溪渡的跳板。雾气贴着水面漫上来，她离家的第十二个年头就这样开始了。",
    "渡伯蹲在船头抽烟，抬眼看了看她腰间的旧铜铃，没有说话。船板上落着一层薄薄的水。",
    "她数出三文钱放在船板上。渡伯把钱收进袖子里，仍然没有起身。",
    "她只好转身走向岸边的石碑，想看清碑上刻的是什么。碑面被水汽打湿，字迹模糊。",
    "石碑背面的刻痕在雾里亮了一下，又暗了下去。",
])

REVIEW = '{"issues": [{"category": "节奏", "severity": "warning", "message": "船上的段落偏慢", "evidence": "船板上落着一层薄薄的水", "suggestion": "并进上一段"}]}'
EMPTY = '{"issues": []}'


class StubHandler(BaseHTTPRequestHandler):
    """本机桩：按系统提示区分角色，回放预先写好的回答。"""

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        self.server.requests.append(
            {"path": self.path, "payload": payload, "authorization": self.headers.get("Authorization")}
        )
        status = self.server.status
        if status == 418:
            body = {"unexpected": True}
        elif status != 200:
            body = {"error": {"message": "stub failure"}}
        else:
            system = payload["messages"][0]["content"]
            content = "```\n" + PROSE + "\n```" if "你是「主笔」" in system else REVIEW
            body = {"choices": [{"message": {"role": "assistant", "content": content}}]}
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class StubServer:
    def __init__(self):
        self.server = HTTPServer(("127.0.0.1", 0), StubHandler)
        self.server.requests = []
        self.server.status = 200
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


class HttpChatClientCase(unittest.TestCase):
    def setUp(self):
        self.stub = StubServer()
        self.stub.__enter__()
        self.client = HttpChatClient(self.stub.base_url, api_key="stub-key", model="stub-model")

    def tearDown(self):
        self.stub.__exit__(None, None, None)

    def test_request_shape_and_response(self):
        self.assertEqual(self.client.complete("系统提示", "用户输入"), REVIEW)
        request = self.stub.server.requests[-1]
        self.assertEqual(request["path"], "/v1/chat/completions")
        self.assertEqual(request["authorization"], "Bearer stub-key")
        self.assertEqual(request["payload"]["model"], "stub-model")
        self.assertEqual([m["role"] for m in request["payload"]["messages"]], ["system", "user"])
        self.assertEqual(request["payload"]["messages"][1]["content"], "用户输入")
        self.assertFalse(request["payload"]["stream"])

    def test_http_error_and_malformed_response(self):
        self.stub.server.status = 500
        with self.assertRaises(BackendError) as caught:
            self.client.complete("s", "u")
        self.assertIn("HTTP 500", str(caught.exception))
        self.stub.server.status = 418
        with self.assertRaises(BackendError):
            self.client.complete("s", "u")

    def test_unreachable_service(self):
        client = HttpChatClient("http://127.0.0.1:9/v1", api_key="", model="m", timeout=3)
        with self.assertRaises(BackendError):
            client.complete("s", "u")

    def test_from_env(self):
        saved = {name: os.environ.get(name) for name in (ENV_BASE_URL, ENV_API_KEY, ENV_MODEL)}
        try:
            for name in saved:
                os.environ.pop(name, None)
            with self.assertRaises(BackendError) as caught:
                HttpChatClient.from_env()
            self.assertIn(ENV_BASE_URL, str(caught.exception))
            self.assertIn(ENV_MODEL, str(caught.exception))
            os.environ.update({ENV_BASE_URL: " http://example.invalid/v1 ", ENV_MODEL: "m", ENV_API_KEY: "k"})
            client = HttpChatClient.from_env()
            self.assertEqual((client.base_url, client.model, client.api_key), ("http://example.invalid/v1", "m", "k"))
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_clean_prose(self):
        fenced = "好的，以下是正文：\n```text\n第1章 青溪渡\n\n第一段。\n\n\n\n第二段。\n```\n希望有帮助。"
        self.assertEqual(clean_prose(fenced), "第一段。\n\n第二段。")
        self.assertEqual(clean_prose("# 第3章 山门\n\n正文。\n"), "正文。")

    def test_parse_issues(self):
        issues = parse_issues(REVIEW, "攻击方")
        self.assertEqual([(i.category, i.severity, i.source) for i in issues], [("节奏", WARNING, "攻击方")])
        self.assertEqual(parse_issues("```json\n" + EMPTY + "\n```", "攻击方"), [])
        loose = parse_issues('{"issues": [{"category": "破绽", "severity": "也许吧", "message": "说不通"}]}', "防御方")
        self.assertEqual(loose[0].severity, WARNING)  # 未知严重程度按提醒处理
        for bad in ("我觉得写得不错。", "{not json}", '{"comments": []}', ""):
            with self.assertRaises(BackendError):
                parse_issues(bad, "攻击方")


class FakeClient:
    """进程内的替身：不经过网络。"""

    def __init__(self, attacker_reply=EMPTY, defender_reply=EMPTY, stylist_reply=EMPTY):
        self.replies = {"攻击方": attacker_reply, "防御方": defender_reply, "文风校验": stylist_reply}
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        for role, reply in self.replies.items():
            if f"你是「{role}」" in system:
                return reply
        if "你是「主笔」" in system:
            return "```\n" + PROSE + "\n```"
        raise AssertionError(f"意料之外的系统提示：{system[:40]}")


class ModelTeamCase(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.book, self.state, self.ledgers = support.open_sample(Path(self.tmp.name) / "book")

    def tearDown(self):
        self.tmp.cleanup()

    def test_model_team_runs_one_chapter_over_http(self):
        with StubServer() as stub:
            team = build_team("model", self.book.config, client=HttpChatClient(stub.base_url, "k", "m"))
            workshop = Workshop(self.book, team, self.ledgers, self.state)
            report = workshop.run(1)
            self.assertEqual([r.verdict.decision for r in report.rounds], ["ACCEPT"])
            self.assertEqual(self.state.state_of(1), ChapterState.PENDING_REVIEW)
            self.assertEqual(self.book.read_chapter(1).body, PROSE)
            self.assertEqual(report.rounds[0].issues["attacker"][0].category, "节奏")
            self.assertEqual(len(stub.server.requests), 4)  # 主笔、攻击方、防御方、文风校验各一次
            first_prompt = stub.server.requests[0]["payload"]["messages"][1]["content"]
            self.assertTrue(first_prompt.rstrip().endswith("（本章是全书第一章，没有上一章结尾）"))
            self.assertIn("## 文风范例", first_prompt)
            workshop.lock(1, AuthorConfirmation(1, "锁定第1章"))
            self.assertEqual(workshop.run(2).verdict.decision, "ACCEPT")
            second_prompt = stub.server.requests[4]["payload"]["messages"][1]["content"]
            self.assertTrue(second_prompt.rstrip().endswith(PROSE.rstrip()))  # 最后读到的是上一章结尾原文

    def test_unparseable_review_is_never_a_silent_pass(self):
        fake = FakeClient(attacker_reply="我觉得写得不错。")
        team = build_team("model", self.book.config, client=fake)
        report = Workshop(self.book, team, self.ledgers, self.state).run(1)
        self.assertEqual([r.verdict.decision for r in report.rounds], ["REVISE", "ESCALATE"])
        self.assertTrue(any(i.category == "流程" and i.severity == BLOCKING for i in report.open_issues))
        self.assertEqual(self.state.state_of(1), ChapterState.PENDING_REVIEW)

    def test_model_flags_are_merged_with_mechanical_checks(self):
        leak = '{"issues": [{"category": "信息越权", "severity": "blocking", "message": "渡伯不该知道铃的来历"}]}'
        fake = FakeClient(defender_reply=leak, stylist_reply=REVIEW)
        team = build_team("model", self.book.config, client=fake)
        report = Workshop(self.book, team, self.ledgers, self.state).run(1, max_rounds=1)
        self.assertEqual(report.verdict.decision, "ESCALATE")
        defender = report.rounds[0].issues["defender"]
        self.assertTrue(any(i.category == "信息越权" and i.source == "防御方" for i in defender))
        self.assertEqual(report.rounds[0].issues["stylist"][0].category, "节奏")


if __name__ == "__main__":
    unittest.main()
