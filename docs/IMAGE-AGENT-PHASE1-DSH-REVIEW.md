# Image Agent Phase 1 — DSH 复查报告

> 复查对象：commit `11336f8`（Claude Code Phase 1 交付）
> 复查人：DSH ｜ 日期：2026-11-29
> 结论：**复查通过（附 3 处 DSH 侧修复）**——真机全链路 10/10 实测通过。

---

## 1. 静态审查（对照任务书红线与 DSH 裁决）

| 检查项 | 结果 | 证据 |
|---|---|---|
| 引擎零 Gantry 依赖 | ✅ | `image_engine/` 全文无 gantry import（仅 docstring 提及） |
| 操作确定性 | ✅ | ops.py 纯函数、固定插值、洪泛固定步长种子；测试逐字节一致 |
| 原图只读（结构保证） | ✅ | project.py 无写 source 的 API + chmod 0o444 + sha256 记录 |
| 版本库 vNNN 序列 | ✅ | v001=源图快照起，save_version 递增，version_path 格式校验 |
| 操作协议状态机 | ✅ | pending→running→completed/failed；awaiting_review 等先定义未启用（符合 P1 范围） |
| 插件自加载不撞车 | ✅ | importlib 命名空间 `cbp_plugin_image_agent_*` |
| 核心修改最小 | ✅ | tools.py +3 行（MUTATING_TOOLS）、ui_refs 汇总 html、pyproject +opencv-headless |
| 独立页面不碰现有前端 | ✅ | 自带 tr()/api()，无 import 现有模块 |
| Agent 工具不覆盖原文件 | ✅ | 三个工具都写 `<stem>_<op>.png` 新文件 |
| 范围红线 | ✅ | 无 React/ComfyUI/本地大模型/EditPlan/Mask 编辑器（均按裁决留 P2+） |

## 2. 复查发现的缺陷与 DSH 侧修复（3 处）

### 缺陷 1（阻断）：独立页被静态路由 404
- **现象**：`/ui/image-agent.html` 与 `/ui/vendor/konva.js` 被 `web_ui_asset` 白名单拦截，
  页面根本打不开。验收报告称"零后端改动"不成立。
- **修复**：`routes_core.py` 白名单放行 `image-agent.html` + `vendor/` 目录。
- **回归测试**：`test_ui_id_refs.py::UiAssetRouteTests`——所有顶层 .html 与页面引用资产
  必须可被 /ui/ 服务（以后新增独立页再漏放行会立即红）。

### 缺陷 2（阻断）：上传依赖未声明的 python-multipart
- **现象**：`_api_create` 用 `request.form()`，venv 无 python-multipart → 上传 500。
  主界面上传先例是 JSON data URL（composer attachments），项目本无 multipart 依赖。
- **修复**：上传改 JSON `{name, filename, data_b64}`（前端 FileReader→base64），
  **零新依赖**，与项目先例一致；补 base64 非法输入测试。
- 涉及：`plugins/image-agent/plugin.py`、`webui/js/imageagent.js`、
  `tests/test_image_agent_plugin.py`（处理器测试同步改 JSON 契约）。

### 缺陷 3（协议漏洞）：crop 负坐标被静默放行
- **现象**：`validate_op_params("crop", {x:-5, y:0, w, h})` 全部参数都在且 w/h 合法时
  直接 return，忽略 `_int` 已记录的 x<0 问题；引擎层 `max(0,x)` 静默吞掉。
  既有测试只覆盖"缺参数"路径，没覆盖"全参数但坐标为负"。
- **修复**：crop 分支 return 前检查 problems；补 x/y 负坐标拒绝测试。
- 真机验证：修复前 `x=-5` 执行成功并推进版本（错误）；修复后 500 拒绝且项目停在 v004（正确）。

## 3. 真机实测（服务运行中，插件 API 全链路）

```
1  create: p20261129-123954-67fa v001（JSON base64 上传，中文文件名）
2  crop (50,40,300,220)      → completed → v002
3  resize width=150          → completed → v003
4  remove_bg border tol=20   → completed → v004（RGBA 输出）
5  versions: v001..v004 齐全，current=v004
6  history: pending→completed ×3（状态变迁日志式记录）
7  export final_v004.png 2533B
8  fetch source(400×300 RGB) / v002(300×220) / export(RGBA) 均 200
9  原图只读 mode=0o444 + sha256 与 manifest 一致（未被修改）
10 非法参数 x=-5 → 拒绝，项目保持 v004 不破坏
```

页面链路：`/ui/image-agent.html` 200（6.9KB）、`vendor/konva.js` 200（197KB）、
`js/imageagent.js` 200（15.8KB）。

## 4. 测试

| 套件 | 结果 |
|---|---|
| test_image_engine（25）+ test_image_agent_plugin（21，含新增 2）| 全绿 |
| test_ui_id_refs（9，含新增 UiAssetRouteTests 2） | 全绿 |
| test_esm_migration + test_invariants + test_tray | 全绿 |
| **全量回归** | **2331 tests，OK (skipped=2)** |

全量回归中连带修复的 3 处（复查改动的同步 + 一处测试隔离缺陷）：

4. `test_esm_migration` 的路由钉住正则同步为 `(?:js|css|img|vendor)` 并断言
   image-agent.html 在白名单（钉住测试与实现同步）。
5. `invariants.py` 白名单 stale 检查：独立 .html 页面（自身真实存在）不再要求被
   index.html 引用——否则每个独立页都会误报"可能已废弃"。
6. `test_tray.TrayTokenTests` 加 setUp/tearDown 统一隔离 GANTRY_API_TOKEN/GANTRY_TOKEN
   ——该类部分用例原本没 pop 环境变量，全量回归时被前序测试进程环境污染
   （单跑通过、全量失败的典型隔离缺陷）。

## 5. 已知小瑕疵（不阻断验收，建议 P2 顺手处理）

1. 参数校验失败返回 HTTP 500（ValueError 未映射 400）——拒绝行为正确，仅状态码语义。
2. history.json 每操作写 pending+final 两条（变迁日志式）——SPEC 未禁止，P2 定 EditPlan
   时可统一为单记录状态更新。
3. v001.png 内容是源图原始字节（jpg 源时扩展名与内容不一致）——imdecode 按内容解码
   不受影响，导出/读取均正常；P2 可统一转码为真 PNG。
4. `_api_project` 对 source 一律回 `image/png` Content-Type（jpg 源靠浏览器 sniff）——同上。

## 6. 验收结论

任务书 §8 Phase 1 验收口径全部满足：上传 → 裁切/缩放/背景处理 → 保存新版本 →
原图/结果对比（并排/叠加/差异）→ 导出；原图保护、版本管理、操作重复性、
失败安全均有测试与真机证据。**Phase 1 通过，可进入 Phase 2**（AI 理解与编辑计划：
vision Provider 结构化分析、EditPlan schema、awaiting_review 状态启用、人工确认流）。
