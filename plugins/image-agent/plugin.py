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

import asyncio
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
edit_plan = _load_sibling("edit_plan")
planner = _load_sibling("planner")
vision = _load_sibling("vision")
segment = _load_sibling("segment")
ai_edit = _load_sibling("ai_edit")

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


_MEDIA_BY_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".webp": "image/webp", ".bmp": "image/bmp",
                 ".tif": "image/tiff", ".tiff": "image/tiff"}


def _bad_request(exc: Exception):
    """业务校验错误 → HTTP 400（dispatch 只映射 PluginError→404，其余冒泡成 500；
    Phase 1 复查瑕疵 1：参数/状态错误应回 400 而非 500）。"""
    raise HTTPException(400, str(exc)[:500]) from exc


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
    try:
        # 解码/格式校验在 project.create 前置完成（v001 需要解码结果转码 PNG）
        import cv2
        import numpy as np
        decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if decoded is None:
            raise ValueError("无法解码上传的图片（格式损坏或不受支持）")
        mp = decoded.shape[0] * decoded.shape[1] / 1_000_000
        max_mp = float(_cfg(_CTX).get("max_input_megapixels", 25))
        if mp > max_mp:
            raise ValueError(f"图片 {mp:.1f}MP 超过上限 {max_mp}MP")
        m = project.create(root, name, filename, data)
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "project": m}


async def _api_project(request):
    root = _workspace_root()
    q = request.query_params
    pid, which = str(q.get("id") or ""), str(q.get("which") or "source")
    if which == "source":
        p = project.source_path(root, pid)
        # 按源图真实格式回 Content-Type（Phase 1 复查瑕疵 3：不再恒 png）
        manifest = project.load(root, pid)
        ext = "." + str(manifest.get("source_format") or
                        p.suffix.lstrip(".") or "png").lower()
        media = _MEDIA_BY_EXT.get(ext, "image/png")
        return Response(content=p.read_bytes(), media_type=media)
    elif which.startswith("export:"):
        # 导出文件下载：只允许 exports/ 内的纯文件名
        fname = which[len("export:"):]
        if not re.fullmatch(r"[A-Za-z0-9._-]+", fname):
            raise HTTPException(400, "导出文件名不合法")
        p = project._project_dir(root, pid) / "exports" / fname
        if not p.is_file():
            raise HTTPException(404, "导出文件不存在")
        media = _MEDIA_BY_EXT.get(p.suffix.lower(), "image/png")
        return Response(content=p.read_bytes(), media_type=media)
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
    try:
        # 先校验 op/params：未知操作以前在 _engine_fn(op) 处 KeyError 漏成 500（审核 2026-11-30）
        ops.validate_op_params(op, params)
        src = project.source_path(root, pid)
        manifest = project.load(root, pid)
        pdir = project._project_dir(root, pid)
        record = ops.execute(
            root, pid, op, params, _engine_fn(op),
            lambda data, note: project.save_version(root, pid, data, note),
            source_file=src,
            input_version=str(manifest.get("current_version") or "v001"),
            project_dir=pdir)
    except (ValueError, KeyError) as exc:
        _bad_request(exc)
    return {"ok": True, "operation": record}


async def _api_project_export(request):
    root = _workspace_root()
    body = await request.json()
    try:
        out = project.export(root, str(body.get("id") or ""),
                             str(body.get("version") or ""),
                             str(body.get("fmt") or "png"))
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "export": out}


# ── Phase 2：AI 编辑计划（vision 分析 → LLM 规划 → 人工确认 → 执行） ──

def _default_llm_fn():
    """文本规划模型：插件 config planner_model 指定 provider，否则第一个**可用**的
    （有 base_url + API Key；未配置的 provider 跳过——实测选了没配 Key 的 openai 会 500）。

    返回 (complete_fn, 展示名, 裸模型 ID)。**同步函数**：OAuth 的 current_api_key()
    可能做阻塞刷新（最长 30s）——调用方必须放 asyncio.to_thread 里，不能进事件循环
    （审核 2026-11-30）。
    """
    from gantry import bridge as _b
    cfg_model = str(_cfg(_CTX).get("planner_model") or "").strip()
    providers = _b.PROVIDERS or {}

    def _usable(p) -> bool:
        try:
            return bool(getattr(p, "base_url", None) and p.current_api_key())
        except Exception:
            return False

    prov = name = None
    if cfg_model:
        want = cfg_model.split("/", 1)[0]
        if want in providers and _usable(providers[want]):
            prov, name = providers[want], want
    if prov is None:
        for n, p in providers.items():
            if _usable(p):
                prov, name = p, n
                break
    if prov is None:
        raise ValueError("没有可用的规划模型 Provider（请在 config providers 配置 API Key）")
    model = cfg_model.split("/", 1)[1] if "/" in cfg_model else ""
    if not model:
        # provider 的默认模型：models 列表第一个（config providers.<name>.models）
        models = list(getattr(prov, "models", None) or [])
        model = models[0] if models else str(getattr(prov, "default_model", "") or "")
    if not model:
        raise ValueError(f"Provider {name} 没有可用模型（config providers.{name}.models 为空）")

    async def _fn(m: str, messages: list) -> str:
        return await prov.complete(m or model, messages)
    return _fn, (f"{name}/{model}" if model else name), model


async def _api_plan_create(request):
    """生成编辑计划（vision 分析 + LLM 规划）→ awaiting_review。"""
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    task = str(body.get("task") or "").strip()
    if not task:
        raise HTTPException(400, "task 不能为空")
    cfg = _cfg(_CTX)
    vmodel = str(cfg.get("vision_model") or "")

    async def _vision_fn(b64, w, h, model=""):
        return await vision.analyze(b64, w, h, model=model or vmodel)

    try:
        # OAuth Key 刷新是阻塞调用：整段放线程（审核 2026-11-30，AUD-P1-15 同源）
        llm_fn, used, bare_model = await asyncio.to_thread(_default_llm_fn)
    except ValueError as exc:
        _bad_request(exc)
    try:
        plan = await planner.make_plan(
            root, pid, task, vision_fn=_vision_fn, llm_fn=llm_fn,
            model=bare_model, vision_model=vmodel)
    except ValueError as exc:
        _bad_request(exc)
    plan["planner_model"] = used
    pdir = project._project_dir(root, pid)
    edit_plan.save_plan(pdir, plan)
    return {"ok": True, "plan": plan}


async def _api_plan_get(request):
    root = _workspace_root()
    pid = str(request.query_params.get("id") or "")
    try:
        pdir = project._project_dir(root, pid)
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "plan": edit_plan.load_plan(pdir)}


async def _api_plan_approve(request):
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    try:
        src = project.source_path(root, pid)
        manifest = project.load(root, pid)
        plan = await planner.approve(
            root, pid, decided_by="user",
            engine_fn=_engine_fn,
            save_version_fn=lambda data, note: project.save_version(root, pid, data, note),
            source_file=src,
            current_version=str(manifest.get("current_version") or "v001"))
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "plan": plan}


async def _api_plan_reject(request):
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    try:
        plan = planner.reject(root, pid, note=str(body.get("note") or ""),
                              decided_by="user")
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "plan": plan}


# ── Phase 3：分割 + Mask 编辑（AI 选取主体 → 手修 → 应用到原图） ──

def _mask_path(root: Path, pid: str) -> Path:
    return project._project_dir(root, pid) / "masks" / "current.png"


def _load_mask_or_400(root: Path, pid: str, shape) -> "object":
    import numpy as np
    from image_engine.io import read_image
    from image_engine.mask import ensure_mask
    mp = _mask_path(root, pid)
    if not mp.is_file():
        raise HTTPException(400, "当前项目没有选区（先用 AI 选取主体或手动创建）")
    m = read_image(mp)
    if m.ndim == 3:
        m = m[:, :, 0]
    try:
        return ensure_mask(m, shape)
    except ValueError as exc:
        _bad_request(exc)


async def _api_segment(request):
    """AI 选取主体：bbox/element/中心矩形 → GrabCut → masks/current.png。"""
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    try:
        src = project.source_path(root, pid)
        manifest = project.load(root, pid)
        from image_engine.io import read_image, write_image
        img = read_image(src)
        h, w = img.shape[:2]
        bbox = body.get("bbox")
        if bbox is None and body.get("element_id"):
            plan = edit_plan.load_plan(project._project_dir(root, pid))
            analysis = (plan or {}).get("analysis") or {}
            for el in analysis.get("elements") or []:
                if el.get("id") == str(body["element_id"]):
                    bbox = el.get("bbox")
                    break
            if bbox is None:
                raise ValueError(f"计划分析里没有元素 {body['element_id']!r}")
        if bbox is not None:
            if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
                raise ValueError("bbox 必须是 [x, y, width, height]")
            bbox = [int(v) for v in bbox]
        provider = str(body.get("provider") or "grabcut")
        iterations = int(body.get("iter") or 3)
        mask = segment.segment(img, bbox, iterations, provider)
        mp = _mask_path(root, pid)
        mp.parent.mkdir(parents=True, exist_ok=True)
        write_image(mp, mask)
        import numpy as np
        fg = float((mask > 0).mean())
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "mask": {"width": w, "height": h,
                                 "fg_ratio": round(fg, 4),
                                 "provider": provider,
                                 "bbox": bbox, "source_version":
                                 str(manifest.get("current_version") or "v001")}}


async def _api_mask_get(request):
    root = _workspace_root()
    pid = str(request.query_params.get("id") or "")
    mp = _mask_path(root, pid)
    if not mp.is_file():
        raise HTTPException(404, "没有选区")
    return Response(content=mp.read_bytes(), media_type="image/png")


async def _api_mask_save(request):
    """保存手改后的 mask（画布画笔产物）：尺寸必须等于源图。"""
    import base64 as _b64
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    data_b64 = str(body.get("data_b64") or "")
    if not data_b64:
        raise HTTPException(400, "需要 mask 图像（字段 data_b64）")
    try:
        data = _b64.b64decode(data_b64, validate=True)
    except Exception:
        raise HTTPException(400, "data_b64 不是合法 base64")
    try:
        import cv2
        import numpy as np
        from image_engine.io import read_image, write_image
        from image_engine.mask import ensure_mask
        src = project.source_path(root, pid)
        ref = read_image(src)
        m = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if m is None:
            raise ValueError("无法解码 mask 图像")
        if m.ndim == 3:
            m = m[:, :, 0]
        m = ensure_mask(m, ref.shape[:2])
        mp = _mask_path(root, pid)
        mp.parent.mkdir(parents=True, exist_ok=True)
        write_image(mp, m)
        fg = float((m > 0).mean())
    except ValueError as exc:
        _bad_request(exc)
    return {"ok": True, "mask": {"width": m.shape[1], "height": m.shape[0],
                                 "fg_ratio": round(fg, 4)}}


async def _api_mask_apply(request):
    """把当前 mask 应用到原图：fill / outline / remove_bg → 落新版本。"""
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    action = str(body.get("action") or "")
    if action not in ("fill", "outline", "remove_bg"):
        raise HTTPException(400, "action 必须是 fill / outline / remove_bg")
    try:
        import cv2
        from image_engine.io import read_image
        from image_engine import ops as engine_ops
        src = project.source_path(root, pid)
        manifest = project.load(root, pid)
        img = read_image(src)
        mask = _load_mask_or_400(root, pid, img.shape[:2])
        color = body.get("color") or [255, 0, 0]
        if action == "fill":
            out = engine_ops.fill_mask(img, mask, color)
        elif action == "outline":
            out = engine_ops.outline_mask(img, mask, color,
                                          int(body.get("width") or 2))
        else:
            keep = mask
            if img.ndim == 3 and img.shape[2] == 4:
                out = img.copy()
            elif img.ndim == 3:
                out = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
            else:
                out = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
            out[:, :, 3] = keep
        ok, buf = cv2.imencode(".png", out)
        if not ok:
            raise ValueError("结果编码失败")
        saved = project.save_version(root, pid, buf.tobytes(),
                                     f"mask_{action}")
    except ValueError as exc:
        _bad_request(exc)
    # 操作历史记录（与 ops_protocol 同一格式，op=mask_<action>）
    try:
        ops._upsert_history(project._project_dir(root, pid), {
            "op_id": f"{pid}-mask_{action}-{int(__import__('time').time())}",
            "op": f"mask_{action}", "input_version": str(manifest.get("current_version") or "v001"),
            "parameters": {"action": action, "color": color,
                           "width": body.get("width")},
            "provider": "opencv", "mode": "local", "deterministic": True,
            "status": "completed",
            "started_at": __import__("time").time(),
            "finished_at": __import__("time").time(),
            "result": saved, "error": None})
    except Exception:
        pass
    return {"ok": True, "operation": {"result": saved, "action": action}}


async def _api_ai_edit(request):
    """云端生成式局部重绘（Phase 4）：当前 mask 区域按 prompt 重绘。

    「保留其他区域」由**本地合成**确定性保证：云端输出 resize 回源尺寸后，
    mask 外像素用原图覆盖——不依赖云端模型的自觉性。
    结果落新版本（meta 记 ai_generated/provider/prompt，deterministic=false）；
    失败返回 502 + provider 错误，不破坏项目。
    """
    import time as _time
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(400, "prompt 不能为空")
    try:
        import cv2
        import numpy as np
        from image_engine.io import read_image
        src = project.source_path(root, pid)
        manifest = project.load(root, pid)
        img = read_image(src)
        h, w = img.shape[:2]
        mask = _load_mask_or_400(root, pid, (h, w))
        ok, src_buf = cv2.imencode(".png", img)
        if not ok:
            raise ValueError("源图编码失败")
        cfg = _cfg(_CTX)
        result = await ai_edit.ai_edit(
            src_buf.tobytes(), mask, prompt,
            provider=str(body.get("provider") or cfg.get("ai_edit_provider") or "openai"),
            model=str(body.get("model") or cfg.get("ai_edit_model") or ""),
            base_url=str(cfg.get("ai_edit_base_url") or ""),
            api_key=str(cfg.get("ai_edit_api_key") or ""),
            reference_b64=str(body.get("reference_b64") or ""),
            retries=int(body.get("retries") if body.get("retries") is not None else 1))
        cloud = cv2.imdecode(np.frombuffer(result["image_png"], np.uint8),
                             cv2.IMREAD_UNCHANGED)
        if cloud is None:
            raise ValueError("云端返回的图片无法解码")
        if cloud.shape[:2] != (h, w):
            cloud = cv2.resize(cloud, (w, h), interpolation=cv2.INTER_AREA)
        # 本地合成：mask 外贴回原图（确定性保证「保留其他区域」）
        base = img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if base.shape[2] == 4:
            base = base[:, :, :3]
        if cloud.ndim == 2:
            cloud = cv2.cvtColor(cloud, cv2.COLOR_GRAY2BGR)
        elif cloud.shape[2] == 4:
            cloud = cloud[:, :, :3]
        keep = (mask > 0)[:, :, None]
        merged = np.where(keep, cloud, base).astype(np.uint8)
        ok2, out_buf = cv2.imencode(".png", merged)
        if not ok2:
            raise ValueError("结果编码失败")
        saved = project.save_version(
            root, pid, out_buf.tobytes(),
            f"ai_edit[{result['provider']}/{result['model']}]: {prompt[:80]}")
    except ai_edit.AiEditError as exc:
        raise HTTPException(502, str(exc)[:500]) from exc
    except ValueError as exc:
        _bad_request(exc)
    try:
        ops._upsert_history(project._project_dir(root, pid), {
            "op_id": f"{pid}-ai_edit-{int(_time.time())}",
            "op": "ai_edit",
            "input_version": str(manifest.get("current_version") or "v001"),
            "parameters": {"prompt": prompt[:200], "provider": result["provider"],
                           "model": result["model"], "attempts": result["attempts"]},
            "provider": result["provider"], "mode": "cloud",
            "deterministic": False, "status": "completed",
            "started_at": _time.time(), "finished_at": _time.time(),
            "result": saved, "error": None})
    except Exception:
        pass
    return {"ok": True, "operation": {"result": saved, "provider": result["provider"],
                                      "model": result["model"],
                                      "attempts": result["attempts"],
                                      "deterministic": False}}


async def _api_ai_providers(request):
    """云端/本地 Provider 能力清单（UI 据此切换与提示）。"""
    return {"cloud_edit": ai_edit.providers(),
            "segment": segment.providers()}


# ── Phase 5+：批量后台任务（大量项目不阻塞请求） ──
_BATCH_TASKS: dict[str, dict] = {}
_BATCH_MAX = 50


def _batch_gc() -> None:
    if len(_BATCH_TASKS) > _BATCH_MAX:
        for k in sorted(_BATCH_TASKS,
                        key=lambda t: _BATCH_TASKS[t].get("started", 0))[:-_BATCH_MAX]:
            _BATCH_TASKS.pop(k, None)


async def _run_batch(task_id: str, root: Path, ids: list, op: str, params: dict) -> None:
    task = _BATCH_TASKS[task_id]
    try:
        for pid in ids:
            try:
                src = project.source_path(root, str(pid))
                manifest = project.load(root, str(pid))
                pdir = project._project_dir(root, str(pid))
                rec = ops.execute(
                    root, str(pid), op, params, _engine_fn(op),
                    lambda data, note, _p=str(pid): project.save_version(root, _p, data, note),
                    source_file=src,
                    input_version=str(manifest.get("current_version") or "v001"),
                    project_dir=pdir)
                task["results"].append({"id": pid, "ok": True,
                                        "version": rec["result"]["version"]})
            except Exception as exc:               # 单项失败不影响其它项
                task["results"].append({"id": pid, "ok": False,
                                        "error": str(exc)[:200]})
            task["done"] = len(task["results"])
            await asyncio.sleep(0)                 # 让出事件循环（大图处理不卡 WebUI）
    except Exception as exc:                       # 兜底：任务级异常也要落终态
        task["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        task["status"] = "done"
        task["finished"] = _now_ts()


def _now_ts() -> float:
    import time as _t
    return _t.time()


async def _api_batch(request):
    """批量处理：默认同步（≤20 项）；background=true 时后台执行（≤200 项）。

    后台模式立即返回 task_id，用 GET api/batch-status 查询进度——
    大批量不再阻塞 HTTP 请求（Phase 5 遗留项）。
    """
    root = _workspace_root()
    body = await request.json()
    ids = body.get("ids") or []
    op = str(body.get("op") or "")
    params = body.get("params") or {}
    if not isinstance(ids, list) or not ids:
        raise HTTPException(400, "ids 必须是非空数组")
    background = bool(body.get("background"))
    limit = 200 if background else 20
    if len(ids) > limit:
        raise HTTPException(400, f"{'后台' if background else '同步'}批量一次最多 {limit} 个项目")
    if background:
        import uuid as _uuid
        task_id = "batch-" + _uuid.uuid4().hex[:10]
        _BATCH_TASKS[task_id] = {"status": "running", "total": len(ids), "done": 0,
                                 "results": [], "started": _now_ts(), "op": op}
        _batch_gc()
        asyncio.create_task(_run_batch(task_id, root, [str(i) for i in ids], op, params))
        return {"ok": True, "task_id": task_id, "total": len(ids), "background": True}
    results = []
    for pid in ids:
        try:
            src = project.source_path(root, str(pid))
            manifest = project.load(root, str(pid))
            pdir = project._project_dir(root, str(pid))
            rec = ops.execute(
                root, str(pid), op, params, _engine_fn(op),
                lambda data, note, _p=str(pid): project.save_version(root, _p, data, note),
                source_file=src,
                input_version=str(manifest.get("current_version") or "v001"),
                project_dir=pdir)
            results.append({"id": pid, "ok": True,
                            "version": rec["result"]["version"]})
        except Exception as exc:               # 单项失败不影响其它项
            results.append({"id": pid, "ok": False,
                            "error": str(exc)[:200]})
    ok_n = sum(1 for r in results if r["ok"])
    return {"ok": ok_n == len(results), "succeeded": ok_n,
            "failed": len(results) - ok_n, "results": results}


async def _api_batch_status(request):
    task_id = str(request.query_params.get("task_id") or "")
    task = _BATCH_TASKS.get(task_id)
    if not task:
        raise HTTPException(404, f"批量任务不存在或已清理: {task_id}")
    return {"ok": True, "task_id": task_id, **{k: task[k] for k in
            ("status", "total", "done", "results", "op")}}


async def _api_export_batch(request):
    """批量导出（Phase 5）：一个项目的多个版本逐格式导出。"""
    root = _workspace_root()
    body = await request.json()
    pid = str(body.get("id") or "")
    versions = body.get("versions") or []
    fmt = str(body.get("fmt") or "png")
    if not isinstance(versions, list) or not versions:
        raise HTTPException(400, "versions 必须是非空数组")
    out, errors = [], []
    for v in versions[:50]:
        try:
            out.append(project.export(root, pid, str(v), fmt))
        except Exception as exc:
            errors.append({"version": v, "error": str(exc)[:160]})
    return {"ok": not errors, "exports": out, "errors": errors}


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
    ctx.register_api("POST", "api/plan", _api_plan_create)
    ctx.register_api("GET", "api/plan", _api_plan_get)
    ctx.register_api("POST", "api/plan/approve", _api_plan_approve)
    ctx.register_api("POST", "api/plan/reject", _api_plan_reject)
    ctx.register_api("POST", "api/segment", _api_segment)
    ctx.register_api("GET", "api/mask", _api_mask_get)
    ctx.register_api("POST", "api/mask", _api_mask_save)
    ctx.register_api("POST", "api/mask/apply", _api_mask_apply)
    ctx.register_api("POST", "api/ai-edit", _api_ai_edit)
    ctx.register_api("GET", "api/ai-providers", _api_ai_providers)
    ctx.register_api("POST", "api/batch", _api_batch)
    ctx.register_api("GET", "api/batch-status", _api_batch_status)
    ctx.register_api("POST", "api/export-batch", _api_export_batch)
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
