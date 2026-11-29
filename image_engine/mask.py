# -*- coding: utf-8 -*-
"""mask.py — Mask 统一表示：0/255 uint8 单通道，尺寸必须与源图一致。"""
from __future__ import annotations

from typing import Sequence

import numpy as np


def ensure_mask(mask: np.ndarray, shape: Sequence[int]) -> np.ndarray:
    """归一化 mask：任意单通道灰度 → 0/255 uint8；尺寸不符直接拒绝。

    尺寸不一致是图像编辑最常见的隐蔽 bug（任务书 §九：Mask 尺寸和原图一致
    是验收项）——这里不缩放、不猜测，报错让调用方修正。
    """
    m = np.asarray(mask)
    if m.ndim == 3:
        if m.shape[2] == 1:
            m = m[:, :, 0]
        else:
            raise ValueError("mask 必须是单通道（收到 %d 通道）" % m.shape[2])
    if m.ndim != 2:
        raise ValueError(f"mask 必须是 2 维数组（收到 {m.ndim} 维）")
    h, w = int(shape[0]), int(shape[1])
    if m.shape[:2] != (h, w):
        raise ValueError(
            f"Mask 尺寸必须与源图一致：源图 {w}x{h}，mask {m.shape[1]}x{m.shape[0]}")
    out = np.zeros((h, w), np.uint8)
    np.copyto(out, (m > 127).astype(np.uint8) * 255, casting="unsafe")
    return out


def apply_mask(img: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """保留 mask>0 区域，其余像素置 0（通道数原样保留）。"""
    img = np.asarray(img)
    m = ensure_mask(mask, img.shape[:2])
    out = img.copy()
    for c in range(out.shape[2] if out.ndim == 3 else 1):
        if out.ndim == 3:
            out[:, :, c] = np.where(m > 0, out[:, :, c], 0)
        else:
            out = np.where(m > 0, out, 0)
    return out
