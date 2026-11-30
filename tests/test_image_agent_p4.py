# -*- coding: utf-8 -*-
"""Image Agent Phase 4（云端 AI 编辑）+ Phase 5（批量/导出/稳定性）。

云端调用全部 mock（edit_fn 注入），CI 零网络零真实 Key。
"""
import asyncio
import base64
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_PLUGIN_DIR = ROOT / "plugins" / "image-agent"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"ia_p4_{name}",
                                                  _PLUGIN_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"ia_p4_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


project = _load("project")
ai_edit = _load("ai_edit")


def _scene(w=120, h=90):
    img = np.full((h, w, 3), 240, np.uint8)
    cv2.rectangle(img, (30, 20), (90, 70), (30, 60, 200), -1)
    return img


class AiEditProviderTests(unittest.TestCase):
    def test_mask_semantics_flip(self):
        """本地 255=选中 → OpenAI mask 选中区域 alpha=0（待编辑）。"""
        m = np.zeros((10, 10), np.uint8)
        m[2:5, 2:5] = 255
        png = ai_edit.mask_to_openai_png(m)
        out = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(out.shape[2], 4)
        self.assertEqual(out[3, 3, 3], 0, "选中区域 alpha=0")
        self.assertEqual(out[8, 8, 3], 255, "未选中区域 alpha=255")

    def test_providers_and_dashscope_actionable(self):
        ps = {p["name"]: p for p in ai_edit.providers()}
        self.assertIn("openai", ps)
        self.assertIn("dashscope", ps)
        # dashscope 已实装（inpainting 异步任务）：无 key 时给可行动的缺 key 提示。
        # 开发机环境里可能真配置了 DASHSCOPE_API_KEY——测试必须清掉，否则走到
        # 解码环节报"源图解码失败"，与断言目标无关（审核 2026-11-30）。
        from unittest import mock
        with mock.patch.dict("os.environ", {"DASHSCOPE_API_KEY": "",
                                            "OPENAI_API_KEY": ""}):
            with self.assertRaises(ai_edit.AiEditError) as cm:
                asyncio.run(ai_edit.ai_edit(b"x", np.zeros((4, 4), np.uint8), "p",
                                            provider="dashscope", api_key=""))
            self.assertIn("DASHSCOPE_API_KEY", str(cm.exception))
        # 未知 provider 仍可行动
        with self.assertRaises(ai_edit.AiEditError) as cm2:
            asyncio.run(ai_edit.ai_edit(b"x", np.zeros((4, 4), np.uint8), "p",
                                        provider="magic"))
        self.assertIn("openai", str(cm2.exception))

    def test_retry_on_network_error(self):
        calls = []

        async def flaky(img, msk, prm, **kw):
            calls.append(1)
            if len(calls) == 1:
                raise ConnectionError("timeout")
            return cv2.imencode(".png", np.full((4, 4, 3), 7, np.uint8))[1].tobytes()
        r = asyncio.run(ai_edit.ai_edit(b"img", np.zeros((4, 4), np.uint8), "重绘",
                                        edit_fn=flaky, retries=1))
        self.assertTrue(r["ok"])
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(len(calls), 2)

    def test_4xx_not_retried(self):
        calls = []

        async def bad(img, msk, prm, **kw):
            calls.append(1)
            raise ai_edit.AiEditError("云端编辑 HTTP 400: bad request")
        with self.assertRaises(ai_edit.AiEditError):
            asyncio.run(ai_edit.ai_edit(b"img", np.zeros((4, 4), np.uint8), "x",
                                        edit_fn=bad, retries=2))
        self.assertEqual(len(calls), 1, "4xx 不应重试")

    def test_empty_prompt_and_missing_key(self):
        with self.assertRaises(ai_edit.AiEditError):
            asyncio.run(ai_edit.ai_edit(b"img", np.zeros((4, 4), np.uint8), "  "))


class AiEditApiTests(unittest.TestCase):
    """API 处理器级：本地合成保证 mask 外不变。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_p4_"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        import gantry.bridge as _b
        self._saved_root = _b.AGENT_TOOLS.root
        _b.AGENT_TOOLS.root = self.ws
        spec = importlib.util.spec_from_file_location(
            "ia_p4_plugin", _PLUGIN_DIR / "plugin.py")
        self.plugin = importlib.util.module_from_spec(spec)
        sys.modules["ia_p4_plugin"] = self.plugin
        spec.loader.exec_module(self.plugin)
        self.plugin._CTX = type("C", (), {"config": {}})()
        # 用插件自己加载的 ai_edit 模块（类身份一致：AiEditError isinstance 才匹配；
        # 测试另行 _load 会得到同名不同类的第二个模块对象——实测踩到）
        self.ai_edit = self.plugin.ai_edit
        png = cv2.imencode(".png", _scene())[1].tobytes()
        self.m = project.create(self.ws, "p4", "s.png", png)
        self.pid = self.m["id"]
        # 建 mask：左半选中
        m = np.zeros((90, 120), np.uint8)
        m[:, :60] = 255
        mp = self.ws / "projects" / self.pid / "masks" / "current.png"
        mp.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(mp), m)

    def tearDown(self):
        import gantry.bridge as _b
        _b.AGENT_TOOLS.root = self._saved_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _req(self, body):
        class R:
            def __init__(self, b):
                self._b = b
                self.query_params = {}

            async def json(self):
                return self._b
        return R(body)

    def test_ai_edit_composites_outside_mask(self):
        """云端把整图涂绿 → 本地合成后 mask 外必须保持原图。"""
        async def fake_cloud(img, msk, prm, **kw):
            green = np.full((90, 120, 3), (0, 255, 0), np.uint8)
            return cv2.imencode(".png", green)[1].tobytes()
        orig = self.ai_edit.ai_edit

        async def patched(image_png, mask, prompt, **kw):
            kw["edit_fn"] = fake_cloud
            return await orig(image_png, mask, prompt, **kw)
        self.plugin.ai_edit.ai_edit = patched
        try:
            r = asyncio.run(self.plugin._api_ai_edit(
                self._req({"id": self.pid, "prompt": "涂绿"})))
        finally:
            self.plugin.ai_edit.ai_edit = orig
        self.assertTrue(r["ok"])
        self.assertFalse(r["operation"]["deterministic"])
        ver = r["operation"]["result"]["version"]
        out_path = self.ws / "projects" / self.pid / "versions" / f"{ver}.png"
        out = cv2.imread(str(out_path), cv2.IMREAD_UNCHANGED)
        self.assertEqual(tuple(int(v) for v in out[45, 30]), (0, 255, 0),
                         "mask 内=云端结果")
        self.assertEqual(tuple(int(v) for v in out[10, 100]), (240, 240, 240),
                         "mask 外=原图（保留其他区域）")
        det = project.load(self.ws, self.pid)
        ai_ops = [o for o in det["operations"] if o["op"] == "ai_edit"]
        self.assertEqual(len(ai_ops), 1)
        self.assertEqual(ai_ops[0]["mode"], "cloud")
        self.assertFalse(ai_ops[0]["deterministic"])

    def test_ai_edit_failure_502_project_intact(self):
        from fastapi import HTTPException
        AE = self.ai_edit.AiEditError

        async def boom(img, msk, prm, **kw):
            raise AE("云端编辑 HTTP 400: bad request")
        orig = self.ai_edit.ai_edit

        async def patched(image_png, mask, prompt, **kw):
            kw["edit_fn"] = boom
            return await orig(image_png, mask, prompt, **kw)
        self.plugin.ai_edit.ai_edit = patched
        try:
            with self.assertRaises(HTTPException) as cm:
                asyncio.run(self.plugin._api_ai_edit(
                    self._req({"id": self.pid, "prompt": "x"})))
        finally:
            self.plugin.ai_edit.ai_edit = orig
        self.assertEqual(cm.exception.status_code, 502)
        det = project.load(self.ws, self.pid)
        self.assertEqual(det["current_version"], "v001", "失败不得产生新版本")

    def test_batch_partial_failure(self):
        png2 = cv2.imencode(".png", _scene())[1].tobytes()
        m2 = project.create(self.ws, "p4b", "b.png", png2)
        r = asyncio.run(self.plugin._api_batch(self._req({
            "ids": [self.pid, "p-nonexistent-0000", m2["id"]],
            "op": "resize", "params": {"width": 60}})))
        self.assertEqual(r["succeeded"], 2)
        self.assertEqual(r["failed"], 1)
        bad = [x for x in r["results"] if not x["ok"]]
        self.assertEqual(len(bad), 1)
        self.assertIn("不存在", bad[0]["error"])
        self.assertEqual(project.load(self.ws, self.pid)["current_version"], "v002")

    def test_export_batch_and_webp(self):
        r = asyncio.run(self.plugin._api_export_batch(self._req({
            "id": self.pid, "versions": ["v001", "v999"], "fmt": "webp"})))
        self.assertEqual(len(r["exports"]), 1)
        self.assertEqual(len(r["errors"]), 1)
        self.assertTrue(r["exports"][0]["filename"].endswith(".webp"))
        webp = (self.ws / "projects" / self.pid / "exports"
                / r["exports"][0]["filename"]).read_bytes()
        self.assertEqual(webp[:4], b"RIFF", "webp 魔数")


if __name__ == "__main__":
    unittest.main()
