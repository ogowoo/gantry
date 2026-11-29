# -*- coding: utf-8 -*-
"""ops.py — 确定性图像操作（crop / resize / remove_bg）。

约定：纯函数、无随机、固定插值算法；错误一律 ValueError + 中文可行动文案。
"""
from __future__ import annotations

from typing import Sequence

import cv2
import numpy as np

# 背景洪泛的边界种子采样步长（确定性：固定步长，避免大图全边界逐个 flood 过慢）
_BORDER_SEED_STEP = 8


def _to_bgr(img: np.ndarray) -> np.ndarray:
    img = np.asarray(img)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    if img.shape[2] == 3:
        return img.copy()
    raise ValueError(f"不支持的图像通道数 {img.shape[2]}（支持灰度/3 通道/4 通道）")


def crop(img: np.ndarray, x: int, y: int, width: int, height: int) -> np.ndarray:
    """裁切矩形 (x, y, width, height)。越界部分自动裁剪到图内。"""
    img = np.asarray(img)
    if img.ndim not in (2, 3):
        raise ValueError("图像必须是 2 维（灰度）或 3 维（BGR/BGRA）")
    try:
        x, y, width, height = (int(v) for v in (x, y, width, height))
    except (TypeError, ValueError) as exc:
        raise ValueError("裁切参数 x/y/width/height 必须是整数") from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"裁切宽高必须大于 0（收到 {width}x{height}）")
    h, w = img.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(w, x + width), min(h, y + height)
    if x2 <= x1 or y2 <= y1:
        raise ValueError(
            f"裁切区域在图片之外（图片 {w}x{h}，裁切 ({x},{y},{width},{height})）；"
            "请用 list_directory/预览确认图片尺寸后重试")
    return img[y1:y2, x1:x2].copy()


def resize(img: np.ndarray, width: int | None = None, height: int | None = None,
           scale: float | None = None) -> np.ndarray:
    """缩放。只给宽或高时按原比例；scale 与宽高互斥。"""
    img = np.asarray(img)
    if img.ndim not in (2, 3):
        raise ValueError("图像必须是 2 维（灰度）或 3 维（BGR/BGRA）")
    given = [v for v in (width, height, scale) if v is not None]
    if not given:
        raise ValueError("resize 需要至少一个参数：width / height / scale")
    if scale is not None and (width is not None or height is not None):
        raise ValueError("scale 与 width/height 互斥，只能二选一")
    h, w = img.shape[:2]
    if scale is not None:
        try:
            scale = float(scale)
        except (TypeError, ValueError) as exc:
            raise ValueError("scale 必须是数字") from exc
        if scale <= 0:
            raise ValueError(f"scale 必须大于 0（收到 {scale}）")
        tw, th = int(round(w * scale)), int(round(h * scale))
    else:
        try:
            tw = int(width) if width is not None else None
            th = int(height) if height is not None else None
        except (TypeError, ValueError) as exc:
            raise ValueError("width/height 必须是整数") from exc
        if tw is not None and tw <= 0 or th is not None and th <= 0:
            raise ValueError(f"目标尺寸必须大于 0（收到 {tw}x{th}）")
        if tw is None:
            tw = max(1, int(round(w * th / h)))
        if th is None:
            th = max(1, int(round(h * tw / w)))
    if tw < 1 or th < 1:
        raise ValueError(f"缩放结果尺寸非法（{tw}x{th}）")
    interp = cv2.INTER_AREA if (tw <= w and th <= h) else cv2.INTER_CUBIC
    return cv2.resize(img, (tw, th), interpolation=interp)


def remove_bg(img: np.ndarray, method: str = "border", tolerance: int = 16,
              target_color: Sequence[int] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """去背景：返回 (RGBA 结果, 0/255 保留区 mask)。

    - method="border"：从四边采样种子洪泛（RGB 距离 ≤ tolerance 视为背景）。
      适合主体不与边缘相连的图（确定性算法，P1 不接分割模型）。
    - method="color"：移除接近 target_color 的像素（tolerance 为 RGB 距离阈值）。
    """
    method = str(method or "border").strip().lower()
    try:
        tolerance = int(tolerance)
    except (TypeError, ValueError) as exc:
        raise ValueError("tolerance 必须是 0~255 的整数") from exc
    if not 0 <= tolerance <= 255:
        raise ValueError(f"tolerance 必须在 0~255（收到 {tolerance}）")
    if method not in ("border", "color"):
        raise ValueError(f"method 只支持 border / color（收到 {method!r}）")

    bgr = _to_bgr(img)
    h, w = bgr.shape[:2]
    if method == "color":
        if target_color is None:
            raise ValueError("method=color 需要 target_color（RGB 三元组，例如 [255,255,255]）")
        try:
            tc = np.array([int(v) for v in target_color[:3]], dtype=np.uint8)
        except (TypeError, ValueError, IndexError) as exc:
            raise ValueError("target_color 必须是 RGB 三元组数字") from exc
        lo = np.clip(tc.astype(int) - tolerance, 0, 255)
        hi = np.clip(tc.astype(int) + tolerance, 0, 255)
        bg_mask = cv2.inRange(bgr, lo, hi)
    else:
        # 洪泛：掩码为 1 的像素 = 背景。cv2.floodFill 的 mask 需要外扩 2px。
        flood = np.zeros((h + 2, w + 2), np.uint8)
        seeds: list[tuple[int, int]] = []
        for x in range(0, w, _BORDER_SEED_STEP):
            seeds.append((x, 0))
            seeds.append((x, h - 1))
        for y in range(0, h, _BORDER_SEED_STEP):
            seeds.append((0, y))
            seeds.append((w - 1, y))
        for sx, sy in seeds:
            if flood[sy + 1, sx + 1]:
                continue                      # 已被标记为背景，跳过
            cv2.floodFill(bgr, flood, (sx, sy), 0,
                          loDiff=(tolerance, tolerance, tolerance, 0),
                          upDiff=(tolerance, tolerance, tolerance, 0),
                          flags=cv2.FLOODFILL_MASK_ONLY | 4)
        bg_mask = flood[1:-1, 1:-1].astype(np.uint8) * 255
    keep = (bg_mask == 0).astype(np.uint8) * 255
    rgba = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA)
    rgba[:, :, 3] = keep
    return rgba, keep


def segment_grabcut(img: np.ndarray, rect: Sequence[int],
                    iterations: int = 3) -> np.ndarray:
    """GrabCut 交互式分割：rect=(x,y,w,h) 初始化，返回 0/255 前景 mask。

    确定性：固定迭代次数与初始化方式（GC_INIT_WITH_RECT），同输入同输出。
    零新依赖（OpenCV 内置）；CPU 毫秒级（300×400 约 200ms / 5 iter 实测）。
    """
    from .mask import ensure_mask  # 延迟导入避免环
    bgr = _to_bgr(img)
    h, w = bgr.shape[:2]
    try:
        x, y, rw, rh = (int(v) for v in rect)
    except (TypeError, ValueError) as exc:
        raise ValueError("rect 必须是 (x, y, width, height) 四个整数") from exc
    try:
        iterations = int(iterations)
    except (TypeError, ValueError) as exc:
        raise ValueError("iterations 必须是整数") from exc
    if not 1 <= iterations <= 10:
        raise ValueError(f"iterations 必须在 1~10（收到 {iterations}）")
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(w, x + rw), min(h, y + rh)
    if x2 <= x1 or y2 <= y1:
        raise ValueError(
            f"分割矩形在图片之外（图片 {w}x{h}，矩形 ({x},{y},{rw},{rh})）")
    mask = np.zeros((h, w), np.uint8)
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(bgr, mask, (x1, y1, x2 - x1, y2 - y1), bgd, fgd,
                iterations, cv2.GC_INIT_WITH_RECT)
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD),
                  255, 0).astype(np.uint8)
    return ensure_mask(fg, (h, w))


def _parse_color(color: Sequence[int]) -> tuple[int, int, int]:
    try:
        c = [int(v) for v in color[:3]]
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("color 必须是 RGB 三元组数字，例如 [255,0,0]") from exc
    if len(c) != 3 or any(not 0 <= v <= 255 for v in c):
        raise ValueError(f"color 分量必须在 0~255（收到 {color!r}）")
    return (c[2], c[1], c[0])          # RGB → BGR


def fill_mask(img: np.ndarray, mask: np.ndarray,
              color: Sequence[int]) -> np.ndarray:
    """把 mask 选中区域填充为指定颜色（任务书 image_fill_holes 的落地）。"""
    from .mask import ensure_mask
    out = np.asarray(img).copy()
    if out.ndim not in (2, 3):
        raise ValueError("图像必须是 2 维（灰度）或 3 维（BGR/BGRA）")
    m = ensure_mask(mask, out.shape[:2])
    bgr = _parse_color(color)
    if out.ndim == 2:
        out[m > 0] = int(round(sum(bgr) / 3))
    else:
        if out.shape[2] == 4:
            out[m > 0] = (bgr[0], bgr[1], bgr[2], 255)
        else:
            out[m > 0] = bgr
    return out


def outline_mask(img: np.ndarray, mask: np.ndarray, color: Sequence[int],
                 width: int = 2) -> np.ndarray:
    """沿 mask 边缘描边（任务书 image_outline）：边缘 = 膨胀差分，宽度可控。"""
    from .mask import ensure_mask
    out = np.asarray(img).copy()
    if out.ndim not in (2, 3):
        raise ValueError("图像必须是 2 维（灰度）或 3 维（BGR/BGRA）")
    m = ensure_mask(mask, out.shape[:2])
    try:
        width = int(width)
    except (TypeError, ValueError) as exc:
        raise ValueError("width 必须是整数") from exc
    if not 1 <= width <= 20:
        raise ValueError(f"width 必须在 1~20（收到 {width}）")
    bgr = _parse_color(color)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (width * 2 + 1, width * 2 + 1))
    dil = cv2.dilate(m, k)
    ero = cv2.erode(m, k)
    edge = cv2.subtract(dil, ero)
    if out.ndim == 2:
        out[edge > 0] = int(round(sum(bgr) / 3))
    elif out.shape[2] == 4:
        out[edge > 0] = (bgr[0], bgr[1], bgr[2], 255)
    else:
        out[edge > 0] = bgr
    return out
