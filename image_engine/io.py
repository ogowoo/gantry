# -*- coding: utf-8 -*-
"""io.py — 图像读写（OpenCV 薄封装）。

约定（与 ops.py 相同）：
- 读 = 原样解码（IMREAD_UNCHANGED，保留 alpha 与灰度）；
- 写 = 按扩展名（或显式 fmt）编码落盘，父目录自动创建；
- 错误一律 ValueError + 中文可行动文案——插件层把它映射成 400/工具错误。
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

_EXTS = ("png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff")


def read_image(path: str | Path) -> np.ndarray:
    """读取图片为 ndarray（BGR/BGRA/灰度原样返回）。

    路径不存在、或内容解码失败（损坏/不是图片）都抛 ValueError。
    """
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"图片不存在：{p}（先确认项目/路径，或重新上传）")
    img = cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8),
                       cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"无法解码图片 {p.name}（格式损坏或不受支持；"
                         f"支持 {'/'.join(_EXTS)}）")
    return img


def write_image(path: str | Path, img: np.ndarray, fmt: str | None = None) -> Path:
    """把 ndarray 编码写入 path；fmt 显式指定时覆盖扩展名推断。

    父目录不存在会自动创建；返回实际写入的路径。
    """
    p = Path(path)
    arr = np.asarray(img)
    if arr.ndim not in (2, 3):
        raise ValueError("图像必须是 2 维（灰度/mask）或 3 维（BGR/BGRA），"
                         f"收到 {arr.ndim} 维")
    ext = str(fmt).lower().lstrip(".") if fmt else p.suffix.lower().lstrip(".")
    if not ext:
        ext = "png"
        p = p.with_suffix(".png")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in _EXTS:
        raise ValueError(f"不支持的图片格式 {ext!r}（支持 {'/'.join(_EXTS)}）")
    ok, buf = cv2.imencode("." + ext, arr)
    if not ok:
        raise ValueError(f"图片编码失败（格式 .{ext}，尺寸 {arr.shape[1]}x{arr.shape[0]}）")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(buf.tobytes())
    return p
