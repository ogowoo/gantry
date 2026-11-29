# Image Agent Phase 2 — 任务书（DSH 下发）

> 依据：任务书 §8 Phase 2 + DSH Phase 0 裁决 #6 + Phase 1 复查报告 §5（3 瑕疵）。
> 执行：Claude Code ｜ 复查：DSH ｜ 日期：2026-11-29
> 流程：先按本任务书细化 SPEC（模块 I/O），再实现；完成后 DSH 复查。

---

## 1. 范围

### A. Vision Provider 封装（决策 #6：接现有 Provider，不引新模型）
- 新增 `plugins/image-agent/vision.py`：调 `gantry.providers` 现有 vision 能力
  （base64 image block，kimi/anthropic 已实测）。
- 输入：项目 source 图 + 分析指令；输出**结构化 JSON**：
  ```json
  {"image_type": "logo|photo|screenshot|document|other",
   "width": 1200, "height": 800,
   "elements": [{"id": "el_1", "type": "person|background|text|logo|object",
                 "description": "...", "bbox": [x, y, w, h], "editable": true}],
   "colors": ["#rrggbb"], "notes": "..."}
  ```
- JSON schema 校验；解析失败重试 ≤2 次；Provider 失败/超时 → 返回 error 结构，
  **不破坏项目**；模型可配（插件 config `vision_model`），默认走现有默认 vision 模型。
- bbox 必须落在图内（校验时裁剪或拒绝），elements 可为空数组（诚实 > 编造）。

### B. EditPlan schema（`edit_plan.py`）
统一数据结构（落 `operations/edit_plan.json`）：
```json
{"plan_id": "plan-...", "task_text": "用户原话",
 "analysis": {…A 的结构…}, "status": "draft|awaiting_review|approved|rejected|executing|completed|failed",
 "steps": [{"step_id": "s1", "op": "crop|resize|remove_bg|note",
            "params": {…}, "reason": "为什么这一步", "status": "pending|done|failed|skipped"}],
 "review": {"required": true, "decided_by": null, "decided_at": null, "note": ""},
 "created": "...", "error": null}
```
- `note` 为说明性步骤（不执行，纯意图表达，如"保留人物"）。
- schema 校验：缺字段/非法 op/非法 params（复用 `ops_protocol.validate_op_params`）/
  step_id 重复 → 拒绝并列出全部问题（供模型重生成）。
- steps 可为空（任务无需操作 → 直接 completed，不强制编造步骤）。

### C. 规划流程（`planner.py`）
`plan(project, task_text) → EditPlan`：
1. 调 vision 分析（A）；
2. 把 task_text + 分析结果 + 可用操作清单（含参数约束）发给文本模型生成 EditPlan JSON；
3. schema 校验，不合规把问题清单回喂模型重生成 ≤2 次；
4. 落 edit_plan.json，status=awaiting_review。
- LLM 调用走 `gantry.providers` 文本通道；**测试必须 mock，CI 零网络依赖**。
- 模型选择：插件 config `planner_model`，默认会话模型。

### D. 人工确认流（状态机启用）
- API：`POST api/plan/approve {id}` → 逐步执行（每步 ops_protocol.execute → 落版本，
  input_version 链式传递）→ completed；`POST api/plan/reject {id, note?}` → 终态，项目不动。
- 单步失败：plan=failed，已完成步骤的版本**保留**（不静默回滚），error 记录失败步骤。
- 无 plan 或 plan 非 awaiting_review 时 approve/reject → 400。
- `review.decided_by` 记录 "user"（本地单用户），decided_at 落时间。

### E. UI（只改 imageagent.js/image-agent.html，不碰现有模块）
右栏加「AI 编辑」区：任务输入框 →「分析并生成计划」→ 步骤列表（op+params+reason
只读展示 + note 步骤斜体）→「批准执行」「拒绝」；执行后刷新版本/历史；三语 tr() 补键。

### F. 顺手处理 Phase 1 复查 3 瑕疵
1. **400 语义**：ops_protocol 的 ValueError 在 API 层映射 HTTPException(400)
   （dispatch 不吞状态码；处理器级测试断言 400 而非 500）。
2. **history 单记录**：ops_protocol.execute 改为 op_id 定位**更新**同一条记录
   （pending→running→completed/failed 状态流转写回），不再追加两条；
   读取端兼容旧的两条格式（迁移期不炸）；历史 UI 不变。
3. **v001 真 PNG**：project.create 时源图经引擎 read→write 转码为真 PNG 存 v001
   （source 原文件保持原字节不动）；`_api_project` source 分支按真实格式回
   Content-Type（png/jpg/webp…按扩展名映射）。

## 2. 红线
- 不碰 AgentRunner/提示词系统/会话存储/现有插件/现有 WebUI 模块（i18n.js 等）。
- Provider 全部 mock 测试；CI 零网络、零真实 API Key 依赖。
- 不引入新模型/新 pip 依赖（尤其不得引入 python-multipart）。
- **AI 生成内容不得直接写版本库**——必须 approved 后才执行（任务书核心原则）。
- P1 确定性语义与既有测试标准不许降（只能加不能删）。

## 3. 测试要求
- vision：合规输出解析 / 不合规重试 / Provider 异常降级 / bbox 越界处理。
- EditPlan：schema 校验全反例（缺字段/非法 op/非法 params/重复 step_id/空 steps 合法）。
- 状态机：draft→awaiting→approved→executing→completed；rejected 终态；
  步骤失败 plan=failed 且已完成版本保留；非 awaiting 状态 approve → 400。
- 全链路（mock LLM）：任务文本 → plan → approve → v002..vNNN 落盘 →
  history 单记录状态流转 → UI 数据接口返回 plan。
- 3 瑕疵各自回归测试（400 语义 / 单记录+旧格式兼容 / v001 真 PNG+Content-Type）。
- 全量回归绿。

## 4. 交付物
代码 + 测试 + `docs/IMAGE-AGENT-PHASE2-SPEC.md`（模块 I/O 细化）+
`docs/IMAGE-AGENT-PHASE2-REPORT.md`（验收对照/测试结果/已知问题/修改文件清单）。

## 5. 验收口径（任务书 §8 Phase 2 原文）
用户可以通过自然语言描述编辑要求，Agent 能生成合理的结构化计划，并在确认后执行。
