# -*- coding: utf-8 -*-
"""系统托盘（Windows，纯 ctypes，不加第三方依赖）。

为什么自己写而不是用 pystray：本项目要求"零依赖运行"（requirements 里只有 web 相关 +
pywin32 可选），而托盘只需要 user32/shell32 的几个 API。这里用**消息窗 + Shell_NotifyIcon**
实现：右键出菜单、双击打开控制台、气泡提示结果。

线程模型：托盘在自己的线程里跑 `GetMessageW` 循环（uvicorn 要在主线程装信号处理器，
所以服务占主线程、托盘放 worker 线程）。`stop()` 用 `PostThreadMessageW(WM_QUIT)` 收尾。

菜单里的动作都走**本地 HTTP 接口**（`/v1/agent/browser`、`/v1/restart`、`/v1/shutdown`），
所以托盘不需要 import 服务内部对象，也天然和"服务是否活着"解耦：
服务还没起来时点菜单只会得到一条"服务未响应"的气泡，不会崩。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

log = logging.getLogger("gantry.tray")

# ── Win32 常量 ──────────────────────────────────────────────────────────────
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_NULL = 0x0000
WM_QUIT = 0x0012
WM_USER = 0x0400
WM_TRAY = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_ERROR = 0x1, 0x3

MF_STRING, MF_SEPARATOR, MF_GRAYED, MF_POPUP = 0x0, 0x800, 0x1, 0x10
TPM_LEFTALIGN, TPM_BOTTOMALIGN = 0x0, 0x20
TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0x2, 0x80, 0x100

IDI_APPLICATION = 32512
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
HWND_MESSAGE = -3


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT),
        ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128), ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256), ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
        ("guidItem", wt.BYTE * 16), ("hBalloonIcon", wt.HICON),
    ]


class NOTIFYICONIDENTIFIER(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT),
                ("guidItem", wt.BYTE * 16)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE), ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [("hWnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM),
                ("lParam", wt.LPARAM), ("time", wt.DWORD), ("pt", wt.POINT)]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.DefWindowProcW.restype = ctypes.c_void_p
    u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    u.CreateWindowExW.restype = wt.HWND
    u.DestroyWindow.argtypes = [wt.HWND]
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    u.LoadIconW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
    u.LoadIconW.restype = wt.HICON
    u.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int,
                             ctypes.c_int, wt.UINT]
    u.LoadImageW.restype = wt.HANDLE
    u.CreatePopupMenu.restype = wt.HMENU
    u.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    u.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, wt.HWND, wt.LPVOID]
    u.TrackPopupMenu.restype = ctypes.c_int
    u.DestroyMenu.argtypes = [wt.HMENU]
    u.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    u.SetForegroundWindow.argtypes = [wt.HWND]
    u.GetMessageW.argtypes = [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT]
    u.GetMessageW.restype = ctypes.c_int
    u.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    u.DispatchMessageW.restype = ctypes.c_void_p
    u.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.DestroyIcon.argtypes = [wt.HICON]
    # 更新确认框：WebUI 进不去时，托盘是唯一的更新入口，必须给原生是/否对话框
    u.MessageBoxW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
    u.MessageBoxW.restype = ctypes.c_int
    return u


def _shell32():
    s = ctypes.WinDLL("shell32", use_last_error=True)
    s.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    s.Shell_NotifyIconW.restype = wt.BOOL
    # 查图标矩形：能区分"真的加上了"与"其实没加"（Win11 折叠区里肉眼看不到）
    s.Shell_NotifyIconGetRect.argtypes = [ctypes.POINTER(NOTIFYICONIDENTIFIER),
                                          ctypes.POINTER(wt.RECT)]
    s.Shell_NotifyIconGetRect.restype = ctypes.c_long
    return s


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    k.GetModuleHandleW.restype = wt.HINSTANCE
    # 线程 id 在 kernel32（user32 里没有这个导出——写错会在第一次 selftest 就炸）
    k.GetCurrentThreadId.argtypes = []
    k.GetCurrentThreadId.restype = wt.DWORD
    return k


_TOKEN_QUERY = 0x0008
_TOKEN_INFO_ELEVATION = 20     # GetTokenInformation 的 TokenElevation 信息类号


class _TokenElevationInfo(ctypes.Structure):
    """注意：类名不要和信息类常量同名——同名会让常量被类覆盖，
    `GetTokenInformation` 收到一个类对象，ctypes 抛 ArgumentError，
    外层宽异常又把"其实已提权"吞成 False（踩过一次）。"""
    _fields_ = [("TokenIsElevated", wt.DWORD)]


def is_elevated() -> bool:
    """当前进程是否以**提升（管理员）权限**运行；非 Windows 或查询失败一律 False。

    为什么托盘必须先判它：Windows 的 UIPI 不允许提升进程向**非提升**的
    `explorer.exe` 注册通知图标，`Shell_NotifyIcon(NIM_ADD)` 会稳定返回
    ERROR_ACCESS_DENIED(5)——重试多少次都没用（实测重试 3 次全被拒，最后托盘线程
    抛异常退出，日志里只剩一串看不懂的 "Shell_NotifyIcon 失败：5"）。
    提前判掉，把"为什么没有托盘"写成一句人能看懂的话。

    注意**不要**用 `GetCurrentProcess()` 的伪句柄：没设 argtypes 时它会被截成
    32 位，`OpenProcessToken` 直接 ERROR_INVALID_HANDLE(6)，于是永远判成"没提权"。
    这里走 `OpenProcess(GetCurrentProcessId())`，argtypes 全部显式声明。
    """
    if os.name != "nt":
        return False
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcessId.argtypes = []
        kernel32.GetCurrentProcessId.restype = wt.DWORD
        kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        kernel32.OpenProcess.restype = wt.HANDLE
        kernel32.CloseHandle.argtypes = [wt.HANDLE]
        kernel32.CloseHandle.restype = wt.BOOL
        advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD,
                                              ctypes.POINTER(wt.HANDLE)]
        advapi32.OpenProcessToken.restype = wt.BOOL
        advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int,
                                                 ctypes.c_void_p, wt.DWORD,
                                                 ctypes.POINTER(wt.DWORD)]
        advapi32.GetTokenInformation.restype = wt.BOOL
        process = kernel32.OpenProcess(0x1000, False,      # PROCESS_QUERY_LIMITED_INFORMATION
                                       kernel32.GetCurrentProcessId())
        if not process:
            return False
        try:
            tok = wt.HANDLE()
            if not advapi32.OpenProcessToken(process, _TOKEN_QUERY, ctypes.byref(tok)):
                return False
            try:
                info = _TokenElevationInfo()
                needed = wt.DWORD()
                ok = advapi32.GetTokenInformation(
                    tok, _TOKEN_INFO_ELEVATION, ctypes.byref(info),
                    ctypes.sizeof(info), ctypes.byref(needed))
                return bool(ok and info.TokenIsElevated)
            finally:
                kernel32.CloseHandle(tok)
        finally:
            kernel32.CloseHandle(process)
    except Exception:                      # noqa: BLE001 - 查不到就当没提权
        return False


# ── 菜单动作（全部走本地 HTTP，避免依赖服务内部对象）──────────────────────────
# ── 多语言文案 ─────────────────────────────────────────────────────────────
# 托盘是原生菜单，拿不到浏览器的 localStorage（WebUI 语言存在那边），所以语言来源是：
#   config.json 的 ui.language（首选，显式可控）> GANTRY_LANG 环境变量 > Windows 界面语言。
TEXT = {
    "zh": {
        "open_webui": "打开控制台",
        "open_cli": "打开 CLI",
        "start_browser": "启动自动化浏览器",
        "open_logs": "打开日志",
        "open_data": "打开数据目录",
        "restart": "重启服务",
        "quit_tray": "退出托盘",
        "shutdown": "停止服务并退出",
        "running": "运行中",
        "down": "未响应",
        "teams": "Teams 机器人",
        "teams_ready": "就绪",
        "teams_dry": "演练中",
        "teams_readonly": "只读",
        "teams_busy": "处理中",
        "teams_error": "异常",
        "teams_off": "未启用",
        "tip": "{title} {ver} · {state} · 端口 {port}",
        "starting_browser": "正在启动自动化浏览器…",
        "browser_ready": "浏览器已就绪（{mode}）",
        "headless": "无头",
        "visible": "可见窗口",
        "restarting": "正在重启服务…",
        "restarted": "服务已重启",
        "restart_timeout": "60 秒内没起来，看 data/logs/crash.log",
        "restart_rejected": "重启请求被拒绝（HTTP {code}），服务未重启",
        "shutdown_rejected": "停机请求被拒绝（HTTP {code}），服务仍在运行",
        "shutdown_failed": "停机请求失败：{err}（服务仍在运行）",
        "failed": "操作失败",
        "http_denied": "未授权（HTTP {code}）：api_token 不对或缺失，检查 config.json / data/api_token",
        "no_service": "服务未响应：{err}",
        "language": "语言",
        "check_update": "检查更新",
        "update_available": "发现新版本 {ver}",
        "update_ok": "已是最新版本",
        "update_checking": "正在检查更新…",
        "update_confirm_title": "安装更新",
        "update_confirm": "发现新版本 {ver}（{m}）。\n更新前会自动备份，完成后服务将自动重启。\n现在更新吗？",
        "update_downloading": "正在下载并安装更新 {ver}…",
        "update_done": "已更新到 {ver}，服务正在重启…",
        "update_failed": "更新失败：{err}",
    },
    "tw": {
        "open_webui": "開啟控制台",
        "open_cli": "開啟 CLI",
        "start_browser": "啟動自動化瀏覽器",
        "open_logs": "開啟日誌",
        "open_data": "開啟資料目錄",
        "restart": "重新啟動服務",
        "quit_tray": "結束托盤",
        "shutdown": "停止服務並結束",
        "running": "執行中",
        "down": "無回應",
        "teams": "Teams 機器人",
        "teams_ready": "就緒",
        "teams_dry": "演練中",
        "teams_readonly": "唯讀",
        "teams_busy": "處理中",
        "teams_error": "異常",
        "teams_off": "未啟用",
        "tip": "{title} {ver} · {state} · 埠 {port}",
        "starting_browser": "正在啟動自動化瀏覽器…",
        "browser_ready": "瀏覽器已就緒（{mode}）",
        "headless": "無介面",
        "visible": "可見視窗",
        "restarting": "正在重新啟動服務…",
        "restarted": "服務已重新啟動",
        "restart_timeout": "60 秒內沒起來，看 data/logs/crash.log",
        "restart_rejected": "重新啟動請求被拒絕（HTTP {code}），服務未重新啟動",
        "shutdown_rejected": "停止請求被拒絕（HTTP {code}），服務仍在執行",
        "shutdown_failed": "停止請求失敗：{err}（服務仍在執行）",
        "failed": "操作失敗",
        "http_denied": "未授權（HTTP {code}）：api_token 不對或缺失，檢查 config.json / data/api_token",
        "no_service": "服務無回應：{err}",
        "language": "語言",
        "check_update": "檢查更新",
        "update_available": "發現新版本 {ver}",
        "update_ok": "已是最新版本",
        "update_checking": "正在檢查更新…",
        "update_confirm_title": "安裝更新",
        "update_confirm": "發現新版本 {ver}（{m}）。\n更新前會自動備份，完成後服務將自動重新啟動。\n現在更新嗎？",
        "update_downloading": "正在下載並安裝更新 {ver}…",
        "update_done": "已更新到 {ver}，服務正在重新啟動…",
        "update_failed": "更新失敗：{err}",
    },
    "en": {
        "open_webui": "Open console",
        "open_cli": "Open CLI",
        "start_browser": "Start automation browser",
        "open_logs": "Open log",
        "open_data": "Open data folder",
        "restart": "Restart service",
        "quit_tray": "Quit tray",
        "shutdown": "Stop service and quit",
        "running": "running",
        "down": "not responding",
        "teams": "Teams bot",
        "teams_ready": "ready",
        "teams_dry": "dry-run",
        "teams_readonly": "read-only",
        "teams_busy": "busy",
        "teams_error": "error",
        "teams_off": "disabled",
        "tip": "{title} {ver} · {state} · port {port}",
        "starting_browser": "Starting the automation browser…",
        "browser_ready": "Browser ready ({mode})",
        "headless": "headless",
        "visible": "visible window",
        "restarting": "Restarting the service…",
        "restarted": "Service restarted",
        "restart_timeout": "not up within 60s — see data/logs/crash.log",
        "restart_rejected": "Restart request rejected (HTTP {code}); service not restarted",
        "shutdown_rejected": "Shutdown request rejected (HTTP {code}); service still running",
        "shutdown_failed": "Shutdown request failed: {err} (service still running)",
        "failed": "Action failed",
        "http_denied": "Unauthorized (HTTP {code}): api_token missing or wrong — check config.json / data/api_token",
        "no_service": "Service not responding: {err}",
        "language": "Language",
        "check_update": "Check for updates",
        "update_available": "New version {ver} available",
        "update_ok": "Already up to date",
        "update_checking": "Checking for updates…",
        "update_confirm_title": "Install update",
        "update_confirm": "New version {ver} ({m}) found.\nA backup is made first and the service restarts afterwards.\nUpdate now?",
        "update_downloading": "Downloading and installing {ver}…",
        "update_done": "Updated to {ver}; the service is restarting…",
        "update_failed": "Update failed: {err}",
    },
}


LANG_LABELS = {"zh": "简体中文", "tw": "繁體中文", "en": "English"}


def _console_python() -> str:
    """取一个**有控制台**的 Python 解释器，用来开 CLI 对话窗口。

    服务常跑在 pythonw.exe（窗口版 Python，无控制台）下，sys.executable
    也指向 pythonw——用它启动 `-m gantry.cli chat` 只会得到一个秒退/无输出
    的窗口（实测：「打开 CLI」点了没反应）。venv 的 Scripts 里 python.exe
    与 pythonw.exe 并存（pythonw3.x.exe 对应 python3.x.exe），换过去即可。
    """
    exe = Path(sys.executable)
    name = exe.name
    if name.lower().startswith("pythonw"):
        cand = exe.with_name(name.replace("pythonw", "python", 1))
        if cand.is_file():
            return str(cand)
        cand = exe.with_name("python.exe")          # venv Scripts 命名兜底
        if cand.is_file():
            return str(cand)
    return str(exe)


def detect_lang(root: Path | None = None) -> str:
    """决定托盘语言：config.json `ui.language` > GANTRY_LANG > Windows 界面语言。"""
    import os

    def norm(v: str) -> str:
        v = (v or "").strip().lower().replace("_", "-")
        if v.startswith("en"):
            return "en"
        if v in ("tw", "zh-tw", "zh-hk", "zh-mo", "zh-hant"):
            return "tw"
        if v.startswith("zh"):
            return "zh"
        return ""

    if root:
        try:
            cfg = json.loads((Path(root) / "config.json").read_text(encoding="utf-8"))
            v = norm(str((cfg.get("ui") or {}).get("language") or ""))
            if v:
                return v
        except Exception:                       # noqa: BLE001
            pass
    v = norm(os.environ.get("GANTRY_LANG") or "")
    if v:
        return v
    try:                                        # Windows 界面语言
        import ctypes

        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        primary, sub = lid & 0x3FF, (lid >> 10) & 0x3F
        if primary == 0x04:                     # 中文：区分简繁
            return "tw" if sub in (0x01, 0x03) else "zh"
        # 产品默认中文（WebUI 的 gantry-lang 默认也是 zh）；英文/其它语言可在托盘菜单里切，
        # 选择会写进 config.json 的 ui.language，下次启动仍然是它。
        return "zh"
    except Exception:                           # noqa: BLE001
        return "zh"


def http_json(url: str, payload=None, timeout: float = 8.0, token: str = "") -> dict:
    """POST/GET 本地接口。服务没起来时抛 OSError，由调用方转成气泡提示。"""
    data = None
    headers = {}
    if token:
        headers["X-Gantry-Token"] = token
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (本地地址)
        return json.loads(r.read().decode("utf-8") or "{}")


class Tray:
    """托盘图标 + 右键菜单。

    menu_spec: [(action, 中文label) | ("-",) | (None, 纯信息行)]；每次弹出时重建，
               所以可以显示"服务：运行中/未响应"这类动态文案。
    """

    def __init__(self, *, port: int, root: Path, title: str = "Gantry",
                 menu_spec: Callable[["Tray"], list] | None = None,
                 icon_path: Path | None = None, lang: str | None = None) -> None:
        self.port = int(port)
        self.root = Path(root)
        self.title = title
        self.lang = (lang if lang in TEXT else detect_lang(self.root))
        self.text = TEXT[self.lang]
        self._menu_spec = menu_spec or default_menu
        self._icon_path = icon_path
        self._user32 = self._shell32 = self._kernel32 = None
        self._hwnd = None
        self._hicon = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None
        self._status_thread: threading.Thread | None = None
        self._status_stop = threading.Event()
        self._quitting = False
        self._skip_reason = ""          # 非空 = 本机起不了托盘（目前只有 elevated）

    @property
    def skipped_reason(self) -> str:
        """托盘被跳过的原因（"" = 正常启动）。启动方据此避免刷无意义的告警。"""
        return self._skip_reason

    # ── 生命周期 ──
    def start(self) -> "Tray":
        """在后台线程里建图标并开始消息循环。"""
        if self._thread and self._thread.is_alive():
            return self
        self._thread = threading.Thread(target=self._run, name="gantry-tray", daemon=True)
        self._thread.start()
        return self

    def wait_ready(self, timeout: float = 5.0) -> bool:
        """等图标真正加上（selftest/启动确认用）。"""
        ok = self._ready.wait(timeout)
        if self._error:
            raise RuntimeError(f"托盘初始化失败：{self._error}") from self._error
        return ok

    def stop(self, timeout: float = 3.0) -> None:
        self._quitting = True
        self._status_stop.set()
        if self._thread_id:
            try:
                self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:  # noqa: BLE001
                pass
        if self._thread:
            self._thread.join(timeout)

    # ── 消息循环 ──
    def _run(self) -> None:
        try:
            # 提权进程注册不了托盘（UIPI 挡住 Shell_NotifyIcon），提前退出并说明原因，
            # 不要让它伪装成"重试 3 次后崩溃"。
            if is_elevated():
                self._skip_reason = "elevated"
                log.warning(
                    "托盘已跳过：当前进程以管理员权限运行 —— Windows 不允许提升进程"
                    "向非提升的任务栏注册图标（Shell_NotifyIcon 会返回 ACCESS_DENIED）。"
                    "服务不受影响；用**普通权限**重新启动即可恢复托盘，"
                    "不需要托盘时用 --no-tray 关掉这条提示。")
                self._ready.set()
                return
            self._create_window()
            self._add_icon()
            self._ready.set()
            self._status_stop.clear()
            self._status_thread = threading.Thread(target=self._refresh_status_loop, daemon=True)
            self._status_thread.start()
            self._pump()
        except BaseException as exc:                    # noqa: BLE001 - 交给 wait_ready 抛
            self._error = exc
            self._ready.set()
            log.exception("托盘线程异常退出")
        finally:
            self._remove_icon()

    def _create_window(self) -> None:
        u = self._user32 = _user32()
        self._shell32 = _shell32()
        self._kernel32 = _kernel32()
        self._thread_id = self._kernel32.GetCurrentThreadId()
        hinst = self._kernel32.GetModuleHandleW(None)
        self._wndproc = WNDPROC(self._on_message)       # 必须保引用，否则被回收
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = "GantryTrayWnd"
        if not u.RegisterClassW(ctypes.byref(wc)):
            err = ctypes.get_last_error()
            if err not in (1410,):                      # 1410 = 类已注册（重复 start）
                raise OSError(f"RegisterClassW 失败：{err}")
        self._hwnd = u.CreateWindowExW(0, "GantryTrayWnd", self.title, 0, 0, 0, 0, 0,
                                       ctypes.c_void_p(HWND_MESSAGE), None, hinst, None)
        if not self._hwnd:
            raise OSError(f"CreateWindowExW 失败：{ctypes.get_last_error()}")

    def _load_icon(self):
        u = self._user32
        if self._icon_path and Path(self._icon_path).is_file():
            h = u.LoadImageW(None, str(self._icon_path), IMAGE_ICON, 0, 0,
                             LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if h:
                return h
        return u.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    def _nid(self) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        return nid

    def _add_icon(self) -> None:
        self._hicon = self._load_icon()
        nid = self._nid()
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self._hicon
        nid.szTip = self._tooltip()[:127]
        # explorer 对连续 add/remove 托盘图标会偶发回 ERROR_ACCESS_DENIED(5)
        # （服务重启瞬间旧图标刚删、新图标就加，几乎必现），隔一两秒重试就好；
        # 自检进程同样命中过，失败就完全没有托盘可用，所以必须兜底重试。
        last_err = 0
        for attempt in range(3):
            if self._shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                log.info("托盘图标已添加（pid=%s）", os.getpid())
                return
            last_err = ctypes.get_last_error()
            if last_err != 5 or attempt == 2:    # 只重试 ACCESS_DENIED，其余直接抛
                break
            log.warning("Shell_NotifyIcon 被拒（ACCESS_DENIED），%.1fs 后重试 %s/2",
                        1.5 * (attempt + 1), attempt + 1)
            time.sleep(1.5 * (attempt + 1))
        raise OSError(f"Shell_NotifyIcon 失败：{last_err}")

    def _remove_icon(self) -> None:
        try:
            if self._hwnd:
                nid = self._nid()
                self._shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._hicon:
                self._user32.DestroyIcon(self._hicon)
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._hwnd:
                self._user32.DestroyWindow(self._hwnd)
        except Exception:  # noqa: BLE001
            pass

    def _pump(self) -> None:
        msg = MSG()
        while True:
            got = self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if got in (0, -1):                          # 0=WM_QUIT，-1=错误
                break
            self._user32.TranslateMessage(ctypes.byref(msg))
            self._user32.DispatchMessageW(ctypes.byref(msg))

    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                ev = int(lparam) & 0xFFFF
                if ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu()
                elif ev == WM_LBUTTONDBLCLK:
                    self.act("open_webui")
            elif msg == WM_COMMAND:
                self.act(int(wparam) & 0xFFFF)
            elif msg == WM_DESTROY:
                self._user32.PostQuitMessage(0)
        except Exception:                               # noqa: BLE001
            log.exception("托盘消息处理失败")
        return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ── 菜单 ──
    def _show_menu(self) -> None:
        u = self._user32
        spec = self._menu_spec(self)
        menu = u.CreatePopupMenu()
        cmds: dict[int, str] = {}
        next_id = 1000
        try:
            for item in spec:
                if item and item[0] == "-":
                    u.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                    continue
                if item and item[0] == "--submenu--":   # (标记, 标签, [(action, 标签)])
                    sub = u.CreatePopupMenu()
                    for sact, slab in item[2]:
                        cmds[next_id] = sact
                        u.AppendMenuW(sub, MF_STRING, next_id, slab)
                        next_id += 1
                    u.AppendMenuW(menu, MF_POPUP, int(sub or 0), item[1])
                    continue
                action, label = item[0], item[1]
                if action is None:                       # 纯信息行
                    u.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, label)
                    continue
                cmds[next_id] = action
                u.AppendMenuW(menu, MF_STRING, next_id, label)
                next_id += 1
            pt = wt.POINT()
            u.GetCursorPos(ctypes.byref(pt))
            u.SetForegroundWindow(self._hwnd)            # 否则点别处菜单不消失
            cmd = u.TrackPopupMenu(
                menu, TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON
                      | TPM_NONOTIFY | TPM_RETURNCMD,
                pt.x, pt.y, 0, self._hwnd, None)
            u.PostMessageW(self._hwnd, WM_NULL, 0, 0)
        finally:
            u.DestroyMenu(menu)
        action = cmds.get(int(cmd or 0))
        if action:
            self.act(action)

    # ── 动作 ──
    def balloon(self, title: str, text: str, error: bool = False) -> None:
        try:
            nid = self._nid()
            nid.uFlags = NIF_INFO
            nid.szInfo = (text or "")[:255]
            nid.szInfoTitle = (title or "")[:63]
            nid.dwInfoFlags = NIIF_ERROR if error else NIIF_INFO
            self._shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:  # noqa: BLE001
            log.debug("气泡提示失败", exc_info=True)

    def set_language(self, lang: str) -> None:
        """切换托盘语言并写回 config.json（`ui.language`），下次启动沿用。"""
        if lang not in TEXT:
            return
        self.lang = lang
        self.text = TEXT[lang]
        try:
            cfg_path = self.root / "config.json"
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg.setdefault("ui", {})["language"] = lang
            tmp = cfg_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
            tmp.replace(cfg_path)
            log.info("托盘语言已切换为 %s（已写入 config.json ui.language）", lang)
        except Exception as exc:                 # noqa: BLE001
            log.warning("写 config.json 失败（本次会话内仍生效）：%s", exc)

    def _api_token(self) -> str:
        """托盘动作也要过 api_token：环境变量 > data/api_token > config.json。

        最后一档兜底必须有：config.json 里配了实值 token 时，data/api_token 可能
        缺失或过期，只有 config 知道答案。拿不到正确 token，托盘所有写操作
        （停止服务/重启/更新）都会被 401 拒绝——「停止服务并退出」就是因此
        静默失败、只退掉图标而服务还活着。
        """
        tok = str(os.environ.get("GANTRY_API_TOKEN") or "").strip()
        if tok:
            return tok
        try:
            tok = (self.root / "data" / "api_token").read_text(
                encoding="utf-8").strip()
        except OSError:
            tok = ""
        if tok:
            return tok
        try:
            cfg = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        except Exception:                       # noqa: BLE001
            return ""
        raw = str(cfg.get("api_token") or "").strip()
        if not raw:
            return ""
        try:
            # 与 bridge/api.py 相同的占位符语义：先补 .env，再解析 ${VAR}。
            # 预检占位符是否可解析——未解析时直接返回，避免 resolve_placeholders
            # 打 warning（托盘每 8 秒刷 tooltip 会调用这里，会刷屏）。
            import re as _re

            from .envfile import load_env_file, resolve_placeholders

            load_env_file(self.root / ".env")
            names = _re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", raw)
            if names and not all(os.environ.get(n, "").strip() for n in names):
                return ""
            resolved = str(resolve_placeholders(raw)).strip()
        except Exception:                       # noqa: BLE001
            return ""
        if resolved and "${" not in resolved:
            return resolved
        return ""

    def _http(self, path: str, payload=None, timeout: float = 8.0) -> dict:
        return http_json(self.base_url() + path, payload, timeout,
                         token=self._api_token())

    def _teams_status(self) -> str:
        """Teams 机器人就绪状态（托盘/控制台可见）。"""
        try:
            d = self._http("/v1/plugins/teams-bot/api/status", timeout=1.2)
        except Exception:                        # noqa: BLE001
            label = self.text["teams_off"]
        else:
            if not d.get("enabled"):
                label = self.text["teams_off"]
            elif d.get("last_error"):
                label = self.text["teams_error"]
            elif d.get("busy"):
                label = self.text["teams_busy"]
            elif d.get("dry_run"):
                label = self.text["teams_dry"]
            elif not d.get("send_enabled"):
                label = self.text["teams_readonly"]
            else:
                label = self.text["teams_ready"]
        if label != getattr(self, "_teams_last", ""):
            log.info("Teams 机器人状态：%s", label)
            self._teams_last = label
        return label

    def _status(self) -> tuple[str, str]:
        """(状态文案, 版本号)；服务没起来就是"未响应"。"""
        try:
            h = self._http("/health", timeout=1.2)
            ok = h.get("status") == "ok"
            return (self.text["running"] if ok else self.text["down"],
                    str(h.get("version") or ""))
        except Exception:                        # noqa: BLE001
            return self.text["down"], ""

    def _tooltip(self) -> str:
        state, ver = self._status()
        teams = self._teams_status()
        return (self.text["tip"].format(title=self.title,
                                        ver=("v" + ver) if ver else "",
                                        state=state, port=self.port)
                + f" · {self.text['teams']}: {teams}")

    def _refresh_status_loop(self) -> None:
        while not self._status_stop.wait(8.0):
            nid = self._nid()
            nid.uFlags = NIF_TIP
            nid.szTip = self._tooltip()[:127]
            self._shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def icon_rect(self) -> tuple[int, int, int, int] | None:
        """通知区里这个图标的矩形；没加上/查不到返回 None。

        注：Win11 把新图标收进折叠区时，这里仍能拿到矩形（坐标落在折叠面板内），
        所以它是"图标是否真的注册成功"的可靠判据。
        """
        try:
            ident = NOTIFYICONIDENTIFIER()
            ident.cbSize = ctypes.sizeof(NOTIFYICONIDENTIFIER)
            ident.hWnd = self._hwnd
            ident.uID = 1
            rect = wt.RECT()
            hr = self._shell32.Shell_NotifyIconGetRect(ctypes.byref(ident),
                                                       ctypes.byref(rect))
            if hr != 0:
                return None
            return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
        except Exception:                            # noqa: BLE001
            return None

    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def act(self, action: str) -> None:
        """菜单动作入口：耗时的一律丢线程，别卡住消息循环（否则菜单会僵住）。"""
        if action == "quit_tray":
            log.info("托盘：退出（服务继续运行）")
            self.stop()
            return
        fn = getattr(self, f"_a_{action}", None)
        if fn is None:
            log.warning("托盘：未知动作 %s", action)
            return
        threading.Thread(target=self._guard, args=(action, fn), daemon=True).start()

    def _guard(self, action: str, fn) -> None:
        try:
            fn()
        except Exception as exc:                        # noqa: BLE001
            log.warning("托盘动作 %s 失败：%s", action, exc)
            self.balloon("操作失败", f"{action}: {exc}"[:200], error=True)

    def _balloon_action_failed(self, exc: Exception) -> None:
        """动作失败的统一气泡：HTTP 拒绝（401/403/5xx）与"服务未响应"必须分开。

        401 时服务明明活着、问题在凭据——说成"服务未响应"会把用户带偏
        （实测：更新按钮 401 后提示"服务未响应：HTTP Error 401"，无从下手）。
        """
        if isinstance(exc, urllib.error.HTTPError):
            self.balloon(self.text["failed"],
                         self.text["http_denied"].format(code=exc.code),
                         error=True)
        else:
            self.balloon(self.text["failed"],
                         self.text["no_service"].format(err=str(exc)[:160]),
                         error=True)

    # 每个动作一个方法，便于 _a_<action> 反射
    def _a_open_webui(self) -> None:
        url = self.base_url() + "/ui/"
        log.info("托盘：打开控制台 %s", url)
        webbrowser.open(url)

    def _a_start_browser(self) -> None:
        log.info("托盘：启动自动化浏览器（按需拉起，无需先跑登录脚本）")
        self.balloon(self.title, self.text["starting_browser"])
        try:
            r = self._http("/v1/agent/browser", {}, timeout=30)
        except Exception as exc:                        # noqa: BLE001
            self._balloon_action_failed(exc)
            return
        if r.get("started"):
            self.balloon(self.title, self.text["starting_browser"])
            return
        mode = self.text["headless"] if r.get("headless") else self.text["visible"]
        self.balloon(self.title, self.text["browser_ready"].format(mode=mode))

    def _a_toggle_browser(self) -> None:
        try:
            cur = self._http("/v1/agent/browser")
        except Exception as exc:                        # noqa: BLE001
            self._balloon_action_failed(exc)
            return
        target = not bool(cur.get("headless"))
        try:
            self._http("/v1/agent/browser", {"headless": target}, timeout=120)
            self.balloon(self.title, self.text["browser_ready"].format(
                mode=self.text["headless"] if target else self.text["visible"]))
        except Exception as exc:                        # noqa: BLE001
            self.balloon(self.text["failed"], str(exc)[:160], error=True)

    def _a_open_logs(self) -> None:
        from .logcfg import log_file

        p = log_file(self.root)
        log.info("托盘：打开日志 %s", p)
        os.startfile(str(p))                            # noqa: S606 (Windows 专用)

    def _a_open_log_dir(self) -> None:
        from .logcfg import log_dir

        os.startfile(str(log_dir(self.root)))           # noqa: S606

    def _a_open_data(self) -> None:
        os.startfile(str(self.root / "data"))           # noqa: S606

    def _a_open_install(self) -> None:
        os.startfile(str(self.root))                    # noqa: S606

    def _a_open_cli(self) -> None:
        """开一个终端跑 Gantry CLI 对话（`gantry chat` REPL，能直接对话）。

        不是开"裸终端停在安装目录"（第一版做错了）：用户要的是直接能聊。
        Windows Terminal 优先，退回 PowerShell/cmd；进程退出后窗口保留
        （cmd /K / -NoExit），方便回看最后一段对话。

        2026-12-01 实测 bug：服务跑在 pythonw.exe 下，sys.executable 也是
        pythonw——用它开 CLI 没有控制台，窗口根本起不来（点了没反应）。
        必须用 _console_python() 换同目录的 python.exe。
        """
        import shutil
        import subprocess

        log.info("托盘：打开 CLI 对话（cwd=%s）", self.root)
        root = str(self.root)
        chat_args = [_console_python(), "-m", "gantry.cli", "chat"]
        wt = shutil.which("wt.exe")
        if wt:
            try:
                # cmd /K：REPL 出错/退出后窗口保留，能回看最后一段输出。
                # ⚠ 参数必须作为独立 argv 元素传下去，由各层（Popen/wt/cmd）
                # 自己加引号：曾把整条命令预包成 f'"{inner}"' 一个参数，
                # 穿过三层后被 cmd 当成「带引号的单个程序名」执行（实测报
                # '...is not recognized'）。这里也不给 wt 传命令名再拼 /K
                # ——cmd.exe /K 是 wt 命令行的一部分，由 wt 负责拼接引号。
                subprocess.Popen([wt, "-d", root, "cmd.exe", "/K"] + chat_args)  # noqa: S603
                return
            except Exception:                           # noqa: BLE001 - 别名失效就退回下一档
                log.info("托盘：wt.exe 启动失败，退回 PowerShell/cmd", exc_info=True)
        shell = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
        if shell:
            # PowerShell 调用运算符 + 单引号包路径（PS 单引号是字面量）
            ps_line = "& " + " ".join(f"'{a}'" if (" " in a or not a) else a
                                      for a in chat_args)
            subprocess.Popen([shell, "-NoExit", "-Command", ps_line], cwd=root,  # noqa: S603
                             creationflags=subprocess.CREATE_NEW_CONSOLE)
            return
        subprocess.Popen(["cmd.exe", "/K"] + chat_args, cwd=root,   # noqa: S603
                         creationflags=subprocess.CREATE_NEW_CONSOLE)

    def _a_restart(self) -> None:
        """重启：POST 之后**等 /health 回来**再报成功。

        以前固定 sleep 1.5s 就弹"服务已重启"——2026-11-01 那次重启后进程其实没起来，
        托盘却说成功了（用户只能自己发现页面打不开）。现在等不到就明确报失败。
        """
        log.info("托盘：重启服务")
        self.balloon(self.title, self.text["restarting"])
        try:
            self._http("/v1/restart", {}, timeout=20)
        except urllib.error.HTTPError as exc:
            # 401/403/5xx：重启根本没发生，别装模作样等 60 秒再报"超时"
            log.warning("重启请求被拒绝（HTTP %s）", exc.code)
            self.balloon(self.text["failed"],
                         self.text["restart_rejected"].format(code=exc.code),
                         error=True)
            return
        except Exception as exc:                        # noqa: BLE001
            # 重启时连接被主动断开是正常的，继续等 /health
            log.info("重启请求返回异常（可能是连接先断）：%s", exc)
        deadline = time.time() + 60
        while time.time() < deadline:
            time.sleep(1.0)
            try:
                h = self._http("/health", timeout=2.0)
                if h.get("status") == "ok":
                    self.balloon(self.title, self.text["restarted"])
                    log.info("托盘：服务已恢复（%s）", h.get("version") or "")
                    return
            except Exception:                           # noqa: BLE001
                continue
        self.balloon(self.text["failed"], self.text["restart_timeout"], error=True)
        log.warning("托盘：重启后 60s 内 /health 未恢复（看 data/logs/crash.log）")

    def _confirm(self, caption: str, text: str) -> bool:
        """原生是/否对话框。托盘更新流程用：WebUI 进不去时用户在这里拍板。"""
        MB_YESNO, MB_ICONQUESTION, IDYES = 0x4, 0x20, 6
        try:
            u = getattr(self, "_user32", None) or _user32()
            return u.MessageBoxW(
                None, text, caption, MB_YESNO | MB_ICONQUESTION) == IDYES
        except Exception:                               # noqa: BLE001
            # 对话框都弹不出来时按「否」处理：更新会重启服务，不能在用户无感知下进行
            return False

    def _a_check_update(self) -> None:
        log.info("托盘：检查更新")
        self.balloon(self.title, self.text["update_checking"])
        try:
            d = self._http("/v1/update/check", timeout=15)
        except Exception as exc:                        # noqa: BLE001
            self._balloon_action_failed(exc)
            return
        if not d.get("update_available"):
            self.balloon(self.title, self.text["update_ok"])
            return
        ver = str(d.get("latest") or "?")
        method = str(d.get("method") or "")
        self.balloon(self.title, self.text["update_available"].format(ver=ver))
        # 确认后走与 WebUI 相同的本地接口：备份/替换/依赖同步/自动重启都在服务端
        if not self._confirm(self.text["update_confirm_title"],
                             self.text["update_confirm"].format(ver=ver, m=method)):
            return
        self.balloon(self.title, self.text["update_downloading"].format(ver=ver))
        try:
            r = self._http("/v1/update/apply",
                           {"version": ver, "method": method, "restart": True},
                           timeout=900)                  # 含下载与依赖同步，给足时间
        except urllib.error.HTTPError as exc:
            detail = str(exc)
            try:
                detail = str(json.loads(exc.read().decode("utf-8") or "{}").get("detail") or detail)
            except Exception:                           # noqa: BLE001
                pass
            log.warning("托盘：更新失败 HTTP %s：%s", exc.code, detail)
            self.balloon(self.text["failed"],
                         self.text["update_failed"].format(err=detail[:180]), error=True)
            return
        except Exception as exc:                        # noqa: BLE001
            log.warning("托盘：更新失败：%s", exc)
            self.balloon(self.text["failed"],
                         self.text["update_failed"].format(err=str(exc)[:180]), error=True)
            return
        target = str((r or {}).get("target") or ver)
        log.info("托盘：已更新到 %s，服务将自动重启", target)
        self.balloon(self.title, self.text["update_done"].format(ver=target))

    def _a_lang_zh(self) -> None:
        self.set_language("zh")

    def _a_lang_tw(self) -> None:
        self.set_language("tw")

    def _a_lang_en(self) -> None:
        self.set_language("en")

    def _a_shutdown(self) -> None:
        log.info("托盘：停止服务并退出")
        try:
            r = self._http("/v1/shutdown", {}, timeout=20)
            if not (r or {}).get("stopping"):
                # 服务回了 200 却没确认停机（理论上不会）——按失败处理，别默默退托盘
                self.balloon(self.text["failed"],
                             self.text["shutdown_rejected"].format(code="200"),
                             error=True)
                return
        except urllib.error.HTTPError as exc:
            # 401/403/5xx：停机请求根本没被接受，服务还在跑。托盘不能退——
            # 否则就是"图标没了、服务还在"（用户实测的 bug）。
            log.warning("停机请求被拒绝（HTTP %s），托盘保持运行", exc.code)
            self.balloon(self.text["failed"],
                         self.text["shutdown_rejected"].format(code=exc.code),
                         error=True)
            return
        except Exception as exc:                        # noqa: BLE001
            # 连接类错误：既可能是服务已经停了，也可能只是瞬时失败。
            # 用 /health 区分——连健康检查都打不通才算"已经停了"。
            try:
                self._http("/health", timeout=2.0)
            except Exception:                           # noqa: BLE001
                log.info("服务已不可达（%s），按已停止处理", exc)
            else:
                log.warning("停机请求失败但服务仍在：%s", exc)
                self.balloon(self.text["failed"],
                             self.text["shutdown_failed"].format(err=str(exc)[:120]),
                             error=True)
                return
        self.stop()


def default_menu(tray: Tray) -> list:
    """托盘菜单：**短**。状态/版本/端口都在图标 tooltip 里，菜单第一行只放版本号。

    之前把 "Gantry vX · 运行中 · 端口 8765" 当菜单首行，菜单被撑得很宽（用户："不要那么宽"）。
    现在只保留 8 条动作，标签去掉括号注解。
    """
    t = tray.text
    state, ver = tray._status()
    teams = tray._teams_status()
    head = f"{tray.title} v{ver}" if ver else f"{tray.title} · {state}"
    return [
        (None, head),
        (None, f"{t['teams']}: {teams}"),
        ("-",),
        ("open_webui", t["open_webui"]),
        ("start_browser", t["start_browser"]),
        ("-",),
        ("open_logs", t["open_logs"]),
        ("open_data", t["open_data"]),
        ("open_cli", t["open_cli"]),
        ("-",),
        ("check_update", t["check_update"]),
        ("restart", t["restart"]),
        ("-",),
        ("--submenu--", t["language"],
         [("lang_zh", LANG_LABELS["zh"]), ("lang_tw", LANG_LABELS["tw"]),
          ("lang_en", LANG_LABELS["en"])]),
        ("quit_tray", t["quit_tray"]),
        ("shutdown", t["shutdown"]),
    ]


def selftest(port: int, root: Path, seconds: float = 1.5) -> int:
    """冒烟：真的建图标 → 发一条气泡 → 收尾。用于验证 Win32 调用在本机可用。

    返回 0=成功、1=失败、2=跳过（提权进程：本机就不该有托盘图标）。
    """
    tray = Tray(port=port, root=root, menu_spec=default_menu)
    tray.start()
    ready = tray.wait_ready(5.0)
    if tray.skipped_reason == "elevated":
        print("SKIP: 管理员权限下 Windows 不注册托盘图标（UIPI）。"
              "用普通权限运行本自检，或直接以普通权限启动服务。")
        return 2
    if not ready:
        print("FAIL: 托盘未就绪")
        return 1
    tray.balloon("Gantry 托盘自检", "如果你能看到这条气泡，说明托盘能工作")
    time.sleep(0.3)
    rect = tray.icon_rect()
    time.sleep(max(0.2, seconds - 0.3))
    tray.stop()
    if not rect:
        print("FAIL: 图标注册了但 Shell_NotifyIconGetRect 查不到（可能被系统忽略）")
        return 1
    x, y, w, h = rect
    print(f"OK: 托盘图标已创建（矩形 {w}×{h} @ {x},{y}），并已正常退出")
    return 0
