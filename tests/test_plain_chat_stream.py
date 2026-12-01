# -*- coding: utf-8 -*-
"""/v1/agent/completions 普通对话分支的流式支持（stream=true）。

三层各测其一：
- 路由层：stream_plain_completions 的 SSE 事件形状（OpenAI chunk + [DONE] +
  session_id），错误路径产出 error 事件；
- 回合层（provider）：plain_chat_stream_turn 的 provider 分支逐段产出、完整落库、
  回退规则与 provider_session_chat 一致（共享 _provider_chat_pieces）；
- 纯函数：续聊流式跳过上一轮答案残留前缀。
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gantry import bridge as b                     # noqa: E402 - 必须先于 agentrun（循环导入）
from gantry.session_store import SessionStore      # noqa: E402

from gantry.agentrun import plain_chat_stream_turn, skip_previous_prefix  # noqa: E402
from gantry.api import stream_plain_completions, heartbeat_stream         # noqa: E402


def run(coro):
    return asyncio.run(coro)


class FakeStreamProvider:
    """与 tests/test_provider_chat_stream.py 同款假提供商。"""

    def __init__(self, pieces, fail_after=None):
        self.pieces = pieces
        self.fail_after = fail_after
        self.complete_calls = 0

    async def stream(self, model, messages, response_schema=None):
        for i, piece in enumerate(self.pieces):
            if self.fail_after is not None and i >= self.fail_after:
                from gantry import providers as P
                raise P.ProviderError("流式中断")
            await asyncio.sleep(0)
            yield piece

    async def complete(self, model, messages, response_schema=None):
        self.complete_calls += 1
        return "来自非流式"


class SkipPrefixTests(unittest.TestCase):
    def test_exact_prefix_swallowed(self):
        part, skip = skip_previous_prefix("上一轮回答", "上一轮", 0)
        self.assertEqual(part, "")
        self.assertEqual(skip, 3)

    def test_continuation_after_prefix(self):
        part, skip = skip_previous_prefix("上一轮回答", "回答新内容", 3)
        self.assertEqual(part, "新内容")
        self.assertEqual(skip, 5)

    def test_no_overlap_disables_filter(self):
        part, skip = skip_previous_prefix("abc", "xyz", 0)
        self.assertEqual(part, "xyz", "前缀不重合时本段必须原样流出")
        self.assertEqual(skip, 3)

    def test_skip_len_beyond_previous_passthrough(self):
        part, skip = skip_previous_prefix("ab", "cd", 5)
        self.assertEqual(part, "cd")
        self.assertEqual(skip, 5)

    def test_empty_previous_passthrough(self):
        part, skip = skip_previous_prefix("", "新内容", 0)
        self.assertEqual(part, "新内容")


class SseRouteTests(unittest.TestCase):
    def _req(self):
        return SimpleNamespace(session_id="s1", model="copilot-auto")

    async def _collect(self, parts=None, error=None):
        async def fake_turn(req, sid=""):
            if error:
                raise error
            for p in parts or []:
                yield p
        out = []
        with mock.patch.object(b, "plain_chat_stream_turn", side_effect=fake_turn), \
                mock.patch.object(b, "diagnostics"):
            async for line in stream_plain_completions(self._req()):
                out.append(line)
        return out

    def test_chunks_and_done(self):
        lines = run(self._collect(parts=["a", "bc"]))
        import json as _json

        events = [_json.loads(l[len("data: "):].strip())
                  for l in lines if l.startswith("data: ") and l.strip() != "data: [DONE]"]
        self.assertEqual(lines[-1].strip(), "data: [DONE]")
        deltas = [ev["choices"][0]["delta"] for ev in events]
        self.assertEqual(deltas[0], {"role": "assistant"})
        texts = "".join(d["content"] for d in deltas if d.get("content"))
        self.assertEqual(texts, "abc")
        self.assertEqual(deltas[-1], {})
        self.assertEqual(events[-1]["choices"][0]["finish_reason"], "stop")
        for ev in events:
            self.assertEqual(ev.get("session_id"), "s1", "每个 chunk 都要带 session_id")

    def test_generated_session_id_when_missing(self):
        req = SimpleNamespace(session_id=None, model="copilot-auto")

        async def fake_turn(req, sid=""):
            yield "x"
        lines = []
        with mock.patch.object(b, "plain_chat_stream_turn", side_effect=fake_turn), \
                mock.patch.object(b, "diagnostics"):
            run(_drain(stream_plain_completions(req), lines))
        import json as _json

        ev = _json.loads(lines[0][len("data: "):].strip())
        self.assertTrue(ev["session_id"].startswith("task-"),
                        "无 session_id 时服务要生成并回传一个")

    def test_error_event_and_done(self):
        lines = run(self._collect(error=RuntimeError("boom")))
        self.assertEqual(lines[-1].strip(), "data: [DONE]")
        err_line = [l for l in lines if '"error"' in l]
        self.assertTrue(err_line, f"错误要作为 SSE 事件返回：{lines}")
        self.assertIn("boom", err_line[-1])


async def _drain(agen, out):
    async for line in agen:
        out.append(line)


class HeartbeatTests(unittest.TestCase):
    """heartbeat_stream：空窗插 `: keepalive`、顺序保持、异常穿透、快流不发心跳。"""

    def test_keepalive_between_slow_parts(self):
        async def slow():
            await asyncio.sleep(0.12)
            yield "a"
            await asyncio.sleep(0.12)
            yield "b"

        async def collect():
            out = []
            async for line in heartbeat_stream(slow(), interval=0.05):
                out.append(line)
            return out

        out = run(collect())
        self.assertIn(": keepalive\n\n", out, "空窗期要有心跳")
        self.assertEqual([x for x in out if x != ": keepalive\n\n"], ["a", "b"],
                         "内容顺序不能被心跳打乱")

    def test_fast_stream_has_no_keepalive(self):
        async def fast():
            yield "a"

        async def collect():
            return [x async for x in heartbeat_stream(fast(), interval=5.0)]

        self.assertEqual(run(collect()), ["a"])

    def test_generator_error_propagates(self):
        async def bad():
            yield "x"
            raise RuntimeError("boom")

        async def collect():
            out = []
            try:
                async for line in heartbeat_stream(bad(), interval=0.05):
                    out.append(line)
            except RuntimeError as exc:
                return str(exc), out

        msg, out = run(collect())
        self.assertEqual(msg, "boom", "生成器异常必须穿透，不能变成无限心跳")
        self.assertEqual(out, ["x"], "异常前已产出的内容不能丢")

    def test_empty_generator_ends_cleanly(self):
        async def empty():
            if False:                    # noqa: B018 - 模拟空生成器
                yield "x"

        async def collect():
            return [x async for x in heartbeat_stream(empty(), interval=0.05)]

        self.assertEqual(run(collect()), [])


class ProviderStreamTurnTests(unittest.TestCase):
    """plain_chat_stream_turn 的 provider 分支：逐段产出 + 完整落库 + 回退。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbp_plain_stream_"))
        self.saved = (b.AGENT_SESSIONS, dict(b.PROVIDERS), dict(b.RUNTIME))
        b.AGENT_SESSIONS = SessionStore(self.tmp / "agent.db")
        b.PROVIDERS["fakeprov"] = FakeStreamProvider(["你好", "，世界"])
        b.RUNTIME.clear()
        self._patch = mock.patch.object(b, "save_image_attachments", return_value=[])
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        (b.AGENT_SESSIONS, provs, rt) = self.saved
        b.PROVIDERS.clear()
        b.PROVIDERS.update(provs)
        b.RUNTIME.clear()
        b.RUNTIME.update(rt)

    def _req(self, **kw):
        base = dict(session_id="s1", workspace="",
                    messages=[SimpleNamespace(role="user", content="你好")],
                    model="fakeprov/m1", attachments=None)
        base.update(kw)
        return SimpleNamespace(**base)

    async def _collect(self, req):
        out = []
        async for piece in plain_chat_stream_turn(req):
            out.append(piece)
        return "".join(out)

    def test_streams_pieces_and_saves_full_answer(self):
        text = run(self._collect(self._req()))
        self.assertEqual(text, "你好，世界")
        msgs = [m for m in b.AGENT_SESSIONS.messages("s1") if m["role"] == "assistant"]
        self.assertEqual(msgs[-1]["content"], "你好，世界", "完整回答要入库")
        users = [m for m in b.AGENT_SESSIONS.messages("s1") if m["role"] == "user"]
        self.assertEqual(users[-1]["content"], "你好", "user 消息要落库")

    def test_creates_session_when_missing(self):
        req = self._req(session_id="task-new-sess")
        text = run(self._collect(req))
        self.assertEqual(text, "你好，世界")
        self.assertTrue(b.AGENT_SESSIONS.get("task-new-sess"), "缺会话时要自动创建")

    def test_falls_back_to_complete_before_any_chunk(self):
        b.PROVIDERS["fakeprov"] = FakeStreamProvider(["x"], fail_after=0)
        text = run(self._collect(self._req()))
        self.assertEqual(text, "来自非流式")
        self.assertEqual(b.PROVIDERS["fakeprov"].complete_calls, 1)


if __name__ == "__main__":
    unittest.main()
