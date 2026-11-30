# Image Agent Phase 1 — 模块输入输出规格

> 依据：任务书 §11.2「每个模块开发前先定义输入输出」+ DSH 裁决 `IMAGE-AGENT-PHASE0-DSH-REVIEW.md` §4。
> 范围红线：不碰 AgentRunner/提示词/会话存储/现有插件/现有 WebUI 模块（i18n.js 等一律不动）。
> Phase 1 验收口径（任务书 §8）：上传一张图片，能够完成裁切、缩放、背景处理，并保存新版本 + 原图/结果对比 + 导出。

---

## 1. `image_engine/` — 独立图像处理引擎

**依赖：仅 numpy / opencv / Pillow；禁止 import 任何 gantry.***。
**确定性约定：全部操作为纯函数（同输入 → 同输出），无随机种子、固定插值算法。**

### 1.1 `io.py`

| 函数 | 输入 | 输出 | 错误 |
|---|---|---|---|
| `read_image(path: str\|Path) -> np.ndarray` | 文件路径（png/jpg/jpeg/bmp/webp/tif） | BGR uint8（H,W,3）或 BGRA（带透明） | 不存在/格式不支持 → `ValueError`（中文可行动文案） |
| `write_image(path, img, fmt=None)` | 图像数组 + 目标路径 | 写盘成功返回 `Path`；PNG/JPG 由扩展名推断 | 空数组/路径无父目录 → `ValueError` |

### 1.2 `ops.py` — 三个确定性操作

| 函数 | 输入 | 输出 | 规则 |
|---|---|---|---|
| `crop(img, x, y, width, height)` | img + 矩形（int，≥0） | 裁切后图像 | 越界部分自动裁剪；裁切结果为空 → `ValueError("裁切区域在图片之外")`；不改变 dtype/通道 |
| `resize(img, width=None, height=None, scale=None)` | 三者至少给一个（int/float > 0） | 缩放后图像 | 只给宽/高时按比例；`scale` 与宽高互斥（都传 → ValueError）；缩小 INTER_AREA / 放大 INTER_CUBIC（固定） |
| `remove_bg(img, method="border", tolerance=16, target_color=None)` | method ∈ {border, color}；tolerance ∈ [0,255] | `(rgba_img, mask)`：RGBA 结果 + 0/255 uint8 单通道 mask（与源同 H,W） | border=从四边种子洪泛（RGB 距离 ≤ tolerance）；color=target_color 距离阈值；两者都需要 tolerance |

### 1.3 `mask.py`

| 函数 | 输入 | 输出 |
|---|---|---|
| `ensure_mask(mask, shape)` | 任意单通道数组 | 归一化 0/255 uint8；尺寸 ≠ (H,W) → `ValueError("Mask 尺寸必须与源图一致")` |
| `apply_mask(img, mask)` | img + 0/255 mask | 保留 mask>0 区域、其余置 0 |

### 1.4 `compare.py`

| 函数 | 输入 | 输出 |
|---|---|---|
| `diff_stats(a, b)` | 同尺寸两张图 | `{changed_ratio, mean_abs_diff}` |
| `diff_image(a, b)` | 同尺寸两张图 | 差异热图（BGR）——供 UI 叠加显示 |

---

## 2. `plugins/image-agent/` — Gantry 插件

### 2.1 `plugin.json`

```json
{
  "name": "image-agent",
  "version": "0.1.0",
  "description": "通用 AI 图片编辑 Agent——本地图像引擎 + 项目版本库（Phase 1）",
  "gantry": {
    "entry": "plugin.py",
    "permissions": ["tools", "api", "files", "ui"],
    "config": {
      "projects_dir": "projects",
      "max_input_megapixels": 25,
      "version_retention": 100,
      "remove_bg_tolerance": 16
    },
    "allow_uninstall": true
  }
}
```

### 2.2 `project.py` — 项目与版本库（工作区 `projects/<id>/`）

布局（任务书 §六）：

```
projects/<id>/
├── source/<原名>        # 原图：创建后只读（chmod 只读 + 代码层拒绝写）
├── masks/               # 掩码（P3 启用，Phase 1 建目录）
├── operations/
│   ├── edit_plan.json   # Phase 1 空骨架
│   └── history.json     # 操作记录数组（ops_protocol 写入）
├── versions/v001.png …  # 每次操作产生新版本
├── exports/
└── manifest.json        # {id, name, created, source_name, current_version, source_sha256}
```

| 方法 | 输入 | 输出 |
|---|---|---|
| `create(root, name, filename, data) -> dict` | 工作区根 + 项目名 + 源文件名 + 字节 | `{id, path, source, current_version:"v001"}`；写 source 后立即 chmod 只读 + 记 sha256 |
| `list(root) -> list[dict]` / `load(root, id) -> dict` | — | manifest 列表 / 单项目（含 versions 与 operations 摘要） |
| `save_version(root, id, data, fmt, note) -> dict` | 项目 + 图像字节 + 格式 + 备注 | `{version:"vNNN", path, bytes}`；manifest.current_version 更新 |
| `source_path(root, id) -> Path` | — | 源图路径（**唯一读入口**） |
| `export(root, id, version, fmt) -> dict` | 版本号 + 格式 | `{path, bytes}`（写 exports/final_<version>.<fmt>） |
| 守卫 | — | id 正则 `^p[0-9A-Za-z_-]{4,32}$`（防路径穿越）；**任何方法不接受写入 source/ 的路径**；`max_input_megapixels` 超限 → ValueError |

### 2.3 `ops_protocol.py` — 操作协议

- 状态机：`pending → running → completed | failed`；`awaiting_review / approved / rejected` 字段与校验**先定义**（P2 AI 计划启用），Phase 1 只走 completed/failed。
- `Operation`：`{op_id, op, input_version, parameters, provider:"opencv", mode:"local", deterministic:true, status, started_at, finished_at, result, error}`。
- `validate_op_params(op, parameters) -> dict`：crop 需 x/y/width/height 非负整数；resize 需 width/height/scale 至少一个正数；remove_bg 需 method∈{border,color}、tolerance∈[0,255]。不合规 → ValueError 列出全部问题。
- `execute(root, project_id, op, parameters, engine_fn) -> Operation`：校验 → pending → running → 调引擎 → 落新版本（save_version）→ completed 写 history.json；异常 → failed + error。

### 2.4 `plugin.py` — 双入口

**Agent 工具（3 个，写新文件、绝不覆盖原文件）**：

| 工具 | 参数 | 行为 | 返回 |
|---|---|---|---|
| `image_crop(path, x, y, width, height)` | 工作区相对路径 + 矩形 | 读 → engine.crop → 写 `<stem>_cropped.<ext>` | `{path, bytes, width, height}` |
| `image_resize(path, width, height)` | 路径 + 目标宽高 | 同上 → `<stem>_resized.<ext>` | `{path, bytes, width, height}` |
| `image_remove_bg(path, method, tolerance)` | 路径 + method/tolerance | engine.remove_bg → `<stem>_bg.png` + `<stem>_mask.png` | `{path, mask_path, bytes}` |

说明：三个工具名加入核心 `MUTATING_TOOLS`（`gantry/tools.py` 一行）——读-写工具必须遵守 read-only 沙箱（P0-05 不变量）；这是对核心唯一的最小修改，已在报告中标明。

**API（页面按钮快路径，flat 路径 + query/body，dispatch 按签名传 request）**：

| 路由 | 输入 | 输出 |
|---|---|---|
| `GET api/projects` | — | 项目列表 |
| `POST api/projects` | multipart：file + name | 创建结果（含 id） |
| `GET api/project` | query：id、which=source\|vNNN | 图像字节（Response，image/png） |
| `POST api/project-op` | body：id、op、params | Operation 记录（含新版本号） |
| `POST api/project-export` | body：id、version、fmt | `{path, filename}` |

**面板**：`register_panel(view="markdown")` —— 项目概览 + 「打开图像编辑器」入口链接（`/ui/image-agent.html`）。

---

## 3. WebUI 独立页面

- `webui/image-agent.html` + `webui/js/imageagent.js`（ES 模块）+ `webui/vendor/konva.js`（Konva 10.9.1 UMD，已 vendor）。由现有 `/ui/{asset}` 静态路由直接服务，**零后端改动**。
- 页面自带三语 `tr()`（约 30 个键，不依赖/不修改现有 i18n.js）；`api()` 本地实现（`X-Gantry-Token` 取 localStorage `gantry-token`，与主界面一致）。
- 布局三段：左=项目列表/上传；中=Konva 画布（源图 / 结果**并排** + 差异**叠加滑块**）；右=操作参数（裁切数值输入、缩放、背景处理容差）+ 版本列表 + 导出按钮。
- 操作历史：显示 ops_protocol 的 history.json 记录。

## 4. 依赖与核心修改（最小清单）

1. `pyproject.toml`：`"opencv-python-headless>=4.10,<6"`（DSH 裁决 #2）。
2. `gantry/tools.py`：`MUTATING_TOOLS` 增加 `image_crop/image_resize/image_remove_bg` 三行（沙箱合规，唯一核心修改）。

## 5. 测试矩阵（任务书 §九 对照）

| 检查项 | 测试 |
|---|---|
| 原图保护 | 项目 source chmod 只读 + store 无任何写 source API + 工具从不覆盖原文件 |
| 版本管理 | create→op×3→v001…v004 可逐版读取 |
| 操作重复性 | 同参数两次执行 → 字节级一致（确定性） |
| Mask 尺寸 | remove_bg mask.shape == 源 (H,W) |
| 图像尺寸 | resize 输出符合指定尺寸/比例 |
| 边界图 | 透明 PNG、超长宽比、超大图（>max_megapixels 拒绝） |
| 导出 | 导出文件可被引擎读回 |
| 失败安全 | 非法参数 → ValueError + 项目状态不破坏 |
| 前端 | ESM 严格解析（现有门自动覆盖 js/imageagent.js） |

## 6. 文件清单

```
image_engine/__init__.py, io.py, ops.py, mask.py, compare.py
plugins/image-agent/plugin.json, plugin.py, project.py, ops_protocol.py, README.md
webui/image-agent.html, webui/js/imageagent.js, webui/vendor/konva.js
tests/test_image_engine.py, tests/test_image_agent_plugin.py
docs/IMAGE-AGENT-PHASE1-REPORT.md（验收报告）
pyproject.toml（+1 依赖）、gantry/tools.py（+3 行）
```
