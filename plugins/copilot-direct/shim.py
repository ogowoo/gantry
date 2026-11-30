# -*- coding: utf-8 -*-
"""shim.py — OpenAI 兼容层：messages ↔ 单条 prompt，回答 ↔ OpenAI 响应/SSE。

Copilot 直连协议没有角色通道（一回合就是一条 user 文本），所以把 OpenAI
messages 拍平成一段带角色标签的文本；Gantry 的提供商通道每回合自带历史，
拍平后上下文不丢（代价是历史每回合重发，与任何无状态 OpenAI 提供商相同）。
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

_ROLE_LABEL = {"system": "【系统】", "user": "【用户】",
               "assistant": "【助手】", "tool": "【工具结果】"}


def _content_text(content: Any) -> str:
    """OpenAI content 既可以是字符串也可以是分块数组，统一取纯文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") in (None, "text", "input_text"):
                parts.append(str(item.get("text") or ""))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(p for p in parts if p)
    return "" if content is None else str(content)


def flatten_messages(messages: list[dict[str, Any]]) -> str:
    """把 OpenAI messages 拍平成一条 Copilot 用户消息。

    只有一条 user 消息时原样发送（Gantry Agent 每回合的提示词就是这种，
    加标签只会干扰模型对协议的逐字理解）。
    """
    msgs = [m for m in (messages or []) if isinstance(m, dict)]
    if len(msgs) == 1 and msgs[0].get("role") == "user":
        return _content_text(msgs[0].get("content"))
    parts: list[str] = []
    for m in msgs:
        role = str(m.get("role") or "user")
        text = _content_text(m.get("content")).strip()
        if not text:
            continue
        parts.append(f"{_ROLE_LABEL.get(role, '【' + role + '】')}\n{text}")
    return "\n\n".join(parts)


def openai_response(model: str, text: str) -> dict[str, Any]:
    """非流式的 chat.completion 响应体。"""
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": text},
            "finish_reason": "stop",
        }],
        # 直连协议不回传 token 计数；给 0 而不是编数字（诚实优先）
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def sse_chunk(model: str, content: str | None = None,
              finish: str | None = None, chunk_id: str = "") -> str:
    """一条 OpenAI SSE 增量（`data: {...}\\n\\n`）。"""
    delta: dict[str, Any] = {}
    if content:
        delta["content"] = content
    payload = {
        "id": chunk_id or f"chatcmpl-{uuid.uuid4().hex[:24]}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


SSE_DONE = "data: [DONE]\n\n"


def openai_error(message: str, err_type: str = "upstream_error",
                 code: str | None = None) -> dict[str, Any]:
    """OpenAI 风格的错误体（Gantry 的 providers 层会读 error.message）。"""
    return {"error": {"message": message, "type": err_type, "code": code}}
