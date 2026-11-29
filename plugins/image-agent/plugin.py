# -*- coding: utf-8 -*-
"""image-agent 插件入口：Agent 工具 + UI API + 面板（双入口汇入同一引擎）。

- Agent 工具（3 个）：对工作区文件执行确定性操作，**写新文件、绝不覆盖原文件**；
- UI API（按钮快路径）：项目制——上传建项目 → 操作落版本 → 对比 → 导出；
- 操作协议与版本库在 ops_protocol.py / project.py（本插件自有，不复用 tasks.db）。

插件多文件加载：入口按 image-gen 的 sys.path 模式处理会与其他插件的
同名模块撞车，这里用 importlib 以命名空间名（cbp_plugin_image_agent_*）
加载兄弟模块。
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi.responses import Response

_HERE = Path(__file__).resolve().parent


def _load_sibling(name: str):
    path = _HERE / f"{name}.py"
    mod_name = f"cbp_plugin_image_agent_{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"image-agent 插件缺文件：{path.name}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


project = _load_sibling("project")
ops = _load_sibling("ops_protocol")

_ENGINE_FNS = {}


def _engine_fn(op: str):
    """操作名 → 引擎函数（懒导入 image_engine，插件重载时刷新）。"""
    if op not in _ENGINE_FNS:
        from image_engine import ops as engine_ops
        _ENGINE_FNS.update({
            "crop": lambda img, p: engine_ops.crop(img, p["x"], p["y"],
                                                  p["width"], p["height"]),
            "resize": lambda img, p: engine_ops.resize(
                img, width=p.get("width"), height=p.get("height"),
                scale=p.get("scale")),
            "remove_bg": lambda img, p: engine_ops.remove_bg(
                img, method=p.get("method", "border"),
                tolerance=p.get("tolerance", 16),
                target_color=p.get("target_color"))[0],
        })
    return _ENGINE_FNS[op]


def _workspace_root() -> Path:
    """当前任务工作区根（无任务时回退默认工作区）——kb 插件同款解析。"""
    from gantry import bridge as _b
    sid = _b.current_session()
    rec = _b.AGENT_SESSIONS.get(sid) if sid else {}
    ws = str((rec or {}).get("workspace") or "").strip()
    if ws:
        p = Path(ws)
        if not p.is_absolute():
            p = (Path(__file__).resolve().parent.parent.parent / ws)
        try:
            return p.resolve()
        except OSError:
            pass
    try:
        root = Path(getattr(_b.AGENT_TOOLS, "root", None) or (_b.BASE / "workspace"))
        return root.resolve()
    except Exception:                          # noqa: BLE001
        return Path.cwd()


def _resolve(path: str, root: Path) -> Path:
    p = (root / str(path)).resolve()
    try:
        p.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"路径越界：{path!r} 必须在工作区 {root} 内（含 ../ 或绝对路径都会被拒绝）") from exc
    return p


def _out_path(src: Path, suffix: str, fmt: str = "png") -> Path:
    return src.with_name(f"{src.stem}_{suffix}.{fmt}")


async def _tool_read(path: str):
    from image_engine.io import read_image
    root = _workspace_root()
    return read_image(_resolve(path, root))


def _tool_write(p: Path, img) -> dict:
    from image_engine.io import write_image
    write_image(p, img)
    h, w = img.shape[:2]
    return {"path": str(p), "bytes": p.stat().st_size, "width": w, "height": h}


async def image_crop(path: str, x: int, y: int, width: int, height: int) -> dict:
    """裁切工作区图片，结果写成新文件 <原名>_cropped.png（原文件不动）。"""
    from image_engine.ops import crop as _crop
    img = await _tool_read(path)
    return _tool_write(_out_path(_resolve(path, _workspace_root()), "cropped"),
                       _crop(img, x, y, width, height))


async def image_resize(path: str, width: int = 0, height: int = 0) -> dict:
    """缩放工作区图片（只给一个维度按比例），结果写成 <原名>_resized.png。"""
    from image_engine.ops import resize as _rs
    img = await _tool_read(path)
    out = _rs(img, width=int(width) if width else None,
              height=int(height) if height else None)
    return _tool_write(_out_path(_resolve(path, _workspace_root()), "resized"), out)


async def image_remove_bg(path: str, method: str = "border",
                          tolerance: int = 16) -> dict:
    """去背景（border=边缘洪泛 / color=目标色，P1 为确定性算法），
    结果写成 <原名>_bg.png，掩码写成 <原名>_mask.png。"""
    from image_engine.io import write_image
    from image_engine.ops import remove_bg as _rb
    img = await _tool_read(path)
    rgba, mask = _rb(img, method=method, tolerance=tolerance)
    base = _resolve(path, _workspace_root())
    out = _tool_write(_out_path(base, "bg"), rgba)
    mask_p = _out_path(base, "mask")
    write_image(mask_p, mask)
    out["mask_path"] = str(mask_p)
    return out


def _cfg(ctx: Any) -> dict:
    return dict(ctx.config or {})


async def _api_projects(request):
    root = _workspace_root()
    return {"projects": project.list_projects(root)}


async def _api_create(request):
    root = _workspace_root()
    # JSON base64 上传（与主界面 composer 附件同一先例）：项目无 python-multipart
    # 依赖，request.form() 会 500——Phase 1 复查发现的阻断缺陷，已改 JSON。
    import base64
    body = await request.json()
    name = str(body.get("name") or "")
    filename = str(body.get("filename") or "image.png")
    data_b64 = str(body.get("data_b64") or "")
    if not data_b64:
        raise HTTPException(400, "需要上传图片（字段 data_b64，base64 编码）")
    try:
        data = base64.b64decode(data_b64, validate=True)
    except Exception:
        raise HTTPException(400, "data_b64 不是合法 base64")
    if not data:
        raise HTTPException(400, "上传的图片是空文件")
    # 解码校验 + 尺寸上限（防超大图直接落盘）
    import cv2
    import numpy as np
    decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if decoded is None:
        raise HTTPException(400, "无法解码上传的图片（格式损坏或不受支持）")
    mp = decoded.shape[0] * decoded.shape[1] / 1_000_000
    max_mp = float(_cfg(_CTX).get("max_input_megapixels", 25))
    if mp > max_mp:
        raise HTTPException(400, f"图片 {mp:.1f}MP 超过上限 {max_mp}MP")
    m = project.create(root, name, filename, data)
    return {"ok": True, "project": m}


async def _api_project(request):
    root = _workspace_root()
    q = request.query_params
    pid, which = str(q.get("id") or ""), str(q.get("which") or "source")
    if which == "source":
        p = project.source_path(root, pid)
    elif which.startswith("export:"):
        # 导出文件下载：只允许 exports/ 内的纯文件名
        fname = which[len("export:"):]
        if not re.fullmatch(r"[A-Za-z0-9._-]+", fname):
            raise HTTPException(400, "导出文件名不合法")
        p = project._project_dir(root, pid) / "exports" / fname
        if not p.is_file():
            raise HTTPException(404, "导出文件不存在")
    else:
        p = project.version_path(root, pid, which)
    return Response(content=p.read_bytes(), media_type="image/png")


async def _api_project_detail(request):
    root = _workspace_root()
    pid = str(request.query_params.get("id") or "")
    return {"ok": True, "project": project.load(root, pid)}


async def _api_project_op(request):
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    op = str(body.get("op") or "")
    params = body.get("params") or {}
    src = project.source_path(root, pid)
    manifest = project.load(root, pid)
    pdir = project._project_dir(root, pid)
    record = ops.execute(
        root, pid, op, params, _engine_fn(op),
        lambda data, note: project.save_version(root, pid, data, note),
        source_file=src,
        input_version=str(manifest.get("current_version") or "v001"),
        project_dir=pdir)
    return {"ok": True, "operation": record}


async def _api_project_export(request):
    root = _workspace_root()
    body = await request.json()
    out = project.export(root, str(body.get("id") or ""),
                         str(body.get("version") or ""),
                         str(body.get("fmt") or "png"))
    return {"ok": True, "export": out}


async def _api_panel(request):
    root = _workspace_root()
    projects = project.list_projects(root)
    lines = [f"**Image Agent（Phase 1）**：本地图像引擎 + 项目版本库，"
             f"当前 {len(projects)} 个图像项目。",
             "",
             "打开编辑器：[/ui/image-agent.html](/ui/image-agent.html)",
             ""]
    if projects:
        lines.append("最近项目：")
        for m in projects[:5]:
            lines.append(f"- `{m['id']}` {m.get('name') or ''}（{m.get('current_version')}）")
    return {"markdown": "\n".join(lines)}


_CTX: Any = None


def setup(ctx: Any) -> None:
    global _CTX
    _CTX = ctx
    ctx.register_tool(
        "image_crop", image_crop,
        "裁切工作区图片（x,y 为左上角，width/height 为宽高，越界自动裁剪）；"
        "结果写成新文件 <原名>_cropped.png，绝不覆盖原文件",
        {"path": "工作区相对路径", "x": "左上角 x", "y": "左上角 y",
         "width": "裁切宽度", "height": "裁切高度"})
    ctx.register_tool(
        "image_resize", image_resize,
        "缩放工作区图片（width/height 只给一个则按比例）；结果写成新文件 "
        "<原名>_resized.png，绝不覆盖原文件",
        {"path": "工作区相对路径", "width": "目标宽（可 0 表示按比例）",
         "height": "目标高（可 0 表示按比例）"})
    ctx.register_tool(
        "image_remove_bg", image_remove_bg,
        "去掉工作区图片背景（确定性算法：border=从四边洪泛、color=按目标色；"
        "适合主体不与边缘相连的图，P1 不接分割模型）。结果写成 <原名>_bg.png、"
        "掩码写成 <原名>_mask.png，绝不覆盖原文件",
        {"path": "工作区相对路径", "method": "border 或 color",
         "tolerance": "颜色距离容差 0~255，默认 16"})
    ctx.register_api("GET", "api/projects", _api_projects)
    ctx.register_api("POST", "api/projects", _api_create)
    ctx.register_api("GET", "api/project", _api_project)
    ctx.register_api("GET", "api/project-detail", _api_project_detail)
    ctx.register_api("POST", "api/project-op", _api_project_op)
    ctx.register_api("POST", "api/project-export", _api_project_export)
    ctx.register_api("GET", "api/panel", _api_panel)
    ctx.register_panel({
        "id": "overview",
        "title": "Image Agent",
        "view": "markdown",
        "api": {"method": "GET", "path": "api/panel"},
    })
    ctx.log(f"image-agent 已就绪：{len(project.list_projects(_workspace_root()))} 个图像项目")


def teardown(ctx: Any) -> None:
    _ENGINE_FNS.clear()
