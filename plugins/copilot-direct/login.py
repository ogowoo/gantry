# -*- coding: utf-8 -*-
"""login.py — 浏览器登录与 chat token 捕获（本插件唯一用浏览器的地方）。

copilot.com 登录后，它的 MSAL 客户端会向 token 端点请求 chat token（scope
substrate.office.com/sydney）；我们监听那个响应，拿到 access token +
refresh token + 账号 id（X-AnchorMailbox 表单字段）。之后续期走纯 HTTP
（session.py），浏览器只在 refresh token 也过期时再来一次。

实现要点（移植自 sums001/Windows-Copilot-API 的 copilot/browser.py，MIT）：
- 持久化 Chromium/Edge profile（登录态跨重启）；
- 页面若持有仍有效的缓存 token 就不发 token 请求——等 8 秒没动静就清掉
  localStorage 里那条缓存再 reload，逼 MSAL 走网络重新兑换；
- OH.SID 等会话 cookie 会被 Chromium 在关闭时丢掉（WCA issue #34），
  所以快照到磁盘、下次启动恢复。

Playwright 同步 API 必须在独立线程里跑（Gantry 主循环是 asyncio）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _mod(name: str):
    """兄弟模块解析（与 session.py 同款）：插件加载器按文件路径加载非包环境。"""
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


sess = _mod("session")

NEW_CHAT_URL = "https://copilot.com/chat"
_LOGIN_HOSTS = ("login.microsoftonline.com", "login.live.com")

# 丢掉页面缓存的 chat access token，逼 MSAL 走网络重换（key 名是明文）
_DROP_CHAT_TOKEN_JS = """
() => {
  let n = 0;
  for (const k of Object.keys(localStorage)) {
    if (k.indexOf('|accesstoken|') !== -1 && k.indexOf('substrate.office.com/sydney') !== -1) {
      localStorage.removeItem(k); n++;
    }
  }
  return n;
}
"""

_SSO_GRACE = 10   # /login 跳转可能弹回 SSO，给这么多秒


class LoginError(RuntimeError):
    """登录流程本身失败（浏览器起不来、超时未捕获、用户关窗）。"""


def _launch(playwright, profile_dir: Path, headless: bool, channel: str,
            proxy: str | None):
    """起持久化上下文；channel 优先 Edge（Gantry 本就依赖系统 Edge），
    失败回退 bundled Chromium（提示 playwright install chromium）。"""
    kwargs = dict(
        headless=headless,
        args=["--disable-blink-features=AutomationControlled"],
        ignore_default_args=["--enable-automation"],
    )
    if proxy:
        u = urlparse(proxy)
        server = f"{u.scheme}://{u.hostname}:{u.port}" if u.port else f"{u.scheme}://{u.hostname}"
        kwargs["proxy"] = {"server": server,
                           **({"username": u.username} if u.username else {}),
                           **({"password": u.password} if u.password else {})}
    if channel:
        try:
            return playwright.chromium.launch_persistent_context(
                str(profile_dir), channel=channel, **kwargs)
        except Exception:
            pass  # 回退到 bundled chromium
    try:
        return playwright.chromium.launch_persistent_context(str(profile_dir), **kwargs)
    except Exception as exc:
        raise LoginError(
            f"浏览器启动失败：{exc}（没有系统 Edge 时需要 "
            "playwright install chromium）") from exc


def capture_login(*, headless: bool, channel: str = "msedge",
                  proxy: str | None = None, timeout: int = 300,
                  token_path: Path = sess.TOKEN_FILE,
                  profile_dir: Path = sess.PROFILE_DIR,
                  on_event=None) -> dict:
    """跑一轮登录/捕获，返回保存后的 auth dict；失败抛 LoginError。

    headless=False 弹可见窗口等用户登录；headless=True 用于已登录 profile
    的静默重签（refresh token 过期后的兜底）。
    """
    from playwright.sync_api import Error as PlaywrightError, sync_playwright

    events: list[str] = []

    def log(msg: str) -> None:
        events.append(msg)
        if on_event:
            try:
                on_event(msg)
            except Exception:
                pass

    captured: dict = {}

    def on_response(response) -> None:
        try:
            if "/oauth2/v2.0/token" not in response.url or response.status != 200:
                return
            form = parse_qs(response.request.post_data or "")
            if "substrate.office.com/sydney" not in (form.get("scope") or [""])[0]:
                return
            body = response.json()
            anchor = (form.get("X-AnchorMailbox") or [None])[0]  # "Oid:<oid>@<tenant>"
            if not anchor or "access_token" not in body:
                return
            oid = anchor.split(":", 1)[-1].split("@", 1)[0]
            captured.update(sess.auth_from_token_response(body, oid, anchor, time.time()))
        except Exception:
            pass  # 无关/读不了的响应

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    cookies_file = sess.SESSION_COOKIES_FILE

    pw = sync_playwright().start()
    context = None
    try:
        context = _launch(pw, profile_dir, headless, channel, proxy)
        # 恢复会话 cookie（Chromium 关闭时会丢 session cookie）
        try:
            cookies = json.loads(cookies_file.read_text(encoding="utf-8"))
            if isinstance(cookies, list) and cookies:
                context.add_cookies(cookies)
        except (OSError, ValueError):
            pass
        page = context.pages[0] if context.pages else context.new_page()
        page.set_default_timeout(60_000)
        page.on("response", on_response)

        log(f"打开 {NEW_CHAT_URL}（{'无头' if headless else '可见'}窗口）")
        try:
            page.goto(NEW_CHAT_URL, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            raise LoginError(f"打不开 copilot.com：{exc}") from exc

        deadline = time.time() + timeout
        nudge_at = time.time() + 8
        nudged = False
        on_login_since: float | None = None
        while time.time() < deadline and not captured:
            try:
                if page.is_closed():
                    break
                url = urlparse(page.url)
                on_login = (url.hostname in _LOGIN_HOSTS
                            or ((url.hostname or "").endswith("copilot.com")
                                and url.path.startswith("/login")))
                if on_login:
                    on_login_since = on_login_since or time.time()
                    if headless and time.time() - on_login_since > _SSO_GRACE:
                        break  # 无头模式等不到人工登录
                    nudge_at = time.time() + 8
                else:
                    on_login_since = None
                    if not nudged and time.time() >= nudge_at:
                        nudged = True
                        try:
                            if page.evaluate(_DROP_CHAT_TOKEN_JS):
                                log("已清缓存 token，reload 逼 MSAL 重新兑换")
                                page.reload(wait_until="domcontentloaded")
                        except PlaywrightError:
                            pass
                page.wait_for_timeout(500)
            except PlaywrightError:
                break

        if not captured:
            raise LoginError(
                "没有捕获到 chat token（窗口被关闭、超时或未完成登录）；"
                "请重试「登录 Copilot」并在浏览器里完成 Microsoft 登录")
        log("已捕获 chat token")
        return sess.save_token(captured, token_path)
    finally:
        if context is not None:
            try:
                cookies = [c for c in context.cookies() if c.get("expires", -1) == -1]
                cookies_file.write_text(json.dumps(cookies), encoding="utf-8")
            except Exception:
                pass
            try:
                context.close()
            except Exception:
                pass
        try:
            pw.stop()
        except Exception:
            pass
