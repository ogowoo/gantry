# -*- coding: utf-8 -*-
"""planner.py — 自然语言 → EditPlan → 人工确认 → 执行（Phase 2-C/D）。

流程：vision 分析 → 文本模型生成计划 JSON → schema 校验（不合规回喂 ≤2 次）→
awaiting_review → approve（逐步执行落版本）/ reject（终态）。

vision_fn / llm_fn / engine_fn 全部注入：测试 mock，CI 零网络零真实 Key。
AI 生成内容**必须 approved 后才执行**（任务书核心原则：人工可控）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from importlib import import_module

_ep = None
_ops = None
_proj = None


def _mod(name: str):
    """兄弟模块解析：与 plugin.py 的 _load_sibling 同款——按本文件所在目录加载，
    无论插件命名空间（cbp_plugin_image_agent_*）还是测试命名空间加载都能找到。"""
    import importlib.util
    import sys
    from pathlib import Path
    mod_name = f"cbp_plugin_image_agent_{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    path = Path(__file__).resolve().parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"image-agent 插件缺文件：{path.name}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _modules():
    global _ep, _ops, _proj
    if _ep is None:
        _ep = _mod("edit_plan")
    if _ops is None:
        _ops = _mod("ops_protocol")
    if _proj is None:
        _proj = _mod("project")
    return _ep, _ops, _proj


_PLANNER_PROMPT = """你是图片编辑规划器。根据用户任务和图片分析，输出一个编辑计划 JSON（只输出 JSON，不要任何解释）：
{{"steps":[{{"step_id":"s1","op":"crop|resize|remove_bg|note","params":{{…}},"reason":"为什么这一步"}}]}}

可用操作与参数约束：
- crop: {{"x":int≥0,"y":int≥0,"width":int>0,"height":int>0}}（裁切矩形，越界自动裁剪）
- resize: {{"width":int>0}} 或 {{"height":int>0}} 或 {{"scale":float>0}}（scale 与宽高互斥）
- remove_bg: {{"method":"border|color","tolerance":0~255}}；method=color 另需 "target_color":[r,g,b]
- note: 无参数（说明性步骤，表达"保留某物/注意某事"等意图，不执行）

规则：
- 只使用上面列出的操作；没有需要的操作时 steps 返回 []（诚实优先，不要编造步骤）
- 步骤按执行顺序排列；每步给一句 reason
- 用户要求"保留/不要动"的内容用 note 步骤表达，不要为它发明操作

用户任务：{task}
图片分析：{analysis}"""


def parse_plan_json(raw: str) -> dict:
    """从模型输出提取计划 JSON（剥围栏/截取首个对象）。"""
    import re
    s = str(raw or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        s = s[i:j + 1]
    try:
        data = json.loads(s)
    except json.JSONDecodeError as exc:
        raise ValueError(f"计划不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("计划必须是 JSON 对象")
    return data


def build_planner_prompt(task_text: str, analysis: dict | None) -> str:
    ana = json.dumps(analysis, ensure_ascii=False)[:3000] if analysis else "（无分析，按任务文本规划）"
    return _PLANNER_PROMPT.format(task=str(task_text or "")[:1500], analysis=ana)


async def make_plan(root: Path, project_id: str, task_text: str, *,
                    vision_fn: Callable[..., Awaitable[dict]] | None = None,
                    llm_fn: Callable[[str, list], Awaitable[str]] | None = None,
                    model: str = "",
                    vision_model: str = "",
                    max_retries: int = 2) -> dict:
    """生成计划并落盘（awaiting_review）。vision 失败不阻断（analysis=None 继续）。

    model=文本规划模型（裸 ID，不带 provider 前缀）；vision_model=视觉分析模型——
    两者分开：旧实现把 planner_model 前缀串同时喂给 vision 与 llm（审核 2026-11-30）。
    """
    ep, ops, _proj = _modules()
    import base64 as _b64

    from image_engine.io import read_image
    _, _, _proj = _modules()

    task_text = str(task_text or "").strip()
    if not task_text:
        raise ValueError("任务描述不能为空")
    src = _proj.source_path(root, project_id)
    img = read_image(src)
    h, w = img.shape[:2]
    analysis = None
    if vision_fn is not None:
        try:
            with open(src, "rb") as f:
                b64 = _b64.b64encode(f.read()).decode()
            vr = await vision_fn(b64, w, h, model=vision_model)
            if isinstance(vr, dict) and vr.get("ok"):
                analysis = vr.get("analysis")
        except Exception:
            analysis = None                      # 分析失败降级：纯文本规划
    if llm_fn is None:
        raise ValueError("缺少 llm_fn（规划模型调用）")
    plan = ep.new_plan(task_text, analysis)
    prompt = build_planner_prompt(task_text, analysis)
    last_err = ""
    for attempt in range(max_retries + 1):
        messages = [{"role": "user", "content":
                     prompt if not last_err else
                     prompt + f"\n\n上次计划有问题：{last_err}；请修正后重新只输出 JSON。"}]
        raw = await llm_fn(model, messages)
        try:
            data = parse_plan_json(raw)
            plan["steps"] = data.get("steps") or []
            plan = ep.validate_plan(plan, ops.validate_op_params)
            plan["status"] = "awaiting_review"
            pdir = _proj._project_dir(root, project_id)
            ep.save_plan(pdir, plan)
            return plan
        except ValueError as exc:
            last_err = str(exc)[:500]
    raise ValueError(f"计划多次不合规，已放弃：{last_err}")


def _transition(plan: dict, to: str, *, decided_by: str | None = None,
                note: str = "") -> dict:
    plan["status"] = to
    if decided_by is not None:
        plan["review"]["decided_by"] = decided_by
        plan["review"]["decided_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        plan["review"]["note"] = str(note or "")[:300]
    return plan


async def approve(root: Path, project_id: str, *,
                  decided_by: str = "user",
                  engine_fn=None, save_version_fn=None,
                  source_file: Path | None = None,
                  current_version: str = "v001") -> dict:
    """批准并执行：逐步 ops_protocol.execute，input_version 链式传递。

    单步失败：plan=failed + error；已完成步骤的版本保留（不静默回滚）。
    """
    ep, ops, _proj = _modules()

    pdir = _proj._project_dir(root, project_id)
    plan = ep.load_plan(pdir)
    if not plan:
        raise ValueError("没有可批准的计划（请先生成计划）")
    if plan.get("status") != "awaiting_review":
        raise ValueError(f"计划当前状态是 {plan.get('status')}，只有 awaiting_review 可以批准")
    if engine_fn is None or save_version_fn is None or source_file is None:
        raise ValueError("approve 需要 engine_fn / save_version_fn / source_file")
    _transition(plan, "approved", decided_by=decided_by)
    plan["status"] = "executing"
    ep.save_plan(pdir, plan)
    version = current_version
    current_step = None
    try:
        for st in plan["steps"]:
            current_step = st
            if st["op"] == "note":
                st["status"] = "done"
                continue
            # 版本链：第 1 步读 current_version 的版本文件（v001 也有实体文件），
            # 之后每步读**上一步产出的版本**——旧实现每步都传原始 source_file，
            # 多步计划等于各步独立作用于原图（审核 2026-11-30 实测 v003 尺寸错）。
            step_src = _proj.version_path(root, project_id, version)
            rec = ops.execute(
                root, project_id, st["op"], st["params"], engine_fn(st["op"]),
                save_version_fn, source_file=step_src,
                input_version=version, project_dir=pdir)
            version = str((rec.get("result") or {}).get("version") or version)
            st["status"] = "done"
        plan["status"] = "completed"
        plan["error"] = None
    except Exception as exc:
        if current_step is not None and current_step["status"] == "pending":
            current_step["status"] = "failed"      # 失败的那一步本身标 failed
        for st in plan["steps"]:
            if st["status"] == "pending":
                st["status"] = "skipped"           # 后续未执行的标 skipped
        plan["status"] = "failed"
        plan["error"] = str(exc)[:500]
    ep.save_plan(pdir, plan)
    return plan


def reject(root: Path, project_id: str, note: str = "", *,
           decided_by: str = "user") -> dict:
    ep, _, _proj = _modules()

    pdir = _proj._project_dir(root, project_id)
    plan = ep.load_plan(pdir)
    if not plan:
        raise ValueError("没有可拒绝的计划（请先生成计划）")
    if plan.get("status") != "awaiting_review":
        raise ValueError(f"计划当前状态是 {plan.get('status')}，只有 awaiting_review 可以拒绝")
    _transition(plan, "rejected", decided_by=decided_by, note=note)
    for st in plan["steps"]:
        if st["status"] == "pending":
            st["status"] = "skipped"
    ep.save_plan(pdir, plan)
    return plan
