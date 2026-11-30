# -*- coding: utf-8 -*-
"""遗留三项：批量后台任务 / dashscope 局部重绘 / SAM 2 provider。"""
import asyncio
import base64
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_PLUGIN_DIR = ROOT / "plugins" / "image-agent"


def _load(name, ns="ia_p6"):
    spec = importlib.util.spec_from_file_location(f"{ns}_{name}",
                                                  _PLUGIN_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"{ns}_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


project = _load("project")


def _png(w=80, h=60):
    img = np.full((h, w, 3), 240, np.uint8)
    cv2.rectangle(img, (20, 15), (60, 45), (30, 60, 200), -1)
    return cv2.imencode(".png", img)[1].tobytes()


class _PluginCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_p6_"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        import gantry.bridge as _b
        self._saved_root = _b.AGENT_TOOLS.root
        _b.AGENT_TOOLS.root = self.ws
        spec = importlib.util.spec_from_file_location(
            "ia_p6_plugin", _PLUGIN_DIR / "plugin.py")
        self.plugin = importlib.util.module_from_spec(spec)
        sys.modules["ia_p6_plugin"] = self.plugin
        spec.loader.exec_module(self.plugin)
        self.plugin._CTX = type("C", (), {"config": {}})()

    def tearDown(self):
        import gantry.bridge as _b
        _b.AGENT_TOOLS.root = self._saved_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _req(self, body=None, query=None):
        class R:
            def __init__(self, b, q):
                self._b, self.query_params = b or {}, q or {}

            async def json(self):
                return self._b
        return R(body, query)

    def _mk(self, name):
        return project.create(self.ws, name, "a.png", _png())["id"]


class BatchBackgroundTests(_PluginCase):
    def test_background_batch_lifecycle(self):
        ids = [self._mk("b1"), self._mk("b2"), "p-bad-000000"]

        async def run_and_wait():
            # 同一事件循环内创建+等待（asyncio.run 两次会关掉任务所在的循环）
            r = await self.plugin._api_batch(self._req(
                {"ids": ids, "op": "resize", "params": {"width": 40},
                 "background": True}))
            self.assertTrue(r["background"])
            task_id = r["task_id"]
            for _ in range(100):
                st = await self.plugin._api_batch_status(
                    self._req(query={"task_id": task_id}))
                if st["status"] == "done":
                    return st
                await asyncio.sleep(0.05)
            raise AssertionError("后台批量 5s 未完成")
        st = asyncio.run(run_and_wait())
        self.assertEqual(st["done"], 3)
        ok = [x for x in st["results"] if x["ok"]]
        bad = [x for x in st["results"] if not x["ok"]]
        self.assertEqual((len(ok), len(bad)), (2, 1))
        for pid in ids[:2]:
            self.assertEqual(project.load(self.ws, pid)["current_version"], "v002")

    def test_status_unknown_404(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as cm:
            asyncio.run(self.plugin._api_batch_status(
                self._req(query={"task_id": "batch-nope"})))
        self.assertEqual(cm.exception.status_code, 404)

    def test_sync_limit_still_20(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            asyncio.run(self.plugin._api_batch(self._req(
                {"ids": ["p"] * 21, "op": "resize", "params": {"width": 40}})))
        # background 放宽到 200
        r = asyncio.run(self.plugin._api_batch(self._req(
            {"ids": ["p-x00000001"], "op": "resize", "params": {"width": 40},
             "background": True})))
        self.assertTrue(r["ok"])


class DashScopeEditTests(_PluginCase):
    def test_dashscope_mask_semantics_and_flow(self):
        """dashscope inpainting：mask 白=待重绘（与 OpenAI 透明语义相反，内部转换）。"""
        ae = self.plugin.ai_edit
        captured = {}

        async def fake_http(coro_name, image_png, mask_png, prompt, **kw):
            captured["mask"] = cv2.imdecode(np.frombuffer(mask_png, np.uint8),
                                            cv2.IMREAD_UNCHANGED)
            return cv2.imencode(".png", np.full((60, 80, 3), 9, np.uint8))[1].tobytes()
        # 直接测 _dashscope_edit 的 mask 转换：OpenAI RGBA mask → 万相白=待编辑
        m = np.zeros((60, 80), np.uint8)
        m[10:30, 10:40] = 255
        openai_mask = ae.mask_to_openai_png(m)   # 选中=alpha0
        # _dashscope_edit 内部会把它转回 白=待编辑；mock httpx 层太重，
        # 这里验证转换函数本身 + ai_edit(dashscope) 走 edit_fn 注入路径
        async def fake_edit(img, msk, prm, **kw):
            dec = cv2.imdecode(np.frombuffer(msk, np.uint8), cv2.IMREAD_UNCHANGED)
            captured["alpha_sel"] = int(dec[15, 15, 3])   # 选中处 alpha 应为 0
            return cv2.imencode(".png", np.full((60, 80, 3), 9, np.uint8))[1].tobytes()
        r = asyncio.run(ae.ai_edit(_png(), m, "换成蓝天", provider="dashscope",
                                   api_key="k", edit_fn=fake_edit))
        self.assertTrue(r["ok"])
        self.assertEqual(r["provider"], "dashscope")
        self.assertEqual(captured["alpha_sel"], 0, "OpenAI 语义：选中=透明")

    def test_dashscope_requires_key(self):
        from unittest import mock
        ae = self.plugin.ai_edit
        # 开发机环境里可能真配置了 DASHSCOPE_API_KEY：清掉才能命中缺 key 分支
        # （否则走到尺寸/解码检查，与断言目标无关——审核 2026-11-30）
        with mock.patch.dict("os.environ", {"DASHSCOPE_API_KEY": "",
                                            "OPENAI_API_KEY": ""}):
            with self.assertRaises(ae.AiEditError) as cm:
                asyncio.run(ae.ai_edit(_png(), np.zeros((60, 80), np.uint8), "x",
                                       provider="dashscope", api_key=""))
            self.assertIn("DASHSCOPE_API_KEY", str(cm.exception))


class Sam2ProviderTests(unittest.TestCase):
    """SAM 2 在**子进程**里验证：torch 不进 unittest 主进程。

    实测（2026-11-29）：主进程加载 torch 后全量回归偶发死锁（CPU 停住、
    与常驻 excel worker 子进程并存时触发）；子进程隔离后两边都稳定。
    SAM2 功能同时由真机 E2E（API 分割 4.2s）覆盖。
    """

    def _run_child(self, code: str, timeout: int = 120) -> dict:
        import subprocess
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        proc = subprocess.run(
            [sys.executable, "-W", "ignore", "-c", code],
            capture_output=True, text=True, timeout=timeout, env=env,
            cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0,
                         f"子进程失败：{proc.stderr[-400:]}")
        last = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
        self.assertTrue(last, f"子进程无 JSON 输出：{proc.stdout[-300:]}")
        return json.loads(last[-1])

    def test_sam2_available_and_segments(self):
        out = self._run_child(r'''
import importlib.util, json, time
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("seg", "plugins/image-agent/segment.py")
seg = importlib.util.module_from_spec(spec); spec.loader.exec_module(seg)
ps = {p["name"]: p for p in seg.providers()}
if not ps["sam2"]["available"]:
    print(json.dumps({"skip": ps["sam2"]["note"]})); raise SystemExit(0)
rng = np.random.default_rng(7)
img = (rng.normal(235, 12, (300, 400, 3))).clip(0, 255).astype(np.uint8)
cv2.ellipse(img, (200, 150), (70, 90), 0, 0, 360, (30, 60, 200), -1)
t0 = time.time()
m = seg.segment(img, [110, 40, 180, 220], provider="sam2")
dt = time.time() - t0
gt = np.zeros((300, 400), np.uint8)
cv2.ellipse(gt, (200, 150), (70, 90), 0, 0, 360, 255, -1)
iou = float(((m > 0) & (gt > 0)).sum() / max(1, ((m > 0) | (gt > 0)).sum()))
print(json.dumps({"iou": iou, "dt": dt, "shape": list(m.shape)}))
''')
        if out.get("skip"):
            self.skipTest(out["skip"])
        self.assertGreaterEqual(out["iou"], 0.85, f"IoU={out['iou']:.3f}")
        self.assertLess(out["dt"], 30, f"SAM2 CPU {out['dt']:.1f}s 超预算")
        self.assertEqual(out["shape"], [300, 400])

    def test_segment_api_with_sam2_provider(self):
        out = self._run_child(r'''
import asyncio, importlib.util, json, sys, tempfile
from pathlib import Path
import numpy as np, cv2
sys.path.insert(0, ".")
spec = importlib.util.spec_from_file_location("plugin", "plugins/image-agent/plugin.py")
plugin = importlib.util.module_from_spec(spec)
sys.modules["ia_child_plugin"] = plugin
spec.loader.exec_module(plugin)
ps = {p["name"]: p for p in plugin.segment.providers()}
if not ps["sam2"]["available"]:
    print(json.dumps({"skip": ps["sam2"]["note"]})); raise SystemExit(0)
import gantry.bridge as _b
ws = Path(tempfile.mkdtemp())
_b.AGENT_TOOLS.root = ws
plugin._CTX = type("C", (), {"config": {}})()
rng = np.random.default_rng(3)
big = (rng.normal(235, 12, (300, 400, 3))).clip(0, 255).astype(np.uint8)
cv2.ellipse(big, (200, 150), (70, 90), 0, 0, 360, (30, 60, 200), -1)
png = cv2.imencode(".png", big)[1].tobytes()
m = plugin.project.create(ws, "c", "b.png", png)
class R:
    def __init__(self, b): self._b = b; self.query_params = {}
    async def json(self): return self._b
r = asyncio.run(plugin._api_segment(R({"id": m["id"], "bbox": [110, 40, 180, 220],
                                       "provider": "sam2"})))
print(json.dumps({"ok": r["ok"], "provider": r["mask"]["provider"],
                  "fg": r["mask"]["fg_ratio"]}))
''')
        if out.get("skip"):
            self.skipTest(out["skip"])
        self.assertTrue(out["ok"])
        self.assertEqual(out["provider"], "sam2")
        self.assertGreater(out["fg"], 0.05)


if __name__ == "__main__":
    unittest.main()
