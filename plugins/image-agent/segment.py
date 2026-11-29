# -*- coding: utf-8 -*-
"""segment.py — 分割 Provider（任务书 §4.4 Segmentation Provider / Phase 3-1）。

基准裁决（IMAGE-AGENT-PHASE3-SPEC §0）：
- GrabCut：OpenCV 内置、零新依赖、CPU 毫秒级（203ms/300×400/5iter 实测）、
  确定性（固定迭代）——P3 主引擎。
- SAM 2：未安装（需新 pip 依赖 + ~150MB 权重；torch CPU 5-15s/图预估）——
  留 Provider 接口位，**未经用户确认不引入**；调用返回可行动错误。
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np


def providers() -> list[dict[str, Any]]:
    """可用分割 Provider 列表（含不可用的原因与启用方式）。"""
    out = [{"name": "grabcut", "available": True, "deterministic": True,
            "note": "OpenCV 内置 GrabCut；bbox 初始化；CPU 毫秒级"}]
    try:
        import sam2  # noqa: F401
        sam2_ok, sam2_note = True, "SAM 2 已安装"
    except ImportError:
        sam2_ok = False
        sam2_note = ("SAM 2 未安装：需 pip install sam2 并下载 checkpoint（~150MB），"
                     "CPU 推理预估 5-15s/图；启用前需用户确认（新依赖红线）")
    out.append({"name": "sam2", "available": sam2_ok,
                "deterministic": False, "note": sam2_note})
    return out


def segment(img: np.ndarray, bbox: Sequence[int] | None = None,
            iterations: int = 3, provider: str = "grabcut") -> np.ndarray:
    """分割 → 0/255 前景 mask（与源图同尺寸）。

    bbox=None 时用图中心 60% 矩形（GrabCut 需要初始化框；这是确定性回退，
    不是"智能"——调用方应优先传 vision 分析的 element bbox）。
    """
    provider = str(provider or "grabcut").strip().lower()
    h, w = np.asarray(img).shape[:2]
    if provider == "grabcut":
        from image_engine.ops import segment_grabcut
        if bbox is None:
            bw, bh = int(w * 0.6), int(h * 0.6)
            bbox = [(w - bw) // 2, (h - bh) // 2, bw, bh]
        return segment_grabcut(img, bbox, iterations)
    if provider == "sam2":
        info = next(p for p in providers() if p["name"] == "sam2")
        raise ValueError(f"SAM 2 不可用：{info['note']}")
    raise ValueError(f"未知分割 Provider {provider!r}；可用: "
                     f"{[p['name'] for p in providers() if p['available']]}")
