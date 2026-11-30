# Image Agent Phase 0 — DSH 汇总核对与裁决意见

> 对应稿件：`docs/IMAGE-AGENT-PHASE0.md`（Claude Code 独立调查稿）
> 日期：2026-11-29
> 状态：**调查通过，6 项决策已裁决，待项目所有者确认后进入 Phase 1**

---

## 1. 事实核查结果

对调查报告的 8 个关键声明逐一验证（当前 main）：

| 声明 | 验证 | 结论 |
|---|---|---|
| vision Provider 存在（base64 image block） | `providers.py:87,226` vision 标志 + anthropic 默认 | ✅ |
| RapidOCR 懒加载于 kb_ocr | `kb_ocr.py:2,24` 可选依赖 + 可行动报错 | ✅ |
| image-gen 插件为文生图样板 | `plugins/image-gen/`（plugin.json + providers） | ✅ |
| 插件可注册 tool/api/panel/save_file | `plugins.py:183,200,220,208` | ✅ |
| 上传接口 `/v1/uploads/{name}` | `routes_core.py:208` | ✅ |
| SnapshotStore 存在（会话级回滚） | `snapshots.py:27` | ✅ |
| 工具可声明 approval | `plugins.py:185` | ✅ |
| pyproject 仅声明 Pillow/numpy，opencv/torch 未声明 | `pyproject.toml:28-29` | ✅（缺口属实） |

**结论：报告事实基础可靠，架构判断成立。**

## 2. 六项决策裁决

| # | 议题 | Claude Code 建议 | DSH 裁决 | 理由 |
|---|---|---|---|---|
| 1 | 前端技术栈 | 原生 ESM + vendored Konva | **同意** | Gantry WebUI 全体系是无构建 ESM（boot/i18n/vendor），引 React 必须引入 node 构建链，违反任务书 §2.1「优先复用、不重构」；Konva 框架无关，画布能力（图层/蒙版/缩放/对比）覆盖 Phase 1–3 需求 |
| 2 | OpenCV 入 pyproject | 入（headless） | **同意** | 引擎硬依赖必须可安装复现；`opencv-python-headless` 纯 CPU 无 GUI 依赖，符合集成显卡环境约束；torch 不入（P3 再评估） |
| 3 | 项目库位置 | 工作区 `projects/` | **同意** | 工作区是沙箱/审批/快照的组织核心，用户项目文件应可见可管理；`data/` 是服务私有数据，放那里不利于导出和备份 |
| 4 | UI 形态 | 独立页面 | **同意** | 现有插件面板是轻量 kv/list/table，放不下三栏画布工作流；新增 `webui/image-agent.html` + `/ui/image-agent` 路由是纯增量，不碰现有页面 |
| 5 | 双入口 | UI 按钮 + Agent 工具同时做 | **同意** | 确定性操作（裁切/缩放/换色）走 API 快路径；复合任务走 Agent 循环 + Edit Plan；两路汇入同一引擎与同一操作协议，不重复实现 |
| 6 | Vision 接入 | 先接现有 vision Provider | **同意** | `providers.py` vision 已实测可用（kimi/anthropic base64），封装为结构化分析 Provider（JSON schema 约束 elements），不引入新模型，换模型只改配置 |

**六项全部按 Claude Code 建议方向对齐**——这与任务书 §2.1/§2.2 的约束（复用 Gantry 调度、不重构核心、本地优先、不过度设计）一致。

## 3. DSH 补充意见（对齐时一并确认）

1. **操作协议不复用 tasks.db**。任务图（tasks.db）是 Agent 长任务的状态机；任务书 §五的操作协议是 Image Agent 插件自有数据结构（`operations/edit_plan.json` + 状态 `pending→running→completed/failed→awaiting_review→approved/rejected`）。两者职责不同，插件侧做 schema 校验，模型输出不合规即拒绝重生成。调查报告 §3 已持此立场，确认。
2. **原图只读必须在引擎层强制**，不是约定：引擎入口统一「读 source → 复制到版本缓冲 → 缓冲上操作」，`source/` 路径在引擎层拒绝写入；CI 测试项「原图保护」钉死。报告 §7.6 方向正确，Phase 1 必须落地。
3. **确定性 vs 生成式分离**：OpenCV/Pillow 操作同输入同输出（测试钉住）；云端生成式操作标 `deterministic: false` 并在计划中显式声明。报告 §7.7 确认。
4. **SAM 2 纪律**：torch 不进 pyproject；P3 前必须做 CPU 性能基准，不达标则走轻量 onnx 分割（RapidSAM 类）或云端分割 Provider，不允许硬上。
5. **Phase 1 范围红线**（防过度设计）：不做 ComfyUI、不做 React 构建链、不做本地大模型、不改造 AgentRunner/提示词/会话存储/现有插件/现有 WebUI 模块；OCR、分割、云端编辑全部不进 Phase 1。

## 4. Phase 1 范围确认（按任务书 §8 验收口径）

**交付目标**：上传一张图片 → 裁切/缩放/背景处理 → 保存新版本 → 原图/结果对比 → 导出。

**模块边界**（与调查报告 §8 一致）：

```
image_engine/            # 独立包，numpy/opencv/pillow，零 Gantry import
├── ops/                 # crop / resize / remove_bg（P1 先这三项）
├── mask.py
└── compare.py

plugins/image-agent/     # Gantry 插件
├── plugin.json          # permissions: tools/api/files
├── plugin.py            # setup：注册工具 + API + 项目库
├── project.py           # 项目/版本库（source 只读、versions/vNNN、manifest.json）
└── ops_protocol.py      # 操作协议状态机 + schema 校验

webui/image-agent.html   # 独立页面（vanilla ESM + vendored Konva）
webui/js/imageagent.js
```

**Phase 1 必做**：图片上传（复用 `/v1/uploads`）、项目创建（source 只读落盘）、三个引擎操作（按钮直调 API + Agent 工具双入口）、版本落盘、原图/结果并排对比、PNG 导出、引擎单测（确定性 + 原图保护）。

**Phase 1 不做**：Edit Plan AI 规划（P2）、Mask 编辑器（P3）、OCR/分割/云端编辑（P1 后期/P3/P4）。

## 5. 流程确认

- 本裁决与调查报告一并构成 Phase 0 交付（任务书 §8 Phase 0 交付项：项目现状报告、技术架构建议、模块复用清单、实施计划——均已具备）。
- 待项目所有者确认后，按任务书 §11 进入 Phase 1：先定模块输入输出，再实施，Phase 1 结束跑全量测试并提交验收报告。
