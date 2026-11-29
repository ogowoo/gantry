# Image Agent Phase 1 — 验收报告

> 任务书 §8 Phase 1 验收口径：上传一张图片，能够完成裁切、缩放、背景处理，
> 并保存新版本（+ 原图/结果对比 + 导出）。范围按 DSH 裁决 §4，模块 I/O 见
> `docs/IMAGE-AGENT-PHASE1-SPEC.md`。

## 交付内容

| 模块 | 文件 | 说明 |
|---|---|---|
| 图像引擎（独立包） | `image_engine/{__init__,io,ops,mask,compare}.py` | 纯 numpy/opencv/pillow，零 Gantry 依赖（测试钉住）；crop/resize/remove_bg 确定性纯函数 + Mask 统一表示 + 差异图；中文路径安全读写 |
| Gantry 插件 | `plugins/image-agent/{plugin.json,plugin.py,project.py,ops_protocol.py,README.md}` | 双入口：Agent 工具 ×3（写新文件不覆盖原图）+ 按钮 API（项目制）；项目版本库（source 只读、versions/vNNN、history.json）；操作协议状态机 |
| WebUI 独立页 | `webui/image-agent.html`、`webui/js/imageagent.js`、`webui/vendor/konva.js`（Konva 10.9.1 UMD） | 上传→三操作→并排/叠加/差异对比→版本→导出；页面自带三语 tr()，不依赖不修改任何现有前端模块 |
| 规格与报告 | `docs/IMAGE-AGENT-PHASE1-SPEC.md`、本报告 | 模块输入输出 + 验收 |

## 核心修改（最小清单，2 处）

1. `pyproject.toml` + `requirements.txt`：`opencv-python-headless>=4.10,<6`（DSH 裁决 #2）。
2. `gantry/tools.py`：`MUTATING_TOOLS` 增加 3 个图像写工具（read-only 沙箱合规）。
3. `gantry/ui_refs.py`：前端 id 完整性检查改为汇总 webui 下**所有** .html 的 id 定义
   （独立页面元素同样是真实存在的引用目标）——这是新增独立页带来的最小必要修正。

## 测试结果

- `tests/test_image_engine.py`：25 用例全绿（确定性逐字节、裁切越界、缩放比例冲突、
  洪泛/颜色去背景、Mask 尺寸校验、透明 PNG、中文路径、零 Gantry import）。
- `tests/test_image_agent_plugin.py`：20 用例全绿（项目布局、**原图只读**（chmod + 行为
  断言）、版本序列 v001→vNNN、导出回读、id 穿越守卫、协议三态流转、失败不破坏项目、
  工具写新文件不动原图、按钮 API 处理器级全链路、超大图拒绝）。
- 回归：ESM 迁移（含新页面的 .mjs 严格解析与跨模块命名合规）15、invariants 4、
  首轮提示 6 等——**本批 73 用例全绿**；引擎/插件改动不触碰 Agent 循环与现有页面。

## 验收对照（任务书 §8 / §九）

| 验收项 | 结果 |
|---|---|
| 上传图片 / 裁切 / 缩放 / 背景处理 / 保存新版本 | ✅ 按钮 API 全链路处理器级验证（crop→resize→remove_bg→v004）；待服务重启后补真机实测（见下） |
| 原图与结果图对比 / 叠加 | ✅ Konva 并排 + 叠加滑块 + 像素差异图 |
| 导出 | ✅ png/jpg，导出文件可被引擎回读 |
| 原图保护 | ✅ chmod 只读 + 结构上无写 source 的 API + 行为断言 |
| 版本管理 / 操作重复性 / Mask 尺寸 / 边界图 / 失败安全 | ✅ 逐项有测试（见上） |

## 已知问题与限制（Phase 1 范围红线内）

1. **真机实测待服务重启**：本机 Gantry 服务在验收时处于停止状态（用户手动停止），
   插件未在运行实例上加载；处理器级测试已覆盖全部业务逻辑，服务重启后启用插件
   即可用（启用命令见插件 README）。入口：插件面板「Image Agent」或直接打开
   `/ui/image-agent.html`。
2. 背景处理是确定性算法（边缘洪泛/目标色），主体与边缘相连的图效果有限——智能分割
   是 Phase 3（SAM 2 需先过 CPU 性能基准，见 Phase 0 §7.4）。
3. 暂不提供「删除历史版本」接口（任务书：不允许未经用户确认删除历史版本）；
   `version_retention` 配置预留、未启用自动清理。
4. AI 编辑计划（EditPlan）、Mask 编辑器、OCR、云端编辑分别属于 P2/P3/P4，未实现。
5. 差异图在前端做像素计算（降采样至 ≤800px 保流畅）；超大图对比以预览尺寸呈现。

## 下一阶段

Phase 2（AI 理解与编辑计划）：接入现有 vision Provider 的结构化分析（决策 #6）、
EditPlan schema 落地、操作协议 awaiting_review/approved/rejected 状态启用、人工确认流。
