# -*- coding: utf-8 -*-
"""命令行入口（headless）：把服务当作本地 API 用，无需打开 WebUI。

设计取舍：CLI **不**在进程内初始化浏览器/桥接（那会把 Playwright 与 Edge 配置
拖进每次调用，且与服务里的会话状态不一致），而是走 HTTP 调同一个服务——
和 WebUI 看到的是同一份事实。

    gantry run "把 docs 里的死链列出来" --model kimi-coding/k3
    gantry run "重构 X" --plan          # 计划模式（只读，产出方案后停）
    gantry serve --port 8765
    gantry sessions / gantry tools / gantry plugins list / gantry mcp list / gantry sandbox
"""
from __future__ import annotations

import argparse
import json
import os

from .brand import env
import sys
from pathlib import Path
from typing import Any

import httpx

DEFAULT_URL = env("URL", "http://127.0.0.1:8765")
DEFAULT_TOKEN = env("TOKEN", "")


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


# ────────────────────────── 子命令 ──────────────────────────

def cmd_run(args) -> int:
    """跑一个 Agent 任务（headless），打印结果。"""
    if not args.task.strip():
        return _fail("任务内容不能为空")
    body = {
        "model": args.model,
        "stream": False,
        "agent_mode": True,
        "messages": [{"role": "user", "content": args.task}],
    }
    if args.session:
        body["session_id"] = args.session
    if args.workspace:
        body["workspace"] = args.workspace
    if args.plan:
        body["plan_mode"] = True
    if args.sandbox:
        body["sandbox_mode"] = args.sandbox
    with _client(args) as c:
        try:
            r = c.post("/v1/agent/completions", json=body)
        except httpx.ConnectError:
            return _fail(f"连不上服务 {args.url or DEFAULT_URL}（先运行 gantry serve）")
        if r.status_code >= 400:
            return _fail(f"HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    print(content.strip())
    if not args.quiet:
        steps = data.get("agent_steps") or []
        print(f"\n— {len(steps)} 步 · 会话 {data.get('session_id')} · "
              f"工作区 {data.get('workspace')}", file=sys.stderr)
    return 0


def _model_rows(data: Any) -> list[dict]:
    """从 /v1/models 响应里取 {id, description, available} 行。"""
    return [m for m in ((data or {}).get("data") or []) if m.get("id")]


def format_models(models: list[dict], current: str) -> str:
    """编号列出模型，当前模型打 *；不可用（如未配 API Key）标注出来。"""
    lines = []
    for i, m in enumerate(models, 1):
        mark = "*" if m.get("id") == current else " "
        desc = str(m.get("description") or "")[:40]
        avail = "" if m.get("available", True) else "（不可用）"
        lines.append(f" {mark}{i:>3}. {m['id']}  {desc}{avail}".rstrip())
    return "\n".join(lines) or "（服务未返回任何模型）"


def pick_model(models: list[dict], spec: str, current: str) -> tuple[str | None, str]:
    """按 序号 / 完整 id / 前缀 / 包含 匹配模型。返回 (模型 id 或 None, 提示语)。"""
    ids = [str(m.get("id") or "") for m in models]
    if spec.isdigit():
        i = int(spec)
        if 1 <= i <= len(ids):
            return ids[i - 1], f"模型已切换：{ids[i - 1]}"
        return None, f"序号越界（1~{len(ids)}，用 /model 查看）"
    if spec in ids:
        return spec, f"模型已切换：{spec}"
    for m in ids:
        if m.startswith(spec):
            return m, f"模型已切换：{m}"
    for m in ids:
        if spec.lower() in m.lower():
            return m, f"模型已切换：{m}"
    return None, f"没有匹配的模型：{spec}（用 /model 查看全部）"


def format_sessions(rows: list[dict], current: str) -> str:
    """编号列出最近会话，当前会话打 *。"""
    lines = []
    for i, s in enumerate(rows[:10], 1):
        mark = "*" if str(s.get("id") or "") == current else " "
        lines.append(f" {mark}{i:>3}. {str(s.get('id') or '')[:24]:<24} "
                     f"{str(s.get('state') or '')[:10]:<10} "
                     f"{str(s.get('title') or '')[:50]}")
    return "\n".join(lines) or "（没有会话）"


def pick_session(rows: list[dict], spec: str, current: str) -> tuple[str | None, str]:
    """按 序号 选会话，或直接把 spec 当会话 ID（WebUI 里复制的 id 也能用）。"""
    if spec.isdigit():
        i = int(spec)
        if 1 <= i <= len(rows):
            sid = str(rows[i - 1].get("id") or "")
            if not sid:
                return None, "该行没有会话 ID"
            return sid, f"会话已切换：{sid}"
        return None, f"序号越界（1~{len(rows)}，用 /session 查看）"
    return spec, f"会话已切换：{spec}"


def format_health(d: dict) -> str:
    return (f"服务: {d.get('status')} · 忙碌: {d.get('busy')} · "
            f"Copilot: {d.get('browser_state')}（ready={d.get('copilot_ready')}）")


def _chat_help() -> str:
    return ("命令：\n"
            "  /model             列出可用模型（当前打 *），然后**直接输入序号**选择\n"
            "  /model <id|序号>    一步切换模型（本 REPL 内生效；支持前缀/包含匹配）\n"
            "  /session           列出最近会话\n"
            "  /session <id|序号>  切换会话（后续消息续接该会话）\n"
            "  /status            服务健康状态\n"
            "  /new               下一条消息起新会话\n"
            "  /exit              退出")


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
            print(f"（HTTP {resp.status_code}: {resp.read().decode('utf-8', 'replace')[:200]}）",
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
                        print("（等待服务回复…）", end="", flush=True)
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
                    print(f"（错误：{msg}）", file=sys.stderr)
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
            print("\n（60 秒没有响应：服务可能卡住，或旧版服务没有心跳。Ctrl+C 可退出）")
        except Exception as exc:                 # noqa: BLE001
            print(f"\n（流式读取失败：{exc}）", file=sys.stderr)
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
    print(f"gantry chat — 模型 {model}" + (f"，续接会话 {sid}" if sid else ""))
    print("输入消息回车发送。/model 选模型 · /session 切会话 · /status 状态 · "
          "/new 新会话 · /help 帮助 · /exit 退出")
    _models: list[dict] = []
    _sessions: list[dict] = []
    choosing_model = False
    with _client(args) as c:
        while True:
            try:
                line = input("\n你 › ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                if choosing_model:
                    choosing_model = False       # 空行退出选择模式
                continue
            if line in ("/exit", "/quit", ":q"):
                break
            if line == "/new":
                sid = ""
                choosing_model = False
                print("（下一条消息起新会话）")
                continue
            if line == "/help":
                print(_chat_help())
                continue
            if line == "/status":
                try:
                    print(format_health(_get(c, "/health")))
                except httpx.HTTPError as exc:
                    print(f"（拿不到服务状态：{exc}）")
                continue
            if line == "/model" or line.startswith("/model "):
                spec = line[len("/model"):].strip()
                if not _models:
                    try:
                        _models = _model_rows(_get(c, "/v1/models"))
                    except httpx.HTTPError as exc:
                        print(f"（拿不到模型列表：{exc}）")
                        continue
                if not spec:
                    print(format_models(_models, model))
                    choosing_model = True
                    print("输入序号选择模型；空行或直接发消息取消选择。"
                          "也可以一步到位：/model <id|序号>")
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
                        print(f"（拿不到会话列表：{exc}）")
                        continue
                if not spec:
                    print(format_sessions(_sessions, sid))
                    continue
                new_sid, msg = pick_session(_sessions, spec, sid)
                print(msg)
                if new_sid:
                    sid = new_sid
                continue
            if choosing_model:
                # 选择模式：纯序号就是选模型（用户实测会这样操作——只输序号，
                # 结果被当成聊天消息发出去了）；其它输入退出选择、按消息发送。
                if line.isdigit():
                    i = int(line)
                    if 1 <= i <= len(_models):
                        model = str(_models[i - 1].get("id") or "")
                        print(f"模型已切换：{model}")
                    else:
                        print(f"序号越界（1~{len(_models)}）")
                    continue
                choosing_model = False
            body = {"model": model, "stream": args.stream, "agent_mode": False,
                    "messages": [{"role": "user", "content": line}]}
            if sid:
                body["session_id"] = sid
            if args.stream:
                try:
                    new_sid, _keep = _stream_chat_turn(c, body, args)
                except httpx.ConnectError:
                    return _fail(f"连不上服务 {args.url or DEFAULT_URL}（先运行 gantry serve）")
                if new_sid:
                    sid = new_sid
                continue
            try:
                r = c.post("/v1/agent/completions", json=body)
            except httpx.ConnectError:
                return _fail(f"连不上服务 {args.url or DEFAULT_URL}（先运行 gantry serve）")
            except httpx.ReadTimeout:
                print("（等待超时：服务仍在处理，可稍后重试，或调大 --timeout）")
                continue
            if r.status_code >= 400:
                print(f"（HTTP {r.status_code}: {r.text[:200]}）", file=sys.stderr)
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
        return _fail(f"找不到服务入口: {server}")
    argv = [sys.executable, server]
    if args.port:
        os.environ["GANTRY_PORT"] = str(args.port)
        os.environ["CBP_PORT"] = str(args.port)  # 兼容旧名
    try:
        import uvicorn  # noqa: F401
    except Exception:
        return _fail("缺少依赖：pip install -r requirements.txt")
    os.execv(sys.executable, argv)
    return 0


def cmd_fanout(args) -> int:
    """显式扇出：每个 --task 派一个子代理，结果写回一个父会话。"""
    tasks = [t for t in (args.task or []) if t.strip()]
    if len(tasks) < 2 and not (args.goal and args.split == "model"):
        return _fail("至少给两个 --task，或用 --goal + --split model 让模型拆分")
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
            return _fail(f"连不上服务 {args.url or DEFAULT_URL}")
        if d.status_code >= 400:
            return _fail(f"HTTP {d.status_code}: {d.text[:300]}")
        data = d.json()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(f"父会话 {data.get('session_id')} · 成功 {data.get('succeeded')} · "
              f"失败 {data.get('failed')} · {data.get('seconds')}s")
        for r in data.get("results") or []:
            head = f"[{r['index']}] {'ok ' if r.get('ok') else 'ERR'}"
            print(f"{head} {str(r.get('content') or r.get('error') or '')[:200]}")
    return 0 if not data.get("failed") else 1


def cmd_status(args) -> int:
    with _client(args) as c:
        try:
            d = _get(c, "/health")
        except httpx.ConnectError:
            return _fail(f"连不上服务 {args.url or DEFAULT_URL}")
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(format_health(d))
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
        print(f"{len(names)} 个工具：")
        print("  " + " ".join(sorted(str(n) for n in names)))
    return 0


def cmd_sandbox(args) -> int:
    with _client(args) as c:
        if args.mode:
            r = c.post("/v1/agent/sandbox", json={"mode": args.mode,
                                                  "persist": args.persist})
            if r.status_code >= 400:
                return _fail(r.text[:300])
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
                return _fail("需要插件目录/来源（install）或插件名（uninstall）")
            payload = ({"source": args.name, "force": args.force}
                       if args.action == "install" else {"name": args.name})
            path = "/v1/plugins/install" if args.action == "install" else "/v1/plugins/uninstall"
            r = c.post(path, json=payload)
            if r.status_code >= 400:
                return _fail(r.text[:300])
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
            return _fail("需要插件名，例如 gantry plugins enable web-search")
        r = c.post(f"/v1/plugins/{name}/{args.action}")
        if r.status_code >= 400:
            return _fail(r.text[:300])
        print(json.dumps(r.json(), ensure_ascii=False))
    return 0


def cmd_mcp(args) -> int:
    with _client(args) as c:
        if args.action == "list":
            print(json.dumps(_get(c, "/v1/plugins/mcp/api/list"), ensure_ascii=False, indent=2))
            return 0
        if args.action == "add":
            if not args.name:
                return _fail("需要 --name")
            spec = {}
            if args.command:
                spec["command"] = args.command
                spec["args"] = args.arg or []
            if args.http_url:
                spec["url"] = args.http_url
            if not spec:
                return _fail("需要 --command（stdio）或 --http-url（HTTP）")
            r = c.post("/v1/plugins/mcp/api/add", json={"name": args.name, "spec": spec})
            if r.status_code >= 400:
                return _fail(r.text[:300])
            print(json.dumps(r.json(), ensure_ascii=False))
            return 0
        if args.action == "remove":
            if not args.name:
                return _fail("需要 --name")
            r = c.post("/v1/plugins/mcp/api/remove", json={"name": args.name})
            print(r.text[:300])
            return 0
    return _fail(f"未知动作: {args.action}")


# ────────────────────────── 解析入口 ──────────────────────────

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="gantry", description="Gantry 命令行（headless）")
    ap.add_argument("--url", default=DEFAULT_URL, help=f"服务地址（默认 {DEFAULT_URL}）")
    ap.add_argument("--token", default="", help="api_token（也可用环境变量 GANTRY_TOKEN，兼容旧名 CBP_TOKEN）")
    ap.add_argument("--timeout", type=float, default=900.0, help="HTTP 超时秒数")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="跑一个 Agent 任务")
    p.add_argument("task", help="任务内容")
    p.add_argument("--model", default="copilot-auto")
    p.add_argument("--workspace", default="")
    p.add_argument("--session", default="")
    p.add_argument("--sandbox", default="", choices=["", "read-only", "workspace-write",
                                                     "danger-full-access"])
    p.add_argument("--plan", action="store_true", help="计划模式（只读，产出方案后停）")
    p.add_argument("--json", action="store_true")
    p.add_argument("--quiet", action="store_true", help="不打印步骤摘要")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("chat", help="交互式对话（REPL）：直连服务持续聊（普通对话模式）")
    p.add_argument("--model", default="copilot-auto")
    p.add_argument("--session", default="", help="续接已有会话 ID")
    p.add_argument("--stream", action=argparse.BooleanOptionalAction, default=True,
                   help="流式逐字输出（默认开；--no-stream 关闭，整段返回）")
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("serve", help="启动本地服务")
    p.add_argument("--port", type=int, default=0)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("status", help="健康检查")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("fanout", help="显式扇出：多个任务各派一个子代理")
    p.add_argument("--task", action="append", default=[],
                   help="子任务（可重复；与 --goal 二选一）")
    p.add_argument("--goal", default="", help="目标；配合 --split model 让模型拆分")
    p.add_argument("--split", default="none", choices=["none", "model"],
                   help="none=用 --task；model=让模型拆 --goal")
    p.add_argument("--model", default="")
    p.add_argument("--workspace", default="")
    p.add_argument("--max-steps", type=int, default=40)
    p.add_argument("--serial", action="store_true", help="强制顺序执行")
    p.add_argument("--isolate", action="store_true", help="每个子任务独立工作区副本")
    p.add_argument("--merge", action="store_true", help="任务成功后把副本合并回父工作区")
    p.add_argument("--keep-workspace", action="store_true",
                   help="保留隔离副本（默认清理）")
    p.add_argument("--summary", action="store_true", help="让模型汇总结果")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fanout)

    p = sub.add_parser("sessions", help="列出会话")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("tools", help="列出工具")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_tools)

    p = sub.add_parser("sandbox", help="查看/切换沙箱档位")
    p.add_argument("mode", nargs="?", default="")
    p.add_argument("--persist", action="store_true")
    p.set_defaults(func=cmd_sandbox)

    p = sub.add_parser("plugins", help="插件管理")
    p.add_argument("action", choices=["list", "enable", "disable", "reload",
                                     "install", "uninstall", "registry"])
    p.add_argument("name", nargs="?", default="")
    p.add_argument("--force", action="store_true", help="允许降级/覆盖")
    p.set_defaults(func=cmd_plugins)

    p = sub.add_parser("mcp", help="MCP server 管理")
    p.add_argument("action", choices=["list", "add", "remove"])
    p.add_argument("--name", default="")
    p.add_argument("--command", default="")
    p.add_argument("--arg", action="append", default=[])
    p.add_argument("--http-url", default="")
    p.set_defaults(func=cmd_mcp)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except httpx.ConnectError:
        return _fail(f"连不上服务 {getattr(args, 'url', DEFAULT_URL)}（先运行 gantry serve）")
    except httpx.HTTPError as exc:
        return _fail(f"HTTP 错误: {exc}")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
