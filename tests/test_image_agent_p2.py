# -*- coding: utf-8 -*-
"""Image Agent Phase 2：vision 封装 / EditPlan schema / 规划与确认流 / 3 瑕疵回归。

全部 Provider 调用 mock——CI 零网络零真实 Key（任务书红线）。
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
    spec = importlib.util.spec_from_file_location(f"ia_p2_{name}",
                                                  _PLUGIN_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"ia_p2_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


vision = _load("vision")
edit_plan = _load("edit_plan")
planner = _load("planner")
ops_protocol = _load("ops_protocol")
project = _load("project")


def _png_bytes(w=64, h=48, color=(30, 60, 90)) -> bytes:
    img = np.full((h, w, 3), color, np.uint8)
    return cv2.imencode(".png", img)[1].tobytes()


def _jpg_bytes(w=64, h=48) -> bytes:
    img = np.full((h, w, 3), (200, 100, 50), np.uint8)
    return cv2.imencode(".jpg", img)[1].tobytes()


ANALYSIS_OK = {"image_type": "logo", "width": 64, "height": 48,
               "elements": [{"id": "el_1", "type": "logo",
                             "description": "中央标志", "bbox": [10, 8, 40, 30],
                             "editable": True}],
               "colors": ["#1e3c5a"], "notes": "测试图"}

PLAN_OK = {"steps": [
    {"step_id": "s1", "op": "note", "params": {}, "reason": "保留中央标志"},
    {"step_id": "s2", "op": "crop", "params": {"x": 10, "y": 8, "width": 40, "height": 30},
     "reason": "裁出标志区域"},
    {"step_id": "s3", "op": "resize", "params": {"width": 80}, "reason": "放大到 80 宽"}]}


def _mock_vision_ok(b64, w, h, model=""):
    return asyncio.sleep(0, result={"ok": True, "analysis": dict(ANALYSIS_OK)})


def _mock_vision_fail(b64, w, h, model=""):
    return asyncio.sleep(0, result={"ok": False, "error": "provider down"})


def _mock_llm(payload):
    async def _fn(model, messages):
        return payload if isinstance(payload, str) else json.dumps(payload)
    return _fn


class VisionTests(unittest.TestCase):
    def test_validate_ok_and_bbox_clip(self):
        data = dict(ANALYSIS_OK)
        data["elements"] = [dict(ANALYSIS_OK["elements"][0], bbox=[60, 40, 20, 20])]
        out = vision.validate_analysis(data, 64, 48)
        # 越界框被裁剪到图内
        self.assertEqual(out["elements"][0]["bbox"], [60, 40, 4, 8])

    def test_validate_rejects_bad(self):
        with self.assertRaises(ValueError) as cm:
            vision.validate_analysis({"image_type": "alien", "width": 1, "height": 1,
                                      "elements": [{"bbox": [0, 0, -5, 3]}]}, 64, 48)
        msg = str(cm.exception)
        self.assertIn("image_type", msg)
        self.assertIn("bbox", msg)

    def test_analyze_success_and_retry(self):
        calls = []

        async def fn(model, messages):
            calls.append(1)
            if len(calls) == 1:
                return "不是 JSON"
            return json.dumps(ANALYSIS_OK)
        r = asyncio.run(vision.analyze("aGk=", 64, 48, complete_fn=fn))
        self.assertTrue(r["ok"])
        self.assertEqual(r["attempts"], 2, "首次不合规应回喂重试")
        self.assertEqual(r["analysis"]["image_type"], "logo")

    def test_analyze_provider_error_degrades(self):
        async def fn(model, messages):
            raise ConnectionError("provider down")
        r = asyncio.run(vision.analyze("aGk=", 64, 48, complete_fn=fn))
        self.assertFalse(r["ok"])
        self.assertIn("provider down", r["error"])


class EditPlanSchemaTests(unittest.TestCase):
    def _validate(self, plan):
        return edit_plan.validate_plan(plan, ops_protocol.validate_op_params)

    def test_ok_with_note_and_ops(self):
        p = edit_plan.new_plan("裁一下", ANALYSIS_OK)
        p["steps"] = PLAN_OK["steps"]
        out = self._validate(p)
        self.assertEqual(len(out["steps"]), 3)
        self.assertEqual(out["steps"][0]["params"], {}, "note 步骤参数强制为空")

    def test_empty_steps_legal(self):
        p = edit_plan.new_plan("只是问问", None)
        out = self._validate(p)
        self.assertEqual(out["steps"], [])

    def test_rejects_bad(self):
        p = edit_plan.new_plan("x", None)
        p["steps"] = [{"step_id": "s1", "op": "magic", "params": {}},
                      {"step_id": "s1", "op": "crop", "params": {"x": -1, "y": 0, "width": 5, "height": 5}}]
        with self.assertRaises(ValueError) as cm:
            self._validate(p)
        msg = str(cm.exception)
        self.assertIn("magic", msg)
        self.assertIn("重复", msg)


class PlannerFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_p2_"))
        self.root = self.tmp / "ws"
        self.root.mkdir()
        self.m = project.create(self.root, "t", "a.png", _png_bytes())
        self.pid = self.m["id"]
        self.pdir = self.root / "projects" / self.pid

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _engine_fn(self, op):
        from image_engine import ops as engine_ops
        return {"crop": lambda img, p: engine_ops.crop(img, p["x"], p["y"], p["width"], p["height"]),
                "resize": lambda img, p: engine_ops.resize(img, width=p.get("width"),
                                                           height=p.get("height"),
                                                           scale=p.get("scale")),
                "remove_bg": lambda img, p: engine_ops.remove_bg(
                    img, method=p.get("method", "border"),
                    tolerance=p.get("tolerance", 16))[0]}[op]

    def test_make_plan_awaiting_review(self):
        plan = asyncio.run(planner.make_plan(
            self.root, self.pid, "裁出标志再放大",
            vision_fn=_mock_vision_ok, llm_fn=_mock_llm(PLAN_OK)))
        self.assertEqual(plan["status"], "awaiting_review")
        self.assertEqual(len(plan["steps"]), 3)
        self.assertEqual(plan["analysis"]["image_type"], "logo")
        # 落盘可回读
        loaded = edit_plan.load_plan(self.pdir)
        self.assertEqual(loaded["plan_id"], plan["plan_id"])

    def test_make_plan_vision_fail_degrades(self):
        plan = asyncio.run(planner.make_plan(
            self.root, self.pid, "裁一下",
            vision_fn=_mock_vision_fail, llm_fn=_mock_llm(PLAN_OK)))
        self.assertEqual(plan["status"], "awaiting_review")
        self.assertIsNone(plan["analysis"], "vision 失败降级为纯文本规划")

    def test_make_plan_bad_llm_retries_then_raises(self):
        calls = []

        async def bad(model, messages):
            calls.append(1)
            return "完全不是 JSON"
        with self.assertRaises(ValueError) as cm:
            asyncio.run(planner.make_plan(self.root, self.pid, "x",
                                          vision_fn=_mock_vision_ok, llm_fn=bad))
        self.assertIn("不合规", str(cm.exception))
        self.assertEqual(len(calls), 3, "首次 + 2 次重试")

    def test_approve_executes_chain(self):
        asyncio.run(planner.make_plan(self.root, self.pid, "裁+放大",
                                      vision_fn=_mock_vision_ok, llm_fn=_mock_llm(PLAN_OK)))
        plan = asyncio.run(planner.approve(
            self.root, self.pid, engine_fn=self._engine_fn,
            save_version_fn=lambda d, n: project.save_version(self.root, self.pid, d, n),
            source_file=project.source_path(self.root, self.pid),
            current_version="v001"))
        self.assertEqual(plan["status"], "completed")
        self.assertEqual([s["status"] for s in plan["steps"]], ["done", "done", "done"])
        det = project.load(self.root, self.pid)
        # note 不执行：crop → v002，resize → v003
        self.assertEqual(det["current_version"], "v003")
        self.assertEqual(plan["review"]["decided_by"], "user")
        self.assertIsNotNone(plan["review"]["decided_at"])

    def test_approve_wrong_state_rejected(self):
        asyncio.run(planner.make_plan(self.root, self.pid, "x",
                                      vision_fn=_mock_vision_ok, llm_fn=_mock_llm(PLAN_OK)))
        asyncio.run(planner.approve(
            self.root, self.pid, engine_fn=self._engine_fn,
            save_version_fn=lambda d, n: project.save_version(self.root, self.pid, d, n),
            source_file=project.source_path(self.root, self.pid)))
        with self.assertRaises(ValueError) as cm:
            asyncio.run(planner.approve(self.root, self.pid))
        self.assertIn("awaiting_review", str(cm.exception))

    def test_step_failure_keeps_finished_versions(self):
        plan_payload = {"steps": [
            {"step_id": "s1", "op": "crop",
             "params": {"x": 0, "y": 0, "width": 20, "height": 20}, "reason": "ok"},
            {"step_id": "s2", "op": "crop",
             "params": {"x": 999, "y": 999, "width": 10, "height": 10}, "reason": "越界失败"}]}
        asyncio.run(planner.make_plan(self.root, self.pid, "x",
                                      vision_fn=_mock_vision_ok,
                                      llm_fn=_mock_llm(plan_payload)))
        plan = asyncio.run(planner.approve(
            self.root, self.pid, engine_fn=self._engine_fn,
            save_version_fn=lambda d, n: project.save_version(self.root, self.pid, d, n),
            source_file=project.source_path(self.root, self.pid)))
        self.assertEqual(plan["status"], "failed")
        self.assertEqual([s["status"] for s in plan["steps"]], ["done", "failed"])
        det = project.load(self.root, self.pid)
        self.assertEqual(det["current_version"], "v002", "已完成步骤的版本必须保留")

    def test_reject_terminal(self):
        asyncio.run(planner.make_plan(self.root, self.pid, "x",
                                      vision_fn=_mock_vision_ok, llm_fn=_mock_llm(PLAN_OK)))
        plan = planner.reject(self.root, self.pid, note="先不弄")
        self.assertEqual(plan["status"], "rejected")
        self.assertEqual(plan["review"]["note"], "先不弄")
        with self.assertRaises(ValueError):
            planner.reject(self.root, self.pid)


class Phase1FixRegressionTests(unittest.TestCase):
    """Phase 1 复查 3 瑕疵的回归（任务书 F）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_p2_fix_"))
        self.root = self.tmp / "ws"
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_v001_is_real_png_from_jpg_source(self):
        m = project.create(self.root, "jpg 项目", "照片.jpg", _jpg_bytes())
        pdir = self.root / "projects" / m["id"]
        v001 = (pdir / "versions" / "v001.png").read_bytes()
        # 真 PNG：魔数 \x89PNG；源文件保持 jpg 字节
        self.assertEqual(v001[:4], b"\x89PNG")
        src = pdir / "source" / "照片.jpg"
        self.assertEqual(src.read_bytes()[:3], b"\xff\xd8\xff", "source 保持原始字节")
        self.assertEqual(m["source_format"], "jpg")

    def test_history_single_record_updates(self):
        m = project.create(self.root, "t", "a.png", _png_bytes())
        pid = m["id"]
        pdir = self.root / "projects" / pid
        ops_protocol.execute(
            self.root, pid, "crop", {"x": 0, "y": 0, "width": 10, "height": 10},
            lambda img, p: img[:10, :10],
            lambda d, n: project.save_version(self.root, pid, d, n),
            source_file=project.source_path(self.root, pid),
            input_version="v001", project_dir=pdir)
        hist = json.loads((pdir / "operations" / "history.json").read_text(encoding="utf-8"))
        self.assertEqual(len(hist), 1, "单记录：不再 pending+final 两条")
        self.assertEqual(hist[0]["status"], "completed")
        # 旧格式兼容：手工塞一条 pending+completed 两条的旧数据，读取端不炸
        hist.append({"op_id": "old-1", "op": "crop", "status": "pending"})
        hist.append({"op_id": "old-1", "op": "crop", "status": "completed"})
        (pdir / "operations" / "history.json").write_text(
            json.dumps(hist, ensure_ascii=False), encoding="utf-8")
        det = project.load(self.root, pid)
        self.assertEqual(len(det["operations"]), 3)


if __name__ == "__main__":
    unittest.main()


class ReviewFixRegressionTests(unittest.TestCase):
    """2026-11-30 全面审核修复的回归：版本链 / vision 默认模型解析。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_p2_rev_"))
        self.root = self.tmp / "ws"
        self.root.mkdir()
        img = np.full((80, 100, 3), (30, 60, 90), np.uint8)
        data = cv2.imencode(".png", img)[1].tobytes()
        self.m = project.create(self.root, "rev", "src.png", data)
        self.pid = self.m["id"]
        self.pdir = self.root / "projects" / self.pid

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _engine_fn(self, op):
        from image_engine import ops as engine_ops
        return {"crop": lambda img, p: engine_ops.crop(img, p["x"], p["y"], p["width"], p["height"]),
                "resize": lambda img, p: engine_ops.resize(img, width=p.get("width"), height=p.get("height"))}[op]

    def test_plan_chain_uses_previous_version(self):
        """crop(50x10) 后 resize(width=25)：v003 必须是 25x5（读上一步产出），
        而不是 25x40（旧实现每步都读源图 100x80）。"""
        from image_engine.io import read_image
        payload = {"steps": [
            {"step_id": "s1", "op": "crop",
             "params": {"x": 0, "y": 0, "width": 50, "height": 10}, "reason": "裁"},
            {"step_id": "s2", "op": "resize",
             "params": {"width": 25}, "reason": "放大"}]}
        asyncio.run(planner.make_plan(self.root, self.pid, "裁出再放大",
                                      vision_fn=None,
                                      llm_fn=_mock_llm(payload)))
        plan = asyncio.run(planner.approve(
            self.root, self.pid, engine_fn=self._engine_fn,
            save_version_fn=lambda d, n: project.save_version(self.root, self.pid, d, n),
            source_file=project.source_path(self.root, self.pid)))
        self.assertEqual(plan["status"], "completed", plan.get("error"))
        v3 = read_image(self.pdir / "versions" / "v003.png")
        self.assertEqual(v3.shape[:2], (5, 25),
                         f"v003 应为 25x5（上一步裁切的 50x10 缩到 25 宽），实际 {v3.shape[1]}x{v3.shape[0]}")

    def test_vision_default_uses_models_first_and_skips_keyless(self):
        from gantry import bridge as b
        saved = dict(b.PROVIDERS or {})

        class P:
            def __init__(self, vision, key, models):
                self.vision = vision
                self._key = key
                self.models = models
                self.base_url = "http://stub/v1"

            def current_api_key(self):
                return self._key

            async def complete(self, m, messages):
                return "{}"

        try:
            b.PROVIDERS = {"nokey": P(True, "", ["m1"]),
                           "good": P(True, "k", ["vision-model"])}
            fn, model = asyncio.run(vision._default_complete_fn())
            self.assertEqual(model, "vision-model",
                             "默认模型必须是 models[0]，不是 provider 名（旧实现整段不可用）")
            self.assertIsNotNone(fn)
        finally:
            b.PROVIDERS = saved
