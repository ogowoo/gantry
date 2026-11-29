# Image Agent Phase 3 — 任务书 + 模块规格（DSH 实施稿）

> 依据：任务书 §8 Phase 3 + DSH 裁决（SAM 2 纪律）+ 本机基准。
> 验收（任务书原文）：用户能够通过 AI 选取主体，再通过鼠标修正选区，并将结果应用到原图。

---

## 0. 分割方案裁决（DSH 纪律：基准先行，不达标不硬上）

| 方案 | 本机实测 | 结论 |
|---|---|---|
| SAM 2（tiny） | `sam2` 包未安装；需 pip 安装 + 下载 ~150MB checkpoint；torch CPU 推理预估 5–15s/图 | **不装入 P3**；segment.py 留 Provider 接口位，用户确认后才引入（新依赖红线） |
| rembg/u2net | 未安装（~170MB 模型） | 同上 |
| **cv2.grabCut** | **已内置（cv2 5.0）；203ms/图（300×400，5 iter）；合成图 IoU=1.000** | **P3 主分割引擎**：零新依赖、确定性参数、CPU 毫秒级 |

「AI 选取主体」链路：P2 vision 分析的 element bbox → GrabCut(bbox 初始化) → mask；
无分析时用户拖矩形/整图中心矩形初始化。GrabCut 是**确定性**（固定迭代与种子），
纳入引擎层可单测。

## 1. 范围（任务书 §8 Phase 3 七项对照）

| 任务书项 | P3 实现 |
|---|---|
| 1 接入 SAM 2 | 分割 Provider 接口（`segment.py`）+ GrabCut 实装；SAM2 接口占位（未安装返回可行动错误） |
| 2 Mask 显示 | 画布红色半透明叠加层（Konva Image 层，可开关） |
| 3 手动增删选区 | 画笔工具：add（白）/ erase（黑），笔刷大小可调 |
| 4 蒙版编辑 | 清除 / 反选 / 笔刷大小；mask 与源图同尺寸（引擎校验） |
| 5 图像叠加对比 | P1 叠加滑块保留；P3 加 mask 叠加开关 |
| 6 差异图 | P1 已有（复用） |
| 7 撤销和重做 | mask 编辑历史栈（前端快照栈，上限 20，Ctrl+Z/Y + 按钮）；版本级回退 P1 已有 |

**应用 mask 到原图**（验收闭环）：`fill`（选中区填色）/ `outline`（边缘描边）/
`remove_bg`（按 mask 去背）→ 落新版本。

## 2. 引擎新增（`image_engine/ops.py`，确定性纯函数）

| 函数 | 输入 | 输出 | 规则 |
|---|---|---|---|
| `segment_grabcut(img, rect, iter=3) -> mask` | BGR/BGRA + (x,y,w,h) + iter∈[1,10] | 0/255 uint8 (H,W) | rect 越界裁剪；裁后为空 → ValueError；GC_INIT_WITH_RECT，固定 iter（确定性） |
| `fill_mask(img, mask, color) -> img` | img + 0/255 mask + RGB | 同尺寸 img | mask 尺寸≠源 → ValueError；color 非法 → ValueError |
| `outline_mask(img, mask, color, width=2) -> img` | 同上 + width∈[1,20] | 同尺寸 img | 边缘 = dilate(mask)-erode(mask)；width 控制膨胀半径 |

Mask 统一 0/255 单通道（mask.py `ensure_mask` 复用校验）。

## 3. 插件新增（`plugins/image-agent/segment.py` + API）

| API | 输入 | 输出 |
|---|---|---|
| `POST api/segment` | `{id, bbox?:[x,y,w,h], element_id?:str, iter?:3}` | `{ok, mask:{width,height,fg_ratio}}`；无 bbox 时用 P2 计划 analysis 的首个 editable element bbox；都没有 → 图中心 60% 矩形；结果存 `masks/current.png` |
| `GET api/mask` | `?id=` | mask PNG（无 → 404） |
| `POST api/mask` | `{id, data_b64}` | 保存手改 mask（解码+尺寸必须等于源图，否则 400） |
| `POST api/mask/apply` | `{id, action:fill\|outline\|remove_bg, color?:[r,g,b], width?:2}` | 用 current mask 执行 → 落新版本 `{ok, operation}`；无 mask → 400 |

- `segment.py`：`providers()` 列表（grabcut 可用 / sam2 未安装+可行动提示）；
  `segment(img, bbox, iter, provider="grabcut")`。
- mask 存取走 project（masks/ 目录 P1 已建）；current mask 单份（编辑历史在前端）。

## 4. UI（只改 imageagent.html/js）

- 工具栏加：`#maskToggle`（叠加开关）、`#aiSegment`（AI 选取主体）、
  `#brushAdd`/`#brushErase`、`#brushSize`、`#maskUndo`/`#maskRedo`、
  `#maskClear`/`#maskInvert`、`#applyFill`/`#applyOutline`/`#applyBg`（+颜色/宽度）。
- Konva：mask 层 = Image(红色 tint 半透明)，编辑在离屏 canvas（与源图同尺寸），
  笔刷 mousemove 连续画线（add 白/erase 黑），实时更新叠加。
- 撤销重做：每次落笔前 push 快照（ImageData，上限 20）；undo/redo 恢复并重绘。
- 应用成功后：刷新版本 + 清 mask 编辑栈（mask 保留可继续改）。
- 三语 tr() 补 ~18 键；新元素 id 全进 html（ui_refs 门）。

## 5. 测试

| 层 | 覆盖 |
|---|---|
| 引擎 | segment_grabcut 合成图 IoU≥0.9、确定性（两次同 mask）、rect 越界/非法 iter；fill/outline 确定性、mask 尺寸校验、color/width 非法 |
| 插件 | segment API（显式 bbox / element 联动 / 中心回退）、mask 保存尺寸不符 400、apply 三动作各落新版本、无 mask apply → 400、SAM2 provider 报可行动错误 |
| 回归 | P1/P2 全绿；全量回归绿 |

## 6. 红线
- 不装 sam2/rembg/任何新 pip 依赖与模型权重（SAM2 留接口，启用需用户确认）。
- 不碰核心/现有插件/现有 WebUI 模块；P1/P2 测试标准不降。
- mask 编辑撤销重做是前端栈，不写入版本库（版本库只收 apply 产物）。

## 7. 文件清单
新增：`plugins/image-agent/segment.py`、`tests/test_image_agent_p3.py`、本文档。
修改：`image_engine/ops.py`（+3 函数）、`plugins/image-agent/plugin.py`（+4 API）、
`webui/image-agent.html`、`webui/js/imageagent.js`、`tests/test_image_engine.py`（+引擎用例）。
交付报告：`docs/IMAGE-AGENT-PHASE3-REPORT.md`。
