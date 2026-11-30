# -*- coding: utf-8 -*-
"""io.py — 图像读写（Windows 中文路径安全：imdecode/imencode + tofile）。"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

SUPPORTED_SUFFIX = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}


def read_image(path: str | Path) -> np.ndarray:
    """读图（BGR/BGRA，保留透明通道）。

    不用 cv2.imread：Windows 下非 ASCII 路径会静默返回 None（任务书要求
    中文文件名可运行）。用 np.fromfile + cv2.imdecode 绕过。
    """
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"图片不存在：{p}")
    if p.suffix.lower() not in SUPPORTED_SUFFIX:
        raise ValueError(f"不支持的图片格式 {p.suffix!r}；支持 {sorted(SUPPORTED_SUFFIX)}")
    data = np.fromfile(str(p), dtype=np.uint8)
    if data.size == 0:
        raise ValueError(f"图片是空文件：{p}")
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"无法解码图片（文件损坏或格式伪装）：{p}")
    return img


def write_image(path: str | Path, img: np.ndarray, fmt: str | None = None) -> Path:
    """写图（扩展名推断编码；PNG 保留透明）。返回目标路径。"""
    if img is None or getattr(img, "size", 0) == 0:
        raise ValueError("要写入的图像为空")
    p = Path(path)
    ext = (fmt or p.suffix or ".png").lower().lstrip(".")
    if ext in ("jpg", "jpeg"):
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    else:
        ok, buf = cv2.imencode("." + ext, img)
    if not ok:
        raise ValueError(f"图像编码失败（格式 {ext!r}）")
    p.parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(p))
    return p
