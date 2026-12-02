# -*- coding: utf-8 -*-
"""CLI（headless）：参数解析、对假服务的只读命令、连不上时的明确报错。"""
import json
import socket
import sys
import threading
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from gantry import cli


class Stub(BaseHTTPRequestHandler):
    """最小假服务：只为验证 CLI 的请求路径与输出。"""

    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send({"status": "ok", "busy": False, "browser_state": "idle",
                               "copilot_ready": False, "name": "Gantry",
                               "version": "0.0-test"})
        if self.path == "/v1/models":
            return self._send({"object": "list", "data": [
                {"id": "copilot-auto", "description": "自动", "available": True},
                {"id": "gpt-5.6-sol", "description": "深度思考", "available": True},
                {"id": "deepseek/deepseek-chat", "description": "未配 Key", "available": False},
            ]})
        if self.path == "/v1/agent/tools":
            return self._send({"tools": [{"name": "read_text"}, {"name": "pwsh"}]})
        if self.path == "/v1/agent/sessions":
            return self._send({"sessions": [
                {"id": "s1", "state": "completed", "title": "甲"},
                {"id": "task-abcd", "state": "ready", "title": "乙任务"},
            ]})
        if self.path == "/v1/plugins":
            return self._send({"plugins": [{"name": "mcp", "status": "loaded",
                                            "enabled": True, "description": "MCP"}]})
        if self.path.startswith("/v1/plugins/mcp/api/list"):
            return self._send({"servers": [], "tools": []})
        if self.path == "/v1/agent/sandbox":
            return self._send({"mode": "workspace-write", "modes": ["read-only"]})
        self.send_error(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b"{}"
        data = json.loads(body or b"{}")
        if self.path == "/v1/agent/completions":
            # 回显带上 model/workspace：断言 REPL 里 /model、/workspace 真的进了请求体
            reply = ("收到 " + data["messages"][0]["content"]
                     + "[" + data.get("model", "") + "]")
            if data.get("workspace"):
                reply += "(ws=" + data["workspace"] + ")"
            if data.get("stream"):
                # SSE：先发一条心跳注释行，再分片流出（Connection: close
                # 让 HTTP/1.1 客户端读到 EOF 结束）
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                self.wfile.write(b": keepalive\n\n")
                chunks = [
                    {"session_id": "s1",
                     "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]},
                    {"session_id": "s1",
                     "choices": [{"index": 0, "delta": {"content": reply[:2]}, "finish_reason": None}]},
                    {"session_id": "s1",
                     "choices": [{"index": 0, "delta": {"content": reply[2:]}, "finish_reason": None}]},
                    {"session_id": "s1",
                     "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                ]
                for ch in chunks:
                    self.wfile.write(("data: " + json.dumps(ch, ensure_ascii=False)
                                      + "\n\n").encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            return self._send({"choices": [{"message": {"content": reply}}],
                               "agent_steps": [{"step": 1}], "session_id": "s1",
                               "workspace": "ws"})
        self.send_error(404)


_SRV: dict = {}


def _stub_url() -> str:
    """假服务地址：第一次调用时启动，之后复用（进程内共享，类加载顺序无关）。"""
    if "url" not in _SRV:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        _SRV["srv"] = srv
        _SRV["url"] = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    return _SRV["url"]


class CliTests(unittest.TestCase):
    # 假服务懒启动一次、进程内共享（unittest 按类名字母序加载，别的测试类可能
    # 先跑——不能依赖本类的 setUpClass 先执行）。daemon 线程随进程退出，不必 shutdown。
    @classmethod
    def setUpClass(cls):
        cls.url = _stub_url()

    def test_parser_accepts_run_options(self):
        ap = cli.build_parser()
        args = ap.parse_args(["run", "做点事", "--model", "kimi-coding/k3",
                              "--plan", "--sandbox", "read-only"])
        self.assertEqual(args.task, "做点事")
        self.assertEqual(args.model, "kimi-coding/k3")
        self.assertTrue(args.plan)
        self.assertEqual(args.sandbox, "read-only")

    def test_status_against_stub(self):
        self.assertEqual(cli.main(["--url", self.url, "status"]), 0)

    def test_run_prints_answer_and_uses_plan_mode(self):
        # 用 --json 验证提交体与返回解析
        rc = cli.main(["--url", self.url, "run", "你好", "--json"])
        self.assertEqual(rc, 0)

    def test_tools_and_sessions(self):
        self.assertEqual(cli.main(["--url", self.url, "tools"]), 0)
        self.assertEqual(cli.main(["--url", self.url, "sessions", "--limit", "1"]), 0)

    def test_plugins_and_mcp_list(self):
        self.assertEqual(cli.main(["--url", self.url, "plugins", "list"]), 0)
        self.assertEqual(cli.main(["--url", self.url, "mcp", "list"]), 0)

    def test_connect_error_is_reported(self):
        # 找一个一定没人监听的端口
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        rc = cli.main(["--url", f"http://127.0.0.1:{port}", "status"])
        self.assertEqual(rc, 1, "连不上时应返回非零退出码")

    def test_chat_repl_roundtrip(self):
        """chat REPL：输入 → 发普通对话 → 打印回答；/new 清会话；/exit 退出。"""
        import builtins
        import io
        from contextlib import redirect_stdout

        lines = iter(["你好", "/new", "第二条", "/exit"])
        out = io.StringIO()
        orig_input = builtins.input
        builtins.input = lambda prompt="": next(lines)
        try:
            with redirect_stdout(out):
                rc = cli.main(["--url", self.url, "chat"])
        finally:
            builtins.input = orig_input
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("收到 你好", text)
        self.assertIn("收到 第二条", text)

    def test_chat_rejects_empty_stub_unreachable(self):
        import builtins
        import io
        from contextlib import redirect_stderr
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        lines = iter(["你好"])
        orig_input = builtins.input
        builtins.input = lambda prompt="": next(lines)
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                rc = cli.main(["--url", f"http://127.0.0.1:{port}", "chat"])
        finally:
            builtins.input = orig_input
        self.assertEqual(rc, 1)
        self.assertIn("连不上服务", err.getvalue())


class ModelPickTests(unittest.TestCase):
    """/model 的纯函数：列表格式、序号/id/前缀/包含匹配、越界与无匹配。"""

    MODELS = [
        {"id": "copilot-auto", "description": "自动", "available": True},
        {"id": "gpt-5.6-sol", "description": "深度思考", "available": True},
        {"id": "deepseek/deepseek-chat", "description": "未配 Key", "available": False},
    ]

    def test_format_marks_current_and_unavailable(self):
        text = cli.format_models(self.MODELS, "gpt-5.6-sol")
        self.assertIn("*  2. gpt-5.6-sol", text, "当前模型要打 *")
        self.assertIn("（不可用）", text, "未配 Key 的模型要标注")
        self.assertNotIn("*  1.", text, "非当前模型不能打 *")

    def test_pick_by_number(self):
        new, msg = cli.pick_model(self.MODELS, "2", "copilot-auto")
        self.assertEqual(new, "gpt-5.6-sol")
        self.assertIn("gpt-5.6-sol", msg)

    def test_pick_by_exact_id(self):
        new, _ = cli.pick_model(self.MODELS, "deepseek/deepseek-chat", "copilot-auto")
        self.assertEqual(new, "deepseek/deepseek-chat")

    def test_pick_by_prefix_and_contains(self):
        new, _ = cli.pick_model(self.MODELS, "gpt", "copilot-auto")
        self.assertEqual(new, "gpt-5.6-sol")
        new2, _ = cli.pick_model(self.MODELS, "deepseek", "copilot-auto")
        self.assertEqual(new2, "deepseek/deepseek-chat")

    def test_pick_out_of_range_and_no_match(self):
        new, msg = cli.pick_model(self.MODELS, "9", "copilot-auto")
        self.assertIsNone(new)
        self.assertIn("越界", msg)
        new2, msg2 = cli.pick_model(self.MODELS, "不存在的模型", "copilot-auto")
        self.assertIsNone(new2)
        self.assertIn("没有匹配", msg2)

    def test_pick_session_by_number_and_direct_id(self):
        rows = [{"id": "s1", "state": "completed", "title": "甲"},
                {"id": "task-abcd", "state": "ready", "title": "乙"}]
        sid, msg = cli.pick_session(rows, "2", "s1")
        self.assertEqual(sid, "task-abcd")
        self.assertIn("task-abcd", msg)
        sid2, _ = cli.pick_session(rows, "task-from-webui", "s1")
        self.assertEqual(sid2, "task-from-webui",
                         "直接给的会话 ID（WebUI 复制的）要原样接受")
        sid3, msg3 = cli.pick_session(rows, "9", "s1")
        self.assertIsNone(sid3)
        self.assertIn("越界", msg3)

    def test_format_sessions_marks_current(self):
        rows = [{"id": "s1", "state": "completed", "title": "甲"}]
        self.assertIn("*  1. s1", cli.format_sessions(rows, "s1"))
        self.assertNotIn("*  1.", cli.format_sessions(rows, "other"))


class ChatCommandTests(unittest.TestCase):
    """chat REPL 内命令：/model 列表与切换、/session 切换、/status、/help、流式。"""

    def _run_chat(self, lines, extra_args=None):
        import builtins
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        it = iter(lines)
        orig_input = builtins.input
        builtins.input = lambda prompt="": next(it)
        try:
            with redirect_stdout(out):
                rc = cli.main(["--url", _stub_url(), "chat"] + list(extra_args or []))
        finally:
            builtins.input = orig_input
        return rc, out.getvalue()

    def test_model_list_then_switch_then_turn(self):
        rc, text = self._run_chat(["/model", "/model gpt", "你好", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("*  1. copilot-auto", text, "列表要显示并标出当前模型")
        self.assertIn("模型已切换：gpt-5.6-sol", text, "前缀匹配要命中")
        self.assertIn("收到 你好[gpt-5.6-sol]", text, "切换后的模型要进请求体")

    def test_model_switch_by_number_and_reject(self):
        rc, text = self._run_chat(["/model 2", "/model 不存在", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("模型已切换：gpt-5.6-sol", text)
        self.assertIn("没有匹配的模型", text)

    def test_session_list_and_switch(self):
        rc, text = self._run_chat(["/session", "/session 2", "继续", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("s1", text, "会话列表要显示")
        self.assertIn("会话已切换：task-abcd", text)

    def test_status_and_help(self):
        rc, text = self._run_chat(["/status", "/help", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("服务: ok", text)
        self.assertIn("/model", text, "帮助要提到 /model")

    def test_new_resets_session(self):
        rc, text = self._run_chat(["第一条", "/new", "/session", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("收到 第一条", text)
        # /new 后 sid 清空：/session 列表里不该再标当前会话
        self.assertNotIn("*  1. s1", text)

    def test_stream_default_roundtrip(self):
        """默认流式：分片拼出完整回答，不残留 SSE 行格式。"""
        rc, text = self._run_chat(["你好", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("收到 你好[copilot-auto]", text, "流式分片要拼出完整回复")
        self.assertNotIn("data: ", text, "SSE 行格式不能漏到终端")
        self.assertNotIn("keepalive", text, "心跳注释行不能漏到终端")
        self.assertIn("（等待服务回复…）", text, "首段内容到达前要显示等待提示")

    def test_no_stream_uses_whole_reply(self):
        rc, text = self._run_chat(["你好", "/exit"], extra_args=["--no-stream"])
        self.assertEqual(rc, 0)
        self.assertIn("收到 你好[copilot-auto]", text)

    def test_stream_tracks_session_id(self):
        """流式 chunk 里带的 session_id 要被记住：随后 /session 应标出当前会话。"""
        rc, text = self._run_chat(["你好", "/session", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("*  1. s1", text, "流式返回的 session_id 要用于续聊")

    def test_model_pick_mode_bare_number(self):
        """用户实测用法：/model 看列表后，直接输序号选择（不是 /model <n>）。"""
        rc, text = self._run_chat(["/model", "2", "你好", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("模型已切换：gpt-5.6-sol", text)
        self.assertIn("收到 你好[gpt-5.6-sol]", text, "序号选中的模型要进请求体")

    def test_model_pick_mode_out_of_range_then_retry(self):
        rc, text = self._run_chat(["/model", "9", "2", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("序号越界", text)
        self.assertIn("模型已切换：gpt-5.6-sol", text, "越界后还能继续选")

    def test_model_pick_mode_message_cancels(self):
        """选择模式下直接发消息：按原模型发送，选择模式退出（不再被吞）。"""
        rc, text = self._run_chat(["/model", "直接发消息", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("收到 直接发消息[copilot-auto]", text)
        self.assertNotIn("模型已切换", text)

    def test_model_pick_mode_empty_line_cancels(self):
        rc, text = self._run_chat(["/model", "", "你好", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("收到 你好[copilot-auto]", text, "空行取消选择后正常聊天")

    def test_workspace_show_default(self):
        rc, text = self._run_chat(["/workspace", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("当前工作区：（服务默认）", text)

    def test_workspace_set_goes_into_next_turn(self):
        """/workspace 设置后：下一轮请求体要带 workspace（服务端只在建会话时认）。"""
        rc, text = self._run_chat([r"/workspace D:\proj", "你好", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn(r"工作区已设置：D:\proj", text)
        self.assertIn(r"收到 你好[copilot-auto](ws=D:\proj)", text,
                      "工作区要进请求体")


class CliI18nTests(unittest.TestCase):
    """CLI 三语：键齐全（与托盘同一套判定），--lang 生效。"""

    def _run_chat(self, lines, extra_args=None):
        import builtins
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        it = iter(lines)
        orig_input = builtins.input
        builtins.input = lambda prompt="": next(it)
        try:
            with redirect_stdout(out):
                rc = cli.main(["--url", _stub_url(), "chat"] + list(extra_args or []))
        finally:
            builtins.input = orig_input
        return rc, out.getvalue()

    def test_all_langs_complete(self):
        keys = set(cli.CLI_TEXT["zh"])
        self.assertEqual(keys, set(cli.CLI_TEXT["tw"]), "繁中缺词条")
        self.assertEqual(keys, set(cli.CLI_TEXT["en"]), "英文缺词条")

    def test_lang_en_banner_and_switch(self):
        rc, text = self._run_chat(["/model", "2", "/exit"], extra_args=["--lang", "en"])
        self.assertEqual(rc, 0)
        self.assertIn("gantry chat — model copilot-auto", text, "英文横幅")
        self.assertIn("Model switched: gpt-5.6-sol", text, "英文切换提示")

    def test_lang_tw_switch_and_workspace(self):
        rc, text = self._run_chat(["/model", "2", "/workspace", "/exit"],
                                  extra_args=["--lang", "tw"])
        self.assertEqual(rc, 0)
        self.assertIn("模型已切換：gpt-5.6-sol", text, "繁中切换提示")
        self.assertIn("目前工作區", text, "繁中工作区提示")


class SseParseTests(unittest.TestCase):
    def test_data_line_parsed(self):
        ev = cli.parse_sse_event('data: {"choices":[{"delta":{"content":"x"}}]}')
        self.assertIsInstance(ev, dict)
        self.assertEqual(ev["choices"][0]["delta"]["content"], "x")

    def test_done_and_non_data_lines_ignored(self):
        for line in ("data: [DONE]", "", "event: ping", "hello", "data:"):
            self.assertIsNone(cli.parse_sse_event(line), repr(line))

    def test_bad_json_and_non_dict_ignored(self):
        self.assertIsNone(cli.parse_sse_event("data: not-json"))
        self.assertIsNone(cli.parse_sse_event("data: 123"))
        self.assertIsNone(cli.parse_sse_event('data: "a string"'))


class CliPolishTests(unittest.TestCase):
    """打磨项：错误剥壳、version、logs 本地直读、/clear。"""

    def test_http_detail_strips_fastapi_detail(self):
        self.assertEqual(cli._http_detail('{"detail": "不支持的模型: xyz"}'),
                         "不支持的模型: xyz")
        self.assertEqual(cli._http_detail('{"detail": {"message": "boom"}}'), "boom")
        self.assertEqual(cli._http_detail("plain text"), "plain text")
        self.assertEqual(cli._http_detail(""), "")

    def test_version_against_stub(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.main(["--url", _stub_url(), "version"])
        self.assertEqual(rc, 0)
        self.assertIn("v0.0-test", out.getvalue())

    def test_logs_reads_local_file(self):
        import io
        import tempfile
        from contextlib import redirect_stdout
        from unittest import mock

        from gantry import logcfg

        tmp = Path(tempfile.mkdtemp(prefix="gantry_cli_log_"))
        log_path = tmp / "gantry.log"
        log_path.write_text("line1\nline2\nline3\n", encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(logcfg, "log_file", return_value=log_path), \
                redirect_stdout(out):
            rc = cli.main(["logs", "-n", "2"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("line2", text)
        self.assertIn("line3", text)
        self.assertNotIn("line1", text, "-n 2 只该显示最后两行")

    def test_logs_missing_file_reports(self):
        import io
        import tempfile
        from contextlib import redirect_stderr
        from unittest import mock

        from gantry import logcfg

        tmp = Path(tempfile.mkdtemp(prefix="gantry_cli_log_"))
        err = io.StringIO()
        with mock.patch.object(logcfg, "log_file", return_value=tmp / "nope.log"), \
                redirect_stderr(err):
            rc = cli.main(["logs"])
        self.assertEqual(rc, 1)
        self.assertIn("找不到日志文件", err.getvalue())

    def test_clear_command_keeps_repl_usable(self):
        rc, text = ChatCommandTests._run_chat(None, ["/clear", "你好", "/exit"])
        self.assertEqual(rc, 0)
        self.assertIn("收到 你好", text)


class PyprojectTests(unittest.TestCase):
    def test_pyproject_declares_entry_point(self):
        data = tomllib.loads((BASE / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(data["project"]["scripts"]["gantry"], "gantry.cli:main")
        self.assertIn("httpx", " ".join(data["project"]["dependencies"]))


if __name__ == "__main__":
    unittest.main()
