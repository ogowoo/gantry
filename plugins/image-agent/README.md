# image-agent 插件（Phase 1）

通用 AI 图片编辑 Agent 的本地核心：图像引擎（`image_engine/`）+ 项目版本库 + 操作协议。

## 安装

1. 依赖：引擎需要 `numpy` / `Pillow` / `opencv-python-headless`（Gantry ≥ 本版本已内置声明）。
2. 插件目录 `plugins/image-agent/` 随 Gantry 发布自带；WebUI「插件管理」中启用即可
   （或 `data/plugins.json` 里把 `image-agent` 设为 enabled）。

## 使用

- **WebUI 编辑器**：插件面板 →「Image Agent」→ 打开 `/ui/image-agent.html`——
  上传图片建项目 → 裁切/缩放/背景处理 → 原图与结果并排对比（含叠加滑块）→
  保存版本 → 导出 PNG/JPG。
- **Agent 工具**（自然语言任务里可直接调用）：
  - `image_crop(path, x, y, width, height)` → 写 `<原名>_cropped.png`
  - `image_resize(path, width, height)` → 写 `<原名>_resized.png`
  - `image_remove_bg(path, method, tolerance)` → 写 `<原名>_bg.png` + `<原名>_mask.png`
  - 三个工具都**写新文件、绝不覆盖原文件**；read-only 沙箱下会被拒绝（已入 MUTATING_TOOLS）。

## 项目布局（工作区 `projects/<id>/`）

```
source/<原名>     原图（创建后只读）
masks/            掩码（P3 启用）
operations/       edit_plan.json（P2）+ history.json（操作协议记录）
versions/         v001.png（源图快照）→ vNNN.png（每次操作新版本）
exports/          导出产物
manifest.json     项目元信息
```

## 配置（插件管理页可改）

- `projects_dir`：项目根目录名（默认 `projects`，位于工作区下）
- `max_input_megapixels`：上传图片大小上限（默认 25MP）
- `remove_bg_tolerance`：背景容差默认值（默认 16）

## 边界与已知限制（Phase 1）

- 背景处理是**确定性算法**（边缘洪泛/目标色），适合主体不与边缘相连的图；
  智能分割（SAM 2）在 Phase 3。
- 暂不提供「删除历史版本」接口（任务书：不允许未经用户确认删除历史版本）。
- 操作历史随项目存 JSON；AI 编辑计划（EditPlan）在 Phase 2。
