# -*- coding: utf-8 -*-
"""vision.py — 视觉理解 Provider 封装（任务书 §4.4 / Phase 2-A）。

- 调 gantry.providers 现有 vision 能力（base64 image block；kimi/anthropic 实测可用），
  不引入新模型；模型可配（插件 config vision_model）。
- 输出**结构化**分析（elements 带 bbox），JSON schema 校验；解析失败把问题回喂
  重试 ≤2 次；Provider 异常 → 返回错误结构，绝不破坏项目。
- complete_fn 可注入：测试全程 mock，CI 零网络零真实 Key。
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any, Awaitable, Callable

IMAGE_TYPES = ("logo", "photo", "screenshot", "document", "illustration", "other")
ELEMENT_TYPES = ("person", "background", "text", "logo", "object", "shape", "other")

_ANALYSIS_PROMPT = """分析这张图片，只输出一个 JSON 对象（不要输出任何其它文字）：
{
  "image_type": "logo|photo|screenshot|document|illustration|other",
  "width": <整数>, "height": <整数>,
  "elements": [
    {"id": "el_1", "type": "person|background|text|logo|object|shape|other",
     "description": "一句话描述", "bbox": [x, y, width, height], "editable": true}
  ],
  "colors": ["#rrggbb"],
  "notes": "一句话整体说明"
}
要求：bbox 为像素坐标（左上角原点），必须落在图片实际范围内；没有可识别元素时
elements 返回 []（诚实优先，不要编造）；宽高必须与图片真实尺寸一致。"""


def _strip_fence(raw: str) -> str:
    s = str(raw or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    # 截取首个 { 到末个 }（模型偶尔在 JSON 前后加解释）
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        s = s[i:j + 1]
    return s


def validate_analysis(data: Any, width: int, height: int) -> dict:
    """归一化 + 校验分析结果；非法抛 ValueError（列出全部问题）。"""
    problems: list[str] = []
    if not isinstance(data, dict):
        raise ValueError("分析结果必须是 JSON 对象")
    it = str(data.get("image_type") or "").strip().lower()
    if it not in IMAGE_TYPES:
        problems.append(f"image_type 必须是 {list(IMAGE_TYPES)} 之一（收到 {it!r}）")
    try:
        w = int(data.get("width"))
        h = int(data.get("height"))
    except (TypeError, ValueError):
        w = h = 0
        problems.append("width/height 必须是整数")
    if w > 0 and h > 0 and (abs(w - width) > 2 or abs(h - height) > 2):
        problems.append(f"声明尺寸 {w}x{h} 与真实尺寸 {width}x{height} 不一致")
    elements = data.get("elements")
    if elements is None:
        elements = []
    if not isinstance(elements, list):
        problems.append("elements 必须是数组")
        elements = []
    out_elements = []
    seen_ids: set[str] = set()
    for i, el in enumerate(elements):
        if not isinstance(el, dict):
            problems.append(f"elements[{i}] 必须是对象")
            continue
        eid = str(el.get("id") or f"el_{i + 1}").strip() or f"el_{i + 1}"
        if eid in seen_ids:
            problems.append(f"elements[{i}].id 重复：{eid!r}")
        seen_ids.add(eid)
        et = str(el.get("type") or "").strip().lower()
        if et not in ELEMENT_TYPES:
            problems.append(f"elements[{i}].type 必须是 {list(ELEMENT_TYPES)} 之一（收到 {et!r}）")
        bbox = el.get("bbox")
        if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
            problems.append(f"elements[{i}].bbox 必须是 [x,y,width,height]")
            bbox = [0, 0, 0, 0]
        try:
            x, y, bw, bh = (int(round(float(v))) for v in bbox)
        except (TypeError, ValueError):
            problems.append(f"elements[{i}].bbox 必须是数字")
            x = y = bw = bh = 0
        # 越界裁剪到图内（模型常给略超边界的框）；裁完为空 → 问题
        x1, y1 = max(0, min(x, width)), max(0, min(y, height))
        x2, y2 = max(0, min(x + bw, width)), max(0, min(y + bh, height))
        if x2 <= x1 or y2 <= y1:
            problems.append(f"elements[{i}].bbox 在图片之外（图 {width}x{height}，框 {bbox}）")
            x1 = y1 = x2 = y2 = 0
        out_elements.append({
            "id": eid, "type": et if et in ELEMENT_TYPES else "other",
            "description": str(el.get("description") or "")[:200],
            "bbox": [x1, y1, max(0, x2 - x1), max(0, y2 - y1)],
            "editable": bool(el.get("editable", True)),
        })
    colors = data.get("colors") or []
    if not isinstance(colors, list):
        colors = []
    colors = [str(c) for c in colors if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c))][:12]
    if problems:
        raise ValueError("分析结果校验失败：" + "；".join(problems))
    return {"image_type": it, "width": width, "height": height,
            "elements": out_elements, "colors": colors,
            "notes": str(data.get("notes") or "")[:300]}


async def _default_complete_fn():
    """从 bridge.PROVIDERS 找第一个**可用**的 vision provider，返回 (complete_fn, model_id)。

    可用 = vision 标志 + 真拿得到 Key（OAuth 刷新是阻塞调用，放线程里做——
    事件循环审计 AUD-P1-15）+ models[0] 非空。旧实现把 **provider 名**当模型
    ID 下发（ApiProvider 没有 default_model 属性），且不查 Key：第一个没配
    Key 的预设会挡住后面可用的 provider（审核 2026-11-30）。
    """
    import asyncio
    from gantry import bridge as _b
    for _name, prov in (_b.PROVIDERS or {}).items():
        if not getattr(prov, "vision", False):
            continue
        try:
            key = await asyncio.to_thread(prov.current_api_key)
        except Exception:
            key = ""
        if not key:
            continue
        models = list(getattr(prov, "models", None) or [])
        model = models[0] if models else str(getattr(prov, "default_model", "") or "")
        if not model:
            continue
        async def _fn(m: str, messages: list) -> str:
            return await prov.complete(m or model, messages)
        return _fn, model
    raise ValueError("没有可用的 vision Provider（请在 config providers 里配置支持图片的模型）")


async def analyze(image_b64: str, width: int, height: int, *,
                  model: str = "",
                  complete_fn: Callable[[str, list], Awaitable[str]] | None = None,
                  max_retries: int = 2) -> dict:
    """分析图片 → {ok:True, analysis} 或 {ok:False, error}（绝不抛异常破坏项目）。"""
    try:
        base64.b64decode(image_b64[:64] + "==", validate=False)  # 粗略 sanity
    except Exception:
        return {"ok": False, "error": "image_b64 不是合法 base64"}
    try:
        fn = complete_fn
        used_model = model
        if fn is None:
            fn, default_model = await _default_complete_fn()
            used_model = model or default_model
        prompt = (_ANALYSIS_PROMPT +
                  f"\n图片真实尺寸：{width}x{height}（width/height 字段请填这个值）")
        last_err = ""
        for attempt in range(max_retries + 1):
            messages = [{"role": "user", "content": [
                {"type": "text", "text": prompt if not last_err else
                 prompt + f"\n\n上次输出有问题：{last_err}；请修正后重新只输出 JSON。"},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/png;base64,{image_b64}"}}]}]
            raw = await fn(used_model, messages)
            try:
                data = json.loads(_strip_fence(raw))
                return {"ok": True, "analysis": validate_analysis(data, width, height),
                        "model": used_model, "attempts": attempt + 1}
            except (json.JSONDecodeError, ValueError) as exc:
                last_err = str(exc)[:400]
        return {"ok": False, "error": f"视觉分析多次不合规：{last_err}",
                "model": used_model}
    except Exception as exc:  # Provider 网络/鉴权等异常：降级返回，不破坏项目
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
