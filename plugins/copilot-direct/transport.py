# -*- coding: utf-8 -*-
"""transport.py — 纯 HTTP/WebSocket 的 Copilot 聊天驱动。

直接对 substrate.office.com 的 SignalR hub 说话（协议见 protocol.py），
传输用 curl_cffi（Chrome TLS 指纹）——不需要浏览器。浏览器只在登录/
重新签发 token 时用（login.py）。

本文件是同步阻塞实现（curl_cffi 是同步库），调用方负责放进线程
（asyncio.to_thread），别在事件循环里直接跑。
移植自 sums001/Windows-Copilot-API 的 copilot/driver.py（MIT）。
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from select import select
from typing import Iterator
from urllib.parse import quote, urlencode


def _mod(name: str):
    """兄弟模块解析（与 session.py 同款）：插件加载器按文件路径加载非包环境，
    用命名空间名避免与其它插件同名模块撞车。"""
    import importlib.util
    import sys
    mod_name = f"cbp_plugin_copilot_direct_{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    path = Path(__file__).resolve().parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"copilot-direct 插件缺文件：{path.name}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


protocol = _mod("protocol")
_session = _mod("session")
DEP_HINT = _session.DEP_HINT
DependencyMissing = _session.DependencyMissing

_CURL_SOCKET_BAD = -1   # libcurl 的"无活动 socket"哨兵


class ClearanceRequired(RuntimeError):
    """端点要求人机验证（challenge/captcha/turnstile）——签名回合今天不需要，
    真冒出来时给用户一句明白话而不是笼统失败。"""


class AuthExpired(RuntimeError):
    """socket 拒绝了 access token（过期/被吊销）——调用方应续期后重试。"""


class TransportError(RuntimeError):
    """其它传输层失败（网络、超时、异常回包）。"""


_TOKEN_IN_URL_RE = None


def redact(text: str) -> str:
    """抹掉错误串里的 access_token——token 在 WS URL query 里，curl 的连接
    错误串可能带出完整 URL（面板/日志/返回体都会看到这个错误文本）。"""
    global _TOKEN_IN_URL_RE
    import re
    if _TOKEN_IN_URL_RE is None:
        _TOKEN_IN_URL_RE = re.compile(r"(access_token=)[^&\s\"']+", re.I)
    try:
        return _TOKEN_IN_URL_RE.sub(r"\1[REDACTED]", str(text))
    except Exception:                          # noqa: BLE001
        return str(text)


def _curl_bits():
    try:
        from curl_cffi.const import CurlECode, CurlInfo
        from curl_cffi.curl import CurlError
        from curl_cffi.requests import CurlWsFlag, Session
    except ImportError as exc:
        raise DependencyMissing(DEP_HINT) from exc
    return CurlECode, CurlInfo, CurlError, CurlWsFlag, Session


def chat_turn(prompt: str, access_token: str, oid: str, *,
              tenant: str = protocol.MSA_TENANT, proxy: str | None = None,
              conversation_id: str | None = None, timeout: int = 600,
              idle_timeout: int = 90) -> Iterator[str]:
    """发起一回合聊天，流式产出回答文本增量（同步生成器，线程里跑）。

    conversation_id 为空即新会话（客户端自选 UUID）；目前没有角色通道，
    多轮上下文由调用方拼进 prompt（Gantry 的提供商通道本就每回合带历史）。
    """
    CurlECode, CurlInfo, CurlError, CurlWsFlag, Session = _curl_bits()

    start_of_session = conversation_id is None
    if start_of_session:
        conversation_id = str(uuid.uuid4())
    request_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())
    query = {
        "chatsessionid": request_id,
        "XRoutingParameterSessionKey": oid,
        "clientrequestid": request_id,
        "X-SessionId": session_id,
        "ConversationId": conversation_id,
        "access_token": access_token,
        "variants": protocol.VARIANTS,
        **protocol.HUB_PARAMS,
    }
    ws_url = (protocol.CHATHUB_URL.format(oid=oid, tenant=tenant)
              + "?" + urlencode(query, quote_via=quote, safe=","))

    with Session(timeout=timeout, proxy=proxy, impersonate="chrome",
                 headers={"Origin": "https://copilot.com"}) as sess:
        try:
            wss = sess.ws_connect(ws_url)
        except CurlError as exc:
            msg = str(exc)
            if "401" in msg or "403" in msg:
                raise AuthExpired(f"Copilot 拒绝了 access token：{redact(msg)}") from exc
            raise TransportError(f"聊天 socket 连接失败：{redact(msg)}") from exc
        wss.send(protocol.HANDSHAKE, CurlWsFlag.TEXT)
        wss.send(protocol.PING, CurlWsFlag.TEXT)
        wss.send(protocol.encode(
            protocol.chat_frame(prompt, request_id, session_id, start_of_session)),
            CurlWsFlag.TEXT)
        yield from _read_stream(wss, timeout, idle_timeout, CurlECode, CurlInfo, CurlError)


def _read_stream(wss, timeout: int, idle_timeout: int,
                 CurlECode, CurlInfo, CurlError) -> Iterator[str]:
    """消费 hub 记录直到回合完成，产出回答文本增量。

    idle_timeout 限制"等下一帧"的时长，socket 卡死时报错而不是干等到
    整体超时（一回合 Think 更久但相邻增量不该隔太久）。
    """
    parser = protocol.TurnParser()
    buffer = ""
    last_record = None
    overall_deadline = time.time() + timeout
    while not parser.done:
        idle_deadline = time.time() + idle_timeout
        try:
            chunk = _recv_frame(wss, min(overall_deadline, idle_deadline),
                                CurlECode, CurlInfo, CurlError)
        except Exception:
            break  # socket 关闭/出错 → 按流结束处理（已有文本就交付）
        if chunk is None:  # 超时仍无帧
            if time.time() >= overall_deadline:
                raise TransportError(f"Copilot 流超过 {timeout}s 总超时")
            raise TransportError(
                f"聊天 socket {idle_timeout}s 没有新数据；最后一条记录是 {last_record!r}")
        buffer += chunk.decode("utf-8", "replace")
        *complete, buffer = buffer.split(protocol.RECORD_SEPARATOR)
        for record in protocol.split_records(protocol.RECORD_SEPARATOR.join(complete)):
            last_record = record
            for text in parser.feed(record):
                yield text
            if parser.error:
                _raise_error(parser.error)
    if not parser.done and not parser.text:
        raise TransportError(f"回合结束但没有回答文本；最后一条记录：{last_record!r}")


def _raise_error(error) -> None:
    message = redact(str(error))
    lowered = message.lower()
    if any(w in lowered for w in ("challenge", "captcha", "turnstile")):
        raise ClearanceRequired(f"Copilot 要求人机验证：{message}")
    if any(w in lowered for w in ("unauthorized", "token", "authentication")):
        raise AuthExpired(f"Copilot 拒绝了 access token：{message}")
    raise TransportError(f"Copilot 返回错误：{message}")


def _recv_frame(wss, deadline: float, CurlECode, CurlInfo, CurlError):
    """阻塞等一个完整 WS 帧；过了 deadline 返回 None。

    curl_cffi 的 recv() 在 CURLE_AGAIN 上空转不返回，这里自己组碎片循环
    以便遵守截止时间（WCA 原实现同款规避）。
    """
    sock_fd = wss.curl.getinfo(CurlInfo.ACTIVESOCKET)
    if sock_fd == _CURL_SOCKET_BAD:
        raise ConnectionError("WebSocket 没有活动 socket")
    from curl_cffi.requests import CurlWsFlag
    chunks = []
    while True:
        try:
            chunk, frame = wss.recv_fragment()
            chunks.append(chunk)
            if frame.bytesleft == 0 and frame.flags & CurlWsFlag.CONT == 0:
                return b"".join(chunks)
        except CurlError as e:
            if e.code != CurlECode.AGAIN:
                raise
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            select([sock_fd], [], [], min(0.5, remaining))
