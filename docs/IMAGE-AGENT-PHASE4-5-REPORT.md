# Image Agent Phase 4 + Phase 5 — 验收报告（DSH 实施稿）

> Phase 4 验收（任务书原文）：能够对指定区域进行生成式编辑，保留其他区域，并支持人工确认。
> Phase 5 验收（任务书原文）：系统可以稳定完成多个连续编辑任务，不会因为某个
> Provider 失败而破坏原始文件或其他任务。

---

## Phase 4：云端 AI 编辑

### 交付

| 任务书项 | 实现 |
|---|---|
| 1 接入 GPT Image 或同类 | `ai_edit.py`：OpenAI 兼容 `/images/edits`（gpt-image-1）；凭据走 env/config（与 image-gen 同款）；dashscope 局部重绘留 Provider 位（可行动提示） |
| 2 蒙版编辑调用 | 本地 mask（255=选中）→ OpenAI mask（选中=透明待编辑）语义转换（测试钉住）；`POST api/ai-edit` 用当前选区 |
| 3 参考图输入 | `reference_b64` 参数（作为第二 image[] 上传） |
| 4 失败重试 | 网络/5xx 重试 ≤1（可配）；**4xx 不重试**（测试钉住）；失败 → HTTP 502 + provider 错误，**不产生新版本** |
| 5 结果版本管理 | 结果落 vNNN；历史记录 `op=ai_edit, mode=cloud, deterministic:false, provider/model/attempts/prompt` |
| 6 云端/本地切换 | 本地确定性操作（P1/P3）与云端生成式并存；`GET api/ai-providers` 返回能力清单（可用性诚实标注），UI 可据此前置提示 |

### 「保留其他区域」的确定性保证
云端输出 resize 回源尺寸后，**mask 外像素用本地原图覆盖**（`np.where(keep, cloud, base)`）
——不依赖云端模型的自觉性。测试：云端整图涂绿 → mask 外像素等于原图。

### 人工确认
结果落新版本后用户在并排/叠加视图确认；不满意点旧版本即回退（版本只增不删）。

## Phase 5：稳定性与插件扩展

| 任务书项 | 实现 |
|---|---|
| 1 插件注册机制 | 复用现有 plugins.py（无改动）；image-agent 能力经 register_tool/api/panel 注册 |
| 2 任务日志 | 操作历史含 provider/mode/deterministic/attempts；ai_edit 失败不写入假成功 |
| 3 异常处理 | Provider 失败 502 不破坏项目（测试+真机）；批量单项失败独立记录 |
| 4 批量处理接口 | `POST api/batch`：≤20 项目同一确定性操作，逐项独立成败 |
| 5 导出接口 | 格式 +WebP（魔数验证）；`POST api/export-batch` 多版本导出，坏版本独立报错 |
| 6 自动化测试 | `tests/test_image_agent_p4.py` 9 用例（全 mock 零网络） |
| 7 用户使用文档 | `docs/IMAGE-AGENT-USER-GUIDE.md`（上手/AI 计划/云端重绘/批量/FAQ） |

## 真机实测（服务运行中，ALL PASS）

```
1  两项目创建
2  ai-providers：openai available=False（未配 Key，诚实标注）、dashscope 占位、grabcut=True
3  segment fg=18.8%
4  ai-edit 无 Key → 502「未配置 OPENAI_API_KEY…」；项目停在 v001（不破坏）✓ 预期降级
5  batch：2 ok / 1 failed（不存在 id 独立报错，好项目正常落版本）
6  export-batch：2 ok / 1 err（v999 不存在）
7  webp 魔数 RIFF ✓
```

## 测试

| 套件 | 结果 |
|---|---|
| `tests/test_image_agent_p4.py`（9：mask 语义翻转、dashscope 可行动、重试/4xx 不重试、合成保留区外、502 项目完整、批量部分失败、批量导出+webp） | 全绿 |
| 前端门（ui_id_refs / ESM / invariants） | 全绿 |
| **全量回归** | **2368 tests，OK (skipped=2)**（基线 2359 + 9 新增） |

## 已知边界

1. 真实云端重绘未在本机验证（未配 OPENAI_API_KEY）——降级路径（502+项目完整）已验证；
   配 Key 后即走真实 `/images/edits`。
2. dashscope 局部重绘（异步任务）未实装，Provider 清单如实标注。
3. 批量接口为同步执行（≤20 项）；超大批量后续可改后台任务。
4. ai_edit 的 multipart 用 httpx files（服务端无 python-multipart 依赖——是**客户端**行为）。

## 修改文件清单

新增：`plugins/image-agent/ai_edit.py`、`tests/test_image_agent_p4.py`、
`docs/IMAGE-AGENT-USER-GUIDE.md`、本报告。
修改：`plugins/image-agent/plugin.py`（+5 API）、`plugins/image-agent/project.py`
（导出 +webp）、`webui/image-agent.html`、`webui/js/imageagent.js`（AI 重绘区）。
零新 pip 依赖；未改核心与现有模块。

---

## V1.0 完成标准对照（任务书 §十）

- [x] 上传常见图片格式（png/jpg/webp/bmp/tif）
- [x] AI 理解图片内容（vision 结构化分析，P2）
- [x] AI 理解自然语言修改要求（planner，P2）
- [x] 生成结构化编辑计划（EditPlan schema，P2）
- [x] 调用本地 OpenCV 工具（引擎 8 操作）
- [x] 执行基础图像编辑（crop/resize/remove_bg/fill/outline/segment）
- [x] 显示真实修改结果（并排/叠加/差异/mask 叠加）
- [x] 人工修改 Mask（画笔增删/反选/清除/撤销重做，P3）
- [x] 对比原图与结果图（P1）
- [x] 撤销和恢复历史版本（版本库只增不删 + mask 编辑栈）
- [x] 配置云端 AI Provider（env/config，能力清单）
- [x] 云端调用失败错误处理（502 + 项目完整 + 4xx 不重试）
- [x] 导出 PNG（+JPG/WebP）
- [x] 基本自动化测试（73 个 image-agent 用例 + 全量 2368 绿）
- [x] 独立运行不依赖 Gantry 内部实现（引擎零 Gantry import；插件经公开插件机制）

**V1.0 全部达标。**
