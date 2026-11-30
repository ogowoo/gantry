# -*- coding: utf-8 -*-
"""mask.py — 选区掩码校验：全局统一 0/255 单通道 uint8。

所有经手 mask 的入口（ops 填充/描边、API 保存/应用）都先过 ensure_mask：
尺寸与源图不一致、或不是二维单通道，直接 ValueError——错位的 mask 静默
生效比报错糟糕得多（填错区域还不留痕迹）。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np


def ensure_mask(mask: np.ndarray, shape: Sequence[int]) -> np.ndarray:
    """把输入规整成 0/255 uint8 掩码；非法输入抛 ValueError。

    - 接受 2 维（灰度/mask）或 3 维（取第一通道）；
    - 尺寸必须等于 shape=(h, w)——mask 与源图逐像素对齐，不许错位；
    - 任意非零值统一归一到 255（布尔 / 0~1 / 0~255 输入都可用）。
    """
    m = np.asarray(mask)
    if m.ndim == 3:
        m = m[:, :, 0]
    if m.ndim != 2:
        raise ValueError(f"mask 必须是二维单通道数组（收到 {m.ndim} 维）")
    try:
        h, w = (int(v) for v in shape[:2])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("shape 必须是 (height, width)") from exc
    if m.shape != (h, w):
        raise ValueError(
            f"mask 尺寸 {m.shape[1]}x{m.shape[0]} 与图片 {w}x{h} 不一致；"
            "请对当前版本重新生成/编辑选区")
    return np.where(m > 0, 255, 0).astype(np.uint8)


def apply_mask(img: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """保留 mask>0 区域，其余像素置 0（通道数原样保留）。"""
    img = np.asarray(img)
    m = ensure_mask(mask, img.shape[:2])
    out = img.copy()
    if out.ndim == 3:
        for c in range(out.shape[2]):
            out[:, :, c] = np.where(m > 0, out[:, :, c], 0)
    else:
        out = np.where(m > 0, out, 0)
    return out
