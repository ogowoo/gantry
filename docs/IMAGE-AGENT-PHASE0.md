# Image Agent Phase 0 — Gantry 现状调查与技术接入方案（Claude Code 独立审查稿）

> 项目：通用 AI 图片编辑 Agent（Image Agent V1.0）
> 阶段：Phase 0（现有项目调查），**未开始编写代码**
> 日期：2026-11-29
> 说明：本稿为 Claude Code 的独立调查结论，供与 DSH 的汇总结果交叉核对。
> 未与 DSH 对齐前，不进入 Phase 1。

---

## 0. 一句话结论

Image Agent 的 Agent 调度、审批、Provider、持久化、WebUI 骨架在 Gantry 里**全部有现成底座**，最佳接入方式是 **「独立图像处理引擎包 + Gantry 插件 + WebUI 内嵌页面」**：引擎与 Gantry 零耦合（纯 numpy/opencv/pillow），插件负责把引擎能力注册成 Agent 工具与 API，UI 复用现有 ESM 前端体系新开一个页面。
**最大的架构分歧点是任务书指定的「React + TypeScript + Konva」与 Gantry 现有「纯 ESM 无构建」前端体系的冲突**——本稿给出了两种裁决路径，需要双方拍板（见 §9）。

---

## 1. Gantry 当前架构（与 Image Agent 相关的部分）

### 1.1 系统定位与分层

Gantry 是本地 Agent 自动化平台（见 `docs/ARCHITECTURE.md` 基线）：

- **服务层**：Python + FastAPI（`app.py` / `start.py` 入口，`gantry/api.py` + `gantry/routes_*.py`），本机 127.0.0.1 运行，`api_token` 鉴权（`/v1/*` 全部需要）。
- **运行态**：`gantry/bridge.py` 模块级单例（配置、页面、会话存储、窗口池的 facade）。
- **Agent 层**：`gantry/agent.py` 的 `AgentRunner` 循环——提示词装配（`agent_prompt.py`）→ 动作解析（`agent_parse.py`）→ 工具分发（`ToolRegistry`）→ 验证门 → 结果回灌；支持批量动作、spill 落盘（超大结果不直接进上下文）、会话切换续跑。
- **浏览器/Provider 双通道**：Playwright 驱动 Edge 的 M365 Copilot 网页版；OpenAI 兼容 Provider 抽象（`gantry/providers.py`，**含 vision 能力**）。
- **持久化**：SQLite（`gantry/session_store.py`：sessions/messages/steps/file_events）+ `kb.db` + `tasks.db`（任务图）。
- **管理界面**：`webui/`——**纯 ESM、无构建步骤**（`index.html` → `boot.js`/`globals.js`/`i18n.js` 经典脚本 + `js/*.js` ES 模块，入口 `js/main.js` 把函数绑到 window）；三级 i18n（简/繁/英）。

### 1.2 插件体系（Image Agent 的主要挂载点）

`plugins/<name>/plugin.json`（`gantry` 字段：entry / permissions / contributes / config）+ 生命周期 load→setup→enable/disable→unload。`PluginContext` 提供：

| 能力 | 接口 | 证据 |
|---|---|---|
| Agent 工具 | `ctx.register_tool(name, fn, description, arguments, approval=False)` | `gantry/plugins.py:183` |
| HTTP API | `ctx.register_api(method, path, handler)` → `/v1/plugins/<name>/api/...` | `gantry/plugins.py:200` |
| 界面面板 | `ctx.register_panel({id,title,view:kv/list/table,api})` | `gantry/plugins.py:220` |
| 模型 Provider | `ctx.register_provider(name, cfg)`（OpenAI 兼容） | deepseek-web 插件实测 |
| 落盘 | `ctx.save_file(rel, data)` | `gantry/plugins.py` |
| 插件配置 | manifest `config` 默认值 + 插件管理页可改 | image-gen 插件 |

现成样板插件：**image-gen**（文生图：通义万相/OpenAI，自动回退策略，生成后落盘工作区 `generated/`——正是任务书「图像生成 Provider」的雏形）；**deepseek-web**（register_provider + 面板 + 状态缓存）；**kb**（可选重依赖的懒加载范式）。

### 1.3 与图片处理直接相关的现有资产

| 资产 | 现状 | 对 Image Agent 的意义 |
|---|---|---|
| `fileview.py` | IMAGE_EXT 识别 + 图片卡片展示 | 复用扩展名表与展示 |
| `preview.js` | 图片预览弹窗（打开/下载/外开） | 基础预览；画布编辑需新增 |
| `webui/js/composer.js` | 粘贴/拖拽附件上传（`data/uploads/`） | **图片上传入口直接复用**（`/v1/uploads/{name}`，名字白名单） |
| `kb_ocr.py` | **RapidOCR（ONNX、CPU、纯 Python、中文强）懒加载单例** + 可选 Xiaomi OCR | 任务书 P1 的 OCR Provider **基本已具备**，换个壳即用 |
| `snapshots.py` | SnapshotStore：逐回合 capture/diff/versions/回滚（保留 50） | 回滚/差异思路可复用；**不直接等于**项目版本库（见 §7.5） |
| `providers.py` | vision 标志 + base64 image block（kimi/anthropic 端点实测可用） | 视觉理解 Provider 直接走现有 Provider 体系 |
| `approvals.js` + 审批后端 | 「仅本次 / 整会话放行 / 拒绝」+ 参数摘要横幅 | 逐操作人工确认的**现成模式**（画布审批 UI 仍需新增） |
| `task_plan`（tasks.db） | 任务图：计划→任务→验收状态机 | 操作协议的状态机思想可参考，数据结构需插件自有 |

### 1.4 本机运行环境（实测）

- Windows 11 Pro（10.0.26300），Edge 自动化就绪（Playwright persistent context）。
- 项目 venv 已装：**opencv-python-headless 5.0.0.93、Pillow 13.0.0、numpy 2.5.4、onnxruntime 1.31.1、torch 2.15.0（cuda: False，纯 CPU）、torchvision、transformers 5.22.2**。
- ⚠️ 注意：`pyproject.toml` 的正式依赖**只声明了 Pillow/numpy**；opencv/torch/onnx 是 venv 里的「环境既有物」，不是项目依赖——新机器 `pip install .` 不会带上它们（见 §7.2）。
- 无 GPU（`torch.cuda.is_available() == False`）——与任务书「集成显卡环境必须优先保证 CPU 模式」一致，SAM 2 等必须过性能测试。

---

## 2. 可直接复用的模块（对照任务书 3.1 各层）

| 任务书模块 | 复用 Gantry 资产 | 复用方式 |
|---|---|---|
| Agent 调度（Agent Layer） | `AgentRunner` + 工具面裁剪 + 验证门 + 审批 + spill | Image Agent 的全部操作注册成 Agent 工具，自然语言任务直接进入现有循环，**零改动** |
| AI Provider Layer | `providers.py`（vision/base64）、image-gen 插件的文生图、kb_ocr 的 OCR | 视觉理解/图像生成/OCR 三个 Provider 全部有现成底座；分割 Provider 需新增 |
| Workflow Engine 的 Undo/版本 | `snapshots.py` 的 capture/diff/versions 思路 | 思路复用；实现需按 §4 新写项目级版本库 |
| Review 的「人工确认」 | 审批系统（仅本次/放行/拒绝 + 参数摘要 + 拒绝并取消） | 逐操作确认沿用此交互模式；画布/Mask 编辑器需新增 |
| 文件上传 | composer 附件 + `/v1/uploads` | 直接复用为图片上传 |
| 导出 | fileview 的下载入口 + 现有文件工具 | PNG/JPG 落盘后走现有下载/预览 |
| 配置/凭据管理 | Provider 凭据（env/安全配置）+ 插件 config | API Key 走现有 provider 体系（`api_key_env` 回退已有安全校验） |
| 测试设施 | `tests/` 体系 + CI 门（含 ESM 严格解析、Trusted Release） | 引擎的确定性操作单测直接入现有体系 |

**结论：任务书要求的「不重复开发 Agent 基础设施」成立——新增量集中在图像引擎本身 + 项目版本库 + 画布 UI 三块。**

## 3. 需要新增的模块

| 模块 | 内容 | 依赖 |
|---|---|---|
| `image_engine/`（独立包，P0） | 纯函数图像操作：`image_crop / image_resize / image_remove_bg / image_mask / image_fill_holes / image_outline / image_color_replace / image_quantize / image_compare / image_export`；Mask 统一为与源图同尺寸的数组/单通道 PNG；全部确定性、可单测 | numpy + opencv + Pillow **only**，不 import Gantry |
| `plugins/image-agent/`（P0-P4 逐步） | Gantry 插件：manifest（permissions: tools/api/files/providers）+ 项目库 + Agent 工具注册 + UI API + 面板/页面 |
| 项目与版本库（P0） | `projects/<project_id>/`：`source/`（只读原图）、`masks/`、`operations/edit_plan.json + history.json`、`versions/v001.png…`、`exports/`；项目清单落 SQLite 或 JSON index |
| EditPlan 数据协议（P1） | 统一 `edit_plan.json` schema + 操作协议（§5 的 JSON 状态机），插件内做 schema 校验，模型输出不合规即拒绝重生成 |
| 视觉分析 Provider 封装（P1） | 调现有 vision provider，输出**结构化**分析结果（image_type/elements[id,type,description,bbox,editable]），带 JSON schema 约束 |
| 画布 UI（P1 基础 / P3 完整） | 上传→分析→计划确认→执行→预览→修正→导出的工作流页面；Konva 画布（对比/叠加/缩放）；P3 加 Mask 编辑、画笔、撤销重做 |
| 分割 Provider（P3） | SAM 2 接入（本地 CPU 性能测试先行；达不到就云端分割或 RapidSAM/小模型） |
| 云端图像编辑 Provider（P4） | GPT Image 类：蒙版局部重绘、参考图输入、失败重试、本地/云端切换——image-gen 插件模式直接扩 |

## 4. 需要修改的模块（最小侵入原则）

| 修改 | 理由 | 侵入度 |
|---|---|---|
| `pyproject.toml` 增加 `opencv-python-headless`（P0 必须） | 引擎硬依赖；headless 包小、纯 CPU，符合环境约束 | 一行依赖；**需双方确认**（任务书禁止未经确认引入依赖） |
| 插件清单/plugins.py：**无 pip 依赖机制** → 沿用 kb 的「可选依赖 + 懒导入 + 可行动报错」范式，不新增机制 | 引擎不在时给「pip install …」提示 | 零改动（范式复用） |
| WebUI：新增 image-agent 页面路由（`/ui/image-agent` 静态页 + 服务端路由放行） | 现有 masks 是轻面板，放不下完整画布工作流；新增页而非改造现有页 | 新增一个静态文件 + 一条路由（参考现有 `/ui/` 服务方式） |
| 审批系统：无需改动——image 工具用 `approval=True` 注册即接入现有「仅本次/放行/拒绝」 | 人工确认（P1）与画布审批（P3）分阶段 | 零改动 |

**明确不修改**：AgentRunner 循环、提示词系统、会话存储、现有插件、webui 现有模块——全部通过插件与新增页面完成。

## 5. 本地运行依赖（含缺口）

| 依赖 | 现状 | 行动 |
|---|---|---|
| Python 3.13 + FastAPI/uvicorn/playwright | ✅ 已在 pyproject | 无 |
| numpy / Pillow | ✅ 已声明 | 无 |
| **opencv-python-headless** | ⚠️ venv 有、pyproject 无 | Phase 1 前置：补进 pyproject（待确认） |
| onnxruntime（RapidOCR 底座） | ⚠️ venv 有、未声明 | P1 OCR 时随 kb 同款可选依赖处理 |
| torch（SAM 2 底座） | ⚠️ venv 有（CPU）、未声明、体积大 | **不加入 pyproject**；SAM 2 作为 P3 可选依赖，独立安装引导 |
| Konva（前端画布） | ❌ 无 | 无需构建：CDN（离线则 vendor 单文件 ESM 进 webui/vendor/） |
| SQLite | ✅ 内置 | 无 |

## 6. 云端 API 依赖

| Provider | 用途 | 接入 |
|---|---|---|
| 现有 vision Provider（kimi/anthropic 等，base64 输入实测可用） | 视觉理解（P1） | 复用 `providers.py`，模型可配可切换 |
| 通义万相 / OpenAI 图像 | 文生图（P1 沿用）、云端编辑/局部重绘（P4） | image-gen 插件模式：env API Key + 回退策略 |
| RapidOCR 本地 | OCR（P1） | 已具备，本地零成本 |
| SAM 2 本地 / 云端分割 | 主体分割（P3） | 本地 CPU 性能测试不过则云端或轻量替代 |

所有云端调用沿用现有 Provider 体系的超时/重试/错误分类/凭据防外送校验（审核 ③-1 已加固）。

## 7. 潜在兼容性问题（必须拍板的）

1. **前端技术栈冲突（最高优先级分歧）**：任务书指定 React+TS+Konva 为 P0；Gantry 前端是纯 ESM 无构建体系，引入 React 等于引入 node 工具链与构建产物，违反「未经确认重构 Gantry」。**建议**：Phase 1-3 用原生 ESM + vendored Konva（Konva 与框架无关，画布能力完全够用），React 仅在「新页面完全独立构建、作为静态产物挂载」的前提下才考虑；此点与 DSH 对齐后定案。
2. **OpenCV 依赖归属**：见 §5。建议入 pyproject（headless、小体积），否则引擎安装体验断裂。
3. **插件无 pip 依赖机制**：不新造机制，沿用懒导入 + 可行动报错（kb 范式），Phase 5 再评估是否给插件加 `requires`。
4. **CPU-only 与 SAM 2**：torch CPU 推理 SAM 2 大概率无法流畅（任务书已预警）。P3 前必须做性能基准；备选：RapidSAM/轻量 onnx 分割模型、云端分割 Provider。
5. **会话快照 ≠ 项目版本库**：SnapshotStore 是「任务回合级」回滚（保留 50，按会话组织）；Image Agent 需要「项目级」版本树（source 只读、versions/vNNN、任意回退、禁止未经确认删除）——**新写独立实现**，只复用哈希/差异思路，不改造快照系统。
6. **原图只读保护**：引擎入口一律「读源图 → 复制到版本缓冲 → 在缓冲上操作」；source/ 目录在引擎层就拒绝写路径；测试项「原图保护」直接进 CI。
7. **确定性操作 vs 生成式操作分离**：OpenCV/Pillow 操作必须「同输入同输出」（测试钉住）；云端生成式操作天然不确定，标记 `deterministic: false` 并在计划里显式声明。
8. **中文文件名/路径**：Windows + UTF-8，全链路（上传名、versions 命名、引擎读写）沿用现有 `[A-Za-z0-9._-]` 白名单与显式 utf-8 读写约定。
9. **大图/极端比例**：任务书要求测试超大图、超长宽比、透明 PNG、低清图——引擎设输入尺寸上限（超限先下采样预览、原尺寸后台处理）与超时策略，防单张图打爆内存。

## 8. Phase 1 最小可行方案（待对齐后的实施骨架）

**模块边界**：

```
image_engine/            # 独立包：纯函数，numpy/opencv/pillow，零 Gantry 依赖
├── ops/                 # crop/resize/remove_bg/fill_holes/outline/color_replace/quantize
├── mask.py              # Mask 统一表示（与源图同尺寸）
└── compare.py           # 前后差异图

plugins/image-agent/     # Gantry 插件（P0 起）
├── plugin.json          # permissions: tools/api/files；config：上限/目录/保留数
├── plugin.py            # setup：注册工具 + API + 项目库
├── project.py           # 项目/版本库（source 只读、versions/vNNN、manifest.json）
└── ops_protocol.py      # 操作协议 JSON 状态机（pending→running→completed/failed→awaiting_review→approved/rejected）

webui/image-agent.html   # 独立页面（vanilla ESM + vendor/konva），三语 i18n 复用
webui/js/imageagent.js   # 页面逻辑：上传→预览→操作→对比→保存版本
```

**Phase 1 验收对照（任务书原文）**：「上传一张图片，能够完成裁切、缩放、背景处理，并保存新版本」——对应最小链路：
上传（复用 `/v1/uploads`）→ 项目创建（source 落盘）→ 三个引擎操作（按钮直调 + Agent 工具双入口）→ 版本落盘 `versions/v001.png` → 原图/结果并排对比（Konva 或 CSS 叠加）→ 导出下载。

**明确不做**（防过度设计）：不做 ComfyUI、不做 React 构建链、不做本地大模型、不改造 Agent 核心、P1 的 OCR/分割/云端编辑全部不进 Phase 1。

## 9. 待双方对齐的决策清单（给 DSH 汇总用）

1. 前端：原生 ESM + Konva（本稿建议）还是 React 独立构建？（§7.1）
2. OpenCV 是否入 `pyproject.toml` 正式依赖？（§7.2）
3. 项目库位置：工作区 `projects/` 还是 `data/image-agent-projects/`？（倾向工作区，天然随会话沙箱与快照体系走）
4. UI 形态：独立页面（本稿建议）还是插件面板内嵌？（§4）
5. 图像操作的双入口（UI 按钮直调 API vs Agent 工具）是否同时做——本稿建议同时做，按钮走 API 快路径，自然语言走 Agent 循环。
6. Vision 分析（P1）是否先接现有 vision Provider 做结构化输出，不引入新模型？

---

*本稿基于 2026-11-29 对 `main`（91531de / v0.12.0-beta.44）的代码调查。进入 Phase 1 前请 DSH 汇总核对，双方一致后按任务书 §11 的管理要求逐步实施。*
