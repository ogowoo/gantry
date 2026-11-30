# -*- coding: utf-8 -*-
"""image-agent 插件单测：项目/版本库、原图只读、操作协议、工具、路径守卫。"""
import asyncio
import importlib.util
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins" / "image-agent"))

import cv2
import numpy as np

import project as ia_project
import ops_protocol as ia_ops
import plugin as ia_plugin


def _png_bytes(w=40, h=30, color=(10, 20, 30)) -> bytes:
    img = np.full((h, w, 3), color, np.uint8)
    cv2.circle(img, (w // 2, h // 2), 8, (200, 200, 200), -1)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


class ProjectStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_proj_"))
        self.root = self.tmp / "ws"
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_create_layout_and_manifest(self):
        m = ia_project.create(self.root, "测试项目", "原图.png", _png_bytes())
        d = self.root / "projects" / m["id"]
        self.assertTrue((d / "source" / "原图.png").is_file())
        for sub in ("masks", "operations", "versions", "exports"):
            self.assertTrue((d / sub).is_dir(), sub)
        self.assertEqual(m["current_version"], "v001")

    def test_source_is_read_only(self):
        m = ia_project.create(self.root, "t", "a.png", _png_bytes())
        src = ia_project.source_path(self.root, m["id"])
        self.assertEqual(src.stat().st_mode & stat.S_IWRITE, 0,
                         "创建后原图必须置只读")
        with self.assertRaises(PermissionError):
            src.open("wb").close()

    def test_source_sha256_recorded(self):
        data = _png_bytes()
        m = ia_project.create(self.root, "t", "a.png", data)
        import hashlib
        self.assertEqual(m["source_sha256"], hashlib.sha256(data).hexdigest())

    def test_save_version_sequence(self):
        m = ia_project.create(self.root, "t", "a.png", _png_bytes())
        pid = m["id"]
        v1 = ia_project.save_version(self.root, pid, _png_bytes(color=(1, 1, 1)), "crop")
        v2 = ia_project.save_version(self.root, pid, _png_bytes(color=(2, 2, 2)), "resize")
        self.assertEqual(v1["version"], "v002")
        self.assertEqual(v2["version"], "v003")
        det = ia_project.load(self.root, pid)
        self.assertEqual(det["current_version"], "v003")
        self.assertEqual(sorted(det["version_files"]), ["v001.png", "v002.png", "v003.png"])
        # v001 = 源图本身（版本库包含原图快照）
        self.assertTrue((self.root / "projects" / pid / "versions" / "v001.png").exists())

    def test_export_roundtrip_readable(self):
        from image_engine.io import read_image
        m = ia_project.create(self.root, "t", "a.png", _png_bytes())
        out = ia_project.export(self.root, m["id"], "v001", "png")
        img = read_image(out["path"])
        self.assertEqual(img.shape, (30, 40, 3))
        with self.assertRaises(ValueError):
            ia_project.export(self.root, m["id"], "v001", "gif")

    def test_traversal_guarded(self):
        for bad in ("../evil", "p../x", "px", "p" + "A" * 40):
            with self.assertRaises(ValueError, msg=bad):
                ia_project.load(self.root, bad)

    def test_source_untouched_by_versions_and_export(self):
        """原图只读的行为保证：存版本/导出都不动 source 文件。"""
        m = ia_project.create(self.root, "t", "a.png", _png_bytes())
        src = ia_project.source_path(self.root, m["id"])
        before = (src.read_bytes(), src.stat().st_mtime_ns)
        ia_project.save_version(self.root, m["id"], _png_bytes(color=(9, 9, 9)), "op")
        ia_project.export(self.root, m["id"], "v002", "png")
        after = (src.read_bytes(), src.stat().st_mtime_ns)
        self.assertEqual(before, after, "存版本/导出不得触碰原图")


class OpsProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_ops_"))
        self.root = self.tmp / "ws"
        self.root.mkdir()
        self.m = ia_project.create(self.root, "t", "a.png", _png_bytes())
        self.pid = self.m["id"]
        self.pdir = self.root / "projects" / self.pid

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, op, params, engine_fn):
        return ia_ops.execute(
            self.root, self.pid, op, params, engine_fn,
            lambda data, note: ia_project.save_version(self.root, self.pid, data, note),
            source_file=ia_project.source_path(self.root, self.pid),
            input_version=self.m["current_version"],
            project_dir=self.pdir)

    def test_validate_params(self):
        self.assertEqual(ia_ops.validate_op_params(
            "crop", {"x": 1, "y": 2, "width": 3, "height": 4}),
            {"x": 1, "y": 2, "width": 3, "height": 4})
        with self.assertRaises(ValueError) as cm:
            ia_ops.validate_op_params("crop", {"x": 1, "y": 2, "width": -3})
        self.assertIn("width", str(cm.exception))
        # 全参数都在但坐标为负：协议层必须拒绝（不能靠引擎 max(0,x) 静默吞掉）
        with self.assertRaises(ValueError) as cm2:
            ia_ops.validate_op_params("crop", {"x": -5, "y": 0, "width": 10, "height": 10})
        self.assertIn("x", str(cm2.exception))
        with self.assertRaises(ValueError) as cm3:
            ia_ops.validate_op_params("crop", {"x": 0, "y": -1, "width": 10, "height": 10})
        self.assertIn("y", str(cm3.exception))
        with self.assertRaises(ValueError):
            ia_ops.validate_op_params("resize", {})
        with self.assertRaises(ValueError):
            ia_ops.validate_op_params("remove_bg", {"method": "color"})
        with self.assertRaises(ValueError):
            ia_ops.validate_op_params("magic", {})

    def test_execute_success_flow(self):
        def fn(img, p):
            return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        rec = self._run("crop", {"x": 0, "y": 0, "width": 20, "height": 20}, fn)
        self.assertEqual(rec["status"], "completed")
        self.assertEqual(rec["result"]["version"], "v002")
        det = ia_project.load(self.root, self.pid)
        self.assertEqual(det["current_version"], "v002")
        hist = det["operations"]
        # Phase 2 起单记录（op_id 定位更新）：一个操作一条记录，终态 completed
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["status"], "completed")
        self.assertEqual(hist[0]["op"], "crop")

    def test_execute_failure_records_and_preserves(self):
        def boom(img, p):
            raise ValueError("测试失败")
        with self.assertRaises(ValueError):
            self._run("crop", {"x": 0, "y": 0, "width": 10, "height": 10}, boom)
        det = ia_project.load(self.root, self.pid)
        self.assertEqual(det["current_version"], "v001", "失败不得产生新版本")
        # 单记录：终态 failed + 错误信息
        self.assertEqual(len(det["operations"]), 1)
        self.assertEqual(det["operations"][0]["status"], "failed")
        self.assertIn("测试失败", det["operations"][0]["error"])

    def test_deterministic_through_protocol(self):
        def fn(img, p):
            return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self._run("crop", {"x": 0, "y": 0, "width": 20, "height": 20}, fn)
        b1 = (self.pdir / "versions" / "v002.png").read_bytes()
        det = ia_project.load(self.root, self.pid)
        self.assertEqual(det["current_version"], "v002")
        # 同参数再执行一次（输入版本仍为 v001 源图）：输出字节必须一致
        rec = self._run("crop", {"x": 0, "y": 0, "width": 20, "height": 20}, fn)
        b2 = (self.pdir / "versions" / f"{rec['result']['version']}.png").read_bytes()
        self.assertEqual(b1, b2, "确定性：同输入同输出")


class PluginToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_tool_"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        import gantry.bridge as _b
        self._saved = (_b.AGENT_TOOLS.root, _b.current_session())
        _b.AGENT_TOOLS.root = self.ws
        self._session_saved = None

    def tearDown(self):
        import gantry.bridge as _b
        _b.AGENT_TOOLS.root = self._saved[0]
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, color=(30, 60, 90)):
        from image_engine.io import write_image
        img = np.full((32, 32, 3), color, np.uint8)
        write_image(self.ws / rel, img)
        return self.ws / rel

    def test_crop_tool_writes_new_file_keeps_original(self):
        src = self._write("a.png")
        orig = src.read_bytes()
        out = asyncio.run(ia_plugin.image_crop("a.png", 4, 4, 16, 16))
        self.assertEqual((self.ws / "a_cropped.png").read_bytes().__len__() > 0, True)
        self.assertEqual(src.read_bytes(), orig, "原文件必须原样保留")
        self.assertEqual(out["width"], 16)

    def test_resize_tool_aspect(self):
        self._write("a.png")
        out = asyncio.run(ia_plugin.image_resize("a.png", width=64))
        self.assertEqual(out["width"], 64)
        self.assertEqual(out["height"], 64)

    def test_remove_bg_tool_writes_mask(self):
        self._write("a.png")
        out = asyncio.run(ia_plugin.image_remove_bg("a.png"))
        self.assertTrue((self.ws / "a_bg.png").is_file())
        self.assertTrue((self.ws / "a_mask.png").is_file())
        self.assertIn("mask_path", out)

    def test_tool_path_traversal_guarded(self):
        with self.assertRaises(ValueError) as cm:
            asyncio.run(ia_plugin.image_crop("../outside.png", 0, 0, 5, 5))
        self.assertIn("越界", str(cm.exception))


class SandboxIntegrationTests(unittest.TestCase):
    def test_image_tools_in_mutating_set(self):
        from gantry.tools import MUTATING_TOOLS
        for t in ("image_crop", "image_resize", "image_remove_bg"):
            self.assertIn(t, MUTATING_TOOLS,
                          f"{t} 是写工具，必须遵守 read-only 沙箱（P0-05 不变量）")


class _FakeUpload:
    def __init__(self, filename, data):
        self.filename = filename
        self._data = data

    async def read(self):
        return self._data


class _FakeRequest:
    def __init__(self, query=None, json_body=None, form=None):
        self.query_params = query or {}
        self._json = json_body
        self._form = form or {}

    async def json(self):
        return self._json

    async def form(self):
        return self._form


class ApiHandlerTests(unittest.TestCase):
    """按钮快路径的处理器级验证（HTTP 分发层复用插件既有机制）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_api_"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        import gantry.bridge as _b
        self._saved_root = _b.AGENT_TOOLS.root
        _b.AGENT_TOOLS.root = self.ws
        ia_plugin._CTX = type("C", (), {"config": {"max_input_megapixels": 25}})()

    def tearDown(self):
        import gantry.bridge as _b
        _b.AGENT_TOOLS.root = self._saved_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _create(self):
        import base64 as _b64
        req = _FakeRequest(json_body={
            "name": "api 测试", "filename": "原图.png",
            "data_b64": _b64.b64encode(_png_bytes()).decode()})
        r = asyncio.run(ia_plugin._api_create(req))
        self.assertTrue(r["ok"])
        return r["project"]["id"]

    def test_full_button_flow(self):
        pid = self._create()
        # 三个操作
        for op, params in (("crop", {"x": 2, "y": 2, "width": 20, "height": 20}),
                           ("resize", {"width": 64}),
                           ("remove_bg", {"method": "border", "tolerance": 16})):
            req = _FakeRequest(json_body={"id": pid, "op": op, "params": params})
            r = asyncio.run(ia_plugin._api_project_op(req))
            self.assertTrue(r["ok"], (op, r))
        # 详情：v004 当前，历史 3 条 completed
        req = _FakeRequest(query={"id": pid})
        det = asyncio.run(ia_plugin._api_project_detail(req))["project"]
        self.assertEqual(det["current_version"], "v004")
        self.assertEqual(len([o for o in det["operations"] if o["status"] == "completed"]), 3)
        # 图像服务：源图 + 版本
        req_src = _FakeRequest(query={"id": pid, "which": "source"})
        resp = asyncio.run(ia_plugin._api_project(req_src))
        self.assertEqual(resp.media_type, "image/png")
        req_v = _FakeRequest(query={"id": pid, "which": "v003"})
        self.assertGreater(len(asyncio.run(ia_plugin._api_project(req_v)).body), 0)
        # 导出 + 导出下载
        req_exp = _FakeRequest(json_body={"id": pid, "version": "v004", "fmt": "jpg"})
        r = asyncio.run(ia_plugin._api_project_export(req_exp))
        self.assertTrue(r["ok"])
        fname = r["export"]["filename"]
        req_dl = _FakeRequest(query={"id": pid, "which": "export:" + fname})
        self.assertGreater(len(asyncio.run(ia_plugin._api_project(req_dl)).body), 0)

    def test_bad_op_params_rejected(self):
        pid = self._create()
        req = _FakeRequest(json_body={"id": pid, "op": "crop", "params": {"x": -1}})
        with self.assertRaises(Exception) as cm:
            asyncio.run(ia_plugin._api_project_op(req))
        self.assertIn("参数校验失败", str(cm.exception))
        # 失败后项目不受破坏
        req = _FakeRequest(query={"id": pid})
        det = asyncio.run(ia_plugin._api_project_detail(req))["project"]
        self.assertEqual(det["current_version"], "v001")

    def test_export_traversal_guarded(self):
        pid = self._create()
        req = _FakeRequest(query={"id": pid, "which": "export:../evil.png"})
        with self.assertRaises(Exception):
            asyncio.run(ia_plugin._api_project(req))

    def test_oversize_upload_rejected(self):
        import base64 as _b64
        big = cv2.imencode(".png", np.zeros((6000, 6000, 3), np.uint8))[1].tobytes()
        req = _FakeRequest(json_body={"name": "big", "filename": "big.png",
                                      "data_b64": _b64.b64encode(big).decode()})
        with self.assertRaises(Exception) as cm:
            asyncio.run(ia_plugin._api_create(req))
        self.assertIn("上限", str(cm.exception))

    def test_bad_base64_rejected(self):
        req = _FakeRequest(json_body={"name": "x", "filename": "x.png",
                                      "data_b64": "!!!not-base64!!!"})
        with self.assertRaises(Exception) as cm:
            asyncio.run(ia_plugin._api_create(req))
        self.assertIn("base64", str(cm.exception))


if __name__ == "__main__":
    unittest.main()


class ExifNormalizationTests(unittest.TestCase):
    """EXIF 方向归一化（审核 2026-11-30）：source 与 v001 必须同一像素网格。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ia_exif_"))
        self.root = self.tmp / "ws"
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_jpeg_orientation_6_normalized_at_ingest(self):
        import io as _io
        from PIL import Image

        from image_engine.io import read_image

        img = Image.new("RGB", (100, 60), (200, 100, 50))
        exif = Image.Exif()
        exif[0x0112] = 6                      # 浏览器按 EXIF 显示为 60x100
        buf = _io.BytesIO()
        img.save(buf, format="JPEG", exif=exif)
        m = ia_project.create(self.root, "exif", "photo.jpg", buf.getvalue())
        src = read_image(ia_project.source_path(self.root, m["id"]))
        v001 = read_image(self.root / "projects" / m["id"] / "versions" / "v001.png")
        self.assertEqual(src.shape[:2], (60, 100),
                         "EXIF Orientation=6 应在入库时转正为 60x100")
        self.assertEqual(src.shape[:2], v001.shape[:2],
                         "source 与 v001 必须同一像素网格（mask 校验的前提）")

    def test_jpeg_without_exif_untouched(self):
        import io as _io
        from PIL import Image

        from image_engine.io import read_image

        img = Image.new("RGB", (80, 40), (10, 20, 30))
        buf = _io.BytesIO()
        img.save(buf, format="JPEG")
        m = ia_project.create(self.root, "plain", "p.jpg", buf.getvalue())
        src = read_image(ia_project.source_path(self.root, m["id"]))
        self.assertEqual(src.shape[:2], (40, 80))
