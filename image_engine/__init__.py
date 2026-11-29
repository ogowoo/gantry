# -*- coding: utf-8 -*-
"""image_engine — Image Agent 本地图像处理引擎（独立包）。

约束（任务书 Phase 1 / DSH 裁决）：
- 依赖仅 numpy / opencv / Pillow，**禁止 import 任何 gantry.***（有测试钉住）；
- 全部操作为**确定性纯函数**：同输入 → 同输出，无随机种子；
- 引擎层**不写**项目的 source/ 原图（项目层的守卫在插件侧，引擎只对
  调用方给的数组做纯计算，落盘只走 write_image 显式目标路径）。
"""
from __future__ import annotations

__version__ = "0.1.0"

from .compare import diff_image, diff_stats  # noqa: F401
from .io import read_image, write_image  # noqa: F401
from .mask import apply_mask, ensure_mask  # noqa: F401
from .ops import crop, remove_bg, resize  # noqa: F401
