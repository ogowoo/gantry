# -*- coding: utf-8 -*-
"""copilot-direct 插件单测：协议解析、OpenAI 适配、token 逻辑、插件注册。

全部离线：网络（curl_cffi / Playwright / substrate.office.com）不进测试，
HTTP 依赖通过注入的 post callable mock。
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PLUGIN_DIR = ROOT / "plugins" / "copilot-direct"


def _load(name: str):
    """按命名空间名加载插件模块（不把 plugin/session 这类**通用名**塞进
    sys.modules——本套件里 test_image_agent_plugin 也 plain import `plugin`，
    通用名撞车会让两边的测试拿到错的模块对象（实测全量回归红了一批）。"""
    import importlib.util
    mod_name = f"cbp_plugin_copilot_direct_{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, PLUGIN_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


protocol = _load("protocol")
session = _load("session")
shim = _load("shim")
plugin = _load("plugin")


def _frame_update(text=None, delta=None, conv=None):
    arg = {}
    if text is not None:
        arg["messages"] = [{"author": "bot", "messageType": "Chat", "text": text}]
    if delta is not None:
        arg["writeAtCursor"] = delta
    if conv:
        arg["conversationId"] = conv
    return {"type": 1, "target": "update", "arguments": [arg]}


class ProtocolTests(unittest.TestCase):
    def test_split_records_skips_junk(self):
        raw = protocol.encode({"type": 6}) + b"junk" + protocol.RECORD_SEPARATOR.encode() \
            + protocol.encode({"a": 1})
        recs = protocol.split_records(raw)
        self.assertEqual(recs, [{"type": 6}, {"a": 1}])

    def test_chat_frame_carries_prompt_and_ids(self):
        frame = protocol.chat_frame("你好", "req-1", "sess-1", True)
        self.assertEqual(frame["type"], 4)
        self.assertEqual(frame["target"], "chat")
        arg = frame["arguments"][0]
        self.assertEqual(arg["message"]["text"], "你好")
        self.assertEqual(arg["requestId"], "req-1")
        self.assertTrue(arg["isStartOfSession"])
        self.assertEqual(arg["clientInfo"]["clientSessionId"], "sess-1")

    def test_turn_parser_delta_then_snapshot_no_dup(self):
        p = protocol.TurnParser()
        out = []
        out += p.feed(_frame_update(text="你好", conv="c-1"))
        out += p.feed(_frame_update(delta="，世界"))
        # 全文快照：只补增量缺的部分（这里增量已覆盖，所以无新增）
        out += p.feed({"type": 2, "invocationId": "0",
                       "item": {"result": {"value": "Success"},
                                "messages": [{"author": "bot", "messageType": "Chat",
                                              "text": "你好，世界"}],
                                "conversationId": "c-1"}})
        out += p.feed({"type": 3, "invocationId": "0"})
        self.assertEqual("".join(out), "你好，世界")
        self.assertEqual(p.text, "你好，世界")
        self.assertEqual(p.conversation_id, "c-1")
        self.assertTrue(p.done)
        self.assertIsNone(p.error)

    def test_turn_parser_snapshot_fills_gap(self):
        p = protocol.TurnParser()
        out = []
        out += p.feed(_frame_update(text="你好"))
        out += p.feed({"type": 2, "item": {"messages": [
            {"author": "bot", "messageType": "Chat", "text": "你好，世界，好久不见"}]}})
        self.assertEqual("".join(out), "你好，世界，好久不见")

    def test_turn_parser_error_records(self):
        p = protocol.TurnParser()
        p.feed({"type": 2, "item": {"result": {"value": "Throttled",
                                             "message": "限流了"}}})
        self.assertEqual(p.error, "限流了")
        p2 = protocol.TurnParser()
        p2.feed({"type": 7, "error": "closed"})
        self.assertEqual(p2.error, "closed")
        self.assertTrue(p2.done)

    def test_progress_messages_are_not_replies(self):
        p = protocol.TurnParser()
        out = p.feed(_frame_update(text=None))
        out += p.feed({"type": 1, "target": "update", "arguments": [{
            "messages": [{"author": "bot", "messageType": "Chat",
                          "text": "稍等…", "contentOrigin": "EarlyProgress"}]}]})
        self.assertEqual(out, [])


class ShimTests(unittest.TestCase):
    def test_flatten_single_user_passthrough(self):
        # Gantry Agent 每回合的提示词就是单条 user——必须逐字透传，不加标签
        self.assertEqual(shim.flatten_messages(
            [{"role": "user", "content": "完整提示词"}], ), "完整提示词")

    def test_flatten_multi_role_with_labels(self):
        out = shim.flatten_messages([
            {"role": "system", "content": "规则"},
            {"role": "user", "content": "问题"},
            {"role": "assistant", "content": "旧回答"},
            {"role": "user", "content": "追问"},
        ])
        for label in ("【系统】", "【用户】", "【助手】"):
            self.assertIn(label, out)
        self.assertTrue(out.endswith("【用户】\n追问"))

    def test_flatten_content_parts(self):
        out = shim.flatten_messages([{"role": "user", "content": [
            {"type": "text", "text": "第一段"}, {"type": "text", "text": "第二段"}]}])
        self.assertEqual(out, "第一段\n第二段")

    def test_openai_response_shape(self):
        r = shim.openai_response("copilot", "回答")
        self.assertEqual(r["choices"][0]["message"]["content"], "回答")
        self.assertEqual(r["choices"][0]["finish_reason"], "stop")
        self.assertEqual(r["usage"]["total_tokens"], 0, "不编造 token 计数")

    def test_sse_chunk_format(self):
        line = shim.sse_chunk("copilot", content="增量", chunk_id="id-1")
        self.assertTrue(line.startswith("data: "))
        self.assertTrue(line.endswith("\n\n"))
        import json
        payload = json.loads(line[6:-2])
        self.assertEqual(payload["choices"][0]["delta"]["content"], "增量")
        self.assertEqual(payload["id"], "id-1")
        fin = shim.sse_chunk("copilot", finish="stop")
        self.assertIn('"finish_reason": "stop"', fin)


class SessionTests(unittest.TestCase):
    def _auth(self, **kw):
        base = {"access_token": "at", "refresh_token": "rt", "oid": "o-123",
                "anchor": "Oid:o-123@t", "expires_at": 0.0, "saved_at": 0.0}
        base.update(kw)
        return base

    def test_token_fresh_logic(self):
        import time
        now = time.time()
        fresh = self._auth(expires_at=now + 3600, saved_at=now - 10)
        self.assertTrue(session.token_fresh(fresh, now=now))
        expired = self._auth(expires_at=now + 60, saved_at=now - 10)
        self.assertFalse(session.token_fresh(expired, now=now),
                         "离过期不到 5 分钟也算不新鲜（提前续期）")
        aged = self._auth(expires_at=now + 7200, saved_at=now - session.AUTH_MAX_AGE - 1)
        self.assertFalse(session.token_fresh(aged, now=now))
        self.assertFalse(session.token_fresh(self._auth(access_token=""), now=now))

    def test_refresh_keeps_old_refresh_token(self):
        class Resp:
            status_code = 200

            @staticmethod
            def json():
                return {"access_token": "new-at", "expires_in": 3600}

        renewed = session.refresh_auth(self._auth(), post=lambda *a, **k: Resp())
        self.assertEqual(renewed["access_token"], "new-at")
        self.assertEqual(renewed["refresh_token"], "rt", "响应没给新 refresh token 时保留旧的")

    def test_refresh_failure_returns_none(self):
        class Resp:
            status_code = 500

            @staticmethod
            def json():
                return {}

        self.assertIsNone(session.refresh_auth(self._auth(), post=lambda *a, **k: Resp()))
        self.assertIsNone(session.refresh_auth(self._auth(refresh_token=None)))

    def test_ensure_auth_requires_login_when_no_refresh(self):
        tmp = Path(tempfile.mkdtemp(prefix="cd_sess_"))
        missing = tmp / "token.json"
        with self.assertRaises(session.AuthRequired) as cm:
            session.ensure_auth(missing)
        self.assertIn("登录", str(cm.exception))

    def test_status_snapshot_masks_oid_and_hides_token(self):
        tmp = Path(tempfile.mkdtemp(prefix="cd_sess2_")) / "token.json"
        session.save_token(self._auth(oid="abcdefgh-1234"), tmp)
        snap = session.status_snapshot(tmp)
        self.assertTrue(snap["signed_in"])
        self.assertEqual(snap["oid"], "abcd…1234")
        self.assertNotIn("access_token", snap)
        self.assertNotIn("refresh_token", snap)


class PluginWiringTests(unittest.TestCase):
    def _ctx(self):
        rec = {"providers": {}, "api": [], "panel": None, "logs": []}

        class Ctx:
            config = {}

            @staticmethod
            def register_provider(name, cfg):
                rec["providers"][name] = cfg

            @staticmethod
            def register_api(method, path, handler):
                rec["api"].append(f"{method} {path}")

            @staticmethod
            def register_panel(panel):
                rec["panel"] = panel

            @staticmethod
            def log(msg):
                rec["logs"].append(msg)

        return Ctx(), rec

    def test_setup_registers_provider_routes_panel(self):
        ctx, rec = self._ctx()
        plugin.setup(ctx)
        prov = rec["providers"]["cpdirect"]
        self.assertIn("/v1/plugins/copilot-direct/api", prov["base_url"])
        self.assertEqual(prov["api"], "openai")
        self.assertEqual(prov["models"], ["copilot"])
        self.assertTrue(prov["api_key"], "服务配了 api_token 时自调端点也要带凭据")
        for route in ("POST api/chat/completions", "GET api/models",
                      "GET api/status", "POST api/login",
                      "POST api/logout", "POST api/refresh"):
            self.assertIn(route, rec["api"])
        panel = rec["panel"]
        action_ids = [a["id"] for a in panel["actions"]]
        self.assertEqual(action_ids, ["login", "refresh", "logout"])

    def test_err_status_mapping(self):
        # 类身份必须用 plugin 加载的那套模块：测试里顶层 import 的 session 与
        # plugin 经 _load_sibling 加载的 cbp_plugin_copilot_direct_session 是两份
        # 模块对象，类不共享（isinstance 会判假）。
        cases = [
            (plugin.sess.DependencyMissing("dep"), 500),
            (plugin.sess.AuthRequired("login"), 401),
            (plugin.transport.AuthExpired("x"), 401),
            (plugin.transport.ClearanceRequired("x"), 429),
            (plugin.transport.TransportError("x"), 502),
            (ValueError("x"), 500),
        ]
        for exc, want in cases:
            code, _etype, _msg = plugin._err_status(exc)
            self.assertEqual(code, want, type(exc).__name__)

    def test_status_reports_missing_curl_cffi(self):
        # 本测试环境没有 curl_cffi：状态必须如实报缺依赖，而不是假装就绪
        import asyncio
        snap = asyncio.run(plugin._status())
        self.assertIn("dependency_ok", snap)
        if not snap["dependency_ok"]:
            self.assertIn("curl_cffi", snap["dependency_error"])
            self.assertFalse(snap["ready"])
        self.assertEqual(snap["model_ids"], ["cpdirect/copilot"])


if __name__ == "__main__":
    unittest.main()


class ReviewFixRegressionTests(unittest.TestCase):
    """2026-11-30 全面审核修复的回归：流式串行锁 / 端口环境变量 / token 脱敏。"""

    def tearDown(self):
        import os
        os.environ.pop("GANTRY_PORT", None)
        os.environ.pop("CBP_PORT", None)

    def test_redact_hides_token_in_error_text(self):
        transport = _load("transport")
        raw = ("Failed to connect: wss://substrate.office.com/m365Copilot/Chathub/oid@t"
               "?access_token=SECRET123&chatsessionid=x 端口 443")
        out = transport.redact(raw)
        self.assertNotIn("SECRET123", out)
        self.assertIn("[REDACTED]", out)

    def test_server_port_prefers_env(self):
        import os
        import json
        saved_cfg = None
        cfg_path = plugin._ROOT / "config.json"
        try:
            if cfg_path.is_file():
                saved_cfg = cfg_path.read_bytes()
            cfg_path.write_text(json.dumps({"server": {"port": 8765}}), encoding="utf-8")
            os.environ["GANTRY_PORT"] = "9000"
            self.assertEqual(plugin._server_port({"self_port": 0}), 9000,
                             "GANTRY_PORT 必须优先于 config.json（serve --port N 场景）")
        finally:
            if saved_cfg is not None:
                cfg_path.write_bytes(saved_cfg)
            else:
                cfg_path.unlink(missing_ok=True)

    def test_streaming_turns_serialized_by_lock(self):
        import asyncio
        import json
        import time
        from fastapi.responses import StreamingResponse

        active = {"n": 0, "max": 0}
        orig_stream = plugin._run_turn_stream

        def fake_stream(prompt, cfg, put):
            active["n"] += 1
            active["max"] = max(active["max"], active["n"])
            try:
                time.sleep(0.25)
                put("hello")
            finally:
                active["n"] -= 1

        plugin._run_turn_stream = fake_stream
        plugin._CTX = type("C", (), {"config": {}})()
        saved_cfg = None
        cfg_path = plugin._ROOT / "config.json"
        try:
            if cfg_path.is_file():
                saved_cfg = cfg_path.read_bytes()
            cfg_path.write_text(json.dumps({"server": {"port": 8765}}), encoding="utf-8")

            class Req:
                async def json(self):
                    return {"model": "copilot",
                            "messages": [{"role": "user", "content": "hi"}],
                            "stream": True}

            async def run():
                r1 = await plugin._api_chat(Req())
                r2 = await plugin._api_chat(Req())
                assert isinstance(r1, StreamingResponse) and isinstance(r2, StreamingResponse)
                g1 = r1.body_iterator.__aiter__()
                g2 = r2.body_iterator.__aiter__()
                await g1.__anext__()               # 启动 worker1 并拿到首块
                t0 = time.monotonic()
                await g2.__anext__()               # worker2 必须等 worker1 结束
                waited = time.monotonic() - t0
                # 收尾两个流（触发 done）
                async for _ in g1:
                    pass
                async for _ in g2:
                    pass
                return waited

            waited = asyncio.run(run())
            self.assertGreaterEqual(waited, 0.2,
                                    f"第二个流必须排队（实际只等了 {waited:.2f}s）")
            self.assertEqual(active["max"], 1, "任何时刻最多一个 chat socket")
        finally:
            plugin._run_turn_stream = orig_stream
            if saved_cfg is not None:
                cfg_path.write_bytes(saved_cfg)
            else:
                cfg_path.unlink(missing_ok=True)
