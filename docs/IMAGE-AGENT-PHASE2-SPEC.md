# Image Agent Phase 2 — 模块输入输出规格（DSH 实施稿）

> 依据：`IMAGE-AGENT-PHASE2-TASK.md`（范围 A–F）。先定 I/O 再实现（任务书 §11.2）。
> 集成点已核实：`bridge.PROVIDERS[name].complete(model, messages)`（image_url block
> 自动转 anthropic image block）；插件 dispatch 只映射 PluginError→404，业务
> ValueError 由插件处理器自行转 HTTPException(400)。

---

## 1. `plugins/image-agent/vision.py` — 视觉理解封装

| 项 | 内容 |
|---|---|
| `ANALYSIS_KEYS` | image_type / width / height / elements / colors / notes |
| `async analyze(image_b64, width, height, *, model="", complete_fn=None, max_retries=2) -> dict` | 成功 `{ok:True, analysis:{…}}`；失败 `{ok:False, error:str}`（不抛） |
| `validate_analysis(data, width, height) -> dict` | 归一化 + 校验；bbox 越界裁剪到图内；elements 可空；非法 → ValueError 列全部问题 |

- `complete_fn(model, messages) -> str` 可注入（测试 mock）；默认解析
  `gantry.bridge.PROVIDERS` 中第一个 `vision=True` 的 provider。
- messages：`[{role:"user", content:[{type:"text",...},{type:"image_url",image_url:{url:"data:image/png;base64,..."}}]}]`。
- 解析：剥 ```json 围栏 → json.loads → validate；失败把错误清单回喂重试 ≤2。

## 2. `plugins/image-agent/edit_plan.py` — EditPlan schema

```json
{"plan_id":"plan-<ts>-<rand>","task_text":"...","analysis":{…}|null,
 "status":"draft|awaiting_review|approved|rejected|executing|completed|failed",
 "steps":[{"step_id":"s1","op":"crop|resize|remove_bg|note","params":{…},
           "reason":"...","status":"pending|done|failed|skipped"}],
 "review":{"required":true,"decided_by":null,"decided_at":null,"note":""},
 "created":"...","error":null}
```

| 函数 | 契约 |
|---|---|
| `new_plan(task_text, analysis) -> dict` | draft 骨架 |
| `validate_plan(plan) -> dict` | 归一化；step_id 唯一；op 合法；非 note 步骤 params 过 `ops_protocol.validate_op_params`；note 步骤 params 强制 {}；空 steps 合法；非法 → ValueError 列全部问题 |
| `save_plan(project_dir, plan)` / `load_plan(project_dir) -> dict|None` | `operations/edit_plan.json` |

## 3. `plugins/image-agent/planner.py` — 规划与确认流

| 函数 | 契约 |
|---|---|
| `build_planner_prompt(task_text, analysis) -> str` | 含可用操作清单+参数约束+输出 JSON 格式 |
| `parse_plan_json(raw) -> dict` | 剥围栏/截取首个 JSON 对象 → dict；失败 ValueError |
| `async make_plan(root, pid, task_text, *, vision_fn=None, llm_fn=None) -> dict` | vision→llm→validate（回喂 ≤2）→ 落盘 awaiting_review；vision 失败 → plan 带 analysis=null 继续（任务可纯文本规划） |
| `async approve(root, pid, *, decided_by="user", engine_fn, save_version_fn, source_file, current_version) -> dict` | 仅 awaiting_review 可批准（否则 ValueError）；note 步骤标 done；执行步骤走 ops_protocol.execute，input_version 链式；全成 → completed；某步失败 → plan=failed + error，已完成版本保留 |
| `reject(root, pid, note="", *, decided_by="user") -> dict` | 仅 awaiting_review；→ rejected 终态 |

依赖全部注入（vision_fn/llm_fn/engine_fn），CI 零网络。

## 4. `plugin.py` 扩展（API + 400 语义）

| 路由 | 输入 | 输出 |
|---|---|---|
| `POST api/plan` | `{id, task}` | `{ok, plan}`（awaiting_review） |
| `GET api/plan` | `?id=` | `{ok, plan}` 或 `{ok, plan:null}` |
| `POST api/plan/approve` | `{id}` | `{ok, plan}`（completed/failed） |
| `POST api/plan/reject` | `{id, note?}` | `{ok, plan}`（rejected） |

- 所有处理器包 `_bad_request()`：`ValueError → HTTPException(400, str)`（瑕疵 1；
  dispatch 层不动）。
- LLM 默认 `llm_fn`：`bridge.PROVIDERS` 文本 complete（取插件 config `planner_model`
  或第一个可用 provider 的默认模型）。

## 5. 瑕疵 2：history 单记录状态更新

`ops_protocol.execute`：
- `_append_history` → `_upsert_history(project_dir, record)`：按 op_id 定位更新，
  不存在则追加；pending/running/completed/failed 各状态点写回同一条。
- 读取端（project.load / UI）无需改：旧格式（同 op_id 多条）仍是合法列表，
  新格式单条；UI 已按列表渲染不受影响。

## 6. 瑕疵 3：v001 真 PNG + Content-Type

- `project.create`：source 写原始字节（不动）；`versions/v001.png` 经
  `image_engine.io.read_image`（从 bytes）→ `write_image` PNG 转码。
  解码失败 → ValueError("无法解码上传的图片")（创建前置校验，替代插件层 cv2 直调）。
- `_api_project`：`source` 按 `m["source_name"]` 扩展名映射 media_type
  （png/jpg/jpeg/webp/bmp/tif）；版本/导出恒 image/png（它们是真 PNG）。

## 7. UI 扩展（只改 imageagent.js / image-agent.html）

- 右栏「AI 编辑」区（`aiSec`）：任务输入 `#aiTask` → `#aiPlanBtn` 生成计划 →
  `#aiPlanBox` 渲染步骤（op+params+reason；note 斜体）→ `#aiApprove`/`#aiReject`。
- 计划状态徽标（awaiting_review/approved/…）；执行后刷新版本与历史。
- tr() 三语补 ~14 键；所有新元素 id 进 html（过 ui_refs 不变量）。

## 8. 测试矩阵

| 文件 | 覆盖 |
|---|---|
| `tests/test_image_agent_p2.py` | vision 合规/重试/降级/bbox 裁剪；plan schema 全反例+空 steps；planner mock 全链路；approve/reject 状态机；步骤失败保留版本；400 语义；history 单记录+旧格式兼容；v001 真 PNG（jpg 源）+Content-Type 映射 |
| 回归 | test_image_engine / test_image_agent_plugin / ui_id_refs / esm / invariants 全绿；全量回归绿 |

## 9. 文件清单

新增：`vision.py`、`edit_plan.py`、`planner.py`、`tests/test_image_agent_p2.py`、
`docs/IMAGE-AGENT-PHASE2-REPORT.md`。
修改：`plugin.py`（API+400+plan 路由）、`ops_protocol.py`（单记录）、
`project.py`（v001 转码）、`webui/image-agent.html`、`webui/js/imageagent.js`。
不改：核心任何文件、现有插件、现有 WebUI 模块、P1 测试。
