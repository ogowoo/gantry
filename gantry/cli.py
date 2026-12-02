# -*- coding: utf-8 -*-
"""命令行入口（headless）：把服务当作本地 API 用，无需打开 WebUI。

设计取舍：CLI **不**在进程内初始化浏览器/桥接（那会把 Playwright 与 Edge 配置
拖进每次调用，且与服务里的会话状态不一致），而是走 HTTP 调同一个服务——
和 WebUI 看到的是同一份事实。

    gantry run "把 docs 里的死链列出来" --model kimi-coding/k3
    gantry run "重构 X" --plan          # 计划模式（只读，产出方案后停）
    gantry serve --port 8765
    gantry sessions / gantry tools / gantry plugins list / gantry mcp list / gantry sandbox

三语（zh/tw/en）：与托盘同一套判定（config.json ui.language > GANTRY_LANG >
Windows 界面语言），也可 `--lang en` 显式指定；所有面向用户的文案都走 CLI_TEXT。
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import uuid

from .brand import env
import sys
from pathlib import Path
from typing import Any

import httpx

DEFAULT_URL = env("URL", "http://127.0.0.1:8765")
DEFAULT_TOKEN = env("TOKEN", "")

# ── 文案（zh/tw/en）── 判定优先级：--lang > config ui.language > GANTRY_LANG > 系统语言
CLI_TEXT = {
    "zh": {
        "desc": "Gantry 命令行（headless）",
        "url_help": "服务地址（默认 {0}）",
        "token_help": "api_token（也可用环境变量 GANTRY_TOKEN，兼容旧名 CBP_TOKEN）",
        "timeout_help": "HTTP 超时秒数",
        "lang_help": "界面语言（默认取 config.json ui.language / GANTRY_LANG / 系统语言）",
        "run_help": "跑一个 Agent 任务",
        "task_help": "任务内容",
        "workspace_help": "工作区",
        "session_help": "续接已有会话 ID",
        "sandbox_help": "沙箱档位",
        "plan_help": "计划模式（只读，产出方案后停）",
        "quiet_help": "不打印步骤摘要",
        "chat_help": "交互式对话（REPL）：直连服务持续聊（普通对话模式）",
        "stream_help": "流式逐字输出（默认开；--no-stream 关闭，整段返回）",
        "serve_help": "启动本地服务",
        "status_help": "健康检查",
        "fanout_help": "显式扇出：多个任务各派一个子代理",
        "fanout_task_help": "子任务（可重复；与 --goal 二选一）",
        "fanout_goal_help": "目标；配合 --split model 让模型拆分",
        "fanout_split_help": "none=用 --task；model=让模型拆 --goal",
        "serial_help": "强制顺序执行",
        "isolate_help": "每个子任务独立工作区副本",
        "merge_help": "任务成功后把副本合并回父工作区",
        "keep_ws_help": "保留隔离副本（默认清理）",
        "summary_help": "让模型汇总结果",
        "sessions_help": "列出会话",
        "tools_help": "列出工具",
        "sandbox_help2": "查看/切换沙箱档位",
        "plugins_help": "插件管理",
        "force_help": "允许降级/覆盖",
        "mcp_help": "MCP server 管理",
        "prompt": "你 ›",
        "banner": "gantry chat — 模型 {model}",
        "banner_session": "，续接会话 {sid}",
        "banner_hint": "输入消息回车发送。/model 选模型 · /session 切会话 · /workspace 工作区 · "
                       "/status 状态 · /new 新会话 · /help 帮助 · /exit 退出",
        "help": ("命令：\n"
                 "  /model             列出可用模型（当前打 *），然后**直接输入序号**选择\n"
                 "  /model <id|序号>    一步切换模型（本 REPL 内生效；支持前缀/包含匹配）\n"
                 "  /session           列出最近会话\n"
                 "  /session <id|序号>  切换会话（后续消息续接该会话）\n"
                 "  /workspace         查看当前工作区\n"
                 "  /workspace <路径>   设置工作区（下一条消息起新会话生效）\n"
                 "  /status            服务健康状态\n"
                 "  /clear             清屏\n"
                 "  /new               下一条消息起新会话\n"
                 "  /exit              退出"),
        "workspace_default": "（服务默认）",
        "workspace_now": "当前工作区：{0}",
        "workspace_set": "工作区已设置：{0}（下一条消息起新会话，工作区在会话创建时生效）",
        "pick_hint": "输入序号选择模型；空行或直接发消息取消选择。也可以一步到位：/model <id|序号>",
        "model_switched": "模型已切换：{0}",
        "model_out_of_range": "序号越界（1~{0}，用 /model 查看）",
        "model_no_match": "没有匹配的模型：{0}（用 /model 查看全部）",
        "models_empty": "（服务未返回任何模型）",
        "unavailable": "（不可用）",
        "model_list_failed": "（拿不到模型列表：{0}）",
        "sessions_empty": "（没有会话）",
        "session_switched": "会话已切换：{0}",
        "session_out_of_range": "序号越界（1~{0}，用 /session 查看）",
        "session_row_no_id": "该行没有会话 ID",
        "sessions_failed": "（拿不到会话列表：{0}）",
        "status_failed": "（拿不到服务状态：{0}）",
        "new_session": "（下一条消息起新会话）",
        "waiting": "（等待服务回复…）",
        "timeout_hint": "（60 秒没有响应：服务可能卡住，或旧版服务没有心跳。Ctrl+C 可退出）",
        "stream_failed": "（流式读取失败：{0}）",
        "stream_error": "（错误：{0}）",
        "turn_timeout": "（等待超时：服务仍在处理，可稍后重试，或调大 --timeout）",
        "health": "服务: {status} · 忙碌: {busy} · Copilot: {browser}（ready={ready}）",
        "connect_failed": "连不上服务 {0}（先运行 gantry serve）",
        "http_error": "HTTP 错误: {0}",
        "task_empty": "任务内容不能为空",
        "run_summary": "— {0} 步 · 会话 {1} · 工作区 {2}",
        "tools_count": "{0} 个工具：",
        "fanout_need": "至少给两个 --task，或用 --goal + --split model 让模型拆分",
        "fanout_summary": "父会话 {0} · 成功 {1} · 失败 {2} · {3}s",
        "plugins_need_source": "需要插件目录/来源（install）或插件名（uninstall）",
        "plugins_need_name": "需要插件名，例如 gantry plugins enable web-search",
        "mcp_need_name": "需要 --name",
        "mcp_need_spec": "需要 --command（stdio）或 --http-url（HTTP）",
        "unknown_action": "未知动作: {0}",
        "serve_missing": "找不到服务入口: {0}",
        "serve_deps": "缺少依赖：pip install -r requirements.txt",
        "version_help": "打印服务版本号",
        "logs_help": "查看服务日志（本地直读，服务未启动也能用）",
        "logs_missing": "找不到日志文件：{0}",
        "logs_n_help": "最后 N 行（默认 30）",
        "logs_f_help": "跟随模式（实时追加）",
        "logs_follow_hint": "（跟踪中，Ctrl+C 停止）",
        "logs_rotated": "（日志已轮转）",
        "run_interrupted": "已中断。任务在服务端的状态用 gantry sessions 查看。",
        "run_progress_default": "处理中",
    },
    "tw": {
        "desc": "Gantry 命令列（headless）",
        "url_help": "服務位址（預設 {0}）",
        "token_help": "api_token（也可用環境變數 GANTRY_TOKEN，相容舊名 CBP_TOKEN）",
        "timeout_help": "HTTP 逾時秒數",
        "lang_help": "介面語言（預設取 config.json ui.language / GANTRY_LANG / 系統語言）",
        "run_help": "執行一個 Agent 任務",
        "task_help": "任務內容",
        "workspace_help": "工作區",
        "session_help": "續接既有會話 ID",
        "sandbox_help": "沙箱檔位",
        "plan_help": "計畫模式（唯讀，產出方案後停）",
        "quiet_help": "不列印步驟摘要",
        "chat_help": "互動式對話（REPL）：直連服務持續聊（一般對話模式）",
        "stream_help": "串流逐字輸出（預設開；--no-stream 關閉，整段回傳）",
        "serve_help": "啟動本機服務",
        "status_help": "健康檢查",
        "fanout_help": "顯式扇出：多個任務各派一個子代理",
        "fanout_task_help": "子任務（可重複；與 --goal 二選一）",
        "fanout_goal_help": "目標；搭配 --split model 讓模型拆分",
        "fanout_split_help": "none=用 --task；model=讓模型拆 --goal",
        "serial_help": "強制依序執行",
        "isolate_help": "每個子任務獨立工作區副本",
        "merge_help": "任務成功後把副本合併回父工作區",
        "keep_ws_help": "保留隔離副本（預設清理）",
        "summary_help": "讓模型彙總結果",
        "sessions_help": "列出會話",
        "tools_help": "列出工具",
        "sandbox_help2": "檢視/切換沙箱檔位",
        "plugins_help": "外掛管理",
        "force_help": "允許降級/覆蓋",
        "mcp_help": "MCP server 管理",
        "prompt": "你 ›",
        "banner": "gantry chat — 模型 {model}",
        "banner_session": "，續接會話 {sid}",
        "banner_hint": "輸入訊息按 Enter 送出。/model 選模型 · /session 切會話 · /workspace 工作區 · "
                       "/status 狀態 · /new 新會話 · /help 說明 · /exit 離開",
        "help": ("命令：\n"
                 "  /model             列出可用模型（目前打 *），然後**直接輸入序號**選擇\n"
                 "  /model <id|序號>    一步切換模型（本 REPL 內生效；支援前綴/包含比對）\n"
                 "  /session           列出最近會話\n"
                 "  /session <id|序號>  切換會話（後續訊息續接該會話）\n"
                 "  /workspace         查看目前工作區\n"
                 "  /workspace <路徑>   設定工作區（下一則訊息起新會話生效）\n"
                 "  /status            服務健康狀態\n"
                 "  /clear             清除畫面\n"
                 "  /new               下一則訊息開新會話\n"
                 "  /exit              離開"),
        "workspace_default": "（服務預設）",
        "workspace_now": "目前工作區：{0}",
        "workspace_set": "工作區已設定：{0}（下一則訊息起新會話，工作區在會話建立時生效）",
        "pick_hint": "輸入序號選擇模型；空行或直接發訊息取消選擇。也可以一步到位：/model <id|序號>",
        "model_switched": "模型已切換：{0}",
        "model_out_of_range": "序號超出範圍（1~{0}，用 /model 查看）",
        "model_no_match": "沒有符合的模型：{0}（用 /model 查看全部）",
        "models_empty": "（服務未傳回任何模型）",
        "unavailable": "（不可用）",
        "model_list_failed": "（取不到模型清單：{0}）",
        "sessions_empty": "（沒有會話）",
        "session_switched": "會話已切換：{0}",
        "session_out_of_range": "序號超出範圍（1~{0}，用 /session 查看）",
        "session_row_no_id": "該列沒有會話 ID",
        "sessions_failed": "（取不到會話清單：{0}）",
        "status_failed": "（取不到服務狀態：{0}）",
        "new_session": "（下一則訊息開新會話）",
        "waiting": "（等待服務回覆…）",
        "timeout_hint": "（60 秒沒有回應：服務可能卡住，或舊版服務沒有心跳。Ctrl+C 可離開）",
        "stream_failed": "（串流讀取失敗：{0}）",
        "stream_error": "（錯誤：{0}）",
        "turn_timeout": "（等待逾時：服務仍在處理，可稍後重試，或調大 --timeout）",
        "health": "服務: {status} · 忙碌: {busy} · Copilot: {browser}（ready={ready}）",
        "connect_failed": "連不上服務 {0}（先執行 gantry serve）",
        "http_error": "HTTP 錯誤: {0}",
        "task_empty": "任務內容不能為空",
        "run_summary": "— {0} 步 · 會話 {1} · 工作區 {2}",
        "tools_count": "{0} 個工具：",
        "fanout_need": "至少給兩個 --task，或用 --goal + --split model 讓模型拆分",
        "fanout_summary": "父會話 {0} · 成功 {1} · 失敗 {2} · {3}s",
        "plugins_need_source": "需要外掛目錄/來源（install）或外掛名（uninstall）",
        "plugins_need_name": "需要外掛名，例如 gantry plugins enable web-search",
        "mcp_need_name": "需要 --name",
        "mcp_need_spec": "需要 --command（stdio）或 --http-url（HTTP）",
        "unknown_action": "未知動作: {0}",
        "serve_missing": "找不到服務入口: {0}",
        "serve_deps": "缺少依賴：pip install -r requirements.txt",
        "version_help": "列印服務版本號",
        "logs_help": "檢視服務日誌（本機直讀，服務未啟動也能用）",
        "logs_missing": "找不到日誌檔案：{0}",
        "logs_n_help": "最後 N 行（預設 30）",
        "logs_f_help": "追蹤模式（即時追加）",
        "logs_follow_hint": "（追蹤中，Ctrl+C 停止）",
        "logs_rotated": "（日誌已輪轉）",
        "run_interrupted": "已中斷。任務在服務端的狀態用 gantry sessions 查看。",
        "run_progress_default": "處理中",
    },
    "en": {
        "desc": "Gantry CLI (headless)",
        "url_help": "Service URL (default {0})",
        "token_help": "api_token (or the GANTRY_TOKEN env var; legacy CBP_TOKEN also works)",
        "timeout_help": "HTTP timeout in seconds",
        "lang_help": "UI language (default: config.json ui.language / GANTRY_LANG / system language)",
        "run_help": "Run an Agent task",
        "task_help": "Task content",
        "workspace_help": "Workspace",
        "session_help": "Resume an existing session ID",
        "sandbox_help": "Sandbox level",
        "plan_help": "Plan mode (read-only; stops after producing a plan)",
        "quiet_help": "Don't print the step summary",
        "chat_help": "Interactive chat (REPL): talk to the local service (plain chat mode)",
        "stream_help": "Stream output word by word (on by default; --no-stream returns the whole reply)",
        "serve_help": "Start the local service",
        "status_help": "Health check",
        "fanout_help": "Explicit fan-out: one sub-agent per --task",
        "fanout_task_help": "Sub-task (repeatable; mutually exclusive with --goal)",
        "fanout_goal_help": "Goal; with --split model the model splits it",
        "fanout_split_help": "none=use --task; model=let the model split --goal",
        "serial_help": "Force sequential execution",
        "isolate_help": "Isolated workspace copy per sub-task",
        "merge_help": "Merge the copy back after success",
        "keep_ws_help": "Keep isolated copies (cleaned up by default)",
        "summary_help": "Have the model summarize results",
        "sessions_help": "List sessions",
        "tools_help": "List tools",
        "sandbox_help2": "View/switch sandbox level",
        "plugins_help": "Manage plugins",
        "force_help": "Allow downgrade/overwrite",
        "mcp_help": "Manage MCP servers",
        "prompt": "you ›",
        "banner": "gantry chat — model {model}",
        "banner_session": ", resuming session {sid}",
        "banner_hint": "Type a message and press Enter. /model pick a model · /session switch sessions · "
                       "/workspace workspace · /status health · /new new session · /help help · /exit quit",
        "help": ("Commands:\n"
                 "  /model             List models (* marks current), then type a number to pick\n"
                 "  /model <id|number> Switch model in one step (prefix/contains match works)\n"
                 "  /session           List recent sessions\n"
                 "  /session <id|number> Switch session (later messages continue it)\n"
                 "  /workspace         Show the current workspace\n"
                 "  /workspace <path>  Set the workspace (takes effect with the next new session)\n"
                 "  /status            Service health\n"
                 "  /clear             Clear the screen\n"
                 "  /new               Next message starts a new session\n"
                 "  /exit              Quit"),
        "workspace_default": "(service default)",
        "workspace_now": "current workspace: {0}",
        "workspace_set": "workspace set: {0} (next message starts a new session; the workspace "
                         "applies at session creation)",
        "pick_hint": "Type a number to pick a model; empty line or a plain message cancels. "
                     "Or switch in one step: /model <id|number>",
        "model_switched": "Model switched: {0}",
        "model_out_of_range": "Out of range (1~{0}; use /model to list)",
        "model_no_match": "No matching model: {0} (use /model to list all)",
        "models_empty": "(service returned no models)",
        "unavailable": " (unavailable)",
        "model_list_failed": "(failed to fetch models: {0})",
        "sessions_empty": "(no sessions)",
        "session_switched": "Session switched: {0}",
        "session_out_of_range": "Out of range (1~{0}; use /session to list)",
        "session_row_no_id": "no session ID on that row",
        "sessions_failed": "(failed to fetch sessions: {0})",
        "status_failed": "(failed to fetch status: {0})",
        "new_session": "(next message starts a new session)",
        "waiting": "(waiting for the service to reply…)",
        "timeout_hint": "(no response for 60s: the service may be stuck, or it's an older "
                        "version without heartbeats. Ctrl+C to exit)",
        "stream_failed": "(stream read failed: {0})",
        "stream_error": "(error: {0})",
        "turn_timeout": "(timed out: the service is still working; retry later or raise --timeout)",
        "health": "service: {status} · busy: {busy} · Copilot: {browser} (ready={ready})",
        "connect_failed": "cannot reach the service at {0} (run `gantry serve` first)",
        "http_error": "HTTP error: {0}",
        "task_empty": "task content cannot be empty",
        "run_summary": "— {0} steps · session {1} · workspace {2}",
        "tools_count": "{0} tools:",
        "fanout_need": "give at least two --task, or --goal with --split model",
        "fanout_summary": "parent session {0} · ok {1} · failed {2} · {3}s",
        "plugins_need_source": "need a plugin dir/source (install) or a plugin name (uninstall)",
        "plugins_need_name": "need a plugin name, e.g. gantry plugins enable web-search",
        "mcp_need_name": "need --name",
        "mcp_need_spec": "need --command (stdio) or --http-url (HTTP)",
        "unknown_action": "unknown action: {0}",
        "serve_missing": "service entry not found: {0}",
        "serve_deps": "missing dependencies: pip install -r requirements.txt",
        "version_help": "Print the service version",
        "logs_help": "View service logs (read locally; works even when the service is down)",
        "logs_missing": "log file not found: {0}",
        "logs_n_help": "Last N lines (default 30)",
        "logs_f_help": "Follow mode (append live)",
        "logs_follow_hint": "(following; Ctrl+C to stop)",
        "logs_rotated": "(log rotated)",
        "run_interrupted": "Interrupted. Check the task's state on the service with `gantry sessions`.",
        "run_progress_default": "working",
    },
}

T: dict = CLI_TEXT["zh"]


def set_cli_lang(lang: str) -> None:
    """切换 CLI 文案语言（main 启动时按 detect_cli_lang 调用）。"""
    global T
    T = CLI_TEXT.get(lang, CLI_TEXT["zh"])


def detect_cli_lang() -> str:
    """语言优先级：--lang > config.json ui.language > GANTRY_LANG > Windows 界面语言。

    与托盘/WebUI 同一套判定：直接复用 gantry.tray.detect_lang，不在第三处
    重写一遍（三处不一致时同一台机器上托盘英文、CLI 中文会很怪）。
    """
    try:
        from .tray import detect_lang

        root = Path(__file__).resolve().parent.parent
        return detect_lang(root) or "zh"
    except Exception:                            # noqa: BLE001
        return "zh"


def _file_token() -> str:
    try:
        return (Path(__file__).resolve().parent.parent / "data" / "api_token").read_text(
            encoding="utf-8").strip()
    except OSError:
        return ""


def _client(args) -> httpx.Client:
    headers = {}
    token = getattr(args, "token", "") or DEFAULT_TOKEN or _file_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(base_url=getattr(args, "url", "") or DEFAULT_URL,
                        headers=headers, timeout=getattr(args, "timeout", 900))


def _fail(msg: str, code: int = 1) -> int:
    print(f"gantry: {msg}", file=sys.stderr)
    return code


def _get(client: httpx.Client, path: str) -> Any:
    r = client.get(path)
    r.raise_for_status()
    return r.json()


def _connect_fail(args) -> int:
    return _fail(T["connect_failed"].format(args.url or DEFAULT_URL))


def _http_detail(text: str, limit: int = 300) -> str:
    """把服务端错误正文剥成干净的一行原因（FastAPI 是 {\"detail\": ...}，
    可能还套一层 {\"detail\": {\"message\": ...}}）。剥不出就截断原样返回。"""
    text = str(text or "").strip()
    try:
        obj = json.loads(text)
    except Exception:                            # noqa: BLE001
        return text[:limit]
    if isinstance(obj, dict):
        d = obj.get("detail")
        if isinstance(d, dict):
            d = d.get("message") or json.dumps(d, ensure_ascii=False)
        if d:
            return str(d)[:limit]
        return json.dumps(obj, ensure_ascii=False)[:limit]
    return text[:limit]


# ────────────────────────── 子命令 ──────────────────────────

def cmd_run(args) -> int:
    """跑一个 Agent 任务（headless）。

    长任务不再"死终端"：POST 放工作线程，主线程连会话的 events SSE
    （/v1/agent/sessions/{sid}/events，快照 + 15s 心跳）画一行原位刷新的
    进度（步数/阶段/详情）；Ctrl+C 随时可中断（心跳让阻塞读保持可唤醒）。
    非 tty（管道/重定向）时跳过进度显示，只等最终结果。
    """
    if not args.task.strip():
        return _fail(T["task_empty"])
    sid = str(args.session or "").strip() or ("cli-" + uuid.uuid4().hex[:12])
    body = {
        "model": args.model,
        "stream": False,
        "agent_mode": True,
        "messages": [{"role": "user", "content": args.task}],
        "session_id": sid,
    }
    if args.workspace:
        body["workspace"] = args.workspace
    if args.plan:
        body["plan_mode"] = True
    if args.sandbox:
        body["sandbox_mode"] = args.sandbox
    result: dict = {}

    def _post():
        with _client(args) as c:
            try:
                result["r"] = c.post("/v1/agent/completions", json=body)
            except BaseException as exc:         # noqa: BLE001 - 异常传回主线程
                result["exc"] = exc

    worker = threading.Thread(target=_post, daemon=True)
    worker.start()
    if sys.stdout.isatty():
        try:
            _show_run_progress(args, sid, lambda: not worker.is_alive())
        except KeyboardInterrupt:
            print("\n" + T["run_interrupted"])
            return 130
        except Exception:                        # noqa: BLE001 - 进度失败不影响任务
            pass
    worker.join()
    if "exc" in result:
        exc = result["exc"]
        if isinstance(exc, httpx.ConnectError):
            return _connect_fail(args)
        return _fail(T["http_error"].format(exc))
    r = result["r"]
    if r.status_code >= 400:
        return _fail(f"HTTP {r.status_code}: {_http_detail(r.text)}")
    data = r.json()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    print(content.strip())
    if not args.quiet:
        steps = data.get("agent_steps") or []
        print("\n" + T["run_summary"].format(len(steps), data.get("session_id"),
                                             data.get("workspace")), file=sys.stderr)
    return 0


def _show_run_progress(args, sid: str, done_check) -> None:
    """Agent 任务期间的实况进度：一行状态栏（\\r 原位刷新）。

    会话可能还没建好（POST 线程刚起）：events 端点回 404 就退避重试。
    done_check 为真（POST 已结束）时收尾并清掉状态行，让答案从行首打印。
    """
    shown = ""
    while True:
        if done_check():
            break
        try:
            with _client(args) as c:
                with c.stream("GET", f"/v1/agent/sessions/{sid}/events",
                              timeout=60.0) as resp:
                    if resp.status_code == 404:
                        pass                        # 会话还没建好：退避重试
                    elif resp.status_code >= 400:
                        return
                    else:
                        for line in resp.iter_lines():
                            line = str(line or "")
                            if line.startswith(":"):
                                continue                # 心跳
                            ev = parse_sse_event(line)
                            if not ev:
                                continue
                            data = ev.get("data") if ev.get("type") == "runtime" else ev
                            if not isinstance(data, dict):
                                continue
                            parts = []
                            phase = str(data.get("phase") or "")
                            if phase and phase != "idle":
                                parts.append(phase)
                            detail = str(data.get("detail") or "")
                            if detail:
                                parts.append(detail)
                            text = " · ".join(parts) or T["run_progress_default"]
                            n = data.get("total_steps") or 0
                            if n:
                                text = f"[{n}] {text}"
                            if text != shown:
                                shown = text
                                sys.stdout.write("\r" + text[:110] + "   ")
                                sys.stdout.flush()
                    if done_check():
                        break
        except httpx.ReadTimeout:
            continue
        except httpx.ConnectError:
            time.sleep(0.5)
            continue
        except KeyboardInterrupt:
            raise
        time.sleep(0.3)                          # 404/断线后的退避
    if shown:
        sys.stdout.write("\r" + " " * min(len(shown) + 3, 110) + "\r")
        sys.stdout.flush()


def _model_rows(data: Any) -> list[dict]:
    """从 /v1/models 响应里取 {id, description, available} 行。"""
    return [m for m in ((data or {}).get("data") or []) if m.get("id")]


def format_models(models: list[dict], current: str) -> str:
    """编号列出模型，当前模型打 *；不可用（如未配 API Key）标注出来。"""
    lines = []
    for i, m in enumerate(models, 1):
        mark = "*" if m.get("id") == current else " "
        desc = str(m.get("description") or "")[:40]
        avail = "" if m.get("available", True) else T["unavailable"]
        lines.append(f" {mark}{i:>3}. {m['id']}  {desc}{avail}".rstrip())
    return "\n".join(lines) or T["models_empty"]


def pick_model(models: list[dict], spec: str, current: str) -> tuple[str | None, str]:
    """按 序号 / 完整 id / 前缀 / 包含 匹配模型。返回 (模型 id 或 None, 提示语)。"""
    ids = [str(m.get("id") or "") for m in models]
    if spec.isdigit():
        i = int(spec)
        if 1 <= i <= len(ids):
            return ids[i - 1], T["model_switched"].format(ids[i - 1])
        return None, T["model_out_of_range"].format(len(ids))
    if spec in ids:
        return spec, T["model_switched"].format(spec)
    for m in ids:
        if m.startswith(spec):
            return m, T["model_switched"].format(m)
    for m in ids:
        if spec.lower() in m.lower():
            return m, T["model_switched"].format(m)
    return None, T["model_no_match"].format(spec)


def format_sessions(rows: list[dict], current: str) -> str:
    """编号列出最近会话，当前会话打 *。"""
    lines = []
    for i, s in enumerate(rows[:10], 1):
        mark = "*" if str(s.get("id") or "") == current else " "
        lines.append(f" {mark}{i:>3}. {str(s.get('id') or '')[:24]:<24} "
                     f"{str(s.get('state') or '')[:10]:<10} "
                     f"{str(s.get('title') or '')[:50]}")
    return "\n".join(lines) or T["sessions_empty"]


def pick_session(rows: list[dict], spec: str, current: str) -> tuple[str | None, str]:
    """按 序号 选会话，或直接把 spec 当会话 ID（WebUI 里复制的 id 也能用）。"""
    if spec.isdigit():
        i = int(spec)
        if 1 <= i <= len(rows):
            sid = str(rows[i - 1].get("id") or "")
            if not sid:
                return None, T["session_row_no_id"]
            return sid, T["session_switched"].format(sid)
        return None, T["session_out_of_range"].format(len(rows))
    return spec, T["session_switched"].format(spec)


def format_health(d: dict) -> str:
    return T["health"].format(status=d.get("status"), busy=d.get("busy"),
                              browser=d.get("browser_state"),
                              ready=d.get("copilot_ready"))


def _chat_help() -> str:
    return T["help"]


def parse_sse_event(line: str) -> dict | None:
    """把一行 SSE 解析成事件 dict；非 data 行 / [DONE] / 空行 / 坏 JSON 返回 None。"""
    line = str(line or "").strip()
    if not line.startswith("data:"):
        return None
    payload = line[len("data:"):].strip()
    if payload in ("[DONE]", ""):
        return None
    try:
        obj = json.loads(payload)
    except Exception:                            # noqa: BLE001
        return None
    return obj if isinstance(obj, dict) else None


def _stream_chat_turn(c, body: dict, args) -> tuple[str, bool]:
    """发一轮流式普通对话：逐段打印回复。返回 (session_id, 是否继续)。

    连接失败抛 httpx.ConnectError（调用方统一报"连不上服务"）；
    读超时/坏流只在行内提示，不回滚会话。服务端没走 SSE（旧版本）时
    自动按整段 JSON 兜底，CLI 兼容新老服务。

    读超时收紧到 60s（服务端 15s 发一次 `: keepalive` 心跳会不断重置它）：
    没有心跳时一次阻塞读最长能卡满整个 HTTP 超时，Ctrl+C 的 KeyboardInterrupt
    要等读返回才能送达——表现就是"Ctrl+C 终止不了"（用户实测）。
    """
    sid = str(body.get("session_id") or "")
    with c.stream("POST", "/v1/agent/completions", json=body,
                  timeout=60.0) as resp:
        if resp.status_code >= 400:
            print(f"（HTTP {resp.status_code}: {_http_detail(resp.read().decode('utf-8', 'replace'))}）",
                  file=sys.stderr)
            return sid, True
        ctype = resp.headers.get("content-type") or ""
        if "text/event-stream" not in ctype:
            # 旧服务把 stream 当整段处理：按普通 JSON 兜底
            try:
                data = resp.json()
            except Exception:                    # noqa: BLE001
                return sid, True
            sid = str(data.get("session_id") or sid)
            content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            print("\n" + content.strip())
            return sid, True
        started = False
        waiting_shown = False
        try:
            for line in resp.iter_lines():
                line = str(line or "")
                if line.startswith(":"):
                    # 服务端心跳：首段内容到达前给个"还在等"的提示
                    if not started and not waiting_shown:
                        print(T["waiting"], end="", flush=True)
                        waiting_shown = True
                    continue
                ev = parse_sse_event(line)
                if ev is None:
                    continue
                if ev.get("session_id"):
                    sid = str(ev["session_id"])
                if ev.get("error"):
                    msg = ev["error"]
                    if isinstance(msg, dict):
                        msg = msg.get("message") or json.dumps(msg, ensure_ascii=False)
                    print(T["stream_error"].format(msg), file=sys.stderr)
                    continue
                delta = (((ev.get("choices") or [{}])[0] or {}).get("delta") or {})
                piece = delta.get("content")
                if piece:
                    if not started:
                        print()
                        started = True
                    sys.stdout.write(piece)
                    sys.stdout.flush()
        except httpx.ReadTimeout:
            print("\n" + T["timeout_hint"])
        except Exception as exc:                 # noqa: BLE001
            print("\n" + T["stream_failed"].format(exc), file=sys.stderr)
        if started or waiting_shown:
            print()
    return sid, True


def cmd_chat(args) -> int:
    """交互式对话（REPL）：直连本地服务的普通对话模式，与 WebUI 同一份会话。

    默认流式逐字输出（--no-stream 整段返回，旧服务自动兜底为整段）。
    命令：/model 选模型、/session 切会话、/status 服务状态、/new 新会话、
    /help 帮助、/exit（或 Ctrl+C）退出。
    """
    sid = str(getattr(args, "session", "") or "")
    model = args.model
    workspace = str(getattr(args, "workspace", "") or "")
    print(T["banner"].format(model=model)
          + (T["banner_session"].format(sid=sid) if sid else ""))
    print(T["banner_hint"])
    _models: list[dict] = []
    _sessions: list[dict] = []
    choosing_model = False
    with _client(args) as c:
        while True:
            try:
                line = input("\n" + T["prompt"] + " ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                if choosing_model:
                    choosing_model = False       # 空行退出选择模式
                continue
            if line in ("/exit", "/quit", ":q"):
                break
            if line in ("/clear", "/cls"):
                try:
                    print("\x1b[2J\x1b[H", end="")    # Windows Terminal / 支持 ANSI 的终端
                except Exception:                     # noqa: BLE001
                    pass
                try:
                    os.system("cls")                  # 旧 conhost 兜底
                except Exception:                     # noqa: BLE001
                    pass
                continue
            if line == "/new":
                sid = ""
                choosing_model = False
                print(T["new_session"])
                continue
            if line == "/help":
                print(_chat_help())
                continue
            if line == "/status":
                try:
                    print(format_health(_get(c, "/health")))
                except httpx.HTTPError as exc:
                    print(T["status_failed"].format(exc))
                continue
            if line == "/model" or line.startswith("/model "):
                spec = line[len("/model"):].strip()
                if not _models:
                    try:
                        _models = _model_rows(_get(c, "/v1/models"))
                    except httpx.HTTPError as exc:
                        print(T["model_list_failed"].format(exc))
                        continue
                if not spec:
                    print(format_models(_models, model))
                    choosing_model = True
                    print(T["pick_hint"])
                    continue
                new_model, msg = pick_model(_models, spec, model)
                print(msg)
                if new_model:
                    model = new_model
                choosing_model = False
                continue
            if line == "/session" or line.startswith("/session "):
                spec = line[len("/session"):].strip()
                if not _sessions:
                    try:
                        _sessions = _get(c, "/v1/agent/sessions").get("sessions") or []
                    except httpx.HTTPError as exc:
                        print(T["sessions_failed"].format(exc))
                        continue
                if not spec:
                    print(format_sessions(_sessions, sid))
                    continue
                new_sid, msg = pick_session(_sessions, spec, sid)
                print(msg)
                if new_sid:
                    sid = new_sid
                continue
            if line == "/workspace" or line.startswith("/workspace "):
                spec = line[len("/workspace"):].strip()
                if not spec:
                    print(T["workspace_now"].format(workspace or T["workspace_default"]))
                    continue
                workspace = spec
                # 服务端只在**会话创建**时认 workspace：换工作区必须开新会话
                sid = ""
                choosing_model = False
                print(T["workspace_set"].format(workspace))
                continue
            if choosing_model:
                # 选择模式：纯序号就是选模型（用户实测会这样操作——只输序号，
                # 结果被当成聊天消息发出去了）；其它输入退出选择、按消息发送。
                if line.isdigit():
                    i = int(line)
                    if 1 <= i <= len(_models):
                        model = str(_models[i - 1].get("id") or "")
                        print(T["model_switched"].format(model))
                    else:
                        print(T["model_out_of_range"].format(len(_models)))
                    continue
                choosing_model = False
            body = {"model": model, "stream": args.stream, "agent_mode": False,
                    "messages": [{"role": "user", "content": line}]}
            if sid:
                body["session_id"] = sid
            if workspace:
                body["workspace"] = workspace
            if args.stream:
                try:
                    new_sid, _keep = _stream_chat_turn(c, body, args)
                except httpx.ConnectError:
                    return _connect_fail(args)
                if new_sid:
                    sid = new_sid
                continue
            try:
                r = c.post("/v1/agent/completions", json=body)
            except httpx.ConnectError:
                return _connect_fail(args)
            except httpx.ReadTimeout:
                print(T["turn_timeout"])
                continue
            if r.status_code >= 400:
                print(f"（HTTP {r.status_code}: {_http_detail(r.text)}）", file=sys.stderr)
                continue
            data = r.json()
            sid = str(data.get("session_id") or sid)
            content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            print("\n" + content.strip())
    return 0


def cmd_serve(args) -> int:
    """启动本地服务（等价于 python start.py）。"""
    server = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "start.py")
    if not os.path.isfile(server):
        return _fail(T["serve_missing"].format(server))
    argv = [sys.executable, server]
    if args.port:
        os.environ["GANTRY_PORT"] = str(args.port)
        os.environ["CBP_PORT"] = str(args.port)  # 兼容旧名
    try:
        import uvicorn  # noqa: F401
    except Exception:
        return _fail(T["serve_deps"])
    os.execv(sys.executable, argv)
    return 0


def cmd_fanout(args) -> int:
    """显式扇出：每个 --task 派一个子代理，结果写回一个父会话。"""
    tasks = [t for t in (args.task or []) if t.strip()]
    if len(tasks) < 2 and not (args.goal and args.split == "model"):
        return _fail(T["fanout_need"])
    body = {"tasks": tasks, "model": args.model or "", "max_steps": args.max_steps}
    if args.workspace:
        body["workspace"] = args.workspace
    if args.goal:
        body["goal"] = args.goal
    if args.split:
        body["split"] = args.split
    for key, flag in (("serial", args.serial), ("isolate_workspace", args.isolate),
                      ("merge", args.merge), ("summary", args.summary),
                      ("keep_workspace", args.keep_workspace)):
        if flag:
            body[key] = True
    with _client(args) as c:
        try:
            d = c.post("/v1/agent/fanout", json=body)
        except httpx.ConnectError:
            return _connect_fail(args)
        if d.status_code >= 400:
            return _fail(f"HTTP {d.status_code}: {_http_detail(d.text)}")
        data = d.json()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(T["fanout_summary"].format(data.get("session_id"), data.get("succeeded"),
                                         data.get("failed"), data.get("seconds")))
        for r in data.get("results") or []:
            head = f"[{r['index']}] {'ok ' if r.get('ok') else 'ERR'}"
            print(f"{head} {str(r.get('content') or r.get('error') or '')[:200]}")
    return 0 if not data.get("failed") else 1


def cmd_status(args) -> int:
    with _client(args) as c:
        try:
            d = _get(c, "/health")
        except httpx.ConnectError:
            return _connect_fail(args)
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(format_health(d))
    return 0


def cmd_version(args) -> int:
    with _client(args) as c:
        try:
            d = _get(c, "/health")
        except httpx.ConnectError:
            return _connect_fail(args)
    if args.json:
        print(json.dumps({"name": d.get("name"), "version": d.get("version")},
                         ensure_ascii=False))
    else:
        print(f"{d.get('name') or 'gantry'} v{d.get('version') or '?'}")
    return 0


def cmd_logs(args) -> int:
    """服务日志（本地直读 data/logs/gantry.log）：服务挂了也能看。

    -f 跟随模式按文件大小增量读取，轮转（文件变小）时重新从头跟。
    """
    from .logcfg import log_file

    root = Path(__file__).resolve().parent.parent
    path = log_file(root)
    try:
        size = path.stat().st_size
    except OSError:
        return _fail(T["logs_missing"].format(path))
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return _fail(T["logs_missing"].format(path))
    for line in data.splitlines()[-args.n:]:
        print(line)
    if not args.follow:
        return 0
    # size 保持**字节**口径（上面 stat 的 st_size）：跟随循环用字节偏移 seek
    print(T["logs_follow_hint"])
    try:
        while True:
            time.sleep(1.0)
            try:
                new_size = path.stat().st_size
            except OSError:
                continue
            if new_size < size:
                size = 0                     # 轮转：从头跟
                print(T["logs_rotated"])
            elif new_size > size:
                with path.open(encoding="utf-8", errors="replace") as f:
                    f.seek(size)
                    chunk = f.read()
                size = new_size
                sys.stdout.write(chunk)
                sys.stdout.flush()
    except KeyboardInterrupt:
        return 0


def cmd_sessions(args) -> int:
    with _client(args) as c:
        d = _get(c, "/v1/agent/sessions")
    rows = (d.get("sessions") or [])[:args.limit]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for s in rows:
        print(f"{(s.get('id') or ''):<24} {(s.get('state') or ''):<10} "
              f"{str(s.get('title') or '')[:60]}")
    return 0


def cmd_tools(args) -> int:
    with _client(args) as c:
        d = _get(c, "/v1/agent/tools")
    items = d.get("tools") if isinstance(d, dict) else d
    names = [x.get("name") for x in items] if items and isinstance(items[0], dict) else items
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        print(T["tools_count"].format(len(names)))
        print("  " + " ".join(sorted(str(n) for n in names)))
    return 0


def cmd_sandbox(args) -> int:
    with _client(args) as c:
        if args.mode:
            r = c.post("/v1/agent/sandbox", json={"mode": args.mode,
                                                  "persist": args.persist})
            if r.status_code >= 400:
                return _fail(_http_detail(r.text))
            print(json.dumps(r.json(), ensure_ascii=False))
        else:
            print(json.dumps(_get(c, "/v1/agent/sandbox"), ensure_ascii=False))
    return 0


def cmd_plugins(args) -> int:
    with _client(args) as c:
        if args.action == "registry":
            print(json.dumps(_get(c, "/v1/plugins/registry"), ensure_ascii=False, indent=2))
            return 0
        if args.action in ("install", "uninstall"):
            if not args.name:
                return _fail(T["plugins_need_source"])
            payload = ({"source": args.name, "force": args.force}
                       if args.action == "install" else {"name": args.name})
            path = "/v1/plugins/install" if args.action == "install" else "/v1/plugins/uninstall"
            r = c.post(path, json=payload)
            if r.status_code >= 400:
                return _fail(_http_detail(r.text))
            print(json.dumps(r.json(), ensure_ascii=False))
            return 0
        if args.action == "list":
            d = _get(c, "/v1/plugins")
            for p in d.get("plugins") or []:
                flag = "on " if p.get("enabled") else "off"
                print(f"[{flag}] {p.get('name'):<14} {p.get('status'):<10} "
                      f"{(p.get('description') or '')[:50]}")
            return 0
        name = args.name
        if not name:
            return _fail(T["plugins_need_name"])
        r = c.post(f"/v1/plugins/{name}/{args.action}")
        if r.status_code >= 400:
            return _fail(_http_detail(r.text))
        print(json.dumps(r.json(), ensure_ascii=False))
    return 0


def cmd_mcp(args) -> int:
    with _client(args) as c:
        if args.action == "list":
            print(json.dumps(_get(c, "/v1/plugins/mcp/api/list"), ensure_ascii=False, indent=2))
            return 0
        if args.action == "add":
            if not args.name:
                return _fail(T["mcp_need_name"])
            spec = {}
            if args.command:
                spec["command"] = args.command
                spec["args"] = args.arg or []
            if args.http_url:
                spec["url"] = args.http_url
            if not spec:
                return _fail(T["mcp_need_spec"])
            r = c.post("/v1/plugins/mcp/api/add", json={"name": args.name, "spec": spec})
            if r.status_code >= 400:
                return _fail(_http_detail(r.text))
            print(json.dumps(r.json(), ensure_ascii=False))
            return 0
        if args.action == "remove":
            if not args.name:
                return _fail(T["mcp_need_name"])
            r = c.post("/v1/plugins/mcp/api/remove", json={"name": args.name})
            print(r.text[:300])
            return 0
    return _fail(T["unknown_action"].format(args.action))


# ────────────────────────── 解析入口 ──────────────────────────

def build_parser(lang: str = "zh") -> argparse.ArgumentParser:
    t = CLI_TEXT.get(lang, CLI_TEXT["zh"])
    # --lang 挂到公共父解析器上：子命令前后都能写（gantry --lang en chat 与
    # gantry chat --lang en 都合法——用户习惯把它放在子命令后面）。
    _langp = argparse.ArgumentParser(add_help=False)
    _langp.add_argument("--lang", default="", choices=["", "zh", "tw", "en"],
                        help=t["lang_help"])
    ap = argparse.ArgumentParser(prog="gantry", description=t["desc"])
    ap.add_argument("--url", default=DEFAULT_URL, help=t["url_help"].format(DEFAULT_URL))
    ap.add_argument("--token", default="", help=t["token_help"])
    ap.add_argument("--timeout", type=float, default=900.0, help=t["timeout_help"])
    ap.add_argument("--lang", default="", choices=["", "zh", "tw", "en"], help=t["lang_help"])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help=t["run_help"], parents=[_langp])
    p.add_argument("task", help=t["task_help"])
    p.add_argument("--model", default="copilot-auto")
    p.add_argument("--workspace", default="", help=t["workspace_help"])
    p.add_argument("--session", default="", help=t["session_help"])
    p.add_argument("--sandbox", default="", choices=["", "read-only", "workspace-write",
                                                     "danger-full-access"],
                   help=t["sandbox_help"])
    p.add_argument("--plan", action="store_true", help=t["plan_help"])
    p.add_argument("--json", action="store_true")
    p.add_argument("--quiet", action="store_true", help=t["quiet_help"])
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("chat", help=t["chat_help"], parents=[_langp])
    p.add_argument("--model", default="copilot-auto")
    p.add_argument("--session", default="", help=t["session_help"])
    p.add_argument("--workspace", default="", help=t["workspace_help"])
    p.add_argument("--stream", action=argparse.BooleanOptionalAction, default=True,
                   help=t["stream_help"])
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("serve", help=t["serve_help"], parents=[_langp])
    p.add_argument("--port", type=int, default=0)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("status", help=t["status_help"], parents=[_langp])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("version", help=t["version_help"], parents=[_langp])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_version)

    p = sub.add_parser("logs", help=t["logs_help"], parents=[_langp])
    p.add_argument("-n", type=int, default=30, help=t["logs_n_help"])
    p.add_argument("-f", "--follow", action="store_true", help=t["logs_f_help"])
    p.set_defaults(func=cmd_logs)

    p = sub.add_parser("fanout", help=t["fanout_help"], parents=[_langp])
    p.add_argument("--task", action="append", default=[], help=t["fanout_task_help"])
    p.add_argument("--goal", default="", help=t["fanout_goal_help"])
    p.add_argument("--split", default="none", choices=["none", "model"],
                   help=t["fanout_split_help"])
    p.add_argument("--model", default="")
    p.add_argument("--workspace", default="", help=t["workspace_help"])
    p.add_argument("--max-steps", type=int, default=40)
    p.add_argument("--serial", action="store_true", help=t["serial_help"])
    p.add_argument("--isolate", action="store_true", help=t["isolate_help"])
    p.add_argument("--merge", action="store_true", help=t["merge_help"])
    p.add_argument("--keep-workspace", action="store_true", help=t["keep_ws_help"])
    p.add_argument("--summary", action="store_true", help=t["summary_help"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fanout)

    p = sub.add_parser("sessions", help=t["sessions_help"], parents=[_langp])
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("tools", help=t["tools_help"], parents=[_langp])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_tools)

    p = sub.add_parser("sandbox", help=t["sandbox_help2"], parents=[_langp])
    p.add_argument("mode", nargs="?", default="")
    p.add_argument("--persist", action="store_true")
    p.set_defaults(func=cmd_sandbox)

    p = sub.add_parser("plugins", help=t["plugins_help"], parents=[_langp])
    p.add_argument("action", choices=["list", "enable", "disable", "reload",
                                     "install", "uninstall", "registry"])
    p.add_argument("name", nargs="?", default="")
    p.add_argument("--force", action="store_true", help=t["force_help"])
    p.set_defaults(func=cmd_plugins)

    p = sub.add_parser("mcp", help=t["mcp_help"], parents=[_langp])
    p.add_argument("action", choices=["list", "add", "remove"])
    p.add_argument("--name", default="")
    p.add_argument("--command", default="")
    p.add_argument("--arg", action="append", default=[])
    p.add_argument("--http-url", default="")
    p.set_defaults(func=cmd_mcp)
    return ap


def _argv_lang(argv: list[str]) -> str:
    """从命令行里直接找 --lang（可能出现在子命令前后任意位置）。"""
    for i, a in enumerate(argv):
        if a == "--lang" and i + 1 < len(argv):
            return argv[i + 1]
    return ""


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    lang = _argv_lang(argv)
    if lang not in CLI_TEXT:
        lang = detect_cli_lang()
    set_cli_lang(lang)
    args = build_parser(lang).parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except httpx.ConnectError:
        return _connect_fail(args)
    except httpx.HTTPError as exc:
        return _fail(T["http_error"].format(exc))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
