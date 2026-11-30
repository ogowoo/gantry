# -*- coding: utf-8 -*-
"""session.py — 直连通道的 token 存取与续期。

存储：``data/copilot-direct/token.json``（chat access token ~8h + refresh token
+ 账号 oid/anchor）。续期是纯 HTTP（refresh_token grant），浏览器只在首次登录
与 refresh token 也过期时才需要（见 login.py）。

依赖：curl_cffi（Chrome TLS 指纹——substrate/login 端点对指纹敏感，
plain httpx/urllib 有被拒风险，所以不做静默降级，缺依赖就给可行动报错）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path


def _mod(name: str):
    """兄弟模块解析：插件加载器按文件路径加载（非包），不能用相对导入；
    用命名空间名（cbp_plugin_copilot_direct_*）避免与其它插件的同名模块撞车
    （session/login 这种名字太容易撞）。测试环境把插件目录加进 sys.path 时
    也能按文件找到。"""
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

_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = _ROOT / "data" / "copilot-direct"
TOKEN_FILE = DATA_DIR / "token.json"
PROFILE_DIR = DATA_DIR / "profile"
# 登录页会话 cookie 快照（WCA issue #34：Chromium 关掉就丢 session cookie）
SESSION_COOKIES_FILE = DATA_DIR / "session_cookies.json"

# chat access token 活 ~8h，缓存只信任这么久
AUTH_MAX_AGE = 7 * 60 * 60
# 离 token 自身过期还差这么久就提前续
_EXPIRY_MARGIN = 5 * 60

DEP_HINT = ("缺少依赖 curl_cffi：pip install curl_cffi "
            "（直连 substrate.office.com 需要 Chrome TLS 指纹）")


class AuthRequired(RuntimeError):
    """没有可用登录态：需要用户走一次面板里的「登录 Copilot」。"""


class DependencyMissing(RuntimeError):
    """缺 curl_cffi（不给静默降级——指纹不对会被端点拒）。"""


def _require_curl_cffi():
    try:
        import curl_cffi  # noqa: F401
    except ImportError as exc:
        raise DependencyMissing(DEP_HINT) from exc


def load_token(path: Path = TOKEN_FILE) -> dict:
    """读缓存的 token；文件不存在/损坏都返回 {}。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_token(auth: dict, path: Path = TOKEN_FILE) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(auth, ensure_ascii=False, indent=2), encoding="utf-8")
    return auth


def clear_token(path: Path = TOKEN_FILE) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def token_fresh(auth: dict, max_age: int = AUTH_MAX_AGE, now: float | None = None) -> bool:
    """缓存 token 是否仍可信（未过自身过期点、且在最大信任年龄内）。"""
    now = time.time() if now is None else now
    return bool(
        auth.get("access_token") and auth.get("oid")
        and now < float(auth.get("expires_at", 0)) - _EXPIRY_MARGIN
        and now - float(auth.get("saved_at", 0)) < max_age
    )


def auth_from_token_response(body: dict, oid: str, anchor: str, stamp: float) -> dict:
    """把 OAuth token 端点响应整理成 token.json 的 dict。"""
    return {
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token"),
        "oid": oid,
        "anchor": anchor,
        "expires_at": stamp + int(body.get("expires_in", 3600)),
        "saved_at": stamp,
    }


def refresh_auth(auth: dict, proxy: str | None = None, *, post=None) -> dict | None:
    """用缓存的 refresh token 走纯 HTTP 续期。

    镜像 copilot.com 自家 MSAL broker 的请求。返回新 auth dict；refresh token
    缺失/过期/被吊销时返回 None。``post`` 可注入便于测试（默认 curl_cffi）。
    """
    if not auth.get("refresh_token"):
        return None
    data = {
        "client_id": protocol.CHAT_CLIENT_ID,
        "redirect_uri": protocol.CHAT_REDIRECT_URI,
        "scope": protocol.CHAT_SCOPE,
        "grant_type": "refresh_token",
        "refresh_token": auth["refresh_token"],
        "client_info": "1",
        "brk_client_id": protocol.BROKER_CLIENT_ID,
        "brk_redirect_uri": protocol.BROKER_REDIRECT_URI,
    }
    if auth.get("anchor"):
        data["X-AnchorMailbox"] = auth["anchor"]
    if post is None:
        def post(url, data, headers):
            _require_curl_cffi()
            from curl_cffi.requests import Session
            with Session(impersonate="chrome", proxy=proxy, timeout=30) as s:
                return s.post(url, data=data, headers=headers)
    try:
        resp = post(
            f"{protocol.TOKEN_URL}?brk_client_id={protocol.BROKER_CLIENT_ID}",
            data, {"Origin": protocol.TOKEN_ORIGIN})
        body = resp.json()
        status = resp.status_code
    except Exception:
        return None
    if status != 200 or "access_token" not in body:
        return None
    renewed = auth_from_token_response(body, auth["oid"], auth.get("anchor"), time.time())
    # 有的响应不签发新 refresh token：保留旧的
    renewed["refresh_token"] = renewed["refresh_token"] or auth["refresh_token"]
    return renewed


def ensure_auth(path: Path = TOKEN_FILE, proxy: str | None = None,
                max_age: int = AUTH_MAX_AGE, force: bool = False) -> dict:
    """返回可用的 auth：缓存新鲜直接用；不新鲜先续期；都不行就要求登录。"""
    cached = load_token(path)
    if not force and token_fresh(cached, max_age=max_age):
        return cached
    if cached.get("oid"):
        renewed = refresh_auth(cached, proxy=proxy)
        if renewed:
            return save_token(renewed, path)
    raise AuthRequired(
        "直连通道未登录或登录态已过期：打开「插件面板 → Copilot 直连」点「登录 Copilot」，"
        "在弹出的浏览器里完成 Microsoft 登录")


def status_snapshot(path: Path = TOKEN_FILE) -> dict:
    """面板用的登录态快照（不泄露 token 本体）。"""
    auth = load_token(path)
    if not auth.get("access_token"):
        return {"signed_in": False}
    now = time.time()
    oid = str(auth.get("oid") or "")
    masked = (oid[:4] + "…" + oid[-4:]) if len(oid) > 8 else oid
    return {
        "signed_in": True,
        "oid": masked,
        "fresh": token_fresh(auth),
        "expires_in_minutes": max(0, int((float(auth.get("expires_at", 0)) - now) / 60)),
        "has_refresh_token": bool(auth.get("refresh_token")),
        "saved_at": auth.get("saved_at"),
    }
