# Image Agent Phase 3 — 验收报告（DSH 实施稿）

> 任务书+规格：`IMAGE-AGENT-PHASE3-SPEC.md`（含分割方案基准裁决）。
> 验收口径（任务书 §8 Phase 3 原文）：用户能够通过 AI 选取主体，再通过鼠标修正
> 选区，并将结果应用到原图。

## 1. 分割方案裁决落地（DSH 纪律：基准先行）

| 方案 | 本机基准 | 结论 |
|---|---|---|
| SAM 2 | 未安装（需新 pip 依赖 + ~150MB 权重，CPU 5-15s/图预估） | **未装入**；`segment.py` 留 Provider 接口位，调用返回可行动错误（"需用户确认后引入"）——零新依赖红线守住 |
| **cv2.grabCut** | **203ms/300×400（5 iter）；合成主体 IoU=1.000** | **P3 主引擎**：OpenCV 内置、确定性（固定迭代）、CPU 毫秒级 |

## 2. 交付内容

| 模块 | 实现 |
|---|---|
| 引擎 +3 操作 | `segment_grabcut`（rect 初始化，确定性，IoU 测试钉住）/ `fill_mask`（选中区填色）/ `outline_mask`（膨胀差分描边，宽度 1-20）——全部纯函数、尺寸/参数校验 |
| 分割 Provider | `plugins/image-agent/segment.py`：providers() 列表（grabcut 可用 / sam2 可行动错误）；bbox 缺省走图中心 60% 矩形（确定性回退） |
| API ×4 | `POST api/segment`（bbox / element_id 联动 P2 分析 / 中心回退 → masks/current.png）、`GET api/mask`、`POST api/mask`（手改保存，尺寸=源图强制）、`POST api/mask/apply`（fill/outline/remove_bg → 落版本 + 历史） |
| UI Mask 编辑器 | 显示选区开关（红色半透明叠加）/ AI 选取主体 / 画笔增选·删选（笔刷 4-80）/ 撤销·重做（快照栈上限 20，Ctrl+Z/Y）/ 反选 / 清除 / 颜色选择 + 填充·描边·去背三应用按钮；三语补 16 键 |
| 叠加对比/差异图 | 复用 P1（叠加滑块、差异图）；mask 叠加为本 Phase 新增 |

## 3. 真机实测（服务运行中，10/10 PASS）

```
1  create p20261129-172600-3237（白底+红椭圆主体）
2  segment bbox=[100,40,200,220] → fg=21.2%（grabcut）
3  GET mask 200，尺寸 300×400 与源图一致
4  手改 mask（中心挖 r=30 洞）→ 保存 fg=18.8%
5  fill(红) → v002
6  outline(绿,3px) → v003
7  remove_bg → v004（RGBA）
8  产物断言：背景 alpha=0 ✓ 手挖洞 alpha=0 ✓ 洞外主体 alpha=255 ✓
   ——「AI 选取 → 手修 → 应用到原图」闭环成立
9  versions v001-v004；历史 [mask_fill, mask_outline, mask_remove_bg]
10 无 mask 项目 apply → HTTP 400
```

## 4. 测试

| 套件 | 结果 |
|---|---|
| `tests/test_image_agent_p3.py`（12：引擎分割 IoU/确定性/校验、fill/outline、Provider 列表+SAM2 可行动错误、中心回退、API 全链路、尺寸不符 400、无 mask 400） | 全绿 |
| 前端门（ui_id_refs 新 id / ESM 严格解析 / invariants） | 全绿 |
| **全量回归** | **2359 tests，OK (skipped=2)**（基线 2347 + 12 新增） |

## 5. 验收对照（任务书 §8 Phase 3 七项）

1. 接入 SAM 2 → **分割 Provider 接口**（GrabCut 实装 + SAM2 占位，基准裁决记录）✅
2. Mask 显示 → 红色半透明叠加层 ✅
3. 手动增删选区 → 画笔 add/erase + 笔刷大小 ✅
4. 蒙版编辑 → 清除/反选/笔刷；尺寸与源图强制一致（引擎+API 双层校验）✅
5. 图像叠加对比 → P1 滑块 + P3 mask 叠加 ✅
6. 差异图 → P1 已有 ✅
7. 撤销和重做 → mask 编辑快照栈（20，Ctrl+Z/Y+按钮）+ 版本级回退（P1）✅

**验收原文达成**：AI 选取主体（bbox/element/中心 → GrabCut）→ 鼠标修正（画笔
增删、手挖洞保存）→ 应用到原图（fill/outline/remove_bg 落版本，产物像素级验证）。

## 6. 已知边界

1. GrabCut 是经典算法：主体与背景颜色相近/主体贴边时效果有限——这类场景等
   SAM 2（用户确认引入后 segment provider 一行切换）。
2. 画笔编辑在并排视图（side 模式）的当前图上进行；overlay/diff 模式只读。
3. mask 编辑历史在前端（刷新页面丢失）；已保存到服务端的 mask 不受影响。
4. apply 的 remove_bg 直接用 mask 作为 alpha（不再洪泛）；与原 remove_bg 操作
   （border/color 洪泛）并存，语义不同已在意图层面区分。

## 7. 修改文件清单

新增：`plugins/image-agent/segment.py`、`tests/test_image_agent_p3.py`、
`docs/IMAGE-AGENT-PHASE3-SPEC.md`、本报告。
修改：`image_engine/ops.py`（+3 函数）、`plugins/image-agent/plugin.py`（+4 API）、
`webui/image-agent.html`、`webui/js/imageagent.js`。
未改：核心、现有插件、现有 WebUI 模块、P1/P2 模块语义；零新 pip 依赖。
