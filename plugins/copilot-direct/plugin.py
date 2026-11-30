# -*- coding: utf-8 -*-
"""copilot-direct 插件：Copilot 直连通道（token + SignalR WebSocket，聊天不开浏览器）。

**与浏览器通道的关系**：Gantry 默认走自动化浏览器驱动 Copilot 网页（DOM 自动化），
功能全但重；本插件走另一条路——登录时抓 chat token，之后聊天直接对
substrate.office.com 的 SignalR hub 说话（协议移植自 sums001/Windows-Copilot-API，
MIT），**不开浏览器、延迟更低**，适合普通对话与不依赖网页 UI 能力的 Agent 任务。

**限制**（诚实清单，选通道前看一眼）：
- 协议是**未公开私有协议**，微软改动即失效——失效时回退浏览器通道；
- 无角色/系统通道：OpenAI messages 拍平成一条用户消息（历史每回合重发）；
- 没有网页 UI 的独有功能（copilot_file 生成、附件上传、视觉、模型菜单）；
- 单账号串行：并发回合排队（Copilot 的 socket 不容忍同进程并发会话）；
- 依赖 curl_cffi（Chrome TLS 指纹）：`pip install curl_cffi`；
- 面向**个人版 copilot.com**（MSA 账号）；企业版 copilot.cloud.microsoft 请用
  浏览器通道。

**接入方式**：本插件在 Gantry 自己的 API 下挂一个 OpenAI 兼容端点
（`/v1/plugins/copilot-direct/api/chat/completions`），再把它注册成提供商
`cpdirect`——模型 ID `cpdirect/copilot`，和任何 API 提供商一样选用。
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent


def _load_sibling(name: str):
    """兄弟模块解析（image-agent 同款）：插件加载器按文件路径加载非包环境，
    用命名空间名（cbp_plugin_copilot_direct_*）避免与其它插件同名模块撞车。"""
    import importlib.util
    import sys
    mod_name = f"cbp_plugin_copilot_direct_{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, _HERE / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"copilot-direct 插件缺文件：{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


login_mod = _load_sibling("login")
sess = _load_sibling("session")
shim = _load_sibling("shim")
transport = _load_sibling("transport")

DEFAULTS = {
    "provider": "cpdirect",
    "models": ["copilot"],
    "timeout_seconds": 600,       # 单回合总超时（Think 类回答可能很长）
    "idle_timeout_seconds": 90,   # 相邻增量之间的静默上限
    "channel": "msedge",          # 登录用的浏览器通道；空串 = bundled chromium
    "proxy": "",                  # http(s)/socks 代理（token 续期与聊天 socket 共用）
    "self_port": 0,               # OpenAI 端点端口；0 = 读 config.json 的 server.port
}

_ROOT = Path(__file__).resolve().parent.parent.parent

# 最近一次真实调用的状态（面板展示 + 排障）
_LAST: dict[str, Any] = {"at": 0.0, "ok": False, "latency_ms": 0, "error": ""}
# 登录线程状态：None=未在登录，否则 {"started":ts, "events":[...], "error":""}
_LOGIN: dict[str, Any] | None = None
_TURN_LOCK: asyncio.Lock | None = None
_CTX: Any = None


def _cfg(ctx: Any) -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    raw = getattr(ctx, "config", None)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if v not in (None, "", []):
                cfg[k] = v
    return cfg


def _server_port(cfg: dict[str, Any]) -> int:
    """Gantry 自身端口：插件配置可覆盖，默认镜像 start.py 的优先级——
    GANTRY_PORT/CBP_PORT 环境变量 > config.json server.port > 8765。
    （serve --port N 走 GANTRY_PORT：旧实现只读 config，provider base_url
    会指错端口，每回合连接拒绝——审核 2026-11-30。）"""
    if int(cfg.get("self_port") or 0) > 0:
        return int(cfg["self_port"])
    try:
        from gantry.brand import env
        env_port = env("PORT")
        if env_port:
            return int(env_port)
    except Exception:                          # noqa: BLE001
        pass
    try:
        conf = json.loads((_ROOT / "config.json").read_text(encoding="utf-8"))
        return int((conf.get("server") or {}).get("port") or 8765)
    except Exception:                          # noqa: BLE001
        return 8765


def _api_token() -> str:
    """服务若配了 api_token，自调 OpenAI 端点也得带（/v1/* 全部鉴权）。"""
    import os
    tok = os.environ.get("GANTRY_API_TOKEN") or os.environ.get("CBP_API_TOKEN") or ""
    if tok:
        return tok
    try:
        conf = json.loads((_ROOT / "config.json").read_text(encoding="utf-8"))
        return str(conf.get("api_token") or "")
    except Exception:                          # noqa: BLE001
        return ""


def _self_base_url(cfg: dict[str, Any]) -> str:
    return f"http://127.0.0.1:{_server_port(cfg)}/v1/plugins/copilot-direct/api"


def _register(ctx: Any, cfg: dict[str, Any]) -> None:
    ctx.register_provider(str(cfg["provider"]), {
        "base_url": _self_base_url(cfg),
        "api_key": _api_token() or "unused",
        "models": [str(m) for m in cfg["models"]],
        "api": "openai",
        "timeout_seconds": int(cfg["timeout_seconds"]),
        "description": "Copilot 直连（token + WebSocket，不开浏览器；插件 copilot-direct）",
    })


# ── 聊天回合 ────────────────────────────────────────────────────
def _run_turn(prompt: str, cfg: dict[str, Any]) -> tuple[str, int]:
    """同步执行一回合（线程里跑）：token 被拒则强制续期重试一次。
    返回 (回答文本, 耗时 ms)；失败抛 transport/session 的异常。"""
    proxy = str(cfg.get("proxy") or "") or None
    t0 = time.monotonic()
    auth = sess.ensure_auth(proxy=proxy)
    for attempt in range(2):
        try:
            parts: list[str] = []
            for piece in transport.chat_turn(
                    prompt, auth["access_token"], auth["oid"], proxy=proxy,
                    timeout=int(cfg["timeout_seconds"]),
                    idle_timeout=int(cfg["idle_timeout_seconds"])):
                parts.append(piece)
            return "".join(parts), int((time.monotonic() - t0) * 1000)
        except transport.AuthExpired:
            if attempt:
                raise
            # 服务端拒了 token：强制续期（缓存哪怕还"新鲜"也重换）再试一次
            auth = sess.ensure_auth(proxy=proxy, force=True)
    raise transport.TransportError("未知错误")  # pragma: no cover


def _run_turn_stream(prompt: str, cfg: dict[str, Any], put) -> None:
    """流式变体（线程里跑）：每个增量回调 put(text)。"""
    proxy = str(cfg.get("proxy") or "") or None
    auth = sess.ensure_auth(proxy=proxy)
    for attempt in range(2):
        produced = False
        try:
            for piece in transport.chat_turn(
                    prompt, auth["access_token"], auth["oid"], proxy=proxy,
                    timeout=int(cfg["timeout_seconds"]),
                    idle_timeout=int(cfg["idle_timeout_seconds"])):
                produced = True
                put(piece)
            return
        except transport.AuthExpired:
            if attempt or produced:
                raise
            auth = sess.ensure_auth(proxy=proxy, force=True)


def _err_status(exc: Exception) -> tuple[int, str, str]:
    """异常 → (HTTP 状态码, OpenAI error.type, 用户可读消息)。"""
    if isinstance(exc, sess.DependencyMissing):
        return 500, "dependency_missing", str(exc)
    if isinstance(exc, sess.AuthRequired):
        return 401, "auth_required", str(exc)
    if isinstance(exc, transport.AuthExpired):
        return 401, "auth_expired", f"登录态被服务端拒绝且续期失败：{transport.redact(str(exc))}；请到插件面板重新登录"
    if isinstance(exc, transport.ClearanceRequired):
        return 429, "clearance_required", transport.redact(str(exc))
    if isinstance(exc, transport.TransportError):
        return 502, "upstream_error", transport.redact(str(exc))
    return 500, "internal_error", f"{type(exc).__name__}: {transport.redact(str(exc))}"


def _record(ok: bool, latency_ms: int, error: str = "") -> None:
    _LAST.update({"at": time.time(), "ok": ok, "latency_ms": latency_ms,
                  "error": transport.redact(error)})


async def _api_chat(request):
    """OpenAI 兼容 POST chat/completions（非流式 + SSE 流式）。"""
    global _TURN_LOCK
    from fastapi.responses import JSONResponse, StreamingResponse

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(shim.openai_error("请求体必须是 JSON", "invalid_request"),
                            status_code=400)
    model = str(body.get("model") or "copilot")
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return JSONResponse(shim.openai_error("messages 不能为空", "invalid_request"),
                            status_code=400)
    prompt = shim.flatten_messages(messages).strip()
    if not prompt:
        return JSONResponse(shim.openai_error("messages 里没有文本内容", "invalid_request"),
                            status_code=400)
    want_stream = bool(body.get("stream"))
    cfg = _cfg(_CTX)

    if _TURN_LOCK is None:
        _TURN_LOCK = asyncio.Lock()
    if not want_stream:
        # 单账号串行：Copilot 的 chat socket 不容忍同进程并发会话（WCA 实测 8 并发 502）
        async with _TURN_LOCK:
            try:
                text, ms = await asyncio.to_thread(_run_turn, prompt, cfg)
            except Exception as exc:                 # noqa: BLE001
                code, etype, msg = _err_status(exc)
                _record(False, 0, msg)
                return JSONResponse(shim.openai_error(msg, etype), status_code=code)
            _record(True, ms)
            return shim.openai_response(model, text)

    # ── SSE：线程推增量进队列，async 生成器转发 ──
    async def gen():
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()

        # 串行锁必须罩住**整个流式生命周期**（worker 启动到 socket 关闭），
        # 不能在外层 async with 里拿——那会在返回 StreamingResponse 时就释放，
        # 两个 stream 请求会同时开两个 chat socket（审核 2026-11-30）。
        await _TURN_LOCK.acquire()
        released = False

        def release():
            nonlocal released
            if not released:
                released = True
                loop.call_soon_threadsafe(_TURN_LOCK.release)

        def worker():
            t0 = time.monotonic()
            try:
                _run_turn_stream(prompt, cfg,
                                 lambda p: loop.call_soon_threadsafe(
                                     q.put_nowait, ("chunk", p)))
                _record(True, int((time.monotonic() - t0) * 1000))
                loop.call_soon_threadsafe(q.put_nowait, ("done", None))
            except Exception as exc:             # noqa: BLE001
                _record(False, 0, str(exc)[:300])
                loop.call_soon_threadsafe(q.put_nowait, ("err", exc))
            finally:
                release()

        threading.Thread(target=worker, daemon=True,
                         name="copilot-direct-turn").start()
        chunk_id = f"chatcmpl-cpdirect{int(time.time())}"
        yield shim.sse_chunk(model, content=None, chunk_id=chunk_id)
        while True:
            kind, val = await q.get()
            if kind == "chunk":
                yield shim.sse_chunk(model, content=val, chunk_id=chunk_id)
            elif kind == "err":
                # 流已开始，没法再改状态码：把错误作为正文尾巴交给调用方
                yield shim.sse_chunk(model, content=f"\n\n[直连通道错误] {val}",
                                     chunk_id=chunk_id)
                break
            else:
                break
        yield shim.sse_chunk(model, finish="stop", chunk_id=chunk_id)
        yield shim.SSE_DONE
        # 锁由 worker 完成（socket 真正关闭）时释放：客户端提前断开时 worker
        # 仍持有 socket，此时放锁会让下一回合与其并发——保持「排队」语义。

    return StreamingResponse(gen(), media_type="text/event-stream")


async def _api_models(_request=None):
    cfg = _cfg(_CTX)
    return {"object": "list",
            "data": [{"id": m, "object": "model", "created": 0, "owned_by": "copilot-direct"}
                     for m in cfg["models"]]}


# ── 登录 / 状态 ────────────────────────────────────────────────
async def _api_login(_request=None):
    """启动交互登录（弹可见浏览器窗口）；已在登录中返回 409。"""
    global _LOGIN
    from fastapi.responses import JSONResponse

    if _LOGIN and not _LOGIN.get("finished"):
        return JSONResponse({"ok": False, "error": "登录窗口已经打开，请在那个窗口里完成登录"},
                            status_code=409)
    cfg = _cfg(_CTX)
    state: dict[str, Any] = {"started": time.time(), "events": [], "finished": False,
                             "error": "", "ok": False}
    _LOGIN = state

    def worker():
        try:
            login_mod.capture_login(
                headless=False, channel=str(cfg.get("channel") or ""),
                proxy=str(cfg.get("proxy") or "") or None,
                on_event=lambda m: state["events"].append(m))
            state["ok"] = True
        except Exception as exc:                     # noqa: BLE001
            state["error"] = str(exc)[:400]
        finally:
            state["finished"] = True

    threading.Thread(target=worker, daemon=True, name="copilot-direct-login").start()
    return {"ok": True, "started": True,
            "hint": "浏览器窗口已打开：完成 Microsoft 登录后会自动关闭并保存 token"}


async def _api_logout(_request=None):
    sess.clear_token()
    return {"ok": True}


async def _api_refresh(_request=None):
    """强制用 refresh token 续期一次（不等自然过期）。"""
    from fastapi.responses import JSONResponse
    cfg = _cfg(_CTX)
    try:
        auth = await asyncio.to_thread(sess.ensure_auth,
                                       sess.TOKEN_FILE,
                                       str(cfg.get("proxy") or "") or None,
                                       sess.AUTH_MAX_AGE, True)
    except Exception as exc:                         # noqa: BLE001
        code, etype, msg = _err_status(exc)
        return JSONResponse(shim.openai_error(msg, etype), status_code=code)
    return {"ok": True, **{k: v for k, v in sess.status_snapshot().items()},
            "expires_at": auth.get("expires_at")}


async def _status(_request=None):
    cfg = _cfg(_CTX)
    try:
        import curl_cffi  # noqa: F401
        dep_ok, dep_error = True, ""
    except ImportError:
        dep_ok, dep_error = False, sess.DEP_HINT
    auth = sess.status_snapshot()
    ready = bool(dep_ok and auth.get("signed_in"))
    login_state = "idle"
    login_events: list[str] = []
    login_error = ""
    if _LOGIN:
        login_state = "finished" if _LOGIN.get("finished") else "running"
        login_events = list(_LOGIN.get("events") or [])[-10:]
        login_error = str(_LOGIN.get("error") or "")
        if _LOGIN.get("finished") and _LOGIN.get("ok"):
            auth = sess.status_snapshot()
    return {
        "provider": str(cfg["provider"]),
        "model_ids": [f"{cfg['provider']}/{m}" for m in cfg["models"]],
        "endpoint": _self_base_url(cfg),
        "dependency_ok": dep_ok,
        "dependency_error": dep_error,
        **auth,
        "ready": ready,
        "login_state": login_state,
        "login_events": login_events,
        "login_error": login_error,
        "last_call_ok": bool(_LAST.get("ok")),
        "last_call_latency_ms": _LAST.get("latency_ms") or 0,
        "last_call_error": _LAST.get("error") or "",
        "last_call_at": _LAST.get("at") or 0,
        "hint": ("" if ready else
                 dep_error or
                 "未登录：点下方「登录 Copilot」，在弹出的浏览器里完成 Microsoft 登录"),
        "channel_note": "直连通道面向个人版 copilot.com（MSA 账号）；"
                        "企业版 copilot.cloud.microsoft 请用浏览器通道",
    }


def setup(ctx: Any) -> None:
    global _CTX
    _CTX = ctx
    cfg = _cfg(ctx)
    _register(ctx, cfg)
    ctx.register_api("POST", "api/chat/completions", _api_chat)
    ctx.register_api("GET", "api/models", _api_models)
    ctx.register_api("GET", "api/status", _status)
    ctx.register_api("POST", "api/login", _api_login)
    ctx.register_api("POST", "api/logout", _api_logout)
    ctx.register_api("POST", "api/refresh", _api_refresh)
    ctx.register_panel({
        "id": "status",
        "title": "Copilot 直连（不开浏览器聊天）",
        "view": "kv",
        "api": {"method": "GET", "path": "api/status"},
        "hint": "登录一次后 token 自动续期；聊天走 WebSocket 不开浏览器",
        "actions": [
            {"id": "login", "label": "登录 Copilot", "method": "POST",
             "path": "api/login"},
            {"id": "refresh", "label": "立即续期 token", "method": "POST",
             "path": "api/refresh"},
            {"id": "logout", "label": "退出登录", "method": "POST",
             "path": "api/logout", "danger": True,
             "confirm": "清除已保存的 token？下次使用需要重新登录"},
        ],
    })
    ctx.log(f"copilot-direct 已注册提供商 {cfg['provider']}（{_self_base_url(cfg)}）")


def teardown(ctx: Any) -> None:
    ctx.log("copilot-direct 已卸载（token 保留在 data/copilot-direct/，可手动删除）")
