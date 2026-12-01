"""routes_core.py — 系统与入口端点：健康检查、模型列表、chat/completions、静态 UI、关停/重启、spans/tools、上传文件、SSE 与流式辅助

从 api.py 拆出（第五批解耦）：只做请求/响应适配。共享状态与基础设施仍在
api.py，这里经 ``a.xxx`` 访问（保持测试对 api 模块的打桩语义）；
本模块用自带 APIRouter 注册路由，由 api.py 在末尾 include。
"""
from __future__ import annotations

import asyncio, hmac, json, logging, re, threading, time, uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request as HttpRequest

from .version import VERSION as _APP_VERSION
from .brand import APP_NAME as _APP_NAME
from fastapi.responses import (StreamingResponse, FileResponse, RedirectResponse,
                               HTMLResponse, JSONResponse)
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from contextlib import AsyncExitStack

from . import api as a
from . import bridge as b
from . import i18n as backend_i18n
from . import prompt_lang

router = APIRouter()


def sse(data):
    if isinstance(data, str):
        return f"data: {data}\n\n"
    return "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"


# 客户端可见的错误摘要：只保留第一行（去掉堆栈），剥离本地路径细节，截断到 limit。
_PATH_TOKEN_RE = re.compile(r"(?:[A-Za-z]:[\\/][^\s\"']+|(?:/Users/|/home/)[^\s\"']+)")
def _client_error_summary(text: str, limit: int = 200) -> str:
    first = (str(text or "").strip().splitlines() or [""])[0]
    return _PATH_TOKEN_RE.sub("<path>", first)[:limit]


def _chat_sid() -> str:
    """普通对话（/v1/chat/completions）的窗口簿记 id。

    它没有会话库记录，但同样要**独占一个自动化窗口**：以前这里只拿全局 `lock`、
    直接驱动共享页，多窗口下会和正在窗口 #1 上跑的 Agent 任务抢同一个标签页
    （两边的输入框/回答互相覆盖，表现为"回答串到别的问题上"）。
    """
    return "chat-" + uuid.uuid4().hex[:12]


async def stream_response(req, prompt):
    rid = "chatcmpl-" + uuid.uuid4().hex
    created = int(time.time())
    try:
        async with b._window(_chat_sid(), need_page=True):
            try:
                selected_model = await b.send(prompt, req.new_conversation, req.model)
                yield sse({
                    "id": rid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": selected_model,
                    "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                })
                async for part in b.updates():
                    yield sse({
                        "id": rid,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": selected_model,
                        "choices": [{"index": 0, "delta": {"content": part}, "finish_reason": None}],
                    })
                yield sse({
                    "id": rid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": selected_model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                })
                yield sse("[DONE]")
            except asyncio.CancelledError:
                b.log("客户端已断开")
                raise
            except Exception as e:
                await b.diagnostics("error")
                import traceback as _tb
                b.log(f"失败: {e}\n{_tb.format_exc()}")
                yield sse(_sse_error(e, "bridge_error"))
                yield sse("[DONE]")
    except b.CopilotBusy as exc:
        # 窗口全忙：明确告诉调用方是"等不到窗口"，而不是"Copilot 报错"
        b.log(f"普通对话未拿到自动化窗口: {exc}")
        yield sse({"error": {"message": f"{exc}（可在设置里调大「Copilot 自动化窗口数」）",
                             "type": "window_busy"}})
        yield sse("[DONE]")


class _PumpError:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc


async def _pump_into(agen, q: "asyncio.Queue", end: object) -> None:
    try:
        async for part in agen:
            await q.put(part)
        await q.put(end)
    except asyncio.CancelledError:
        raise
    except BaseException as exc:      # 生成器异常必须传出去，不能静默吞掉
        await q.put(_PumpError(exc))


async def heartbeat_stream(agen, interval: float = 15.0):
    """给 SSE 流插空窗心跳：底层生成器安静超过 interval 秒就发一条
    `: keepalive` 注释行（SSE 规范里客户端必须忽略注释行）。

    为什么需要：CLI/脚本客户端的 recv 阻塞在读上，Ctrl+C 的 KeyboardInterrupt
    要等读返回才能送达；没有心跳时一次读最长能卡满整个 HTTP 超时（900s），
    表现就是「Ctrl+C 终止不了、终端像死了一样」。心跳每 interval 秒唤醒一次
    客户端读，信号即可送达，客户端也能借它显示「仍在等待」。

    生成器在独立任务里跑：wait_for 超时取消的是「等下一个」这个等待，
    不是生成器本身（取消生成器会把它杀掉，整条流就断了）。
    """
    q: asyncio.Queue = asyncio.Queue()
    _END = object()
    pump = asyncio.ensure_future(_pump_into(agen, q, _END))
    try:
        while True:
            try:
                item = await asyncio.wait_for(q.get(), timeout=interval)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
                continue
            if item is _END:
                break
            if isinstance(item, _PumpError):
                raise item.exc
            yield item
    finally:
        pump.cancel()
        try:
            await pump
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 - 收尾取消
            pass


async def stream_plain_completions(req):
    """/v1/agent/completions 普通对话分支的流式版：Session 绑定，逐段 SSE。

    事件形状与 /v1/chat/completions 一致（OpenAI chunk + [DONE]），每个
    chunk 额外带 session_id——CLI 续聊要知道服务给会话起的 ID（首条消息
    无 session_id 时由服务生成），不然下一轮会开出一个新会话。
    空窗期经 heartbeat_stream 发 `: keepalive`（见其注释）。
    """
    rid = "chatcmpl-" + uuid.uuid4().hex
    created = int(time.time())
    sid = req.session_id or ("task-" + uuid.uuid4().hex[:12])
    try:
        first = True
        async for part in heartbeat_stream(b.plain_chat_stream_turn(req, sid=sid)):
            if part.startswith(":"):
                yield part                 # keepalive 注释行
                continue
            if first:
                yield sse({
                    "id": rid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": req.model,
                    "session_id": sid,
                    "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                })
                first = False
            yield sse({
                "id": rid,
                "object": "chat.completion.chunk",
                "created": created,
                "model": req.model,
                "session_id": sid,
                "choices": [{"index": 0, "delta": {"content": part}, "finish_reason": None}],
            })
        yield sse({
            "id": rid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": req.model,
            "session_id": sid,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        })
        yield sse("[DONE]")
    except asyncio.CancelledError:
        b.log("客户端已断开")
        raise
    except Exception as e:
        await b.diagnostics("error")
        import traceback as _tb
        b.log(f"失败: {e}\n{_tb.format_exc()}")
        yield sse(_sse_error(e, "bridge_error"))
        yield sse("[DONE]")


async def stream_agent(req: a.AgentRequest):
    try:
        result, sid = await b.run_agent(req, attach_paths=b.save_image_attachments(req.attachments))
        yield sse({"session_id": sid, "agent_steps": result.steps,
                   "choices": [{"index": 0, "delta": {"role": "assistant", "content": result.content}, "finish_reason": "stop"}]})
    except Exception as exc:
        import traceback as _tb
        b.log(f"stream_agent 失败: {exc}\n{_tb.format_exc()}")
        yield sse(_sse_error(exc, "agent_error"))
    yield sse("[DONE]")


async def stream_provider(p, model: str, messages: list, tools=None, tool_choice=None):
    """API 提供商的流式响应，转发为 OpenAI chunk 格式（含 tool_calls 分片）。"""
    rid = "chatcmpl-" + uuid.uuid4().hex
    created = int(time.time())
    model_id = f"{p.name}/{model}"
    yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
               "model": model_id,
               "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]})
    finish_sent = False
    try:
        async for choice in p.stream_chunks(model, messages,
                                           tools=tools, tool_choice=tool_choice):
            delta = choice.get("delta") or {}
            finish = choice.get("finish_reason")
            if not delta and not finish:
                continue
            yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
                       "model": model_id,
                       "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
            if finish:
                finish_sent = True
        if not finish_sent:
            yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
                       "model": model_id,
                       "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
    except Exception as exc:
        import traceback as _tb
        b.log(f"stream_provider 失败: {exc}\n{_tb.format_exc()}")
        yield sse(_sse_error(exc, "provider_error"))
    yield sse("[DONE]")


@router.get("/")
async def root():
    # 根地址直接进控制台（访问 http://127.0.0.1:8765/ 就是界面）。
    # 版本/名称不再由这里返回：**/health** 带 name+version（前端轮询它、顺手取版本）。
    # 原来这里 return 之后的 dict 是不可达的死代码，已删——留着会让人以为根路径还是 API。
    return RedirectResponse('/ui/', status_code=302)


@router.get("/health")
async def health(request: HttpRequest):
    try:
        page_url = b.page.url if b.page else None
    except Exception:
        page_url = None  # 浏览器异常时健康检查不应自己 500
    # page_url 含 Copilot 会话标识：只对回环请求返回（局域网可达的 /health 不鉴权，
    # 不能把会话 URL 也开放出去）；其余健康字段对监控/托盘保持免鉴权。
    try:
        _host = (request.client.host if request is not None and request.client else "") or ""
        _loopback = _host in ("127.0.0.1", "::1", "localhost") or _host.startswith("127.")
    except Exception:                       # noqa: BLE001
        _loopback = False
    # 起始状态与"页面是否可用"分开表达：没有 Copilot 时服务仍是 ok（提供商可用），
    # 只是 copilot_ready=false，WebUI 据此显示提示与「重试浏览器」。
    return {
        # 版本信息放这里：`GET /` 已改成 302 → /ui/（首页即控制台），前端拿版本的
        # 唯一稳定入口就是本接口；侧栏底部的版本号/页签标题都靠它。
        "name": _APP_NAME,
        "version": _APP_VERSION,
        "event_source": b.event_source(),   # P2-10 第三期：当前读取路径（columns/projection）
        "status": "ok",
        "copilot_ready": bool(a.BOOT.get("copilot_ready")),
        "browser_state": a.BOOT.get("browser_state"),
        "browser_error": a.BOOT.get("browser_error"),
        "busy": b.any_window_busy(),
        # 窗口池现状（max/windows/busy/waiting/running）：预览分支的多窗口排障入口
        "windows": b.WINDOWS.stats(),
        "page_url": page_url if _loopback else None,
        "default_model": b.DEFAULT_MODEL,
        "headless": b.HEADLESS_CURRENT,
    }


@router.post("/v1/shutdown")
async def shutdown_service():
    """终止本服务（WebUI「终止服务/退出」按钮）。

    先返回响应、再延迟触发停机：直接在这里停会让前端拿到"连接被重置"，看起来
    像操作失败。正在运行的任务会被中断——状态都在 SQLite 里，重启后可恢复。
    优雅停机拿不到 uvicorn server 时由 gantry/lifecycle.py 退回信号，并始终有
    "宽限期后硬退出"兜底（按钮必须真的能停掉服务）。
    """
    if a.lifecycle.shutdown_pending():
        return {"stopping": True, "already": True, "note": "停机已在进行中",
            "note_code": "shutdown_pending"}
    # 用线程定时器而不是 loop.call_later：与事件循环生命周期无关（服务可能由
    # 不同方式启动/重启），也让"先回响应再停"可被测试观察到。
    a.lifecycle.schedule("shutdown", 0.4)
    return {"stopping": True,
            "note": "服务即将终止。正在运行的任务会中断（状态已落库，重启后可恢复）。",
            "note_code": "shutdown_soon"}


@router.get("/v1/uploads/{name}")
async def serve_upload(name: str):
    """给前端供"粘贴附件"图片（聊天区缩略图/放大查看用）。

    文件名是服务端生成的（随机 hex + 扩展名），这里仍做严格校验：
    只允许 [A-Za-z0-9._-]、禁止路径分隔符与 `..`，并且只允许落在 data/uploads
    目录内（解析后的真实路径必须以其开头）。
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or ".." in name:
        raise HTTPException(400, "非法文件名")
    base = (b.BASE / "data" / "uploads").resolve()
    target = (base / name).resolve()
    if not str(target).lower().startswith(str(base).lower()) or not target.is_file():
        raise HTTPException(404, "附件不存在")
    return FileResponse(str(target))


@router.get("/v1/models")
async def models():
    created = int(time.time())
    data = [
        {
            "id": model_id,
            "object": "model",
            "created": created,
            "owned_by": "microsoft-copilot",
            "description": item["description"],
            # 英文说明：WebUI 英文界面用它当 <option title>（否则原生提示是中文）
            "description_en": item.get("description_en") or item["description"],
            # 菜单实况可见性：扫描没见到的不显示在 WebUI
            "available": b.copilot_model_available(item),
        }
        for model_id, item in b.MODELS.items()
    ]
    # API 提供商模型（provider/model），未配置 Key 的标注不可用，WebUI 不显示
    for pname, p in b.PROVIDERS.items():
        for m in p.models:
            data.append({
                "id": f"{pname}/{m}",
                "object": "model",
                "created": created,
                "owned_by": pname,
                "description": p.description + ("" if p.configured else "（未配置 API Key）"),
                "description_en": p.description + ("" if p.configured else " (API key not configured)"),
                "available": p.configured,
            })
    return {"object": "list", "data": data}


@router.post("/v1/models/refresh")
async def refresh_models():
    await a.ensure_browser()   # 按需启动：走到 Copilot 路径才拉起浏览器
    """重新打开 Copilot 模型菜单枚举选项，把新出现的模型并入列表。

    返回结构化结果：scanned=false 时 reason 说明为什么没扫成（浏览器不在
    对话页/未登录/前端改版），界面据此给出明确提示而不是静默。
    """
    # 扫模型菜单要独占地驱动一个窗口：以前只拿全局锁，多窗口下会和任务抢共享页
    try:
        async with b._window("", wait_timeout=15):
            try:
                result = await b.discover_models()
            except Exception as exc:
                await b.diagnostics("models_refresh_failed")
                raise HTTPException(500, f"模型菜单读取失败: {exc}") from exc
    except b.CopilotBusy as exc:
        raise HTTPException(409, f"{exc}（稍后再试，或调大「Copilot 自动化窗口数」）") from exc
    available = [mid for mid, item in b.MODELS.items() if b.copilot_model_available(item)]
    return {"added": result["added"], "scanned": result["scanned"],
            "reason": result["reason"], "labels": result["labels"],
            "url": result["url"], "available_models": available,
            "all_models": list(b.MODELS)}


@router.get("/v1/chat/completions")
async def help_get():
    return {
        "message": "请使用 POST",
        "available_models": b.all_model_ids(),
    }


def _tool_decision_payload(decision: dict, model: str) -> dict:
    tool_calls = decision.get("tool_calls") or None
    content = decision.get("content")
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    finish = "tool_calls" if tool_calls else "stop"
    return {"id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion",
            "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}]}


async def stream_copilot_tool(req: a.Request):
    """Copilot 合成 tool_calls 的流式版本：一次性吐工具分片。"""
    from . import copilot_tools

    rid = "chatcmpl-" + uuid.uuid4().hex
    created = int(time.time())
    yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
               "model": req.model,
               "choices": [{"index": 0, "delta": {"role": "assistant"},
                            "finish_reason": None}]})
    try:
        decision = await copilot_tools.decide(req)
    except Exception as exc:                     # noqa: BLE001
        import traceback as _tb
        b.log(f"stream_copilot_tool 失败: {exc}\n{_tb.format_exc()}")
        yield sse(_sse_error(exc, "tool_shim_error"))
        yield sse("[DONE]")
        return
    calls = decision.get("tool_calls") or None
    if calls:
        for i, call in enumerate(calls):
            call["index"] = i
        yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
                   "model": req.model,
                   "choices": [{"index": 0, "delta": {"tool_calls": calls},
                                "finish_reason": None}]})
        yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
                   "model": req.model,
                   "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
    else:
        content = str(decision.get("content") or "")
        for i in range(0, len(content), 200):
            yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
                       "model": req.model,
                       "choices": [{"index": 0, "delta": {"content": content[i:i + 200]},
                                    "finish_reason": None}]})
        yield sse({"id": rid, "object": "chat.completion.chunk", "created": created,
                   "model": req.model,
                   "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
    yield sse("[DONE]")


@router.post("/v1/chat/completions")
async def chat(req: a.Request):
    # Validate before creating StreamingResponse, so an invalid model returns HTTP 400.
    req.model = b.normalize_model(req.model)
    pm = b.providers_mod.split_provider_model(req.model)
    if pm and pm[0] in b.PROVIDERS:
        # API 提供商（OpenAI 兼容 HTTP API）：直接透传 messages
        p = b.PROVIDERS[pm[0]]
        messages = []
        for m in req.messages:
            item = {"role": m.role,
                    "content": b.message_text(m) if m.content is not None else None}
            if getattr(m, "tool_calls", None):
                item["tool_calls"] = m.tool_calls
            if getattr(m, "tool_call_id", None):
                item["tool_call_id"] = m.tool_call_id
            if getattr(m, "name", None):
                item["name"] = m.name
            messages.append(item)
        if req.stream:
            return StreamingResponse(
                stream_provider(p, pm[1], messages,
                                tools=getattr(req, "tools", None), tool_choice=getattr(req, "tool_choice", None)),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        try:
            result = await p.complete_message(pm[1], messages,
                                              tools=getattr(req, "tools", None), tool_choice=getattr(req, "tool_choice", None))
        except b.providers_mod.ProviderUnavailable as exc:
            raise HTTPException(503, str(exc))
        except b.providers_mod.ProviderError as exc:
            raise HTTPException(400, str(exc))
        content = str(result.get("content") or "")
        tool_calls = result.get("tool_calls") or None
        message = {"role": "assistant",
                   "content": content if (content or not tool_calls) else None}
        if tool_calls:
            message["tool_calls"] = tool_calls
        finish = result.get("finish_reason") or ("tool_calls" if tool_calls else "stop")
        return {"id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion",
                "created": int(time.time()), "model": req.model,
                "choices": [{"index": 0, "message": message,
                             "finish_reason": finish}]}
    # Copilot 网页模型没有原生 function calling：带 tools 且开关打开时，
    # 让模型按 JSON 路由并合成 OpenAI tool_calls。
    if getattr(req, "tools", None):
        from . import copilot_tools

        if copilot_tools.enabled():
            if req.stream:
                return StreamingResponse(
                    stream_copilot_tool(req),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            try:
                decision = await copilot_tools.decide(req)
            except b.CopilotBusy as exc:
                raise HTTPException(409, f"{exc}（稍后再试，或调大「Copilot 自动化窗口数」）")
            except Exception as exc:             # noqa: BLE001
                raise _map_agent_error(exc)
            return _tool_decision_payload(decision, req.model)
    prompts = [b.message_text(m).strip() for m in req.messages
               if m.role == "user" and b.message_text(m).strip()]
    if not prompts:
        raise HTTPException(400, "至少需要一条 user 消息")
    if req.stream:
        return StreamingResponse(
            stream_response(req, prompts[-1]),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    try:
        return await a.nonstream(req, prompts[-1])
    except b.CopilotBusy as exc:
        # 所有窗口都被占着：这是可重试的忙，不是服务端错误
        raise HTTPException(409, f"{exc}（可在设置里调大「Copilot 自动化窗口数」）") from exc
    except HTTPException:
        raise
    except Exception as e:
        await b.diagnostics("error")
        raise _map_agent_error(e) from e


@router.get("/ui", include_in_schema=False)
async def web_ui():
    # 目录形式提供服务：页面里 style.css / js/*.js 用相对路径引用，
    # 必须以 /ui/ 结尾的基地址解析，否则相对引用会落到站点根路径。
    return RedirectResponse("/ui/")


@router.get("/ui/", include_in_schema=False)
async def web_ui_index():
    # 目录形式提供服务：页面里 style.css / js/*.js 用相对路径引用，
    # 必须以 /ui/ 结尾的基地址解析，否则相对引用会落到站点根路径。
    # index.html 里的 {{VERSION}} 换成当前版本号：脚本 URL 随版本变化，
    # 否则浏览器 heuristic 缓存会长期持有旧 JS（实测：ESM 迁移后用户仍拿到
    # 旧的 app.js，/self-upgrade 与插件面板丢失）。
    html = (b.BASE / "webui" / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("{{VERSION}}", _APP_VERSION),
                        headers={"Cache-Control": "no-cache, must-revalidate"})


@router.get("/ui/{asset:path}", include_in_schema=False)
async def web_ui_asset(asset: str):
    # 静态资产白名单，禁止路径穿越（app.js 已退役，逻辑全在 js/*.js 里）
    # favicon 与托盘的 G 图标是同一个文件（webui/favicon.ico）
    # image-agent.html：Image Agent 独立页（Phase 1）——独立页面必须显式放行，
    # 否则新页面会被 404（Phase 1 复查发现的阻断缺陷，已加回归测试钉住）。
    if asset in ("boot.js", "i18n.js", "favicon.ico", "image-agent.html"):
        return FileResponse(b.BASE / "webui" / asset, headers={"Cache-Control": "no-cache, must-revalidate"})
    # ES 模块 / 共享状态 / 拆分后的样式 / vendor 库：只允许 <目录>/<名字>.(js|css|png|webp|svg)，
    # 不许 ".."、不许子目录再嵌套（main.js 与 css/tokens.css 这类一层路径）
    if re.fullmatch(r"(?:js|css|img|vendor)/[0-9A-Za-z._-]+\.(?:js|css|png|webp|svg)", asset):
        return FileResponse(b.BASE / "webui" / asset, headers={"Cache-Control": "no-cache, must-revalidate"})
    raise HTTPException(404, "Not Found")


@router.get("/v1/search")
async def search_messages(q: str = "", limit: int = 30):
    """跨会话搜索对话内容（WebUI 侧栏的"全局搜索"）。

    只搜 messages.content（对话正文）；标题过滤由前端本地做，因此这里不重复。
    返回命中消息 + 其会话的标题/状态，供点开跳转。
    """
    keyword = (q or "").strip()
    if len(keyword) < 1:
        raise HTTPException(400, "搜索词不能为空")
    hits = b.AGENT_SESSIONS.search_messages(keyword, limit=max(1, min(int(limit), 100)))
    return {"query": keyword, "count": len(hits), "results": hits}


@router.post("/v1/restart")
async def restart_service():
    """重启本服务（WebUI「重启服务」菜单）。

    与停机同样的安全模型：**先返回响应、再延迟触发**（直接在这里退会让前端拿到
    "连接被重置"，看起来像失败）。流程是优雅退出 → 由 start.py 在 `server.run()`
    返回后 `os.execv` 就地重启，所以端口不会出现竞争窗口。

    正在运行的任务会中断（状态都在 SQLite 里）；开了 `agent.auto_resume` 的会
    在新进程启动后自动续跑。
    """
    if a.lifecycle.shutdown_pending() or a.lifecycle.restart_requested():
        return {"restarting": True, "already": True,
                "note": "停机/重启已在进行中", "note_code": "restart_pending"}
    a.lifecycle.schedule("restart", 0.4)
    return {"restarting": True,
            "note": "服务正在重启。正在运行的任务会中断（状态已落库）；"
                    "本页会在服务恢复后自动刷新。",
            "note_code": "restart_soon"}


@router.get("/v1/agent/spans")
async def list_spans(limit: int = 200, session_id: str | None = None):
    """最近的操作 span（JSONL 尾部）：回合/工具调用，字段对齐 OTel GenAI 语义约定。"""
    items = b.SPANS.tail(limit=limit)
    if session_id:
        items = [x for x in items
                 if (x.get("attributes") or {}).get("gantry.session_id") == session_id]
    return {"count": len(items), "enabled": b.SPANS.enabled, "path": str(b.SPANS.path),
            "items": items}


@router.get("/v1/agent/tools")
async def agent_tools():
    return {"workspace": str(b.AGENT_TOOLS.root), "tools": b.AGENT_TOOLS.descriptions()}


def _map_agent_error(exc: Exception) -> Exception:
    """把桥接层异常映射为合适的 HTTP 状态码，而不是一律 500。"""
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, b.CopilotServiceUnavailable):
        return HTTPException(503, f"Copilot 服务暂时不可用: {exc}")
    if isinstance(exc, b.CopilotConversationFull):
        return HTTPException(409, f"Copilot 对话达到长度上限: {exc}")
    if isinstance(exc, b.CopilotBusy):
        # 窗口全忙：可重试的忙，不是 500
        return HTTPException(409, f"{exc}（可在设置里调大「Copilot 自动化窗口数」）")
    if isinstance(exc, TimeoutError):
        return HTTPException(504, f"等待 Copilot 回答超时: {exc}")
    return HTTPException(500, str(exc))


def _sse_error(exc: Exception, kind: str) -> dict:
    """SSE 错误帧：经 _map_agent_error 归类，客户端只拿到类别 + 截断摘要。

    完整堆栈/本地路径留在服务端日志（b.log），不回传给调用方。
    """
    mapped = _map_agent_error(exc)
    detail = getattr(mapped, "detail", None) or str(exc)
    return {"error": {"message": _client_error_summary(detail),
                      "type": kind,
                      "status": getattr(mapped, "status_code", 500)}}


@router.post("/v1/agent/completions")
async def agent_completions(req: a.AgentRequest, request: HttpRequest = None):
    prompt_lang.set_request_lang(request.headers.get(a._LANG_HEADER) if request is not None else None)
    # @文件引用展开：新任务也可以 @工作区里的文件（内容随消息一起发）。
    try:
        from .atrefs import expand_at_mentions
        from pathlib import Path as _Path
        _root = _Path(str(req.workspace or b.AGENT_TOOLS.root or (b.BASE / "workspace"))).resolve()
        for _m in (req.messages or []):
            _txt = b.message_text(_m)
            if _m.role == "user" and "@" in _txt:
                _expanded, _refs = expand_at_mentions(_txt, _root)
                if _refs:
                    _m.content = _expanded
    except Exception as _e:
        b.log(f"@ 引用展开失败（忽略）: {_e}")
    if not req.agent_mode:
        # 普通对话模式：创建 Session 绑定 Copilot 会话，但不跑工具循环
        try:
            if req.stream:
                return StreamingResponse(
                    stream_plain_completions(req),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            return await b.plain_completions(req)
        except Exception as exc:
            raise _map_agent_error(exc)
    if req.stream:
        return StreamingResponse(stream_agent(req), media_type="text/event-stream")
    try:
        result, sid = await b.run_agent(req, attach_paths=b.save_image_attachments(req.attachments))
    except Exception as exc:
        raise _map_agent_error(exc)
    return {"id": "agent-" + uuid.uuid4().hex, "object": "chat.completion",
            "created": int(time.time()), "model": req.model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": result.content}, "finish_reason": "stop"}],
            "agent_steps": result.steps, "session_id": sid, "workspace": str(b.AGENT_TOOLS.root)}


# ── Power Automate maker 门户探测（复用共享 EdgeProfile 的租户 SSO）──
@router.post("/v1/power-automate/probe")
async def power_automate_probe():
    from . import power_automate_ui
    try:
        return await power_automate_ui.probe()
    except Exception as exc:
        import traceback
        # 完整堆栈只进服务端日志，客户端只拿异常类型 + 截断摘要（见 _client_error_summary）。
        b.log(f"/v1/power-automate/probe 异常:\n{traceback.format_exc()}")
        return {"ok": False,
                "error": f"{type(exc).__name__}: {_client_error_summary(str(exc))}"}


@router.post("/v1/power-automate/dom")
async def power_automate_dom():
    from . import power_automate_ui
    return await power_automate_ui.dom_snapshot()


@router.post("/v1/power-automate/login")
async def power_automate_login():
    from . import power_automate_ui
    return await power_automate_ui.login()


@router.post("/v1/power-automate/goto")
async def power_automate_goto(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.goto_path(str(payload.get("path") or "/"))


@router.post("/v1/power-automate/click")
async def power_automate_click(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.click_text(str(payload.get("text") or ""),
                                              role=str(payload.get("role") or ""),
                                              index=int(payload.get("index") or 0))


@router.post("/v1/power-automate/fill")
async def power_automate_fill(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.fill_text(
        str(payload.get("label") or ""),
        str(payload.get("value") or ""),
        index=int(payload.get("index") or 0))


@router.post("/v1/power-automate/press")
async def power_automate_press(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.press_key(str(payload.get("key") or ""))


@router.post("/v1/power-automate/import/open")
async def power_automate_import_open():
    from . import power_automate_ui
    return await power_automate_ui.import_open()


@router.post("/v1/power-automate/frames")
async def power_automate_frames():
    from . import power_automate_ui
    return await power_automate_ui.frames_debug()


@router.post("/v1/power-automate/select")
async def power_automate_select(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.select_option(
        label=str(payload.get("label") or ""),
        value=str(payload.get("value") or ""),
        index=int(payload.get("index") or 0))


@router.post("/v1/power-automate/select-connection")
async def power_automate_select_connection(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.select_connection(str(payload.get("label") or ""))


@router.post("/v1/power-automate/save-auth")
async def power_automate_save_auth():
    from . import power_automate_ui
    from . import bridge as _b
    if _b.ctx is None:
        return {"ok": False, "error": "浏览器未启动"}
    path = await power_automate_ui.save_auth_state(_b.ctx)
    return {"ok": bool(path), "path": path}


@router.post("/v1/power-automate/html")
async def power_automate_html(payload: dict):
    from . import power_automate_ui
    return await power_automate_ui.html_snippet(
        str(payload.get("needle") or ""),
        radius=int(payload.get("radius") or 1500))


@router.post("/v1/power-automate/import/run")
async def power_automate_import_run(payload: dict):
    from pathlib import Path as _Path
    from . import power_automate_ui
    raw = str(payload.get("zip") or "")
    if not raw:
        raise HTTPException(400, "缺少 zip")
    # 强制限制在会话工作区内（resolve 后 relative_to 校验）：越界一律 400，
    # 防止用 ../../ 读到工作区外的任意 zip。
    root = _Path(str(b.AGENT_TOOLS.root)).resolve()
    target = _Path(raw)
    if not target.is_absolute():
        target = root / target
    target = target.resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(400, "zip 路径必须位于会话工作区内")
    return await power_automate_ui.import_run(str(target),
                                              dry_run=bool(payload.get("dry_run", True)))

