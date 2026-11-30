# -*- coding: utf-8 -*-
"""ops_protocol.py — 统一操作协议（任务书 §五）。

状态机：pending → running → completed | failed；
        awaiting_review / approved / rejected 状态**先定义**（P2 AI 计划启用），
        Phase 1 的操作默认直接 completed/failed。

Operation 结构（任务书建议格式的插件内落地）：
{
  "op_id": "p20261129-120000-abcd-crop-3",
  "op": "crop",                       # crop | resize | remove_bg（P1）
  "input_version": "v001",
  "parameters": {...},                # 归一化后的参数
  "provider": "opencv", "mode": "local", "deterministic": true,
  "status": "completed", "started_at": ..., "finished_at": ...,
  "result": {"version": "v002", ...}, "error": null
}
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

VALID_OPS = ("crop", "resize", "remove_bg")
STATUSES = ("pending", "running", "completed", "failed",
            "awaiting_review", "approved", "rejected")
_LOCK = threading.Lock()


def _now() -> float:
    return time.time()


def validate_op_params(op: str, parameters: dict | None) -> dict:
    """校验并归一化参数；不合规抛 ValueError（列出全部问题）。"""
    op = str(op or "")
    if op not in VALID_OPS:
        raise ValueError(f"不支持的图像操作 {op!r}；支持 {list(VALID_OPS)}")
    if parameters is not None and not isinstance(parameters, dict):
        # 真值非 dict（列表等）以前在 dict() 处抛 TypeError 漏成 500（审核 2026-11-30）
        raise ValueError(f"参数必须是 JSON 对象（收到 {type(parameters).__name__}）")
    p = dict(parameters or {})
    problems: list[str] = []

    def _int(key: str, minimum: int = 0):
        v = p.get(key)
        try:
            iv = int(v)
        except (TypeError, ValueError):
            problems.append(f"{key} 必须是整数（收到 {v!r}）")
            return None
        if iv < minimum:
            problems.append(f"{key} 必须 ≥ {minimum}（收到 {iv}）")
        return iv

    if op == "crop":
        x, y, w, h = (_int(k) for k in ("x", "y", "width", "height"))
        if None not in (x, y, w, h) and not problems:
            if w <= 0 or h <= 0:
                problems.append(f"width/height 必须 > 0（收到 {w}x{h}）")
            else:
                return {"x": x, "y": y, "width": w, "height": h}
    elif op == "resize":
        if not any(p.get(k) is not None for k in ("width", "height", "scale")):
            problems.append("resize 需要 width / height / scale 至少一个")
        else:
            if p.get("scale") is not None and (
                    p.get("width") is not None or p.get("height") is not None):
                problems.append("scale 与 width/height 互斥")
            out = {}
            for k in ("width", "height"):
                if p.get(k) is not None:
                    v = _int(k, minimum=1)
                    if v is not None:
                        out[k] = v
            if p.get("scale") is not None:
                try:
                    s = float(p["scale"])
                except (TypeError, ValueError):
                    problems.append(f"scale 必须是数字（收到 {p['scale']!r}）")
                else:
                    if s <= 0:
                        problems.append(f"scale 必须 > 0（收到 {s}）")
                    else:
                        out["scale"] = s
            if not problems:
                return out
    elif op == "remove_bg":
        method = str(p.get("method") or "border").strip().lower()
        if method not in ("border", "color"):
            problems.append(f"method 只支持 border / color（收到 {method!r}）")
        tol = _int("tolerance", minimum=0)
        if tol is not None and tol > 255:
            problems.append(f"tolerance 必须 ≤ 255（收到 {tol}）")
        out = {"method": method, "tolerance": tol if tol is not None else 16}
        if method == "color":
            tc = p.get("target_color")
            if not (isinstance(tc, (list, tuple)) and len(tc) == 3):
                problems.append("method=color 需要 target_color RGB 三元组")
            else:
                out["target_color"] = list(tc)
        if not problems:
            return out
    raise ValueError("参数校验失败：" + "；".join(problems))


def _history_path(project_dir: Path) -> Path:
    return project_dir / "operations" / "history.json"


def _upsert_history(project_dir: Path, record: dict) -> None:
    """按 op_id 定位更新同一条记录（状态流转写回），不存在则追加。

    Phase 2 起改为单记录（此前每操作追加 pending+final 两条——DSH 复查瑕疵 2）。
    旧格式数据仍是合法列表，读取端无需迁移。
    """
    with _LOCK:
        path = _history_path(project_dir)
        try:
            history = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            history = []
        if not isinstance(history, list):
            history = []
        oid = record.get("op_id")
        for i, item in enumerate(history):
            if isinstance(item, dict) and item.get("op_id") == oid:
                history[i] = dict(record)
                break
        else:
            history.append(dict(record))
        path.write_text(json.dumps(history, ensure_ascii=False, indent=1),
                        encoding="utf-8")


def execute(project_root: Path, project_id: str, op: str, parameters: dict | None,
            engine_fn: Callable[[np.ndarray, dict], np.ndarray],
            save_version_fn: Callable[[bytes, str], dict],
            source_file: Path, input_version: str, project_dir: Path) -> dict:
    """执行一次操作：校验 → pending → running → 引擎 → 新版本 → completed。

    - engine_fn(img, normalized_params) -> np.ndarray（输出图像）
    - save_version_fn(png_bytes, note) -> {"version", ...}
    - source_file / input_version / project_dir 由调用方（插件入口）解析传入，
      本模块不依赖兄弟模块——协议层保持可独立测试。
    失败时记录 failed 并**重新抛出**（调用方把错误反馈给用户/模型），
    项目与既有版本不受影响。
    """
    from image_engine.io import read_image  # 引擎零依赖，这里才接引擎

    params = validate_op_params(op, parameters)
    n = _read_history_count(project_dir) + 1
    record: dict[str, Any] = {
        "op_id": f"{project_id}-{op}-{n}",
        "op": op,
        "input_version": input_version,
        "parameters": params,
        "provider": "opencv",
        "mode": "local",
        "deterministic": True,
        "status": "pending",
        "started_at": _now(),
        "finished_at": None,
        "result": None,
        "error": None,
    }
    _upsert_history(project_dir, {**record, "status": "pending"})
    try:
        record["status"] = "running"
        _upsert_history(project_dir, dict(record))
        img = read_image(source_file)
        out_img = engine_fn(img, params)
        ok, buf = _encode_png(out_img)
        if not ok:
            raise ValueError("结果编码为 PNG 失败")
        saved = save_version_fn(buf, f"{op} {params}")
        record.update({"status": "completed", "finished_at": _now(),
                       "result": saved})
        return dict(record)
    except Exception as exc:
        record.update({"status": "failed", "finished_at": _now(),
                       "error": str(exc)[:500]})
        raise
    finally:
        _upsert_history(project_dir, dict(record))


def _read_history_count(project_dir: Path) -> int:
    with _LOCK:
        try:
            history = json.loads(_history_path(project_dir).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        return len(history) if isinstance(history, list) else 0


def _encode_png(img: np.ndarray) -> tuple[bool, bytes]:
    import cv2
    ok, buf = cv2.imencode(".png", img)
    return bool(ok), buf.tobytes() if ok else b""
