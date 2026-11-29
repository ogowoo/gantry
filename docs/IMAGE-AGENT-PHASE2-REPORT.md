# Image Agent Phase 2 — 验收报告（DSH 实施稿）

> 任务书：`IMAGE-AGENT-PHASE2-TASK.md`；模块 I/O：`IMAGE-AGENT-PHASE2-SPEC.md`。
> 说明：Claude Code 因会话权限受限（写文件/跑测试被拒）无法执行，Phase 2 由 DSH
> 按其已确认的设计方向实施；测试与真机证据如下，可按同标准复查。

## 1. 交付内容

| 模块 | 文件 | 说明 |
|---|---|---|
| Vision 封装 | `plugins/image-agent/vision.py` | 接 `gantry.providers` 现有 vision（不引新模型）；结构化 elements+bbox 输出；schema 校验+bbox 越界裁剪；不合规回喂重试 ≤2；Provider 异常降级不破坏项目；complete_fn 可注入（测试全 mock） |
| EditPlan schema | `plugins/image-agent/edit_plan.py` | 统一计划结构（plan_id/steps/review/status）；op 含 note 说明性步骤；params 复用 ops_protocol 校验；空 steps 合法；step_id 唯一 |
| 规划与确认流 | `plugins/image-agent/planner.py` | make_plan（vision→LLM→校验回喂≤2→awaiting_review）；approve（逐步执行、input_version 链式、失败步骤标 failed、后续 skipped、已完成版本保留）；reject 终态；依赖全注入 |
| API | `plugin.py` | `POST/GET api/plan`、`POST api/plan/approve|reject`；`_default_llm_fn` 选第一个**可用**（有 Key+模型）provider；ValueError→HTTP 400 |
| UI | `webui/image-agent.html` + `js/imageagent.js` | 右栏 AI 编辑区：任务输入→生成计划→步骤展示（note 斜体）→批准/拒绝；三语 tr() 补 14 键；项目切换自动刷新计划 |

## 2. 顺手处理的 Phase 1 复查 3 瑕疵（任务书 F）

| 瑕疵 | 修复 | 验证 |
|---|---|---|
| 参数错误 500 | 插件处理器统一 `_bad_request`：ValueError→HTTPException(400)，dispatch 层不动 | 真机 #6/#7：非法 crop、错误状态 approve 均 400 |
| history 两条 | `ops_protocol._upsert_history`：按 op_id 定位更新，单记录状态流转；旧格式数据兼容 | 真机 #5：history 单条 completed；P2 测试含旧格式兼容 |
| v001 非真 PNG / Content-Type 恒 png | `project.create` v001 经引擎转码真 PNG（source 原字节不动）；manifest 记 source_format；`_api_project` 按真实格式回 media_type | P2 测试：jpg 源 v001 魔数 \x89PNG、source 保持 jpg 字节 |

## 3. 真机实测（服务运行中，真实 LLM）

```
1 create: p20261129-143638-8092 png
2 plan: awaiting_review，deepseek/deepseek-chat 生成 2 步：
   s1 crop {x:100,y:60,width:200,height:180} — 按用户指定的位置和尺寸裁出中间偏左区域
   s2 resize {width:150} — 将裁剪结果的宽度缩放到 150 像素
3 approve: completed（s1/s2 done）
4 versions: v001-v003，current=v003
5 history: [(crop,completed),(resize,completed)]（单记录）
6 非法 crop(x=-5) → HTTP 400
7 已 completed 计划再 approve → HTTP 400
8 source 200（按真实格式）
9 新计划 → reject：rejected + note「不需要」
ALL PASS
```

## 4. 测试

| 套件 | 结果 |
|---|---|
| `tests/test_image_agent_p2.py`（16：vision 4 / schema 3 / planner 6 / 瑕疵回归 2+1） | 全绿 |
| P1 回归（test_image_agent_plugin 21 + test_image_engine 25，history 两条断言更新为单记录新契约） | 全绿 |
| 前端门（ui_id_refs / esm 严格解析 / invariants） | 全绿 |
| **全量回归** | **2347 tests，OK (skipped=2)**（基线 2331 + 16 新增） |

## 5. 验收对照（任务书 §8 Phase 2 原文）

> 用户可以通过自然语言描述编辑要求，Agent 能生成合理的结构化计划，并在确认后执行。

✅ 达成：自然语言「裁出中间偏左区域再缩放到 150」→ 真实 LLM 生成结构化 2 步计划
（参数合法、reason 清晰）→ awaiting_review → 用户批准 → 逐步执行落 v002/v003。

任务书 Phase 2 七项：① 视觉理解 Provider（vision.py 接现有，结构化输出）✅
② 统一 Provider 接口（complete_fn/llm_fn 注入式）✅ ③ 图片分析（schema+bbox）✅
④ 自然语言编辑计划（planner）✅ ⑤ 操作协议（P1 已有，P2 启用 plan 状态机）✅
⑥ 任务状态管理（draft→awaiting→approved→executing→completed/failed/rejected）✅
⑦ 人工确认机制（approve/reject API + UI）✅。

## 6. 已知问题与边界

1. **vision 分析依赖 vision=True 的 provider**：本机当前 providers 未配 vision 模型时
   自动降级为纯文本规划（analysis=null，计划仍可用）；配了 vision 模型即启用完整分析。
2. LLM 规划质量取决于所配文本模型；schema 校验保证不合规计划**不会**进入执行。
3. approve 逐步执行是同步的（步骤多/图大时请求耗时较长）；P3 可改后台任务+进度。
4. `_default_llm_fn` 取 providers 第一个可用者；要固定规划模型用插件 config
   `planner_model`（格式 `provider/model`）。
5. EditPlan 暂无「编辑后重新生成」入口（改任务文本重新 plan 即可覆盖）。

## 7. 修改文件清单

新增：`plugins/image-agent/{vision,edit_plan,planner}.py`、`tests/test_image_agent_p2.py`、
`docs/IMAGE-AGENT-PHASE2-{TASK,SPEC,REPORT}.md`。
修改：`plugins/image-agent/{plugin,ops_protocol,project}.py`、
`webui/image-agent.html`、`webui/js/imageagent.js`、
`tests/test_image_agent_plugin.py`（history 单记录契约断言更新）。
未改：核心任何文件、现有插件、现有 WebUI 模块、P1 引擎。
