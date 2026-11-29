# -*- coding: utf-8 -*-
"""compare.py — 前后差异：统计 + 差异热图（确定性）。"""
from __future__ import annotations

import cv2
import numpy as np


def diff_stats(a: np.ndarray, b: np.ndarray) -> dict:
    """两张图的差异统计：{changed_ratio, mean_abs_diff}。

    尺寸不同时先把 b 缩放到 a 的尺寸再比（UI 对比的常见场景）；
    通道数不同按较小者比较。
    """
    a = np.asarray(a)
    b = np.asarray(b)
    if a.ndim != b.ndim:
        raise ValueError(f"两张图维度不一致（{a.ndim} vs {b.ndim}）")
    if a.shape[:2] != b.shape[:2]:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    ch = min(a.shape[2], b.shape[2]) if a.ndim == 3 else 1
    xa = a[:, :, :ch] if a.ndim == 3 else a
    xb = b[:, :, :ch] if b.ndim == 3 else b
    diff = cv2.absdiff(xa.astype(np.int16), xb.astype(np.int16))
    per_pixel = diff.max(axis=2) if diff.ndim == 3 else diff
    changed_ratio = float((per_pixel > 0).mean())
    mean_abs_diff = float(diff.mean())
    return {"changed_ratio": round(changed_ratio, 6),
            "mean_abs_diff": round(mean_abs_diff, 4)}


def diff_image(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """差异热图（BGR）：蓝色=无差异，红/黄=差异大的区域。"""
    a = np.asarray(a)
    b = np.asarray(b)
    if a.shape[:2] != b.shape[:2]:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY) if a.ndim == 3 else a
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY) if b.ndim == 3 else b
    d = cv2.absdiff(ga, gb)
    return cv2.applyColorMap(d, cv2.COLORMAP_JET)
