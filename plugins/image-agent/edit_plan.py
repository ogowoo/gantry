# -*- coding: utf-8 -*-
"""edit_plan.py — EditPlan 统一数据结构与校验（任务书 §4.2 / Phase 2-B）。

EditPlan 落 `operations/edit_plan.json`；模型生成的计划必须过 validate_plan
才允许进入 awaiting_review——不合规拒绝并列出全部问题（供回喂重生成）。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

PLAN_STATUSES = ("draft", "awaiting_review", "approved", "rejected",
                 "executing", "completed", "failed")
STEP_STATUSES = ("pending", "done", "failed", "skipped")
PLAN_OPS = ("crop", "resize", "remove_bg", "note")

PLAN_NAME = "edit_plan.json"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def new_plan(task_text: str, analysis: dict | None) -> dict:
    return {"plan_id": "plan-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6],
            "task_text": str(task_text or "")[:2000],
            "analysis": analysis,
            "status": "draft",
            "steps": [],
            "review": {"required": True, "decided_by": None, "decided_at": None, "note": ""},
            "created": _now(),
            "error": None}


def validate_plan(plan: Any, validate_op_params) -> dict:
    """归一化 + 校验；非法抛 ValueError（列出全部问题）。

    validate_op_params 由调用方传入（ops_protocol.validate_op_params），
    本模块不 import 兄弟模块，保持可独立测试。
    """
    problems: list[str] = []
    if not isinstance(plan, dict):
        raise ValueError("计划必须是 JSON 对象")
    steps = plan.get("steps")
    if steps is None:
        steps = []
    if not isinstance(steps, list):
        raise ValueError("steps 必须是数组")
    out_steps = []
    seen: set[str] = set()
    for i, st in enumerate(steps):
        if not isinstance(st, dict):
            problems.append(f"steps[{i}] 必须是对象")
            continue
        sid = str(st.get("step_id") or f"s{i + 1}").strip() or f"s{i + 1}"
        if sid in seen:
            problems.append(f"steps[{i}].step_id 重复：{sid!r}")
        seen.add(sid)
        op = str(st.get("op") or "").strip()
        if op not in PLAN_OPS:
            problems.append(f"steps[{i}].op 必须是 {list(PLAN_OPS)} 之一（收到 {op!r}）")
            continue
        params = st.get("params") or {}
        if not isinstance(params, dict):
            # 模型给出真值非 dict 的 params（如数组）时，validate_op_params 的
            # dict() 会抛 TypeError 漏成 500——这里显式拦下进问题清单（审核 2026-11-30）。
            problems.append(f"steps[{i}]({op}).params 必须是 JSON 对象（收到 {type(params).__name__}）")
            continue
        if op == "note":
            params = {}          # note 是说明性步骤，不执行、无参数
        else:
            try:
                params = validate_op_params(op, params)
            except ValueError as exc:
                problems.append(f"steps[{i}]({op}) 参数非法：{exc}")
                continue
        status = str(st.get("status") or "pending")
        if status not in STEP_STATUSES:
            status = "pending"
        out_steps.append({"step_id": sid, "op": op, "params": params,
                          "reason": str(st.get("reason") or "")[:300],
                          "status": status})
    if problems:
        raise ValueError("计划校验失败：" + "；".join(problems))
    status = str(plan.get("status") or "draft")
    if status not in PLAN_STATUSES:
        status = "draft"
    review = plan.get("review") if isinstance(plan.get("review"), dict) else {}
    return {"plan_id": str(plan.get("plan_id") or new_plan("", None)["plan_id"]),
            "task_text": str(plan.get("task_text") or "")[:2000],
            "analysis": plan.get("analysis"),
            "status": status,
            "steps": out_steps,
            "review": {"required": bool(review.get("required", True)),
                       "decided_by": review.get("decided_by"),
                       "decided_at": review.get("decided_at"),
                       "note": str(review.get("note") or "")[:300]},
            "created": str(plan.get("created") or _now()),
            "error": plan.get("error")}


def save_plan(project_dir: Path, plan: dict) -> None:
    p = Path(project_dir) / "operations" / PLAN_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")


def load_plan(project_dir: Path) -> dict | None:
    p = Path(project_dir) / "operations" / PLAN_NAME
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) and data.get("plan_id") else None
