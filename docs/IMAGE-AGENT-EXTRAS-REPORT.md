# Image Agent 遗留三项 — 实施报告（SAM 2 / dashscope / 后台批量）

> 用户确认的 V1.0 遗留可选项，2026-11-29 全部完成。

## 1. SAM 2 实装（含基准纪律）

**安装路径**（官方渠道部分被墙后的可用路径）：
- 源码：GitHub codeload `facebookresearch/sam2@main`（55.9MB zip → `data/sam2/src/`，
  `pip install -e` 本地安装，`SAM2_BUILD_CUDA=0` 纯 CPU）；
- 权重：fbaipublicfiles 403 → **HuggingFace 镜像** `facebook/sam2-hiera-tiny`
  （148MB → `data/sam2/sam2_hiera_tiny.pt`）。

**CPU 基准**（任务书纪律：达标才接入）：

| 指标 | 实测 |
|---|---|
| 模型加载（一次性，懒加载单例） | ~12s |
| 单图分割（300×400，bbox prompt） | **1209ms** |
| 精度（合成椭圆 IoU） | **0.999**（score 0.985） |

结论：达标（任务书预警的"5-15s 不可流畅"在 tiny 上不成立），实装为
`segment` 的可选 provider；UI「AI 选取主体」旁下拉切换 GrabCut（快）/ SAM 2（准）。

**测试隔离发现**：torch 进 unittest 主进程后全量回归偶发死锁（CPU 停住，
与常驻 excel worker 子进程并存时触发）——SAM2 测试改为**子进程执行**
（主进程永不 import torch），回归恢复 295s 稳定完成。

## 2. dashscope 局部重绘实装

- `wanx2.1-imageedit` inpainting（异步任务：创建 → 轮询 → 下载，与 image-gen 同款模式）；
- **mask 语义差异在内部转换**：OpenAI（选中=透明）↔ 万相（选中=白色）——测试钉住；
- base64 data URI 传图（DashScope 支持）；
- 无 key → 可行动错误（真机验证 502 + "未配置 DASHSCOPE_API_KEY"）；
- providers() 按 env key 诚实标注可用性。

## 3. 批量改后台任务

- `POST api/batch` 加 `background:true`：≤200 项（同步保持 ≤20 兼容），
  立即返回 `task_id`；`GET api/batch-status?task_id=` 查 `{status,done,total,results}`；
- 任务级异常兜底落终态（不再可能永远 running）；内存注册表上限 50（FIFO 清理）；
- 每项独立成败语义与同步一致。

## 验证

```text
真机 E2E ALL PASS：
  providers 清单 sam2=可用（含基准注记）
  SAM2 API 分割 4.2s（含首次加载）→ remove_bg 闭环（背景透明/主体不透明）
  后台批量 3 项（2 成 1 败）状态机完整
  dashscope 无 key 502 可行动错误
全量回归 2375 tests OK (skipped=2)
```

## 新增依赖说明（用户已确认）

- `sam2`（本地 -e 安装）+ 其依赖 hydra-core/omegaconf/iopath/antlr4/portalocker；
- checkpoint 148MB 在 `data/sam2/`（不进 git）；
- torch 为 venv 既有（CPU 版），未新增。
- 未装：rembg、任何 GPU 组件。

## 修改文件

`plugins/image-agent/{segment,ai_edit,plugin}.py`、`webui/image-agent.html`、
`webui/js/imageagent.js`、`tests/test_image_agent_p6.py`（新）、
`tests/test_image_agent_p4.py`（dashscope 契约更新）、
`docs/IMAGE-AGENT-USER-GUIDE.md`。
