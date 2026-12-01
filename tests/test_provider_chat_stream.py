# -*- coding: utf-8 -*-
"""普通对话（chat 模式）的提供商流式：DSH 那种逐字流的后端来源。

背景：provider_session_chat 原先一次性 `provider.complete()`——回答整段到齐
才写库，界面上"等半天然后整段弹出"，与 Agent 回合（早已流式）体验割裂。
现在与 Agent 回合同款：优先流式、边收边写 answer_preview（SSE 推给前端）、
只在**一个增量都没收到**时才退回非流式。
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gantry import bridge as b
from gantry import providers as P
from gantry.session_store import SessionStore
from gantry.snapshots import SnapshotStore


class FakeStreamProvider:
    def __init__(self, pieces, fail_after=None):
        self.pieces = pieces
        self.fail_after = fail_after
        self.complete_calls = 0
        self.stream_calls = 0

    async def stream(self, model, messages, response_schema=None):
        self.stream_calls += 1
        for i, piece in enumerate(self.pieces):
            if self.fail_after is not None and i >= self.fail_after:
                raise P.ProviderError("流式中断")
            await asyncio.sleep(0)
            yield piece

    async def complete(self, model, messages, response_schema=None):
        self.complete_calls += 1
        return "来自非流式"


class ChatStreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbp_chat_stream_"))
        self.ws = self.tmp / "ws"; self.ws.mkdir()
        self.saved = (b.AGENT_SESSIONS, b.SNAPSHOTS, b.AGENT_TOOLS.root,
                      dict(b.PROVIDERS), dict(b.CFG), dict(b.RUNTIME))
        b.AGENT_SESSIONS = SessionStore(self.tmp / "agent.db")
        b.SNAPSHOTS = SnapshotStore(self.tmp / "snaps")
        b.AGENT_TOOLS.set_root(self.ws, False)
        b.RUNTIME.clear(); b._INTERRUPTS.clear()
        b.AGENT_SESSIONS.create("s1", "对话", str(self.ws), "fakeprov/m1")
        b.AGENT_SESSIONS.add_message("s1", "user", "你好", 0)

    def tearDown(self):
        (b.AGENT_SESSIONS, b.SNAPSHOTS, _r, provs, cfg, rt) = self.saved
        b.PROVIDERS.clear(); b.PROVIDERS.update(provs)
        b.CFG.clear(); b.CFG.update(cfg)
        b.RUNTIME.clear(); b.RUNTIME.update(rt)
        b._INTERRUPTS.clear()

    def _run(self, prov):
        b.PROVIDERS["fakeprov"] = prov
        return asyncio.run(b.provider_session_chat("s1", "你好", "fakeprov/m1"))

    def test_chat_streams_and_saves_full_answer(self):
        pieces = ["你好", "，我是", " Copilot"]
        prov = FakeStreamProvider(pieces)
        seen = []
        orig = b.runtime_update

        def spy(sid, **kw):
            if kw.get("phase") == "api_streaming":
                seen.append(kw.get("answer_preview", ""))
            return orig(sid, **kw)

        b.runtime_update = spy
        try:
            out = self._run(prov)
        finally:
            b.runtime_update = orig
        self.assertEqual(out["content"], "".join(pieces))
        self.assertTrue(seen, "chat 模式也应有 api_streaming 的 answer_preview 更新")
        self.assertEqual(seen[-1], "".join(pieces))
        msgs = [m for m in b.AGENT_SESSIONS.messages("s1") if m["role"] == "assistant"]
        self.assertEqual(msgs[-1]["content"], "".join(pieces), "完整回答要入库")
        self.assertEqual(prov.complete_calls, 0)

    def test_falls_back_when_stream_fails_before_any_chunk(self):
        prov = FakeStreamProvider(["x"], fail_after=0)
        out = self._run(prov)
        self.assertEqual(out["content"], "来自非流式")
        self.assertEqual(prov.complete_calls, 1)

    def test_no_fallback_after_partial_content(self):
        prov = FakeStreamProvider(["p1", "p2", "p3"], fail_after=2)
        with self.assertRaises(P.ProviderError):
            self._run(prov)
        self.assertEqual(prov.complete_calls, 0, "已收到内容再重发会重复计费")

    def test_provider_without_stream_uses_complete(self):
        class NoStream:
            def __init__(self):
                self.calls = 0

            async def complete(self, model, messages, response_schema=None):
                self.calls += 1
                return "只有非流式"
        prov = NoStream()
        out = self._run(prov)
        self.assertEqual(out["content"], "只有非流式")
        self.assertEqual(prov.calls, 1)

    def test_config_switch_disables_streaming(self):
        prov = FakeStreamProvider(["不该走流式"])
        b.CFG["stream_provider_chat"] = False
        out = self._run(prov)
        self.assertEqual(out["content"], "来自非流式")
        self.assertEqual(prov.stream_calls, 0)
        self.assertEqual(prov.complete_calls, 1)


if __name__ == "__main__":
    unittest.main()
