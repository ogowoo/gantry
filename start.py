"""服务入口：启动 uvicorn（+ 系统托盘），并支持 WebUI 的「终止服务 / 重启服务」。

## 两种跑法

```
python start.py                 # 默认：**派生后台进程**（相当于 pythonw）后立刻返回
                                #   → 终端可以关掉，托盘图标常驻，日志写 data/logs/gantry.log
python start.py --foreground    # 前台：日志同时打在终端（Ctrl+C 结束），托盘也起
```

后台模式不需要先跑 `scripts/login.py`：托盘菜单里的「启动自动化浏览器」会按需拉起
浏览器（命中服务的 `/v1/agent/browser`），登录态沿用 `EdgeProfile`。

其它开关：`--no-tray`（不起托盘，适合服务/CI）、`--detach` / `--no-detach`（强制是否派生）、
`--tray-selftest`（只建一下图标就退，验证 Win32 可用）、`--print-menu`（打印托盘菜单）。

## 重启语义

先走 uvicorn 优雅停机（关连接、lifespan 收尾、落库），随后 `gantry.lifecycle.exec_restart()`
用**同一解释器**重新执行本脚本。放在 `server.run()` 返回**之后**做，是为了让监听端口先释放
——重启不是"再起一个进程去抢端口"。

Windows 注意：`os.execv` 是"新建进程再退旧的"，新进程有**新 PID**（POSIX 才是原地替换）。
因此慢机器上仍可能撞端口，这里加了绑定重试兜底。
"""
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent
# 从任意 cwd 启动都要能 `import app` / `gantry`（重启时 exec 保留 cwd，
# 用 `gantry serve` 或快捷方式启动时 cwd 未必是项目根）。
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

_CFG_PATH = BASE / "config.json"


# 系统 Temp 拒写（EPERM）时改指 data 下的 tmp——详见 gantry/temphard.py 模块 docstring。
# 必须在起 Playwright/任何写 Temp 的依赖之前完成，所以放模块顶层。
from gantry.temphard import ensure_writable_temp as _ensure_writable_temp

_redirected_tmp = _ensure_writable_temp(BASE)
if _redirected_tmp is not None:
    print(f"[gantry] 系统 Temp 不可写，已改指 {_redirected_tmp}")
if not _CFG_PATH.is_file():
    print("[gantry] 缺少 config.json。先运行：python install.py\n"
          "         （install.py 会自动从 config.example.json 生成）", file=sys.stderr)
    raise SystemExit(1)
CFG: dict = {}
try:
    CFG = json.loads(_CFG_PATH.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"[gantry] config.json 读取失败：{exc}\n"
          "         请检查 JSON 格式，或重新从 config.example.json 复制一份。",
          file=sys.stderr)
    raise SystemExit(1)
SERVER = CFG.get("server", {})
BIND_RETRIES = 6          # 绑定失败重试次数（合计约 6 × 0.8s ≈ 5s 窗口）
BIND_RETRY_DELAY = 0.8
DEFAULT_PORT = 8765


def _port() -> int:
    """端口优先级：环境变量（`gantry serve --port` / 容器）> config.json > 8765。"""
    try:
        from gantry.brand import env as _env

        raw = (_env("PORT") or "").strip()
    except Exception:                       # noqa: BLE001
        raw = (os.environ.get("GANTRY_PORT") or "").strip()
    try:
        return int(raw) if raw else int(SERVER.get("port", DEFAULT_PORT))
    except ValueError:
        return int(SERVER.get("port", DEFAULT_PORT))


def _t(lang: str, key: str, **kw: Any) -> str:
    """按语言取文案，缺 key 回落到 zh，再缺回落到 key 本身。"""
    template = TEXT.get(lang, TEXT["zh"]).get(key) or TEXT["zh"].get(key) or key
    try:
        return template.format(**kw)
    except Exception:                                # noqa: BLE001
        return template


def _write_token_file(path: Path, token: str) -> None:
    """写 data/api_token（原子：先写 .tmp 再 replace，避免读到写一半的内容）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(token + "\n", encoding="utf-8")
    tmp.replace(path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _config_token_effective(raw) -> str:
    """config.json `api_token` 的生效实值；配了但解析不出实值时返回 ""。

    字面量直接用；${VAR} 占位符只有**全部**能解析出非空实值才算"已配置"
    （AUD-P0-03：未解析占位符等于公开常量，必须走生成）。"""
    raw = str(raw or "").strip()
    if not raw:
        return ""
    if "${" not in raw:
        return raw
    names = re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", raw)
    if not names or not all(os.environ.get(n, "").strip() for n in names):
        return ""
    from gantry import envfile as _envfile
    return str(_envfile.resolve_placeholders(raw)).strip()


def ensure_api_token() -> None:
    """回环服务也默认生成 token：本机其它进程/用户不能裸调 /v1/*。

    优先级：config.json 的 api_token 实值（字面量或 ${VAR} 能解析）> data/api_token
    （缺失则生成）。**无论哪条路径**，最终生效的 token 都写进 GANTRY_API_TOKEN
    环境变量，并且 data/api_token 始终与它一致——托盘、CLI、WebUI 都以这两处为
    凭据来源，缺一就会有人拿错 token（实测：托盘「停止服务并退出」被 401 拒绝后
    静默退出，服务还活着）。
    """
    if str(SERVER.get("host", "127.0.0.1")) not in ("127.0.0.1", "localhost", "::1"):
        return
    # 先按 bridge 相同语义加载 .env（已存在的环境变量优先，重复加载幂等），
    # 占位符解析与 api.py 的 b.CFG 保持一致。
    from gantry import envfile as _envfile
    _envfile.load_env_file(BASE / ".env")
    effective = _config_token_effective(CFG.get("api_token"))
    token_file = BASE / "data" / "api_token"
    try:
        existing = token_file.read_text(encoding="utf-8").strip() if token_file.is_file() else ""
    except OSError:
        existing = ""
    lang = _detect_lang()
    if effective:
        # 配置给了实值：尊重配置，但要把文件同步过去。托盘/CLI 只认环境变量和
        # data/api_token，文件缺失或过期会让它们拿错凭据（401）。
        if existing != effective:
            try:
                _write_token_file(token_file, effective)
            except OSError as exc:
                import logging
                logging.getLogger("gantry.start").warning(
                    "写入 %s 失败（本次用内存中的 token）：%s", token_file, exc)
            else:
                if existing:
                    import logging
                    logging.getLogger("gantry.start").info(
                        "api_token 与 config.json 不一致，已按配置同步 %s", token_file)
                else:
                    msg = {
                        "zh": f"[gantry] 已按 config.json 写入 API token：{token_file}",
                        "tw": f"[gantry] 已按 config.json 寫入 API token：{token_file}",
                        "en": f"[gantry] API token written from config.json: {token_file}",
                    }
                    print(msg.get(lang, msg["zh"]))
        os.environ["GANTRY_API_TOKEN"] = effective
        return
    if existing:
        os.environ["GANTRY_API_TOKEN"] = existing
        return
    token = secrets.token_urlsafe(32)
    try:
        _write_token_file(token_file, token)
    except OSError as exc:
        import logging
        logging.getLogger("gantry.start").error(
            "生成 API token 写入失败（本次仅内存生效）：%s", exc)
    else:
        msg = {
            "zh": f"[gantry] 已生成 API token：{token_file}（WebUI 会提示输入，CLI 自动读取）",
            "tw": f"[gantry] 已產生 API token：{token_file}（WebUI 會提示輸入，CLI 自動讀取）",
            "en": f"[gantry] API token generated: {token_file} (WebUI will prompt, CLI reads automatically)",
        }
        print(msg.get(lang, msg["zh"]))
    os.environ["GANTRY_API_TOKEN"] = token


def _loopback_sockets(port: int):
    """预建回环监听 socket：IPv4 127.0.0.1 + IPv6 ::1（都只限本机）。

    为什么需要 ::1：localhost 在 Windows 上优先解析 ::1；服务只绑 IPv4 时，
    ::1 的 RST 在本机实测要 ~2 秒才返回（防火墙/IPv6 栈延迟拒绝），浏览器
    每个新 TCP 连接都先白付这 2 秒——53 个资源的页面累积成"每次约 1 分钟"。
    双栈监听后 ::1 直连毫秒级。仅当 host 配置为回环时启用；绑定失败（无 IPv6
    协议栈的环境）静默退回仅 IPv4。
    """
    import socket

    host = str(SERVER.get("host", "127.0.0.1"))
    if host not in ("127.0.0.1", "localhost", "::1"):
        return None                                  # 非回环：交给 uvicorn 原逻辑
    socks = []
    s4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s4.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s4.bind(("127.0.0.1", port))
    s4.listen(2048)
    socks.append(s4)
    try:
        s6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        s6.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)  # 只收 ::1，不吃 IPv4-mapped
        s6.bind(("::1", port))
        s6.listen(2048)
        socks.append(s6)
    except OSError:
        pass                                         # 无 IPv6：仅 IPv4 也能用
    return socks


def build_server() -> "uvicorn.Server":
    """构造 uvicorn Server 并把"置 should_exit"注入生命周期层。

    不直接用 `uvicorn.run`：server 对象藏在内部，路由层就拿不到，WebUI 的
    「终止服务」只能靠信号硬杀（Windows 上是 TerminateProcess，收尾做不完）。
    """
    import uvicorn

    from gantry import lifecycle

    config = uvicorn.Config(
        "app:app",
        host=SERVER.get("host", "127.0.0.1"),
        port=_port(),
        reload=False,
        log_config=None,                    # 日志统一由 gantry.logcfg 管（否则重复打）
    )
    server = uvicorn.Server(config)
    lifecycle.set_shutdown_hook(lambda: setattr(server, "should_exit", True))
    return server


def serve() -> None:
    """启动服务；端口被占（重启瞬间新旧进程交叠）时短暂重试。"""
    import logging

    ensure_api_token()
    log = logging.getLogger("gantry.start")
    for attempt in range(1, BIND_RETRIES + 1):
        server = build_server()
        socks = None
        try:
            socks = _loopback_sockets(_port())
        except OSError as exc:
            if attempt >= BIND_RETRIES:
                log.error("端口绑定失败（%s），已重试 %s 次，放弃。", exc, BIND_RETRIES)
                raise
            log.warning("端口暂不可用（%s），%.1fs 后重试 %s/%s（重启时的正常现象）",
                        exc, BIND_RETRY_DELAY, attempt, BIND_RETRIES)
            time.sleep(BIND_RETRY_DELAY)
            continue
        try:
            if socks:
                import asyncio as _asyncio

                _asyncio.run(server.serve(sockets=socks))
            else:
                server.run()
            return
        except SystemExit as exc:              # uvicorn 绑定失败会 sys.exit(1)
            code = getattr(exc, "code", 1) or 1
            if attempt >= BIND_RETRIES:
                log.error("端口绑定失败（退出码 %s），已重试 %s 次，放弃。", code, BIND_RETRIES)
                raise
            log.warning("端口暂不可用（退出码 %s），%.1fs 后重试 %s/%s（重启时的正常现象）",
                        code, BIND_RETRY_DELAY, attempt, BIND_RETRIES)
            time.sleep(BIND_RETRY_DELAY)
        except OSError as exc:                 # 少数环境下直接抛 OSError
            if attempt >= BIND_RETRIES:
                raise
            log.warning("启动失败（%s），%.1fs 后重试 %s/%s", exc, BIND_RETRY_DELAY,
                        attempt, BIND_RETRIES)
            time.sleep(BIND_RETRY_DELAY)
        finally:
            for s in (socks or []):
                try:
                    s.close()
                except OSError:
                    pass


# ── 托盘 ───────────────────────────────────────────────────────────────────
def _tray_disabled(args: list[str]) -> bool:
    return "--no-tray" in args or (os.environ.get("GANTRY_NO_TRAY") or "") == "1"


def start_tray(port: int, lang: str | None = None):
    """起托盘（无 GUI 的机器上失败也不该拖垮服务，只记一条日志）。"""
    import logging

    from gantry.tray import Tray, default_menu

    log = logging.getLogger("gantry.start")
    try:
        tray = Tray(port=port, root=BASE, menu_spec=default_menu,
                    icon_path=BASE / "webui" / "favicon.ico", lang=lang)
        tray.start()
        ready = tray.wait_ready(5.0)
        # 提权运行：托盘注册不了（UIPI），Tray 已记录过原因，这里不再重复告警
        if tray.skipped_reason:
            return None
        if ready:
            log.info("托盘已就绪（右键图标有菜单）")
        else:
            log.warning("托盘未能在 5s 内就绪（服务继续运行）")
        return tray
    except Exception as exc:                   # noqa: BLE001
        log.warning("托盘启动失败（服务继续运行）：%s", exc)
        return None


# ── 后台派生（"相当于 pythonw"）──────────────────────────────────────────────
def _venv_python() -> Path | None:
    """项目自带的虚拟环境解释器（优先 `.venv`）。"""
    for rel in (Path(".venv") / "Scripts" / "python.exe",
                Path("venv") / "Scripts" / "python.exe"):
        cand = BASE / rel
        if cand.is_file():
            return cand
    return None


def _has_uvicorn(python_exe: str | Path | None = None) -> bool:
    """解释器能不能拉起本服务（uvicorn + playwright 都得在）。

    只查 uvicorn 不够：Hermes 自己的 venv 带了 uvicorn 但**没有** playwright，
    会被误判为可用，派生子进程后在 app.py import playwright 处静默退出
    （后台模式无 stderr，crash.log 里才看得到）。用 DEVNULL 而不是管道：
    受限环境里 piped stdio 可能直接 EPERM。
    """
    exe = str(python_exe or sys.executable)
    try:
        r = subprocess.run([exe, "-c", "import uvicorn, playwright"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=30)
        return r.returncode == 0
    except Exception:                          # noqa: BLE001
        return False


def _preferred_python() -> str:
    """当前解释器缺依赖时自动改用项目 `.venv`，让 `python start.py` 也能跑。"""
    if _has_uvicorn(sys.executable):
        return sys.executable
    venv = _venv_python()
    if venv and _has_uvicorn(venv):
        return str(venv)
    return sys.executable


def _pythonw() -> str | None:
    """同目录下的 pythonw.exe（无控制台窗口）。找不到就退回当前解释器。"""
    exe = Path(_preferred_python())
    cand = exe.with_name("pythonw.exe")
    return str(cand) if cand.is_file() else None


def build_detach_command(args: list[str]) -> list[str]:
    """派生后台子进程的命令行（抽出来便于测试）。"""
    exe = _pythonw() or _preferred_python()
    return [exe, str(BASE / "start.py"), "--tray-child", *args]


def _crash_tail(limit: int = 12) -> str:
    """crash.log 的最后几行——后台模式没有 stderr，这是唯一线索。"""
    path = BASE / "data" / "logs" / "crash.log"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:                          # noqa: BLE001
        return ""
    return "\n".join(lines[-limit:]).strip()


def _wait_ready(port: int, seconds: float = 30.0) -> bool:
    import urllib.request

    url = f"http://127.0.0.1:{port}/health"
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:      # noqa: S310
                if r.status == 200:
                    return True
        except Exception:                        # noqa: BLE001
            time.sleep(0.4)
    return False


def health_ok(port: int) -> bool:
    return _wait_ready(port, 1.0)


def _detect_lang(argv: list[str] | None = None) -> str:
    """复用 gantry.tray 的语言探测（--lang > config.json ui.language > GANTRY_LANG > Windows 界面语言）。"""
    if argv:
        v = _arg_lang(argv)
        if v in ("zh", "tw", "en"):
            return v
    try:
        from gantry.tray import detect_lang as _detect

        return _detect(BASE)
    except Exception:                                # noqa: BLE001
        return "zh"


TEXT = {
    "zh": {
        "already_running": "服务已在运行：http://127.0.0.1:{port}/ui/（托盘图标在系统托盘里）",
        "missing_deps": "启动失败：当前 Python 缺依赖（无法 import uvicorn/playwright）。",
        "use_venv": "  项目里有虚拟环境，请用它启动：{venv} start.py",
        "install_deps": "  先安装依赖：python -m pip install -r requirements.txt",
        "auto_switched": "提示：当前 Python 缺依赖，已自动改用 {py}",
        "spawn_failed": "派生后台进程失败：{err}",
        "started_bg": "已在后台启动（无窗口）。这个终端可以关了。",
        "ready": "服务就绪：http://127.0.0.1:{port}/ui/",
        "not_ready": "服务 30 秒内未就绪——看日志：",
        "crash_tail": "crash.log 最后几行：",
        "log_file": "日志文件：{path}",
        "tray_hint": "托盘图标在右下角系统托盘：右键可「打开控制台 / 启动自动化浏览器 / 重启 / 停止」。",
        "tray_skipped": "托盘已跳过：当前以管理员权限运行 —— Windows 不允许提升进程注册任务栏图标。"
                        "用普通权限启动即可恢复托盘（不需要托盘可加 --no-tray）。",
        "bg_failed_fg": "后台启动失败，改为前台运行…",
    },
    "tw": {
        "already_running": "服務已在執行：http://127.0.0.1:{port}/ui/（托盤圖示在系統托盤裡）",
        "missing_deps": "啟動失敗：目前 Python 缺少依賴（無法 import uvicorn）。",
        "use_venv": "  專案裡有虛擬環境，請用它啟動：{venv} start.py",
        "install_deps": "  先安裝依賴：python -m pip install -r requirements.txt",
        "auto_switched": "提示：目前 Python 缺少依賴，已自動改用 {py}",
        "spawn_failed": "派生後台程式失敗：{err}",
        "started_bg": "已在後台啟動（無視窗）。這個終端機可以關了。",
        "ready": "服務就緒：http://127.0.0.1:{port}/ui/",
        "not_ready": "服務 30 秒內未就緒——看日誌：",
        "crash_tail": "crash.log 最後幾行：",
        "log_file": "日誌檔案：{path}",
        "tray_hint": "托盤圖示在右下角系統托盤：右鍵可「開啟控制台 / 啟動自動化瀏覽器 / 重新啟動 / 停止」。",
        "tray_skipped": "托盤已跳過：目前以系統管理員權限執行 —— Windows 不允許提升程序註冊工作列圖示。"
                        "用一般權限啟動即可恢復托盤（不需要托盤可加 --no-tray）。",
        "bg_failed_fg": "後台啟動失敗，改為前景執行…",
    },
    "en": {
        "already_running": "Service already running: http://127.0.0.1:{port}/ui/ (tray icon in system tray)",
        "missing_deps": "Startup failed: current Python is missing dependencies (cannot import uvicorn).",
        "use_venv": "  A virtual environment exists; use it to start: {venv} start.py",
        "install_deps": "  Install dependencies first: python -m pip install -r requirements.txt",
        "auto_switched": "Note: current Python is missing dependencies, auto-switched to {py}",
        "spawn_failed": "Failed to spawn background process: {err}",
        "started_bg": "Started in background (no window). You can close this terminal.",
        "ready": "Service ready: http://127.0.0.1:{port}/ui/",
        "not_ready": "Service not ready within 30s — check logs:",
        "crash_tail": "Last lines of crash.log:",
        "log_file": "Log file: {path}",
        "tray_hint": "Tray icon is in the system tray (bottom-right): right-click for menu (Open console / Start automation browser / Restart / Stop).",
        "tray_skipped": "Tray skipped: running elevated — Windows does not allow an elevated process to "
                        "register a taskbar icon. Start it with normal privileges to get the tray back "
                        "(or add --no-tray to silence this).",
        "bg_failed_fg": "Background start failed, switching to foreground…",
    },
}


def _t(lang: str, key: str, **kw: Any) -> str:
    """按语言取文案，缺 key 回落到 zh，再缺回落到 key 本身。"""
    template = TEXT.get(lang, TEXT["zh"]).get(key) or TEXT["zh"].get(key) or key
    try:
        return template.format(**kw)
    except Exception:                                # noqa: BLE001
        return template


def detach(args: list[str]) -> int:
    """把服务丢到后台（无控制台），等它就绪后返回。终端随后可以关掉。"""
    _utf8_stdio()
    from gantry.logcfg import log_file

    lang = _detect_lang(args)
    port = _port()
    if health_ok(port):
        print(_t(lang, "already_running", port=port))
        return 0
    # 缺依赖预检：否则子进程刚起就死，只能看到"30 秒未就绪"这种误导信息
    child_py = _pythonw() or _preferred_python()
    if not _has_uvicorn(child_py):
        venv = _venv_python()
        print(_t(lang, "missing_deps"), file=sys.stderr)
        if venv:
            print(_t(lang, "use_venv", venv=venv), file=sys.stderr)
        else:
            print(_t(lang, "install_deps"), file=sys.stderr)
        return 2
    if Path(child_py).resolve() != Path(sys.executable).resolve():
        print(_t(lang, "auto_switched", py=child_py))
    flags = 0
    if os.name == "nt":
        # DETACHED_PROCESS：不继承父控制台；CREATE_NO_WINDOW：即使目标 pythonw.exe
        # 其实是 console 子系统的垫片（uv/conda 等工具建的 venv 可能是），也不给它
        # 分配控制台窗口。两者同时用对真正的 pythonw.exe 无副作用。
        flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                 | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                 | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    env = dict(os.environ)
    env["GANTRY_TRAY_CHILD"] = "1"
    cmd = build_detach_command(args)
    try:
        subprocess.Popen(cmd, cwd=str(BASE), env=env, creationflags=flags,
                         close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:                    # noqa: BLE001
        print(_t(lang, "spawn_failed", err=exc), file=sys.stderr)
        return 1
    print(_t(lang, "started_bg"))
    if _wait_ready(port, 30.0):
        print(_t(lang, "ready", port=port))
    else:
        print(_t(lang, "not_ready"), file=sys.stderr)
        tail = _crash_tail()
        if tail:
            print(_t(lang, "crash_tail"), file=sys.stderr)
            print(tail, file=sys.stderr)
    print(_t(lang, "log_file", path=log_file(BASE)))
    if _tray_disabled(args):
        return 0
    # 提权派生时子进程会跳过托盘（UIPI 挡住 Shell_NotifyIcon），别再提示"托盘图标在右下角"
    try:
        from gantry.tray import is_elevated          # 只查令牌，不建图标

        elevated = is_elevated()
    except Exception:                                # noqa: BLE001
        elevated = False
    if elevated:
        print(_t(lang, "tray_skipped"), file=sys.stderr)
    else:
        print(_t(lang, "tray_hint"))
    return 0


def _arg_lang(argv: list[str]) -> str | None:
    """`--lang zh|tw|en`（也可用 GANTRY_LANG）。"""
    if "--lang" in argv:
        i = argv.index("--lang")
        if i + 1 < len(argv):
            return argv[i + 1]
    return (os.environ.get("GANTRY_LANG") or "").strip() or None


def print_menu(lang: str | None = None) -> int:
    """打印托盘菜单（不需要 GUI，便于测试/排障）。"""
    from gantry.tray import Tray, default_menu

    tray = Tray(port=_port(), root=BASE, menu_spec=default_menu, lang=lang)
    for item in default_menu(tray):
        if item[0] == "-":
            print("----")
        elif item[0] == "--submenu--":
            print(f"{item[1]}:")
            for act, lab in item[2]:
                print(f"    {act}: {lab}")
        else:
            print(f"{item[0]}: {item[1]}")
    return 0


def _install_hang_dump() -> None:
    """`GANTRY_FAULTHANDLER=1` 时，每 60 秒把所有线程的调用栈写进 data/logs/hang.txt。

    为什么需要：**卡住不等于崩溃**。2026-11-02 重启后进程停在 uvicorn 的
    "Waiting for application startup"，crash.log 里什么都没有（excepthook 只在异常时触发），
    后台模式又没有 stderr —— 只能干瞪眼。

    实现取舍：
      · **覆盖写**（w）：每次进程启动是一份新文件，不会混着上次会话的栈；
      · 自己起守护线程而不是 `dump_traceback_later`：后者只会 append，
        开关被重启继承后会无限增长（实测每小时约 600KB）；
      · 超过 2MB 就从头截断：只看最近一次卡住的栈，旧的不留。
    """
    if (os.environ.get("GANTRY_FAULTHANDLER") or "") != "1":
        return
    try:
        import faulthandler
        import threading

        path = BASE / "data" / "logs" / "hang.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("w", buffering=1, encoding="utf-8")
        handle.write(f"===== 监控开始 {time.strftime('%Y-%m-%d %H:%M:%S')} "
                     f"(pid={os.getpid()}) 每 60s 打一次线程栈 =====\n")
        stop = threading.Event()

        def _loop() -> None:
            while not stop.wait(60):
                try:
                    if path.stat().st_size > 2 * 1024 * 1024:
                        handle.seek(0)
                        handle.truncate()
                        handle.write(f"===== 截断于 {time.strftime('%H:%M:%S')} =====\n")
                    faulthandler.dump_traceback(file=handle, all_threads=True)
                except Exception:                    # noqa: BLE001
                    return

        threading.Thread(target=_loop, name="gantry-hang-dump", daemon=True).start()
        globals()["_hang_handle"] = handle           # 保引用，别被 GC 关掉
        globals()["_hang_stop"] = stop
    except Exception:                                # noqa: BLE001
        pass


def _install_crash_log() -> Path:
    """兜底：异常时把 traceback 写进 data/logs/crash.log。

    为什么需要：后台模式（pythonw + DETACHED_PROCESS）**没有 stderr**，
    而日志要等 `setup_logging` 才可用 —— 启动早期或 import 期崩掉时一行痕迹都没有，
    只能看到"服务起不来"。2026-11-01 点「重启服务」后服务再没起来，日志里
    连"日志已就绪"都没有，就是这种情况；当时只能靠猜。
    """
    path = BASE / "data" / "logs" / "crash.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception:                        # noqa: BLE001
        return path

    def _write(kind: str, exc_type, exc, tb) -> None:
        import traceback

        try:
            with path.open("a", encoding="utf-8") as f:
                f.write(f"\n===== {kind} {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
                f.write("".join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:                    # noqa: BLE001
            pass

    def hook(exc_type, exc, tb):
        _write("uncaught", exc_type, exc, tb)
        # 交给默认实现（stderr 存在时会打出来；不存在时也不会再炸）
        try:
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:                    # noqa: BLE001
            pass

    sys.excepthook = hook
    return path


def _utf8_stdio() -> None:
    """把 stdout/stderr 切成 UTF-8（Windows 控制台默认代码页会把中文打成乱码）。

    ⚠ 必须**逐流判空**：`pythonw.exe` / DETACHED_PROCESS 下 `sys.stdout` 可能是 None，
    直接 `.reconfigure()` 会 AttributeError —— 而且这时 stderr 也是 None、日志还没配好，
    进程会**无声无息地死掉**（2026-11-01「重启服务」后服务再也没起来就是这个）。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        except Exception:                    # noqa: BLE001 - 编码设置失败不该拖垮启动
            pass


_INSTANCE_LOCK = None


def _acquire_instance_lock() -> None:
    """AUD-P1-13：单实例锁。不同端口的第二个实例会执行 recover_interrupted()，
    把第一个实例正在跑的会话置 paused，并可能并发续跑同一 EdgeProfile（审核 ⑦-7）。
    用 msvcrt/fcntl 独占锁 data/.instance.lock；重启场景（旧进程正在退出）给
    15s 重试窗口，超时才拒绝。"""
    global _INSTANCE_LOCK
    lock_path = BASE / "data" / ".instance.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 15
    while True:
        fh = None
        try:
            fh = open(lock_path, "a+b")
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            _INSTANCE_LOCK = fh
            return
        except OSError:
            try:
                if fh is not None:
                    fh.close()
            except Exception:                    # noqa: BLE001
                pass
            if time.monotonic() > deadline:
                print("[gantry] 已有另一个 Gantry 实例在运行（data/.instance.lock 被占用）；\n"
                      "        如确认没有其它实例，删除该文件后重试。", file=sys.stderr)
                raise SystemExit(3)
            time.sleep(0.5)


def main(argv: list[str]) -> int:
    _utf8_stdio()
    _install_crash_log()
    _install_hang_dump()
    from gantry.logcfg import setup_logging

    tray_child = ("--tray-child" in argv) or (os.environ.get("GANTRY_TRAY_CHILD") == "1")
    foreground = ("--foreground" in argv) or ("-f" in argv) or not tray_child

    if "--print-menu" in argv:
        return print_menu(_arg_lang(argv))
    if "--tray-selftest" in argv:
        from gantry.tray import selftest

        setup_logging(BASE, console=True)
        return selftest(_port(), BASE)
    if "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0

    # 单实例锁只挡"真正要起服务"的入口；--print-menu / --tray-selftest / --help
    # 只是查询/自检，不占用端口也不动会话，不该被已运行的服务拒绝。
    _acquire_instance_lock()

    # 后台子进程（或前台）：先把日志配好，再干别的
    setup_logging(BASE, console=foreground and not tray_child)

    tray = None
    if not _tray_disabled(argv):
        tray = start_tray(_port(), _arg_lang(argv))
    try:
        serve()
    finally:
        if tray is not None:
            try:
                tray.stop()
            except Exception:                    # noqa: BLE001
                pass
    # 正常退出后：若这次是「重启服务」触发的，就地重启。
    from gantry import lifecycle

    if lifecycle.restart_requested():
        lifecycle.exec_restart()
    return 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    detached_child = ("--tray-child" in argv) or (os.environ.get("GANTRY_TRAY_CHILD") == "1")
    force_fg = ("--foreground" in argv) or ("-f" in argv)
    no_detach = "--no-detach" in argv
    if detached_child or force_fg or no_detach or "--print-menu" in argv \
            or "--tray-selftest" in argv or "--help" in argv or "-h" in argv:
        sys.exit(main(argv))
    # 默认：先试派生后台；缺依赖（2）不再无谓退回前台
    if os.name == "nt":
        code = detach(argv)
        if code == 0:
            sys.exit(0)
        if code == 2:
            sys.exit(2)
        _lang = _detect_lang(argv)
        print(_t(_lang, "bg_failed_fg"), file=sys.stderr)
    sys.exit(main(argv + ["--foreground"]))
