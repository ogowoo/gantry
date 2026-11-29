# -*- coding: utf-8 -*-
"""Image Agent Phase 3：GrabCut 分割 / Mask 编辑与保存 / 应用到原图。"""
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
    spec = importlib.util.spec_from_file_location(f"ia_p3_{name}",
                                                  _PLUGIN_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"ia_p3_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


project = _load("project")
segment = _load("segment")


def _scene(w=200, h=150):
    """白底 + 中央实心椭圆主体（GrabCut 可分的确定性场景）。"""
    img = np.full((h, w, 3), 245, np.uint8)
    cv2.ellipse(img, (w // 2, h // 2), (w // 5, h // 3), 0, 0, 360, (30, 60, 200), -1)
    return img


class EngineSegmentTests(unittest.TestCase):
    def test_grabcut_iou_and_determinism(self):
        from image_engine.ops import segment_grabcut
        img = _scene()
        m1 = segment_grabcut(img, (60, 20, 80, 110), 3)
        m2 = segment_grabcut(img, (60, 20, 80, 110), 3)
        self.assertEqual(m1.tobytes(), m2.tobytes(), "确定性：同输入同 mask")
        gt = np.zeros(img.shape[:2], np.uint8)
        cv2.ellipse(gt, (100, 75), (40, 50), 0, 0, 360, 255, -1)
        iou = ((m1 > 0) & (gt > 0)).sum() / ((m1 > 0) | (gt > 0)).sum()
        self.assertGreaterEqual(iou, 0.85, f"IoU={iou:.3f}")

    def test_grabcut_bad_rect(self):
        from image_engine.ops import segment_grabcut
        with self.assertRaises(ValueError):
            segment_grabcut(_scene(), (500, 500, 10, 10))
        with self.assertRaises(ValueError):
            segment_grabcut(_scene(), (0, 0, 10, 10), 99)

    def test_fill_and_outline_deterministic(self):
        from image_engine.ops import fill_mask, outline_mask
        img = _scene()
        mask = np.zeros(img.shape[:2], np.uint8)
        mask[40:80, 60:140] = 255
        f1 = fill_mask(img, mask, [255, 0, 0])
        f2 = fill_mask(img, mask, [255, 0, 0])
        self.assertEqual(f1.tobytes(), f2.tobytes())
        self.assertEqual(tuple(f1[50, 100]), (0, 0, 255), "BGR 红")
        self.assertEqual(tuple(f1[10, 10]), (245, 245, 245), "mask 外不变")
        o1 = outline_mask(img, mask, [0, 255, 0], 2)
        self.assertEqual(tuple(o1[40, 100]), (0, 255, 0), "边缘着色")
        self.assertEqual(tuple(o1[60, 100]), (30, 60, 200), "内部不变")

    def test_fill_outline_validation(self):
        from image_engine.ops import fill_mask, outline_mask
        img = _scene()
        bad = np.zeros((10, 10), np.uint8)
        with self.assertRaises(ValueError):
            fill_mask(img, bad, [255, 0, 0])
        with self.assertRaises(ValueError):
            fill_mask(img, np.zeros(img.shape[:2], np.uint8), [300, 0, 0])
        with self.assertRaises(ValueError):
            outline_mask(img, np.zeros(img.shape[:2], np.uint8), [0, 0, 0], 99)


class SegmentProviderTests(unittest.TestCase):
    def test_providers_list_and_sam2_actionable(self):
        ps = segment.providers()
        names = {p["name"]: p for p in ps}
        self.assertTrue(names["grabcut"]["available"])
        self.assertIn("sam2", names)
        if not names["sam2"]["available"]:
            with self.assertRaises(ValueError) as cm:
                segment.segment(_scene(), None, 3, "sam2")
            self.assertIn("未安装", str(cm.exception))
            self.assertIn("确认", str(cm.exception))

    def test_default_bbox_center(self):
        m = segment.segment(_scene(), None, 2)
        self.assertEqual(m.shape, (150, 200))
        self.assertGreater((m > 0).mean(), 0.05, "中心矩形应分出主体")

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            segment.segment(_scene(), None, 3, "magic")


class MaskApiTests(unittest.TestCase):
    """API 处理器级（与 P1 同一套 _FakeRequest 风格）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_p3_"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        import gantry.bridge as _b
        self._saved_root = _b.AGENT_TOOLS.root
        _b.AGENT_TOOLS.root = self.ws
        spec = importlib.util.spec_from_file_location(
            "ia_p3_plugin", _PLUGIN_DIR / "plugin.py")
        self.plugin = importlib.util.module_from_spec(spec)
        sys.modules["ia_p3_plugin"] = self.plugin
        spec.loader.exec_module(self.plugin)
        self.plugin._CTX = type("C", (), {"config": {}})()
        img = _scene(200, 150)
        png = cv2.imencode(".png", img)[1].tobytes()
        self.m = project.create(self.ws, "p3", "s.png", png)
        self.pid = self.m["id"]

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

    def test_segment_then_get_mask(self):
        r = asyncio.run(self.plugin._api_segment(
            self._req({"id": self.pid, "bbox": [60, 20, 80, 110]})))
        self.assertTrue(r["ok"])
        self.assertGreater(r["mask"]["fg_ratio"], 0.05)
        resp = asyncio.run(self.plugin._api_mask_get(
            self._req(query={"id": self.pid})))
        self.assertEqual(resp.media_type, "image/png")
        self.assertGreater(len(resp.body), 0)

    def test_segment_element_fallback_center(self):
        r = asyncio.run(self.plugin._api_segment(self._req({"id": self.pid})))
        self.assertTrue(r["ok"])
        self.assertIsNone(r["mask"]["bbox"], "无 bbox 时走中心矩形回退")

    def test_mask_save_size_mismatch_400(self):
        from fastapi import HTTPException
        bad = cv2.imencode(".png", np.zeros((10, 10), np.uint8))[1].tobytes()
        with self.assertRaises(HTTPException) as cm:
            asyncio.run(self.plugin._api_mask_save(
                self._req({"id": self.pid,
                           "data_b64": base64.b64encode(bad).decode()})))
        self.assertEqual(cm.exception.status_code, 400)

    def test_apply_fill_outline_bg(self):
        asyncio.run(self.plugin._api_segment(
            self._req({"id": self.pid, "bbox": [60, 20, 80, 110]})))
        for action, extra in (("fill", {"color": [255, 0, 0]}),
                              ("outline", {"color": [0, 255, 0], "width": 3}),
                              ("remove_bg", {})):
            r = asyncio.run(self.plugin._api_mask_apply(
                self._req({"id": self.pid, "action": action, **extra})))
            self.assertTrue(r["ok"], action)
        det = project.load(self.ws, self.pid)
        self.assertEqual(det["current_version"], "v004", "三次 apply → v002/v003/v004")
        ops = [o["op"] for o in det["operations"]]
        self.assertEqual(ops, ["mask_fill", "mask_outline", "mask_remove_bg"])

    def test_apply_without_mask_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as cm:
            asyncio.run(self.plugin._api_mask_apply(
                self._req({"id": self.pid, "action": "fill"})))
        self.assertEqual(cm.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
