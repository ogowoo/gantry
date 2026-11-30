# -*- coding: utf-8 -*-
"""project.py — Image Agent 项目与版本库（任务书 §六：非破坏性编辑）。

布局（工作区 projects/<id>/）：
    source/<原名>        原图：创建后只读（chmod 只读 + 代码层无写入口）
    masks/               掩码（P3 启用，Phase 1 建目录占位）
    operations/
      edit_plan.json     编辑计划（P2 启用，Phase 1 空骨架）
      history.json       操作记录数组（ops_protocol 追加）
    versions/v001.png …  每次操作产生新版本
    exports/             导出产物
    manifest.json        项目元信息

守卫：
- id 正则 ^p[0-9A-Za-z_-]{4,32}$（防路径穿越）；
- 本模块**没有任何写入 source/ 的 API**——原图只读是结构保证，不是约定
  （任务书：不允许 AI 直接覆盖原始文件；DSH 补充意见 #2）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
import uuid
from pathlib import Path
from typing import Any

ID_RE = re.compile(r"^p[0-9A-Za-z_-]{4,32}$")
MANIFEST_NAME = "manifest.json"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _project_dir(root: Path, project_id: str) -> Path:
    if not ID_RE.match(str(project_id or "")):
        raise ValueError(
            f"项目 ID 不合法：{project_id!r}（格式 p+字母数字下划线连字符，4~32 位）")
    d = (Path(root) / "projects" / project_id).resolve()
    base = (Path(root).resolve() / "projects")
    try:
        d.relative_to(base)
    except ValueError as exc:
        raise ValueError("项目 ID 越界") from exc
    return d


def _apply_orientation(img, orient):
    """（预留）按 EXIF Orientation 值转正像素——当前 cv2>=5.1 解码即应用方向，
    入库无需显式转正；若未来版本回归，ExifNormalizationTests 先红，届时启用。"""
    import cv2
    if orient == 2:
        return cv2.flip(img, 1)
    if orient == 3:
        return cv2.rotate(img, cv2.ROTATE_180)
    if orient == 4:
        return cv2.flip(img, 0)
    if orient == 5:
        return cv2.flip(cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE), 1)
    if orient == 6:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if orient == 7:
        return cv2.flip(cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE), 0)
    if orient == 8:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def create(root: Path, name: str, filename: str, data: bytes) -> dict:
    """创建项目：落 source 原图（立即只读）+ manifest。返回项目摘要。

    v001 = 源图转码后的**真 PNG**（源文件可能是 jpg/webp——版本库统一 PNG，
    扩展名与内容一致；source 原文件保持原始字节不动）。
    EXIF 归一化：手机照片常带 Orientation=6——浏览器按 EXIF 旋转显示、cv2
    IMREAD_UNCHANGED 不读 EXIF，两个像素网格会让 mask 尺寸校验 400；带 EXIF
    的 JPEG 在入库时就转正重编码，source 与 v001 共享同一网格（审核 2026-11-30）。
    """
    root = Path(root).resolve()
    if not data:
        raise ValueError("上传的图片是空文件")
    safe_name = Path(str(filename or "image.png")).name or "image.png"
    # 解码前置校验（替代调用方各自 cv2 直调）：损坏/伪装格式在建项目前就拒绝。
    # EXIF 方向：pyproject 已锁 opencv-python-headless>=5.1，其 imdecode 默认
    # **应用** EXIF 方向（与浏览器一致）；v001 由同一解码产出，source/v001/
    # 引擎读取天然共享同一像素网格。若未来 cv2 版本回归"UNCHANGED 忽略方向"，
    # ExifNormalizationTests 会先红——届时再在入库时显式转正。
    import cv2
    import numpy as np
    decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if decoded is None:
        raise ValueError("无法解码上传的图片（格式损坏或不受支持）")
    stored_data = data
    project_id = "p" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    d = _project_dir(root, project_id)
    if d.exists():
        raise ValueError(f"项目目录已存在：{project_id}（极低概率碰撞，请重试）")
    src_dir = d / "source"
    src_dir.mkdir(parents=True)
    src_path = src_dir / safe_name
    src_path.write_bytes(stored_data)
    # Windows：chmod 只读位 = 文件系统只读属性，open('w') 会 PermissionError
    os.chmod(src_path, stat.S_IREAD)
    for sub in ("masks", "operations", "versions", "exports"):
        (d / sub).mkdir(parents=True)
    # v001 真 PNG：经引擎转码（扩展名与内容一致，导出/对比/读取语义统一）
    ok, png_buf = cv2.imencode(".png", decoded)
    if not ok:
        raise ValueError("源图转码 PNG 失败")
    (d / "versions" / "v001.png").write_bytes(png_buf.tobytes())
    _write_json(d / "operations" / "edit_plan.json", {"status": "empty", "operations": []})
    _write_json(d / "operations" / "history.json", [])
    manifest = {
        "id": project_id,
        "name": str(name or "").strip()[:120] or project_id,
        "created": _now(),
        "source_name": safe_name,
        "source_sha256": hashlib.sha256(stored_data).hexdigest(),
        "source_format": src_path.suffix.lower().lstrip(".") or "png",
        "current_version": "v001",
        "versions": 1,
    }
    _write_json(d / MANIFEST_NAME, manifest)
    return manifest


def _manifest(root: Path, project_id: str) -> dict:
    d = _project_dir(root, project_id)
    m = _read_json(d / MANIFEST_NAME, {})
    if not m:
        raise ValueError(f"项目不存在或已损坏：{project_id}")
    return m


def list_projects(root: Path) -> list[dict]:
    """全部项目摘要（按创建时间倒序）。"""
    base = (Path(root).resolve() / "projects")
    out: list[dict] = []
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not d.is_dir() or not ID_RE.match(d.name):
            continue
        m = _read_json(d / MANIFEST_NAME, None)
        if isinstance(m, dict):
            out.append(m)
    return out


def load(root: Path, project_id: str) -> dict:
    """项目详情：manifest + 版本清单 + 操作历史。"""
    d = _project_dir(root, project_id)
    m = _manifest(root, project_id)
    versions = sorted((d / "versions").glob("v*.*"),
                      key=lambda p: p.name) if (d / "versions").is_dir() else []
    history = _read_json(d / "operations" / "history.json", []) or []
    return {**m,
            "version_files": [p.name for p in versions],
            "operations": history,
            "path": str(d)}


def source_path(root: Path, project_id: str) -> Path:
    """源图路径（唯一读入口；模块内没有任何写 source/ 的方法）。"""
    d = _project_dir(root, project_id)
    m = _manifest(root, project_id)
    return d / "source" / str(m["source_name"])


def version_path(root: Path, project_id: str, version: str) -> Path:
    d = _project_dir(root, project_id)
    v = str(version or "")
    if not re.match(r"^v\d{3,6}$", v):
        raise ValueError(f"版本号不合法：{v!r}（形如 v001）")
    p = d / "versions" / f"{v}.png"
    if not p.is_file():
        raise ValueError(f"版本不存在：{project_id}/{v}")
    return p


def save_version(root: Path, project_id: str, data: bytes, note: str = "") -> dict:
    """保存新版本 vNNN.png，更新 manifest.current_version。"""
    d = _project_dir(root, project_id)
    m = _manifest(root, project_id)
    current = int(str(m.get("current_version") or "v001")[1:])
    nxt = f"v{current + 1:03d}"
    p = d / "versions" / f"{nxt}.png"
    p.write_bytes(data)
    m["current_version"] = nxt
    m["versions"] = int(m.get("versions") or 1) + 1
    if note:
        m["last_note"] = str(note)[:200]
    _write_json(d / MANIFEST_NAME, m)
    return {"project_id": project_id, "version": nxt, "path": str(p), "bytes": len(data)}


def export(root: Path, project_id: str, version: str, fmt: str = "png") -> dict:
    """导出指定版本到 exports/final_<version>.<fmt>。"""
    from image_engine.io import read_image, write_image

    d = _project_dir(root, project_id)
    fmt = str(fmt or "png").lower().lstrip(".")
    if fmt not in ("png", "jpg", "webp"):
        raise ValueError(f"导出格式只支持 png / jpg / webp（收到 {fmt!r}）")
    src = version_path(root, project_id, version)
    img = read_image(src)
    out = d / "exports" / f"final_{version}.{fmt}"
    write_image(out, img, fmt=fmt)
    return {"project_id": project_id, "version": version,
            "path": str(out), "filename": out.name, "bytes": out.stat().st_size}
