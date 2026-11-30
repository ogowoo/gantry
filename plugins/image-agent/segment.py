# -*- coding: utf-8 -*-
"""segment.py — 分割 Provider（任务书 §4.4 Segmentation Provider / Phase 3-1 + SAM2 实装）。

基准裁决（IMAGE-AGENT-PHASE3-SPEC §0 + SAM2 实装基准）：
- GrabCut：OpenCV 内置、零依赖、203ms/图（300×400）、确定性——默认引擎。
- SAM 2（tiny）：本机 CPU 实测 **1209ms/图、IoU 0.999**（2026-11-29 基准）——
  已实装为可选 Provider；模型懒加载单例（加载 ~12s 一次性），
  checkpoint 在 data/sam2/（HuggingFace 镜像下载，facebook/sam2-hiera-tiny）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent.parent
_CKPT = _ROOT / "data" / "sam2" / "sam2_hiera_tiny.pt"
_CFG = "configs/sam2/sam2_hiera_t.yaml"
_PREDICTOR = None          # 懒加载单例（torch 模型加载 ~12s，只付一次）


def _sam2_ready() -> tuple[bool, str]:
    try:
        import sam2  # noqa: F401
    except ImportError:
        return False, ("SAM 2 包未安装：pip install -e data/sam2/src/sam2-main"
                       "（源码已随项目下载）；确认安装完成后再用 provider=sam2")
    if not _CKPT.is_file():
        return False, (f"SAM 2 checkpoint 缺失：{_CKPT}；从 "
                       "huggingface.co/facebook/sam2-hiera-tiny 下载；"
                       "确认下载完成后再用 provider=sam2")
    return True, "SAM 2 tiny 就绪（CPU）"


def providers() -> list[dict[str, Any]]:
    """可用分割 Provider 列表（含不可用的原因与启用方式）。"""
    out = [{"name": "grabcut", "available": True, "deterministic": True,
            "note": "OpenCV 内置 GrabCut；bbox 初始化；CPU 毫秒级"}]
    ok, note = _sam2_ready()
    out.append({"name": "sam2", "available": ok,
                "deterministic": False,
                "note": note + ("；实测 1209ms/图 IoU0.999（CPU tiny）" if ok else "")})
    return out


def _sam2_predictor():
    global _PREDICTOR
    if _PREDICTOR is None:
        ok, note = _sam2_ready()
        if not ok:
            raise ValueError(f"SAM 2 不可用：{note}")
        from sam2.build_sam import build_sam2
        from sam2.sam2_image_predictor import SAM2ImagePredictor
        model = build_sam2(_CFG, str(_CKPT), device="cpu")
        _PREDICTOR = SAM2ImagePredictor(model)
    return _PREDICTOR


def _segment_sam2(img: np.ndarray, bbox: Sequence[int]) -> np.ndarray:
    import cv2
    bgr = np.asarray(img)
    if bgr.ndim == 2:
        bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
    elif bgr.shape[2] == 4:
        bgr = cv2.cvtColor(bgr, cv2.COLOR_BGRA2BGR)
    h, w = bgr.shape[:2]
    x, y, bw, bh = (int(v) for v in bbox)
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(w, x + bw), min(h, y + bh)
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f"分割矩形在图片之外（图片 {w}x{h}，矩形 {list(bbox)}）")
    pred = _sam2_predictor()
    pred.set_image(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    masks, _scores, _ = pred.predict(box=np.array([x1, y1, x2, y2]),
                                     multimask_output=False)
    return (masks[0] > 0).astype(np.uint8) * 255


def segment(img: np.ndarray, bbox: Sequence[int] | None = None,
            iterations: int = 3, provider: str = "grabcut") -> np.ndarray:
    """分割 → 0/255 前景 mask（与源图同尺寸）。

    bbox=None 时用图中心 60% 矩形（确定性回退，不是"智能"——调用方应优先传
    vision 分析的 element bbox）。provider=grabcut|sam2。
    """
    provider = str(provider or "grabcut").strip().lower()
    h, w = np.asarray(img).shape[:2]
    if bbox is None:
        bw, bh = int(w * 0.6), int(h * 0.6)
        bbox = [(w - bw) // 2, (h - bh) // 2, bw, bh]
    if provider == "grabcut":
        from image_engine.ops import segment_grabcut
        return segment_grabcut(img, bbox, iterations)
    if provider == "sam2":
        return _segment_sam2(img, bbox)
    raise ValueError(f"未知分割 Provider {provider!r}；可用: "
                     f"{[p['name'] for p in providers() if p['available']]}")
