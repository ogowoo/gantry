# -*- coding: utf-8 -*-
"""image_engine 单测：确定性、边界、Mask 尺寸、透明 PNG、中文路径、零 Gantry 依赖。"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from image_engine import (apply_mask, crop, diff_image, diff_stats, ensure_mask,
                          read_image, remove_bg, resize, write_image)


def _img(w=64, h=64, color=(30, 60, 90), alpha=False):
    ch = 4 if alpha else 3
    return np.full((h, w, ch), color, np.uint8)


class EngineDeterminismTests(unittest.TestCase):
    def test_ops_are_deterministic(self):
        img = _img()
        cv2.circle(img, (32, 32), 16, (200, 200, 200), -1)
        for fn, args in ((crop, (img, 4, 4, 40, 40)),
                         (resize, (img, 128, 96, None)),
                         (remove_bg, (img, "border", 12, None))):
            r1 = fn(*args)
            r2 = fn(*args)
            a1, m1 = r1 if isinstance(r1, tuple) else (r1, None)
            a2, m2 = r2 if isinstance(r2, tuple) else (r2, None)
            self.assertTrue(np.array_equal(a1, a2), f"{fn.__name__} 结果必须逐字节一致")
            if m1 is not None:
                self.assertTrue(np.array_equal(m1, m2), f"{fn.__name__} mask 必须一致")


class CropTests(unittest.TestCase):
    def test_crop_basic(self):
        out = crop(_img(64, 64), 10, 20, 30, 24)
        self.assertEqual(out.shape, (24, 30, 3))

    def test_crop_clips_out_of_bounds(self):
        out = crop(_img(64, 64), 50, 50, 100, 100)
        self.assertEqual(out.shape, (14, 14, 3), "越界部分应自动裁剪到图内")

    def test_crop_fully_outside_raises(self):
        with self.assertRaises(ValueError) as cm:
            crop(_img(64, 64), 100, 100, 10, 10)
        self.assertIn("图片之外", str(cm.exception))

    def test_crop_nonpositive_size_raises(self):
        with self.assertRaises(ValueError):
            crop(_img(), 0, 0, 0, 10)


class ResizeTests(unittest.TestCase):
    def test_resize_exact(self):
        out = resize(_img(64, 64), width=128, height=32)
        self.assertEqual(out.shape[:2], (32, 128))

    def test_resize_keeps_aspect(self):
        out = resize(_img(64, 32), width=128)
        self.assertEqual(out.shape, (64, 128, 3), "只给宽应按比例")

    def test_resize_scale_and_size_conflict(self):
        with self.assertRaises(ValueError):
            resize(_img(), width=10, scale=0.5)

    def test_resize_needs_one_param(self):
        with self.assertRaises(ValueError):
            resize(_img())

    def test_extreme_aspect(self):
        tall = np.zeros((1000, 1, 3), np.uint8)
        out = resize(tall, height=100)
        self.assertEqual(out.shape, (100, 1, 3), "超长宽比不得崩")


class RemoveBgTests(unittest.TestCase):
    def test_border_flood_mask_shape_and_subject(self):
        img = np.full((80, 80, 3), (255, 255, 255), np.uint8)
        cv2.circle(img, (40, 40), 18, (10, 20, 30), -1)
        rgba, mask = remove_bg(img, method="border", tolerance=16)
        self.assertEqual(mask.shape, (80, 80), "Mask 尺寸必须与源图一致")
        self.assertEqual(rgba.shape, (80, 80, 4))
        self.assertTrue((mask[40, 40] == 255).all() or mask[40, 40] == 255,
                        "主体中心必须保留")
        self.assertEqual(mask[1, 1], 0, "角落背景必须被移除")

    def test_color_method(self):
        # RGB 语义：全图红色（RGB [255,0,0] = BGR (0,0,255)），中心绿色
        # （RGB [0,255,0] = BGR (0,255,0)）；target=[255,0,0] 应移除红色外圈
        img = np.full((40, 40, 3), (0, 0, 255), np.uint8)
        img[10:30, 10:30] = (0, 255, 0)
        rgba, mask = remove_bg(img, method="color", tolerance=10,
                               target_color=[255, 0, 0])
        self.assertEqual(mask[5, 5], 0, "目标色区域移除")
        self.assertEqual(mask[20, 20], 255, "非目标色保留")

    def test_color_method_needs_target(self):
        with self.assertRaises(ValueError):
            remove_bg(_img(), method="color")

    def test_bad_method_raises(self):
        with self.assertRaises(ValueError) as cm:
            remove_bg(_img(), method="magic")
        self.assertIn("border / color", str(cm.exception))


class MaskTests(unittest.TestCase):
    def test_ensure_mask_normalizes(self):
        m = ensure_mask(np.full((8, 8), 200, np.uint8), (8, 8))
        self.assertEqual(m.dtype, np.uint8)
        self.assertTrue((m == 255).all())

    def test_mask_size_mismatch_raises(self):
        with self.assertRaises(ValueError) as cm:
            ensure_mask(np.zeros((8, 8), np.uint8), (16, 16))
        self.assertIn("不一致", str(cm.exception))

    def test_apply_mask_keeps_and_zeros(self):
        img = _img(8, 8)
        mask = np.zeros((8, 8), np.uint8)
        mask[2:6, 2:6] = 255
        out = apply_mask(img, mask)
        self.assertTrue((out[4, 4] == img[4, 4]).all())
        self.assertTrue((out[0, 0] == 0).all())


class CompareTests(unittest.TestCase):
    def test_identical_images_zero_diff(self):
        img = _img()
        s = diff_stats(img, img.copy())
        self.assertEqual(s["changed_ratio"], 0.0)
        self.assertEqual(s["mean_abs_diff"], 0.0)

    def test_diff_detects_change(self):
        a, b = _img(), _img(color=(200, 0, 0))
        s = diff_stats(a, b)
        self.assertGreater(s["changed_ratio"], 0.9)

    def test_diff_image_shape_matches(self):
        out = diff_image(_img(), _img(color=(1, 2, 3)))
        self.assertEqual(out.shape, (64, 64, 3))


class IoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="imgeng_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_transparent_png_roundtrip(self):
        img = np.zeros((16, 16, 4), np.uint8)
        img[:, :, :3] = (1, 2, 3)
        img[:, :, 3] = 128
        p = write_image(self.tmp / "t.png", img)
        back = read_image(p)
        self.assertEqual(back.shape, (16, 16, 4), "透明通道必须保留")
        self.assertTrue(np.array_equal(back, img))

    def test_chinese_path_roundtrip(self):
        d = self.tmp / "中文目录"
        p = write_image(d / "透明图.png", _img(8, 8))
        self.assertEqual(read_image(p).shape, (8, 8, 3))

    def test_missing_file_raises(self):
        with self.assertRaises(ValueError) as cm:
            read_image(self.tmp / "nope.png")
        self.assertIn("不存在", str(cm.exception))

    def test_unsupported_format_raises(self):
        f = self.tmp / "x.xyz"
        f.write_bytes(b"nope")
        with self.assertRaises(ValueError) as cm:
            read_image(f)
        self.assertIn("无法解码图片", str(cm.exception))


class NoGantryImportTests(unittest.TestCase):
    def test_engine_has_no_gantry_imports(self):
        """任务书：引擎独立于 Gantry 内部实现（只查 import 语句，不看注释）。"""
        import re

        root = Path(__file__).resolve().parent.parent / "image_engine"
        imp = re.compile(r"^\s*(?:from|import)\s+")
        for f in root.glob("*.py"):
            for line in f.read_text(encoding="utf-8").splitlines():
                if imp.match(line) and "gantry" in line:
                    self.fail(f"{f.name} 不得 import gantry：{line.strip()}")


if __name__ == "__main__":
    unittest.main()
