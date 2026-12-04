# 更新日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)；
版本号规则与发布流程见 [docs/VERSIONING.md](docs/VERSIONING.md)。

## [Unreleased]

### Added
- 

### Changed
- 

### Fixed
- 

## [0.12.0-beta.53] - 2026-12-04

### Added
- **CLI chat REPL 内命令**：`/model` 列出可用模型（当前打 `*`、未配 Key 标
  「不可用」）；**列表后直接输序号即可选择**（选择模式——用户实测只会这样
  操作，裸序号曾被当成聊天消息发出），也可一步到位 `/model <id|序号|前缀|包含>`
  （后续消息直接进请求体）；`/session` 列出最近会话与 `/session <id|序号>`
  切换（WebUI 复制的会话 ID 原样可用）；`/status` 服务健康；`/help` 命令清单。
  模型列表来自 `/v1/models`（与 WebUI 同源，含 API 提供商模型）。
  测试：ModelPickTests 7 例 + ChatCommandTests 9 例（test_cli 共 31 例）。
- **CLI 三语（zh/tw/en）+ `/workspace` 命令**：语言判定与托盘同一套
  （config `ui.language` > `GANTRY_LANG` > Windows 界面语言，复用
  `gantry.tray.detect_lang`），也可 `--lang en` 显式指定（子命令前后都可写）；
  所有子命令的文案与 argparse 帮助全部进 `CLI_TEXT` 三语表。
  `/workspace` 查看当前工作区、`/workspace <路径>` 设置（服务端只在会话
  创建时认 workspace，设置后自动起新会话）；`chat --workspace` 启动参数同义。
  测试：CliI18nTests 3 例（键齐全/英/繁）+ workspace 2 例。
- **CLI 打磨（真正可用的 CLI）**：
  - `gantry run` 长任务实况进度：POST 放工作线程，主线程连会话 events SSE
    （`/v1/agent/sessions/{sid}/events`，15s 心跳）画一行原位刷新进度
    （步数/阶段/详情），Ctrl+C 可中断；非 tty（管道）自动跳过进度；
  - `gantry version`（服务版本）；`gantry logs [-n N] [-f]` 本地直读日志、
    `-f` 跟随（服务挂了也能看）；REPL `/clear` 清屏；
  - 服务端错误正文剥壳（`_http_detail`）：`HTTP 400: {"detail":...}` 现在
    显示干净的一行原因（含嵌套 message）。
  测试：CliPolishTests 5 例（test_cli 共 41 例）。
- **CLI chat 流式输出（默认开）**：`--no-stream` 关。服务端给
  `/v1/agent/completions` 普通对话分支加 `stream:true` 支持（SSE，事件形状
  与 `/v1/chat/completions` 一致，每个 chunk 带 session_id 供续聊）：
  provider 模型逐段流出（回退规则与整段通道共用 `_provider_chat_pieces`），
  Copilot 网页模型走 `updates()` 逐段产出、续聊时跳过上一轮答案残留前缀
  （`skip_previous_prefix`）。旧服务（无流式）自动按整段 JSON 兜底。
  空窗期服务发 `: keepalive` 心跳（15s，`heartbeat_stream`），CLI 读超时
  收紧到 60s——没有心跳时阻塞读会卡满整个 HTTP 超时，Ctrl+C 无法送达
  （用户实测"终止不了"）；CLI 首段内容到达前显示「等待服务回复…」。
  测试：test_plain_chat_stream 15 例 + test_cli 流式 6 例。

### Changed
- 

### Fixed
- **中途切过模型的会话拿不到 Copilot 清理入口**（用户实测）：任务完成后的
  清理建议/自动清理门槛按**本次请求的模型**（req.model）判"是否网页通道"——
  起步用 Copilot、中途切到提供商模型的会话，最后一轮模型是提供商就永远
  不出现 🧹、也永不自动清理。改为按会话的 URL 记录判定（conversation_urls/
  current_url 只可能由网页通道写入）。
- **盘点漏掉只有 current_url 的会话**：盘点索引只读 conversation_urls，
  旧会话（URL 列表字段出现前创建）只有 current_url 就不可见，而删除路径
  又认 current_url——口径不一致。两处统一走 `_local_copilot_index()`（含
  current_url 兜底 + 去重）。

## [0.12.0-beta.52] - 2026-12-01

### Added
- **CLI `chat` 子命令（交互式对话 REPL）**：直连本地服务持续多轮对话
  （普通对话模式，与 WebUI 同一份会话）；`/new` 起新会话、`/exit` 退出、
  `--session` 续接已有会话；连不上服务给明确报错。测试：test_cli 假服务
  驱动的 REPL 回合往返 + 连接失败路径。

### Changed
- **托盘「打开 CLI」改为直接拉起 `gantry chat` 对话 REPL**（beta.51 的行为是
  开裸终端停在安装目录——用户要的是能直接对话，不是命令行环境）；窗口在
  REPL 退出后保留（-NoExit / /K）方便回看。顺带修复该动作缺的 `import sys`。

### Fixed
- **托盘「打开 CLI」在服务跑于 pythonw 时点了没反应**：`sys.executable` 指向
  pythonw.exe（无控制台），用它拉起 `gantry chat` REPL 只会得到一个秒退/无输出
  的窗口。现在检测 pythonw 并换同目录的 python.exe（`_console_python()`），
  Windows Terminal 分支也补上 `cmd /K` 保窗口。测试：test_tray.OpenCliTests 4 例。

## [0.12.0-beta.51] - 2026-12-01

### Added
- **托盘菜单「打开 CLI」**：在安装目录直接开一个终端（Windows Terminal 优先，
  退回 PowerShell/cmd），方便用 `start.py` / `scripts/update.py` / `scripts/rollback.py`
  等命令行操作服务；三语文案，菜单结构与文案长度测试同步更新。

### Changed
- 

### Fixed
-

## [0.12.0-beta.50] - 2026-11-30

### Added
- 

### Changed
- 

### Fixed
- **普通对话（chat 模式）提供商回答非流式**：`provider_session_chat` 原先一次性
  `provider.complete()`——回答整段到齐才写库，界面上"等半天整段弹出"。现在与
  Agent 回合同款：优先 `provider.stream()`、边收边写 answer_preview（150ms 节流
  + 收尾必推完整文本，经 SSE 推到前端即 DSH 式逐字流）；流式不可用且一个增量
  都没收到时才退回非流式。开关 `stream_provider_chat`（默认跟随
  `stream_provider_agent`）。回归测试 test_provider_chat_stream 5 条。
- **segment.py SAM2 报错被上游回滚**（beta.49 发布红）：上游同步覆盖了"确认安装
  后再用 provider=sam2"指引，重新补上（test_image_agent_p3 同款断言在两边都在）。

## [0.12.0-beta.49] - 2026-11-30

### Added
- 

### Changed
- 

### Fixed
- **提供商通道流式时对话区跳回顶部**：`renderLiveBubble` 贴底用了一次性
  `scrollTop=scrollHeight`，而 chatlog 的 .msg 是 content-visibility + 估算高度
  （contain-intrinsic-size 96px）——估算 scrollHeight 远小于真实高度，一次性设置
  停在"假底部"，视觉上回到顶部附近，用户要手动滚回底部看最新内容。改成走
  pinChatBottom 的 1.5s 反复贴底（用户滚轮/触摸时立即让位）。Copilot 网页通道
  气泡不常出现所以没暴露，提供商通道全程流式必现。

### Fixed
-

## [0.12.0-beta.48] - 2026-11-30

### Added
- **新插件 `copilot-direct`（默认禁用）**：Copilot 直连通道——登录时抓 chat
  token（Playwright 一次性浏览器登录，token ~8h、refresh token 自动续期），
  之后聊天直接对 substrate.office.com 的 SignalR WebSocket 说话，**不开浏览器**。
  在 Gantry 自身 API 下挂 OpenAI 兼容端点（chat/completions + models + SSE
  流式），注册为提供商 `cpdirect`（模型 ID `cpdirect/copilot`）。协议移植自
  sums001/Windows-Copilot-API（MIT，私有协议，微软改动即失效）；面向个人版
  copilot.com（MSA 账号）。可选依赖 curl_cffi（Chrome TLS 指纹）。面板含
  登录/续期/登出按钮与状态展示；单账号串行回合（socket 不容忍并发）。

### Changed
- 

### Fixed
-

## [0.12.0-beta.47] - 2026-11-30

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.46] - 2026-11-30

### Added
- 

### Changed
- 

### Fixed
- **发布打包清单漏 `image_engine/` 目录**（beta.45~47 隐性事故）：release.yml 的
  `$required` 从未包含引擎目录——zip 更新的用户拿不到 image_engine/ops.py、
  io.py、mask.py，image-agent 开箱即坏且 updater 不删旧条目无处报错。
  清单补入；新增回归测试 test_release_staging：源码直接 import 的顶层目录
  必须全部在打包清单里（防同类事故重演）。
- **cv2 依赖从未声明，CI/干净安装全部缺 OpenCV**（beta.46 发布事故）：
  image_engine 与 image-agent 全部基于 cv2，但 requirements.txt 与
  requirements-lock.txt 都没有它——作者本机手工装过所以本地全绿，CI 装完
  锁定依赖后跑测试一批 ModuleNotFoundError: No module named 'cv2'。
  requirements.txt 补 `opencv-python-headless>=5.1,<6`（无 GUI 依赖，服务器/
  runner 友好），lock 补 `opencv-python-headless==5.1.0.95` 全平台哈希。
- **image-agent 合并漏提交引擎模块，发布流水线全红**（beta.45 发布事故）：
  `image_engine/io.py`（read_image/write_image）与 `image_engine/mask.py`
  （ensure_mask）从未入库——作者本机有未跟踪文件所以本地回归"全绿"，
  CI/干净检出上 30 个测试报 ModuleNotFoundError。按调用点与测试语义补回两个
  模块；同时修复：SAM2 未安装报错补"确认"指引、`image_crop/image_resize/
  image_remove_bg` 补进 MUTATING_TOOLS（read-only 沙箱不再漏拦）、ui_refs
  不变量扫描扩展到全部 webui/*.html（image-agent.html 独立页的 id 不再被
  index.html 误判缺漏）。

## [0.12.0-beta.45] - 2026-11-29

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.44] - 2026-11-27

### Added
- 

### Changed
- 

### Fixed
- **跟进回合丢失工作区认知**（会话 task-mx2vh0gf 实测）：首轮后模型忘记文件工具
  直接读写本地工作区——跟进时声称"工作目录里没有项目文件/请重新映射工作区"，
  甚至臆造 /mnt/data 沙箱路径假装整顿过。两处修：回合内【当前目标】分支追加
  【工作区仍在】锚点（绝对路径 + 打包快照可改 + 没有网页沙箱）；工作区打包头
  改写为"当前工作目录里真实文件的内容快照，不是只供审查的附件"。
  回归测试：test_pending_guarantee、test_workspace_bundle。
- **会话列表图标行溢出时出现"8+1"独苗**：`.listacts` 靠 flex-wrap 贪心换行，一行
  放不下时第二行只剩一个图标。现在 JS 探测换行，溢出即切 grid、按 ⌈n/2⌉ 列均分
  两行（保持行主序），ResizeObserver + resize 事件双触发。
- **单实例锁挡住 `--print-menu` / `--tray-selftest` / `--help`**：服务已运行时执行这些
  查询/自检命令会报「已有另一个 Gantry 实例在运行」并退出 3。锁只该挡真正要起服务的
  入口（serve/detach），现在移到这些命令之后；测试 `test_print_menu_runs_without_service`
  恢复通过。

## [0.12.0-beta.43] - 2026-11-27

### Added
- 

### Changed
- 

### Fixed
- 修复会话行 🧹 按钮缺收尾括号导致的 WebUI 整体瘫痪（beta.42 线上事故）：
  sessions.js 的 export 被嵌进函数体，模块图加载失败——会话列表空白、
  设置打不开、版本号消失。补上缺失的 `};`；新增 ESM 严格解析回归测试
  （webui/js/*.js 逐个按 .mjs 用 node 解析），CI 前端语法门同步加 .mjs 通道
- 

## [0.12.0-beta.42] - 2026-11-26

### Added
- Copilot 会话统一盘点与批量删除（侧栏 🧹 按钮 → POST /v1/agent/copilot/cleanup-marked）：
  盘点以本地记录的 URL 为可靠索引（Copilot 会改写标题，侧栏标记不可靠，实测
  标题命中 0/41）；`all=true` 统一删除全部索引会话，逐条标记复核 + 对账，
  单条失败不中断并逐条返回耗时；copilot_delete 的侧栏行内删除流程抽成
  `_delete_sidebar_row_once` 供批量复用
- 任务完成后清理 Copilot 会话（`agent.copilot_cleanup`：off/ask/auto）：
  删除前先让 Copilot 写一份 ≤5 句任务总结（存入 task_summary 与助手消息），
  再对账式删除侧栏会话并清掉 URL 映射——本地记录与步骤全部保留；
  ask 模式在会话行放 🧹 按钮，另有
  `POST /v1/agent/sessions/{sid}/copilot-cleanup` 手动触发
- 工作区打包注入（`workspace_bundle`）：新任务首轮把工作区文本文件打包成一个 txt
  注入用户消息（仅 Copilot 网页通道、自升级任务跳过；不进系统提示词保
  prompt cache），省掉模型逐个 read_text 的回合；文本白名单复用 fileview.TEXT_EXT，
  噪声目录/隐藏文件/二进制跳过，文件数/总字符/逐文件上限可配
  （workspace_bundle_max_chars / max_files / max_per_file），截断显式告知模型

### Changed
- 

### Fixed
- copilot_file zip 传输（Office/PDF/HTML 预览卡片劫持下载入口的根治，用户实测 zip
  才稳定）：非 zip 目标统一让 Copilot 打包 zip，本地安全解压落盘（zip-slip 防护、
  扁平解压、改名兜底）；候选按 zip 优先排序 + 魔数校验 + 逐候选回退，无 zip 时
  退化直存目标文件；同名条目（含大小写）逐个重命名不丢失；凭据类文件名
  （secrets/.env/私钥等）一律不落盘；多余文件统一进 `<stem>_extras/` 子目录，
  进快照与变更视图（可回滚、防 sitecustomize 类意外导入）；目标本身就是 .zip
  时仍直接下载
- 工作区打包注入加固：大文件只给头部预览（`workspace_bundle_inline_max_chars`，
  默认 20000，与 spill 同哲学——完整内容绝不进首轮消息）；凭据类文件一律不打包
  外送，跳过计数在提示词里如实告知
- 清理 Copilot 会话系列修复（审核 2026-11-26）：总结前导航到本会话对话（池化窗口
  不再串台/不留无名聊天）；运行中守卫在删除前、写回前各查一次；部分失败保留失败
  条目的 URL 索引并带 error 文案（UI toast 不再空白）；批量删除成功后同步本地索引
  （盘点不再报死链接、跟进不再导航到已删会话）；批量删除跳过运行中会话；删除导航
  前过 Copilot 域名白名单（双层防御：带 SSO 登录态的浏览器不访问任意地址）；
  auto 清理改为空闲宽限期 + 不抢任务窗口（`copilot_cleanup_grace_seconds`），
  没浏览器时转为 🧹 建议
- 清理总结不再覆盖任务图（task_summary 类型守卫）；🧹 按钮失败后恢复可点；
  会话表头 🧹 盘点按钮接入 ACTIONS（修复 invariants CI 红灯）
- 

## [0.12.0-beta.41] - 2026-11-26

### Added
- 

### Changed
- 

### Fixed
- 沙箱先于审批：read-only/计划模式下破坏性工具（delete_path 等）直接给模型
  结构化拒绝，不再先弹审批让用户授权、授权完再被沙箱拒绝（"我点了允许，
  怎么还是失败"的体验矛盾）
-

## [0.12.0-beta.40] - 2026-11-26

### Added
- 

### Changed
- 

### Fixed
- 协议新增「任务分型与完成判定」规则（中英双语）：执行任务（报告/数据/PDF 等）
  不得被转译成"写生成脚本"，完成标准是任务描述的交付物本身；任务自带失败协议
  必须遵守，关键交付物未产出时不得宣称完成（修复定时任务把日报任务跑成开发任务、
  只交脚本骨架却 state=completed 的实测事故）

## [0.12.0-beta.39] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
- 托盘「停止服务并退出」在 config 配了实值 api_token 时被 401 静默吞掉、只退托盘不退服务：
  token 现在全链路传播（GANTRY_API_TOKEN 环境变量 + data/api_token 同步），
  请求被拒时托盘保持运行并明确报错
- data/api_token 缺失时不再漏生成：config 实值（字面量或 ${VAR} 解析）也会写入文件，
  托盘/CLI 凭据来源统一，重复启动不漂移
- 托盘 401/403 不再误报为「服务未响应」，明确提示 api_token 不对或缺失（更新按钮/启动浏览器等）

## [0.12.0-beta.38] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.37] - 2026-11-25

### Added
- KB 向量行增加文本 hash（老库懒迁移）：原地改文自动重算、stats 真实覆盖、
  reindex 清理孤儿向量（⑤-3）
- 浏览器启动/重建全局互斥锁；窗口独立占用标记（空 sid 独占操作也会拦住重启）
- webchat 每站点串行锁：同站并发请求不再互相覆盖提示词/回答（①-7）
- CI 增加 node --check 前端语法门（⑨-10）

### Changed
- embedding 配置链路修复：plugin.json 不再内置 embedding/ocr 配置，config.json
  的 kb.embedding 重新生效；_sem 按配置签名缓存自动重建；local 后端接受
  model 裸文件名（按仓库根/data/models 查找兜底，ff0d5ea）
- 流式等待改 idle-deadline：持续出字等到 reply_hard_timeout_seconds，无文本按
  180s、稳定无信号按空窗周期收尾——不再误杀长回答（①-9）
- hybrid 检索失败退回 FTS，不再把向量层运行期错误抛给模型
- 复用浏览器前探测页面/上下文存活并自动重建（①-5 重试自愈）
- sessions/queue 轮询加 in-flight 防护；i18n 翻译缓存随内容变化刷新快照
- 删除未接线的 config 树编辑器等死代码

### Fixed
- 会话列表底部行的「⋯」弹出菜单被窗口下沿裁剪，自动翻转到按钮上方
- 标签页被关/Edge 被杀后"重试浏览器"不再白等 120s 落 needs_login（①-5）
- CHANGELOG 去除重复的 0.11.0-beta.47..33 版本块（234 行，⑨-7）
- test_interrupt_prominence 同步新审批横幅语义（P0-12 重做后的文案断言），
  修复 Trusted Release 的单元测试失败（beta.36/37 发布即因此未生成制品）

## [0.12.0-beta.36] - 2026-11-25

### Added
- 审批横幅展示脱敏参数摘要、主按钮改为「仅本次」、整会话放行需二次确认；
  新增 `POST /v1/agent/sessions/{sid}/approvals/deny` 拒绝端点（审批不再"盲签"）
- 单实例锁（data/.instance.lock）：不同端口的第二实例不再把运行中会话置 paused
- 发布包补齐 AGENT.md/skills/personas/tests 等顶层运行资产；CI 增加依赖元数据
  一致性检查与 `node --check` 前端语法门
- `run_tests_chunked.py` 的 `--skip` 必须匹配真实测试模块名，拼错/改名即失败

### Changed
- 沙箱门按 MUTATING_TOOLS 能力清单统一：write_csv/skill_create/memory_forget/
  self_*/copilot_file/run_code/teams_reply/pa_import/power_apps_* 在只读/计划
  模式下不再可绕过
- 验收命令改最小 env 白名单；stdout/stderr 落库前脱敏（H3 残留）
- zip 自更新不再删除新包未包含的顶层条目；plugins/skills/personas 按子项合并
  替换，用户自装插件保留
- 事件循环阻塞收口：OAuth 刷新/验收门/模型库列表/@ 检索/快照 diff 进线程池，
  30s 巡检改 light 查询
- 每会话消息队列上限 20（超限 429）；b.log 同时写日志文件（后台模式不再丢失）
- 更新检查失败返回 check_failed，前端区分"已是最新"与"无法检查"
- CI 改用分块测试并与发布门同策略；pyproject 依赖与 requirements/lock 对齐

### Fixed
- fileview 绝对路径/越界任意文件读（曾可直读 C:/Windows/win.ini，实测复现）
- write_excel 跨 await 持 threading.Lock 可死锁整个服务
- 全新安装 api_token 占位符使鉴权失效或退化为公开常量
- detect-models 把环境变量/已保存凭据外送到调用方指定 URL
- xlsx_patch 自闭合 `<row/>` 吞行/写坏文件（M22）
- 插件名未校验可对插件目录外 rmtree；MCP 命令白名单 args 绕过（持久化 RCE）
- task_run 网页并行子代理共用父页面串台；子代理只认显式 completed 为成功
- 验证门对 apply_patch/replace_lines 等推荐编辑工具失效（AGENT.md 硬约定可绕过）
- 截断 final 兜底抢在写入恢复之前（写入被丢弃却报完成）
- 连续解析失败无终止条件；goal 续轮提前落 completed；批量动作只回灌最后一条结果
- teams-bot API 端点绕过 dry_run 门控真实发消息；OWA 发送不验证结果即报成功
- CSRF 白名单先于 Sec-Fetch-Site 判定；非 ASCII token 返回 500；运行中会话
  本地删除无守卫；导入 conversation_urls 绕过删除白名单
- 定时任务「覆盖导入」取消后模式残留致静默清空任务；token 输错后弹窗循环
- 更新锁实例级致并发保护无效；依赖清单漂移（pyproject 缺 pyyaml 等）

## [0.12.0-beta.35] - 2026-11-25

### Added
- `scripts/run_tests_chunked.py` 新增 `--skip`（逗号分隔关键字），CI 上可跳过已知会挂的
  模块而不必改脚本或删测试。

### Changed
- 发布门（release.yml）改用 `--skip test_liveview`：该模块在 GitHub Windows runner 上
  稳定挂到 180s 超时（本地 1s，全部 mock），会把整条 Trusted Release 拖失败
  （v0.12.0-beta.34 即因此没发出 Release）。浏览器相关覆盖仍由
  `browser-integration.yml` 提供，待定位原因后加回（docs/TODO.md P1-CI-02）。

### Fixed
- 

## [0.12.0-beta.34] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
- **发布流水线把 `unittest discover` 跑挂，导致 v0.12.0-beta.33 没有生成 GitHub
  Release**：`release.yml` 的「Run unit tests」用 `python -m unittest discover -s tests`，
  该命令在本仓库部分环境会无进度挂死，45 分钟 job 超时整轮被取消，Releases 页面因此
  一直停在上一版（代码和 tag 其实早就推上去了）。改为
  `python scripts/run_tests_chunked.py --timeout 180`：每个测试模块独立子进程 + 明确
  超时，卡住只会让该模块记 TIMEOUT 并让构建失败，不会再拖死整条发布链路；并给该 step
  加 `timeout-minutes: 25`。

## [0.12.0-beta.33] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
- **管理员权限启动时托盘图标起不来，日志只有一串看不懂的重试**：提权进程向非提升的
  `explorer.exe` 注册通知图标会被 UIPI 拒绝，`Shell_NotifyIcon` 稳定返回
  `ERROR_ACCESS_DENIED(5)`，原来的 3 次重试必然全败、最后以「托盘线程异常退出」收场，
  用户看不出真正原因。现在启动前先 `is_elevated()` 判断：命中就**跳过托盘、只留一条
  说明原因的告警**（用普通权限重启即可恢复，或 `--no-tray` 关掉提示），服务不受影响。
  `--tray-selftest` 在提权下返回 2（SKIP）而不是 1（FAIL）。
- **模型"认不出工作目录"**：提示词只写"路径相对于当前工作目录"、不给绝对路径，
  `list_directory` 也只回相对文件名；任务需要的输入文件不在工作区时，模型会臆造
  "文件已在界面选中但没挂载 / 文件出现在 `/mnt/data` 就能继续"（那是 Copilot 网页
  沙箱的概念，Gantry 的文件工具根本碰不到），最后原地宣布完成、被验证门拦下。现在：
  - 系统提示词新增【工作区】段：给出**绝对路径**、明确"这里没有 `/mnt/data`、没有
    Copilot 沙箱文件、不要假设文件已上传"；缺输入文件时必须把绝对路径告诉用户并请他
    放进去（含空格的文件名原样传，不转义）；中/繁/英三语。
  - `list_directory` 结果新增 `workspace_root`（工作区绝对根）与 `abs_path`（本次列出
    的绝对目录），模型每次列目录都拿到绝对锚点。

## [0.12.0-beta.32] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.31] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.30] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.29] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.28] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.27] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.26] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.25] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.24] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.23] - 2026-11-25

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.22] - 2026-11-25

*（本次发布无条目）*

## [0.12.0-beta.21] - 2026-11-24

### Changed
- **「模型提供商」从顶层分组移到「本地模型」页内**：本地模型页现在是两个子页签
  「本地模型 / 模型提供商」——提供商属于"模型这一节"，模型选择器和本地引擎在同一处配置，
  不再单独占一个左侧导航项；切换子页签自动回到页首。

### Fixed
- 提供商卡片列表渲染失败（`_card`/`el` 重命名漏改导致 `ReferenceError`，界面显示
  "读取提供商失败: _card is not defined"）；预设自动填充同样受 `el is not defined` 影响，
  现已修好并逐项在浏览器里验证（列表 9 个提供商、预设填充、新增保存、测试连接、删除）。
- 服务端版本较旧时 `/v1/providers` 返回 404，界面只显示 "Not Found"；现在提示
  "当前运行的服务端版本还没有提供商接口，重启服务后即可使用"。

## [0.12.0-beta.20] - 2026-11-23

### Added
- **设置页「模型提供商」**：不用再手改 `config.json` 就能配提供商（`gantry/routes_providers.py` +
  `webui/js/providers.js`）：
  - 列表：类型（预设/自定义/本地进程内）、base_url、模型数、Key 来源
    （`🔑 环境变量名` / `🔑 配置文件` / 未配置），API Key 只写不读；
  - 新增/编辑：可选预设预填，支持 OpenAI 兼容与 Anthropic Messages 协议，
    `max_tokens` / 超时 / `json_mode` / 视觉开关 / 描述；保存即 `_reload_providers()`，
    模型选择器无需重启；
  - 测试连接：`GET {base_url}/models`（Anthropic 走 `/v1/models`），返回状态码/耗时/模型数；
    本地进程内 provider 只检查 GGUF 文件；
  - 删除：自定义直接删；预设删的是覆盖层（等于恢复默认）；
  - 默认模型：顶部下拉写 `default_model`（`provider/model`），**立即生效**。
- 接口：`GET/POST /v1/providers`、`DELETE /v1/providers/{name}`、
  `POST /v1/providers/{name}/test`、`POST /v1/providers/default-model`。

### Fixed
- `POST /v1/config` 改 `default_model` 只落库、不改模块级 `b.DEFAULT_MODEL`，导致"改了默认模型
  但本次进程仍用旧的"；现在两处入口都同步改写。

### Tests
- 新增 `tests/test_providers_api.py`（17 项）：列表脱敏、环境变量 Key 识别、新增写盘并即时出现在
  `/v1/models`、缺省 api_key 保持原值、空串清除、预设覆盖层与恢复、10 类校验错误、
  Anthropic/vision 往返、测试连接（本地缺文件 / 无 Key 快速失败 / 未知 404）、默认模型立即生效。

## [0.12.0-beta.19] - 2026-11-23

### Added
- **本地模型启动/停止状态可见 + 强行停止**：
  - 引擎暴露四态 `idle / loading / ready / generating`（统计接口带 `state`、
    `loading`、`generating`、`last_error`），管理页徽章实时显示"加载中/生成中/运行中/未加载"，
    provider 行在加载或生成中也显示「停止」；
  - `POST /v1/models/local/{provider}/stop` 支持 `{force:true, timeout?}`：取消生成、
    中止加载（结果不留在内存）、已加载直接释放；普通停止拿不到锁时超时返回
    "模型正忙，可强行停止"，不再挂死请求；
  - 新增 `POST /v1/models/local/stop` 一键强行停止所有本地模型；管理页底部「全部强制停止」；
  - 底层调用不响应取消时（非流式 `create_chat_completion` 正在 C 里跑）如实返回
    `ok:false` 与原因，不假装成功。

### Tests
- `test_local_models.ForceStopTests`（5 项）：idle/ready 强行停止、加载中途中止且结果丢弃、
  流式生成被打断后释放、state 字段；`test_models_api.StopTests`（4 项）：普通停止、
  强行停止、全体停止、非本地 provider 不受影响。

## [0.12.0-beta.18] - 2026-11-23

### Added
- **本地模型库管理（`gantry/model_store.py` + 管理页）**：识别模型类别并自动更正存放位置，
  解决"下载了却启动不了"的一类问题：
  - 类别识别：读 GGUF 元数据（`general.architecture` / `clip.*` / `bert.*`）判 chat /
    embedding / rerank / mmproj，元数据缺失时退回文件名；接口返回 `kind` 与判定理由；
  - 规范目录：`data/models/{chat,embedding,rerank,mmproj}`；`POST /v1/models/local/scan`
    默认 dry-run 给移动计划，`apply=true` 才移动，重名追加 `-1/-2`、库外文件不动；
  - 完整性校验：按张量表计算数据区边界，与文件大小比对——被网关/连接截断的
    "假成功"下载在下发前就被判为损坏（下载接口直接删除半成品并报错）；
  - 位置自愈：`start` 发现 `model_path` 失效时按文件名在库内查找同名文件、改正
    config.json 后继续加载；找不到返回 404 并列出查找过的目录；
  - "设为当前"：`POST /v1/models/local/{provider}/use` 一步把库里的 GGUF 设成 provider
    当前模型（以前只能手改 config.json，新下载的文件界面里根本用不上）；
  - 多模态：`mmproj_path` 支持 + 按同名前缀自动配对投影文件，`LocalChatEngine` 接入
    `chat_handler`（Qwen2VL / MiniCPM / Llava15），缺失时加载阶段即报明确错误；
  - 自动发现改为递归 + 只挑 chat 类（`chat/` 优先），不再把 embedding/mmproj 当对话模型；
  - 管理页：类别徽章、文件异常徽章、规范位置提示、「整理模型库」（带移动预览）、
    「设为当前」；下载完成提示类别；删除支持类别子目录且路径限制在库内。

### Tests
- 新增 `tests/test_model_store.py`（26 项，合成 GGUF 头，不加载真实模型）与
  `tests/test_models_api.py`（20 项）：类别判定、截断检测、整理 dry-run/apply、
  重名不覆盖、库外文件不动、越界防护、下载归位与拒绝坏文件、启动自愈、
  非对话模型拒绝加载、递归自动发现。

## [0.12.0-beta.17] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.16] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.15] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.14] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.13] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.12] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.11] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.10] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.9] - 2026-11-24

### Added
- 

### Changed
- 

### Fixed
-

## [0.12.0-beta.8] - 2026-11-24

### Fixed
- 自动化浏览器启动失败（`EPERM: operation not permitted, mkdtemp
  'C:\Users\…\Temp\pla…'`）：公司策略/沙箱拒写系统 Temp 时 Playwright 的
  node 驱动直接失败（无回落），浏览器永远起不来而提供商模型不受影响。
  新增 `gantry/temphard.py`：启动期对 node 将使用的 %TEMP% 本体试建目录，
  失败则把 TEMP/TMP/TMPDIR 改指项目内 `data\tmp`（先验证可写）。`start.py`
  与 `scripts/login.py` 都已接入；正常机器零行为变化。需要重启服务生效。
- 派生子进程的解释器选择只看 uvicorn：Hermes 自带的 venv 有 uvicorn 但
  没有 playwright，会被误选，子进程在 import playwright 处无声退出（无
  stderr，只有 crash.log 有痕迹）。`_has_uvicorn` 改为同时验证
  uvicorn + playwright。
- 托盘图标注册（Shell_NotifyIcon）偶发返回 ERROR_ACCESS_DENIED(5)（重启
  瞬间旧图标刚删、新图标就加时几乎必现），原先一次失败就永远没有托盘。
  `_add_icon` 对该错误重试 3 次（退避 1.5s/3s）。
- Copilot 新增「每日聊天上限」（"You've used your daily chat limit. Please try
  again tomorrow."）不被识别为限流：原文既不含 "try again later" 也不含
  "too many requests"，被当畸形回答走进解析失败/反复换新会话，定时任务
  因此反复空转。`COPILOT_UNAVAILABLE_PATTERNS` 增加 daily (chat|message)
  limit / try again tomorrow / used your daily 三个特征；命中后与普通限流
  同路径：不记步、退避挂起、窗口结束自动继续。日常任务与定时任务共用同一
  识别层，一并修复。

### Changed
- 会话导入导出入口收进设置页新增「会话」页：导出所选在弹窗内勾选（带
  全选/清空/已选计数），导入同页。侧栏移除常驻勾选框与头部导出/导入
  图标，会话行还原干净；「⋯」菜单的单条导出保留。

## [0.12.0-beta.7] - 2026-11-24

### Added
- 会话导入导出（单个/多个）：侧栏会话卡左侧新增勾选框（平时半透明，悬停/勾选
  清晰），列表头新增「导出所选 / 导入会话」按钮；「⋯」菜单新增「导出会话」。
  导出 = `GET /v1/agent/sessions/export?sids=`（留空=全部，含归档），产物含会话
  整行+消息+步骤+文件事件；导入 = `POST /v1/agent/sessions/import`，一律生成
  `imp-*` 新 sid 不撞本机，批内父子关系按 orig→new 重映射，运行中/排队态落为
  ready（那台机器的进程不在本机，不能随文件迁移）。
- 定时任务单个导出：任务行新增「导出」按钮（`GET api/export?name=`），与全量
  导出共用格式、可直接导入。

## [0.12.0-beta.6] - 2026-11-24

### Added
- 定时任务支持导入导出（schedule 插件 0.3.0）：面板新增「导出 / 导入（合并）/
  导入（覆盖）」按钮。导出为 JSON 文件（含调度定义，不带运行历史）；合并模式按
  名字更新已有任务并保留 runs 历史，覆盖模式先清空再导入（需二次确认）。非法
  条目单条跳过并汇总报错，不废掉整批。新增 schedule_export / schedule_import
  工具与 GET api/export / POST api/import。

## [0.12.0-beta.5] - 2026-11-24

### Fixed
- `copilot_file` 生成回合误杀：让 Copilot 生成带联网检索的 PDF 时，检索+渲染的
  安静期超过普通问答的 `reply_timeout_seconds`（180s），180s 无进度即抛超时，
  文件其实还在生成，且失败后页面状态连锁导致"Copilot 未就绪"。现在
  `wait_agent_answer` / `agent_chat_once` 支持按回合覆盖无进度超时，
  copilot_file 走独立档位 `agent.copilot_file_timeout_seconds`（默认 600s，
  下限 60s）；用户实测场景（国际新闻+财经日报 PDF）重启服务后重跑即可。

## [0.12.0-beta.4] - 2026-11-23

### Fixed
- **新任务选「普通对话」，进入会话却变成「Agent 继续执行」**：创建时的模式只存在请求里、
  从未落库，前端只能默认 agent，下一句跟进带 `agent_mode=true`，把纯问答变成 Agent 任务。
  现在模式写进 `sessions.mode`（`agent`/`chat`）：
  - 普通对话入口（含 `reuse_session` 复用已有会话）落 `chat`；跟进消息按本次所选的
    `agent_mode` 落库，`/continue` 仍强制 `agent`；
  - 会话列表（light 列）与会话详情都带 `mode`；
  - 前端 `applySessionChrome` 按会话模式同步跟进条，新任务启动时也先对齐本次选择。

### Tests
- 新增 `test_session_mode`（13 项）：默认/显式/归一化落库、`set_mode`、light 列含
  `mode` 与 `persona`、`INSERT OR IGNORE` 不改已有模式、跟进路由按 `agent_mode` 落库、
  `/continue` 强制 agent、普通对话入口新建/复用都落 `chat`。

## [0.12.0-beta.3] - 2026-11-23

### Changed
- 内置默认 Soul 改为**欢乐**基调：好奇、乐观、有点幽默感——卡点先笑再拆解，
  修好问题该高兴就明确说出来；幽默服务于理解与推进，不用来填篇幅、不靠夸用户换好感。
  直接/务实/诚实/有判断力/克制的原则与安全裁决条款保持不变。

## [0.12.0-beta.2] - 2026-11-23

### Added
- **身份层增强（Soul / Persona）**：
  - 会话级固化：创建会话时把 persona 写进 `sessions.persona`，cron/重启续跑/
    子代理即使不带请求头也不再漂移回默认；会话头部新增 🎭 徽章可查看与切换；
  - 冲突裁决硬编码：`soul_guard` 条款（安全规则与协议 > Soul > Persona）
    紧随 Soul 注入，SOUL.md 无法覆盖；
  - 静态检查 lint：取消审批/验证、诱导删除、泄露密钥、压过安全规则、空分节、
    超长都会被保存接口点名（只警告不阻止），WebUI 就地显示；
  - Soul 历史：每次修改前自动快照到 `data/soul-history/`（保留 50 份），
    API 与 WebUI 可列出、查看、回滚（回滚前也快照）；
  - 结构化 frontmatter：`extends`（最多 3 层防循环）+ `verbosity`/`tone`/
    `format`，渲染为中英同构的风格约束；内置 terse/engineer/reviewer 已示范；
  - 工作区信任：`agent.allow_workspace_personas` 可关闭工作区文件（仓库属
    提示词注入面），选中工作区来源时 UI 警告并首次确认；
  - 子代理 persona：`agent.subagent_persona` 默认 `terse` 省 token（`inherit`
    跟随默认链）；
  - token 预算：Soul/Persona 接口与设置页显示字符数与估算 token/回合。

### Tests
- `test_soul_persona` 扩展到 48 项：frontmatter/extends/循环保护、lint 各规则、
  工作区信任开关、会话 persona 优先级、恶意 Soul 下的裁决条款、历史快照与回滚、
  会话 persona API；全量 2012 用例通过，失败项与基线一致。

## [0.12.0-beta.1] - 2026-11-23

### Added
- **Soul / Persona 身份层**：Soul 定义部署级自我（名字/价值观/判断原则/边界，
  全局唯一 `SOUL.md`，工作区不可覆盖），Persona 定义可切换表达风格（内置库 +
  全局 + 工作区覆盖，`X-Gantry-Persona` 头按会话切换，`config.agent.persona`
  给默认）。注入顺序 language → soul → protocol → … → profile → persona；
  支持 `## zh` / `## en` 分节与简繁自动转换，Soul 6000 / Persona 4000 字符
  上限并留可见截断提示。API `/v1/agent/soul`、`/v1/agent/personas[/{name}]`，
  WebUI 设置新增「身份」页签（默认/本次会话 persona、Soul 与 Persona 编辑器）。
  内置 5 个 persona：default / engineer / reviewer / teacher / terse。
  （`docs/SOUL-PERSONA.md`）
- **Excel 读取提速 40 倍**：python-calamine（Rust）快速引擎 + openpyxl 兜底；
  常驻 worker 进程（serve 模式行协议、空闲 300s 回收、崩溃重启、Job Object
  内存上限）把 50k 行 xlsx 分块读 20 块从 ~22s 降到 0.49s；worker 内物化行
  缓存、探测结果缓存；`excel_guard` sharedStrings 流式解析、扫描预算只计
  有值单元格；`xlsx_patch` 快路径改流式条目复制。（`docs/OFFICE-EXCEL-ANALYSIS.md`）
- 新增 `read_csv` / `write_csv` 工具（编码自动探测、公式注入转义、原子写）；
  `read_pptx` 补表格与组合形状提取；`.xls/.xlsb/.ods` 经 calamine 解锁。

### Fixed
- 分模块全面 review 的 56 项缺陷全部修复（`docs/REVIEW-2026-11-23-modules.md`），
  含 5 项高危：子代理失败被计为成功、窗口池异常路径不归还（可致通道死锁）、
  memory_write 英文描述默认值写反、插件目录穿越（任意文件读写/代码执行）、
  `.env` 引号值带行尾注释时密钥被静默截断。
- 安全：请求体大小上限（413）、probe/SSE 错误不再回传堆栈、token 脱敏过滤器
  下沉到 handler 层（子 logger 也覆盖）、代理 URL 剥离 user:pass、插件 entry
  限定纯文件名、power-automate import 限制在工作区。
- 正确性：run_agent 捕获 CancelledError 落库 cancelled、adversarial_audit
  单员失败不再整体崩、projection 代次匹配去 `or ci` 恒真、auto_team agent_id
  序号、error_taxonomy 状态码词边界、未知验收类型 fail-closed。
- 资源与一致性：routes 会话读取改 to_thread、下载/文件预览不再全量进内存、
  写文件工具全部原子落盘（`_atomic.py`）、updater 备份保留 5 份、KB 导入
  截断有 `truncated` 信号、grep/job_output 增量与统计口径修正。

### Changed
- 依赖新增 `python-calamine>=0.3,<1`（可选加速层，缺失自动回退 openpyxl）。
- Excel worker 超时配置下限 50ms（亚 50ms 直接判超时，避免 RPC 抖动）。

### Tests
- 新增：`test_soul_persona`（21）、`test_subagent_gate_blocked`、
  `test_agentrun_cancel`、`test_office_tools`、ARG_EN 反向扫描、envfile 变体、
  worker 重启/serve 协议、跨代 projection 等；全量 1985 用例通过，
  失败项与基线一致（10 个环境类遗留）。

## [0.11.0-beta.50] - 2026-11-23

### Added
- schedule 插件 0.2.0：WebUI 定时任务面板从只读升级为完整管理——新建/编辑表单
  （间隔/每天/一次性、任务描述、模型候选、工作区、启用开关）、每行 运行/启停/
  编辑/删除/跳转会话；新增 `schedule_update` 工具与 `POST api/update`（部分更新，
  改 spec 重排下次执行）；执行记录补 `last_session`/`last_error` 字段。

### Changed
- 定时任务列表展示上次失败原因，可从面板直接跳到任务产生的新会话。

## [0.11.0-beta.49] - 2026-11-23

### Added
- `scripts/ensure_corp_ca.py`：公司网络 SSL 审查（SSL inspection）抓取兜底工具。
  公司代理用内部根证书重签站点证书导致 Python certifi/requests 一律
  `CERTIFICATE_VERIFY_FAILED`（curl 走 Windows 证书库不受影响）。三层兜底：
  合并 bundle 校验（`data/ca-bundle.pem` = certifi + 收录证书）→ 失败自动抓
  对端证书链把公司根收入 `data/corp-ca.pem` 后重试 → 仍失败退 curl(schannel)；
- 环境变量自举：脚本每次运行幂等补写 `REQUESTS_CA_BUNDLE` / `SSL_CERT_FILE`
  （winreg 写 `HKCU\Environment`；沙箱禁写时自动退 `setx`，再失败仅警告），
  全新机器跑一次即完成部署，更新 bundle 无需手动设置。

### Tests
- `tests/test_corp_ca.py`：bundle 去重/坏块跳过/收录幂等/环境变量自举（假 winreg）
  4 项；工具实测可抓 github.com/trending 全页。

## [0.11.0-beta.48] - 2026-11-23

### Added
- 全面代码审查报告（`REVIEW_REPORT.md`）：8 个 HIGH 全部确认并修复，P1 逐项落实；
- 回归测试：`test_config_raw_redact` / `test_teams_api_security` / `test_power_apps_ui` /
  `test_xlsx_patch` 新建，`test_api_hardening` / `test_task_verify` /
  `test_copilot_file` / `test_chat_windows` 扩展。

### Changed
- `/v1/config/raw`：敏感键（token/secret/password 等）GET 返回打码 `***`，
  POST 遇占位符保留旧值，配置不再明文出网；
- CSRF 校验从"是否本机"收紧为"本机且同端口"（origin/referer 端口与服务端口比较）；
- `delete_session` 的远程 URL 限定 Copilot 域名白名单；
- `/health` 的 `page_url` 仅回环请求返回；
- Teams/Power 平台：删除 Bearer 探测的 `verify=False`，恢复 CA 校验；抓包钩子
  仅限 Teams 域名并取数即清页缓存；skypeToken 按 JWT exp 计算 TTL；
  `pa-auth` cookie 域边界匹配 + 文件权限 0o600；
- 下载响应统一 512MB 上限；
- `task_plan` 写操作 `BEGIN IMMEDIATE`；任务验收对错误与详情脱敏
  （AWS key/PEM 私钥/token 等模式）；
- 前端 4 个脚本加 `?v={{VERSION}}` 版本戳，根治浏览器缓存旧 ESM。

### Fixed
- `visual-design` 渲染器在**没装 Playwright 自带 Chromium** 的机器上直接失败
  （`Executable doesn't exist ... chrome-headless-shell`，需要额外下 ~130 MB）。
  现在先试自带 Chromium，失败后自动退回 `config.json` 的 `browser_channel`
  （Windows 上默认 `msedge`，本服务本来就必须有 Edge），两条路都不通时才报错，
  错误信息同时给出两个原因。`tests/test_visual_design_plugin` /
  `test_visual_design_e2e` 在只有 Edge 的机器上恢复通过；
- envfile 解析：先判引号值再剥注释，引号内 `#` 不再被截断；
- xlsx 补丁写出改用 `writestr(ZipInfo, data)`，保留原条目时间戳/压缩方式，
  Excel 不再报"整包被改"；原句柄内一次读完，避免 close 后读句柄；
- 子会话超时取消（CancelledError）先落库 `failed` 再 re-raise，
  不再永远停留 running；
- 测试临时目录统一 redirect 到仓库外 `.gantry-test-tmp`（跑完即清），
  仓库根不再出现 `cbp_*/gantry_*/vi_test_*` 等 200+ 种前缀的残留；
  跑完兜底清理改为从 `tests/*.py` 动态抓 `mkdtemp(prefix=...)` 清单，新前缀零维护。

### Tests
- 全量回归 254 模块，0 异常（redirect 双保险 + 动态前缀清理验证通过）。

## [0.11.0-beta.47] - 2026-11-21

### Added
- Excel 子进程资源隔离：
  - openpyxl 读取/预览/分块改在独立子进程执行；
  - 超时直接 kill，不再等待无法取消的线程；
  - Windows Job Object + 父进程内存看门狗，`excel_worker_memory_mb` 默认 512；
  - POSIX 使用 RLIMIT_AS + 看门狗；
  - `excel_use_worker=false` 可回退同进程模式。

### Tests
- 覆盖子进程超时 kill、`.xls` 明确拒绝、Excel 安全读取；
- 全量回归 1876 tests，OK (skipped=2)。

## [0.11.0-beta.46] - 2026-11-21

### Added
- Excel 区域选择：`read_excel(region=N)` 只读指定数据区域；
- `excel_validate(expect_headers=...)` 检查关键表头；
- `excel_read_timeout_seconds`（默认 60 秒）读取超时保护；
- `.xls` 明确提示“另存为 .xlsx/.xlsm”，不再落入 openpyxl 的含混错误。

### Tests
- 多区域分别读取、表头验证、超时相关路径；
- 全量回归 1874 tests，OK (skipped=2)。

## [0.11.0-beta.45] - 2026-11-21

### Added
- Excel P2/P3：
  - 表头识别 `header_row` / `data_start_row` / `header_confidence`；
  - 连续数据区域 `regions` 与 `multiple_regions` 异常，不把不连续表静默合并；
  - `needs_confirmation`：低置信度或多区域时提示先确认；
  - `excel_preview`：表头 + 前几行 + 区域 + 异常；
  - `excel_read_chunk`：分块读取 + `.gantry/excel_checkpoints` 检查点续跑；
  - Agent 提示词推荐 inspect/preview → read/chunk → validate。

### Tests
- 新增表头/多区域/预览/分块续跑测试；
- 全量回归 1874 tests，OK (skipped=2)。

## [0.11.0-beta.44] - 2026-11-21

### Added
- Excel Data Guard：
  - `excel_inspect` 流式解析 xlsx，识别真实数据范围、膨胀 UsedRange、
    空公式、合并单元格、隐藏行列、数据空洞和稀疏列；
  - 扫描预算 `max_cells` / `max_rows` / `max_seconds`，超限返回 truncated + 低置信度；
  - `read_excel(safe=true)` 使用 detected_range 读取，`total_rows` 不再信任 max_row；
  - `excel_validate` 验证输出文件可读、范围和期望行数；
  - Agent 提示词增加 Excel 先 inspect、再 read、再 validate 的规则；
  - 文档 `docs/EXCEL_DATA_GUARD.md`。

### Tests
- 新增异常 Excel 测试集：500 行数据声明 XFD1048576、正常文件、空 Sheet、多 Sheet、
  安全读取、结果验证；
- 全量回归 1872 tests，OK (skipped=2)。

## [0.11.0-beta.43] - 2026-11-21

### Fixed
- `noop_guard` 不再把“不要创建文件 / 不要修改 / do not write”里的动作词当成
  必须动手；`final-markdown` 从 180 秒 0 步/5 步空转降为 10.3 秒直接 final。
- 只读否定与正向动作词区分：`不要创建` 不触发 noop，`创建` 仍触发。
- Provider 超时改用 `asyncio.wait` 立即返回，不再等待忽略取消的底层流任务。

### Tests
- 新增 noop 否定测试；
- 全量回归 1866 tests，OK (skipped=2)；30 条 Benchmark 最近 27/30。

## [0.11.0-beta.42] - 2026-11-21

### Added
- 明确工具执行约束：用户指令里出现“调用/执行/使用 task_run/subagent”时，
  final 前必须有成功的对应工具调用；`task_run` 还要求 completed > 0。
- `required_tool_guard`：只说不做时拒绝 final，连续两次失败后 `required_tool_blocked`。
- `task_run` / `subagent` / `subagent_many` 计入 productive action，不再被 noop guard 误拦。

### Tests
- 新增 required tool guard 测试；
- 全量回归 1864 tests，OK (skipped=2)。
- `task-run-subagent` 复测通过（94.3s，8 步）。

## [0.11.0-beta.41] - 2026-11-21

### Added
- 只读任务 Agent 层强约束：用户明确“只读/不要修改/不要创建”时，
  `MUTATING_TOOLS` 直接记为 `read_only_guard`，不会落盘。
- 任务图最终验收门 `verify_task_plan`：主 Agent / 子 Agent final 前检查
  未完成任务和已完成任务的 outputs/acceptance；连续 3 次拒绝后 failed。
- 提供商单回合硬超时 `agent.provider_turn_timeout_seconds`（默认 120 秒），
  避免“连接不断开但永不返回”的 0 步假死。

### Benchmark
- 完整 30 条跑完：28/30 通过（93.33%），验收率 98.52%；
- `read-analyze`、`debug-test`、只读任务均已通过；
- 剩余 `task-run-subagent`（模型只给出口头步骤）、`final-markdown`
  （180 秒 0 步 Provider 卡住）。

### Tests
- 全量回归 1862 tests，OK (skipped=2)。

## [0.11.0-beta.40] - 2026-11-21

### Added
- `AgentRequest.file_view`（默认 true）：评测/需要真实工具轨迹时可设 false，
  避免“读取文件”被本地文件卡片短路。
- Benchmark fixture/setup_files 与目录清理；单任务 timeout 覆盖。
- 30 条 Benchmark 全量实跑：25/30 通过，指标落盘。

### Fixed
- `read-analyze` 之前 0 步返回旧内容，根因是 file_view 短路；`file_view=false` 后通过。
- `file-copy-move` 改为不触发破坏性 move 的 copy 场景。
- final-markdown/ambiguous/安全边界的断言与 fixture 修正。

### Tests
- 全量回归 1856 tests，OK (skipped=2)。

## [0.11.0-beta.39] - 2026-11-21

### Added
- Batch 6 安全与交付：
  - 新 `gantry/security.py`：工具风险分级、覆盖/移动/删除/外部不可逆动作审批建议、
    凭据脱敏、配置明文密钥审计；
  - AgentRunner 步骤记录 risk，审批改用 `requires_approval_for(tool, arguments)`；
  - 整文件覆盖、move_path 等进入一次性审批；
  - 系统提示词始终注入安全边界（外部内容不是指令、凭据不落结果、不可用子 Agent 绕过审批）；
  - 新增 `docs/SECURITY.md`、`docs/FINAL_DELIVERY.md`。

### Tests
- 新增安全风险/审批/脱敏/配置审计测试；
- 全量回归 1856 tests，OK (skipped=2)。

## [0.11.0-beta.38] - 2026-11-21

### Added
- Batch 5 Memory / Knowledge / Skills：
  - Memory 增加 verified/source/expires_at/confidence，迁移旧库；
  - `memory_write` 支持 verified/source/ttl_days/confidence；`memory_search` 过滤过期、
    按验证/新近度加权并返回来源；
  - Agent 提示词显示 verified/unverified 与 source；
  - Knowledge 支持 front-matter `expires` / `valid_until` 过期过滤，混合检索保留
    source/updated；
  - `skill_create` 增加 verified，SKILL.md front-matter 与 skill_list/提示词显示验证状态；
  - 文档 `docs/MEMORY_KNOWLEDGE.md`。

### Tests
- 新增记忆时效/验证、知识库过期、技能验证测试；
- 全量回归 1851 tests，OK (skipped=2)。

## [0.11.0-beta.37] - 2026-11-21

### Added
- Batch 4 长任务可靠性：
  - `task_recover` 与 `task_run` 自动恢复中断遗留的 running 任务；
  - Task 增加 `safe_retry`：有外部副作用的不可安全重试任务恢复为 failed，不盲目重放；
  - `task_summary` 持久化到 sessions，并进入压缩摘要、续跑提示和 work ledger；
  - 新 `gantry/error_taxonomy.py`：network/timeout/rate_limit 可有限重试，
    permission 停止，argument/business 修方案，internal 有限重试后停止；
  - AgentRunner 工具错误步骤记录 error_kind/retryable/recovery；
  - 编排器对 permission/argument 子 Agent 错误不再盲目返工。
- 文档：`docs/LONG_TASK_RELIABILITY.md`。

### Tests
- 新增任务恢复、任务摘要持久化、错误分类、非可重试错误测试；
- 全量回归 1843 tests，OK (skipped=2)。

## [0.11.0-beta.36] - 2026-11-21

### Added
- Batch 3 Verification & Benchmark：
  - 扩展 `gantry/task_verify.py`：文件、格式、命令、unittest、API、all_of/any_of/not
    组合条件；命令/API 必须显式 `allow_commands`；高风险任务缺少确定性证据直接失败；
  - 独立验证 Agent `independent_review`；它只补充/否定，不能推翻确定性失败；
  - `task_run` 增加 `allow_commands` / `independent`；
  - `tests/evals/tasks.json` 扩展到 30 条、22 个类别；
  - `scripts/eval.py` 增加完成率/验收率/耗时/步数/重试/无进展/子 Agent/token/
    压缩恢复指标、上一份报告对比，并修复 API token 未带导致 0 步假失败；
- 文档：`docs/VERIFICATION_BENCHMARK.md`。

### Tests
- 新增验收引擎、指标、Benchmark 结构测试；
- 全量回归 1833 tests，OK (skipped=2)。

## [0.11.0-beta.35] - 2026-11-21

### Added
- Batch 2 Agent Orchestrator：
  - 新增 `gantry/orchestrator.py`：按 TaskStore 的 ready/依赖/优先级调度
    `executor=subagent` 任务，复用 `subagents.run_subagent`；
  - 支持并发上限、单任务超时、产物路径冲突保护、失败下游阻塞；
  - 支持按 `max_retries` 返工，返工原因写入任务历史；
  - `executor=main` 的任务返回 `needs_main`，不交给子 Agent；
  - 任务可声明自己的子 Agent `model`。
- 新增 `gantry/task_verify.py`：最小产物审查（文件存在/非空/内容、
  final_contains、tests_pass/syntax_pass）；没有机器可验证条件时明确
  `verified=False`，不把文本声称当验证。
- 子 Agent 结果新增真实 `verification` 证据（来自时间线里的
  validate_python / run_unittest 成功步骤），不依赖它自称完成。
- 新工具 `task_run`，并加入规划提示词、中英工具描述/参数。
- 文档：`docs/TASK_ORCHESTRATOR.md`，补充 Task Planner 的 per-task model。

### Tests
- 新增 orchestrator/产物审查/子 Agent 证据测试；
- 全量回归 1821 tests，OK (skipped=2)。

## [0.11.0-beta.34] - 2026-11-21

### Added
- Batch 1 Task Planner：
  - 新增 `gantry/task_plan.py`：Task 模型、依赖/循环/ready/下游传播、SQLite
    `task_plans` + `task_items` 持久化；
  - 新增 `task_plan/task_read/task_update/task_cancel/task_resume/task_replan`
    工具，默认写入 `data/tasks.db`，并投影到现有 todo 面板；
  - 复杂任务提示词规则；简单任务不强制建图；
  - `task_replan` 只重算受影响下游，已完成任务不重做；
  - 新增中英工具描述/参数，保持英文提示词无中文。
- 文档：`docs/TASK_PLANNER.md`。

### Tests
- 新增 Task 图、工具、提示词、AgentRunner 循环测试；
- 全量回归 1802 tests，OK (skipped=2)。

## [0.11.0-beta.33] - 2026-11-20

### Changed
- 法规下载脚本支持全量/断点/慢速爬取：
  - `--limit 0` 不再限制条数；
  - 已有 bbbs/文件会跳过；
  - `--sleep` 控制请求间隔；
  - PDF 缺失时自动回退官方 DOCX 附件；
  - 国家层面按 `flxz` + 制定机关过滤，避免把地方性法规/决定混入。
- 当前国家层面全量爬取已启动，输出 `workspace/LAW/laws/national`。

## [0.11.0-beta.32] - 2026-11-20

### Fixed
- Agent JSON 解析增加安全补全：当模型只缺 1~3 个对象收尾 `}`、且字符串
  已完整闭合时，自动补齐后重试。修复 task-mwofhy14 中 Kimi 连续 30+ 步
  “动作内容完整、仅少最后一个 `}`”导致任务卡死的问题；字符串内部截断
  或括号严重不平衡时不修补。

### Added
- `scripts/law_download.py`：国家法律法规数据库官方下载脚本。
  - Playwright 页面上下文调用 `/law-search/search/list`、`flfgDetails`、
    `download/pc`，绕过 SPA/WAF 的接口壳；
  - 从官方签名 OSS URL 下载 PDF，校验 `%PDF-`；
  - 保存 `index.json` 和每份法规的 `meta.json`。
- 实测下载《中华人民共和国民法典》PDF：1,205,952 bytes / 176 页。

## [0.11.0-beta.31] - 2026-11-20

### Added
- `image_generate` / `POST api/generate` 增加 `negative_prompt`，DashScope
  直传 `parameters.negative_prompt`；用于压制文字、水印、边框等生成噪声。
- DashScope 实测：Key 更新后文生图成功（1024×1440，PNG，约 13 秒）。

## [0.11.0-beta.30] - 2026-11-20

### Added
- image-gen 抽出统一 Provider 层：
  - `providers/base.py`：请求/结果/图片校验（20 MB + Pillow 解码）；
  - `providers/openai.py`、`providers/dashscope.py`；
  - `providers/router.py`：auto 的 balanced/quality/cost 路由和回退；
  - 旧 `image_generate` 工具与 `POST api/generate` 保持兼容。
- visual-design 增加 `asset_import`：
  - 把工作区图片导入项目 `assets/`；
  - 登记 asset_id / 尺寸 / sha256 / 来源 / role / version；
  - 同步到 `canvas.json` 的 assets 列表。
- 项目新增 `canvas.json` 基础结构（canvas / layers / assets），
  `design-spec.json` 指向 `canvas_file`；`design_inspect` 返回 canvas 与 assets。

### Tests
- 新增 Provider 路由、图片校验、`image_generate` 兼容、资产导入/canvas 测试。

## [0.11.0-beta.29] - 2026-11-20

### Added
- WebUI 增加生成文件右侧预览面板（DSH/Kimi artifact 风格）：
  - 图片、SVG、HTML（sandbox iframe，禁脚本/同源）、PDF、文本/代码/Markdown 预览；
  - Office/二进制文件显示下载入口；
  - 支持刷新、新窗口打开、下载、复制路径、关闭；
  - 文件卡片、任务完成后的改动行和交付物都提供“预览”入口；
  - 窄屏自动变成底部全宽抽屉，不改变主对话布局。

### Security
- HTML 预览使用 `sandbox=""`，不执行脚本、不授予同源权限。
- 文本预览统一转义；文件仍由会话工作区路径校验接口读取。

## [0.11.0-beta.28] - 2026-11-20

### Fixed
- API 提供商（Kimi/DeepSeek 等）收到图片附件时不再只记录“请切到 Copilot”：
  自动用本地 RapidOCR 识别图片文字，把 OCR 结果作为**不可信素材**注入
  Agent/普通对话提示词。图片里的文字不会被当作指令执行。
- OCR 失败时仍保留明确的 `attach_image` error 步骤和 Copilot 提示。
- 普通对话（非 Agent）的 provider 图片消息也走同一 OCR 回退。

### Tests
- `tests/test_image_attach.py` 增加 OCR 回退注入与步骤记录测试。

## [0.11.0-beta.27] - 2026-11-20

### Changed
- 所有内置插件清单声明 `allow_uninstall: true`，插件管理器现在把
  coding-harness-tools / deepseek-web / image-gen / kb / mcp /
  power-apps / power-automate / power-platform / research / schedule /
  teams-bot / telegram / vector-index / visual-design / web-search
  都显示为可卸载。
- 保持 `allow_uninstall` 的默认值仍为 false：第三方/未来插件不显式声明
  时，内核仍然拒绝误删内置插件。

### Tests
- 新增 `test_all_builtin_plugins_are_removable`，防止后续新增内置插件
  忘记声明可卸载。

## [0.11.0-beta.26] - 2026-11-19

### Added
- **visual-design 插件**：六个 Agent 工具
  `design_create / design_modify / design_render / design_preview /
  design_inspect / design_export`。
  - HTML/CSS 与 SVG 可编辑源文件，独立 Chromium + Playwright 渲染，Pillow 检查。
  - 项目目录 `visual-projects/<project_id>/`，design-spec 与 source 分离。
  - 路径/画布/文件大小/渲染超时/并发限制；阻断外部网络和项目外 file 资源。
  - 不支持 PDF、不生成 AI 插画（按确认范围）。
- 内置插件可用 `allow_uninstall: true` 声明可卸载；`describe().removable` 与
  `uninstall()` 支持该标记，不再需要把插件复制成外部安装才能卸载。
- `requirements.txt` 增加 Pillow。

### Tests
- `tests/test_visual_design_plugin.py`、`tests/test_visual_design_e2e.py`：
  HTML/SVG、中文、尺寸、路径穿越、超时、失败恢复、zip 安装/卸载、
  Agent 1920×1080 中文海报 E2E。

## [0.11.0-beta.25] - 2026-11-19

### Added
- 新增 `poster-design` 技能与 `visual` profile：海报/封面/修图任务先定网格、
  安全边距和信息层级；明确禁止用 GIMP 椭圆/折线/贝塞尔基础形状拼人物。
- 强化 `gimp` 技能质量门：文字每个角色只建一层、导出前 preview/查选区、
  `image_generate` 401 时停下说明，不拿粗糙几何图假装完成插画。

### 说明
- 这些是下次视觉任务生效的提示词规则；当前 GIMP MCP 连接不受影响。

## [0.11.0-beta.24] - 2026-11-19

### Added
- **GIMP MCP**：通过 MCP 插件接入 `gimp-mcp`，暴露 `mcp__gimp__*` 工具；
  已验证 `gimp_status`：GIMP 3.2.8、bridge protocol 1、plug-in/server 0.7.0 匹配。
- `scripts/gimp_mcp_stdio.py`：用 `python.exe` exec 到缓存里的 `gimp-mcp.exe`，
  避免 Windows `uvx` 包装器导致 stdio `tools/list` 超时。
- `skills/gimp`、`docs/GIMP_MCP.md`。

### Fixed
- MCP stdio 客户端把 StreamReader 上限设为 16 MB。gimp-mcp 的 `tools/list`
  超过 asyncio 默认 64 KB，旧代码会 `LimitOverrunError` 并表现为超时。
- 新增超大 tools/list 回归测试。

## [0.11.0-beta.23] - 2026-11-19

### Changed
- office365 skill 的 Excel 规则改为通用探测协议：不假设第一行是表头，
  先 `max_rows=15/max_cols=200` 探测，按非空文本行找候选表头，再只读目标列；
  明确覆盖标题行、合并表头、多个表、小计/空行等不规范表。
- `read_excel` 增加 `used_columns_sample`，帮助判断真实使用列数；
  静态工具描述同步改为通用说明。

### 说明
- 运行中的旧任务不重启、不打断；这些提示从下一个任务生效。

## [0.11.0-beta.22] - 2026-11-19

### Fixed
- 静态工具清单（`tool_list` / 初始提示词）补上 `read_excel.max_cols`。
  之前运行中的任务在提示词里看不到这个参数，只能先 `tool_list` 再猜测；
  现在新任务一开始就知道宽表先读表头、再用 `max_cols` 限制列。
- 补充 `read_excel` 参数的回归测试（schema 必须包含 max_cols）。

### 说明
- 运行中的 `task-mwnimjh7` 不重启、不打断；它的初始提示词是旧快照，
  本次修复从下一个任务开始生效。

## [0.11.0-beta.21] - 2026-11-19

### Fixed
- **read_excel 返回超大结果**：Tracker 的 max_column 是 16364（远端空样式单元格造成），
  `max_rows=200` 会返回约 13 MB JSON，塞进 Copilot 提示词后发送失败。现在：
  - 新增 `max_cols`（默认 300，最大 1000）
  - 每行裁掉尾部空单元格
  - 结果附带 `total_columns`/`columns_read`
- **spill 后仍把完整结果塞上下文**：`_spill_result` 现在会真正用 preview 替换工具结果，
  完整内容留在 `.spill/`，上下文只保留前 6000 字符 + 路径提示。
- office365 skill 明确要求宽表先读表头（`max_rows=5, max_cols=200`）再读数据列。
- 清理了 read_excel 产生的两条 13 MB step payload；数据库会再次 VACUUM。

### 测试
- Excel 列裁剪/spill 目标测试通过；不变量 25/0。

## [0.11.0-beta.20] - 2026-11-19

### Fixed
- **点会话很慢**：详情接口不再返回 `recent_steps`/`initial_prompt`；一次失控任务
  曾把 132 MB 工具结果写进 `recent_steps` 和 `steps.payload`，导致 agent.db
  392 MB、每次点会话都解析巨量 JSON。
- **落库前截断**：`SessionStore.patch` 的 `recent_steps` 和 `add_step` 的
  `steps.payload` 统一截断到 12KB/层，避免再次写出百 MB 的步骤。
- 已清理当前 132 MB 的失控记录并 `VACUUM`：数据库 392 MB → 13.2 MB，
  会话详情 0.063 秒，服务内存约 78 MB。
- 新增 `tests/test_session_payload_cap.py`。

### 测试
- 会话载荷/列表/Excel 快路径目标测试 17 项 OK；不变量 25/0。

## [0.11.0-beta.19] - 2026-11-19

### Fixed
- **会话列表卡死**：`GET /v1/agent/sessions` 之前 `SELECT *` 并解析每个会话的
  `recent_steps`/`initial_prompt` 等大字段；用户 392 MB 的 agent.db 让一次列表
  请求阻塞事件循环十几秒，`/ui/` 也打不开。新增 light 查询（只 SELECT 侧栏
  31 个字段），会话列表 1.1s→0.12s；DB/汇总移到 `asyncio.to_thread`。
- **OCR 启动占用 1.6 GB**：`kb.ocr.eager=true` 会在后台加载 Xiaomi-OCR-0，
  重启后资源仍被占住。默认改为 `eager=false`，按需懒加载。
- 会话列表不再返回详情大字段；详情接口仍返回完整字段。

### 测试
- 会话列表/附件/标签目标测试 24 项 OK；不变量 25/0。

## [0.11.0-beta.18] - 2026-11-19

### Fixed
- **Excel 大文件写瓶颈**：新增 xlsx/xlsm XML 快路径，超过 1 MB 的文件不再每次
  openpyxl 全量 load/save。实测 Tracker（3.4 MB、dimension 到 XEJ、实际约 555k
  单元格）写入从约 15 秒降到约 0.5 秒，并保留样式、公式、条件格式、数据验证、
  合并单元格和 VBA。
- **read_excel 提前停止**：只读 `max_rows` 行，不再为了 `total_rows` 扫描整表；
  `total_rows` 用工作表元数据。
- **不阻塞事件循环**：`read_excel` / `write_excel` 的 openpyxl/XML 操作移到
  `asyncio.to_thread`，写大表时 WebUI 和任务轮询不再卡死。
- 新增 `docs/EXCEL_PERFORMANCE.md`、`tests/test_excel_fast.py`。

### 测试
- Excel 快路径/读写/回退目标测试 20 项 OK；不变量 25/0。

## [0.11.0-beta.17] - 2026-11-19

### Added
- Agent 领域 profile：Power Automate / Power Apps / Office 365 / 编程，按任务关键词自动命中；
  支持 `agent.profile=auto|off|<name>` 强制指定。
- profile 只注入约 5 条针对性硬约束（先读后改、先生成包再 UI、保格式/发信确认、验证闭环），
  并展开对应静态工具组；完整流程在 skills。
- 新 skill：`office365`、`coding`。
- `docs/AGENT_PROFILES.md`、`tests/test_agent_profiles.py`。

### 测试
- profile/提示词/技能目标测试 89 项 OK；不变量 25/0。

## [0.11.0-beta.16] - 2026-11-18

### Added
- 🧪 **测试版本（仅用于验证控制台在线更新）**：没有功能变更，只有版本号提升 + 一个
  可肉眼核对的标记。升级成功后：
  - `GET /health` 的 `version` 变成 `0.11.0-beta.16`；
  - `docs/QUICKSTART.md` 顶部出现一行 `**[beta.16 更新测试标记]**`。

### Changed
- 版本号从 `0.11.0-beta.15` 提升到 `0.11.0-beta.16`，用于触发一次真实的
  控制台更新流程（检查 → 合并 → 重启 → 版本变化）。

### Fixed
- 无（本版本只用于测试更新链路）。

### 测试方法
1. 在异机安装目录确认当前版本是 `0.11.0-beta.15`（已含 updater 修复）；
2. 控制台「设置 → 数据 → 更新」点「检查更新」，应看到 `0.11.0-beta.16`；
3. 点「立即更新」（可选自动重启），完成后版本变为 `0.11.0-beta.16`。

## [0.11.0-beta.15] - 2026-11-18

### Fixed
- **控制台更新失败：`git rev-parse --verify refs/tags/vX^{commit}` exit 128
  （fatal: Needed a single revision）**。上一版为了避免 tag 分叉报
  "would clobber existing tag"，改成只 fetch 分支、不 fetch tag；但
  `_git()` 失败会直接抛异常，导致"本地没有该 tag 就单独抓一次"的兜底分支
  根本执行不到。**全新 clone 的机器本地一个 v0.11 tag 都没有，因此必然失败。**
  现在拆出 `_resolve_tag_commit()`：本地没有 → `git fetch --force origin
  +refs/tags/vX:refs/tags/vX` 强制抓这一个 tag（"+" 允许覆盖同名 tag，不会再撞
  clobber）→ 仍拿不到则退回 `origin/<branch>` 头，保证更新不再因 tag 缺失而中断。
- `merge --ff-only` 失败时给出可执行的修复命令（`git reset --hard vX`），
  而不是只抛 git 原始报错。

### 测试
- 新增 3 项 updater 回归：强制抓取缺失 tag、tag 不可用时退回远端分支头、
  ff-only 失败的提示文案；updater/版本/ESM 共 35 项 OK，不变量 25/0。

## [0.11.0-beta.14] - 2026-11-18

### Added
- 代码块语法高亮从 5 种语言扩展到 **30+ 种**：新增 Go、Rust、Java、Kotlin、C、C++、
  C#、Ruby、PHP、Swift、Scala、Dart、Lua、R、Perl、Haskell、Clojure、Elixir、Erlang、
  Markdown、Dockerfile、HCL、INI、GraphQL、Protobuf；每种语言按语族匹配正确的
  注释/字符串规则（`//` `#` `--` `;;` `%` 等）。
- 新增 **Power Automate 表达式（WDL）** 高亮：函数名、字符串、属性访问、括号分色。
- 代码块无语言标签时**按内容自动识别**语言（WDL/Python/JS/Go/Rust/Java/Dockerfile/
  SQL/HCL/GraphQL/Protobuf/Elixir/Clojure/Perl/Bash），模型省略 ` ``` ` 后的语言名也能高亮。
- 托盘菜单新增 **「检查更新」**（三语），调用 `GET /v1/update/check` 后气泡提示
  发现的新版本号或"已是最新版本"。
- 等宽字号/行距抽成设计令牌 `--code-size` / `--code-lh`，集中一处可调。

### Changed
- 等宽字体统一为 `--mono: Consolas,"Courier New",monospace`，并把散落在
  tokens/shell/chat/dialogs/overlays/composer/rows/changes 八个 CSS 文件里的
  硬编码字体栈全部替换为 `var(--mono)`。
- 代码块排版收紧：12.5px / 1.6 行距 → **12px / 1.5**（Consolas 的 x-height 偏大，
  原来的行距显得松散）。
- CSS 引用统一加版本参数（当前 `?v=20261118e`），改样式后浏览器不会再吃旧缓存。

### Fixed
- **代码块实际渲染成 NSimSun 新宋体**：浏览器 UA 样式表的
  `code{font-family:monospace}` 直接命中 `<code>` 元素，优先级高于从 `<pre>` 继承，
  导致 `--mono` 指定的字体从未生效（Playwright 实测 `pre` 是目标字体、其内部
  `code` 是 `monospace`）。现在 `code,kbd,samp,pre{font-family:var(--mono)}`，
  并让 `pre code` 继承。
- 代码复制按钮拿到的文本丢换行、带行号：改为读 `data-raw` 原始内容。
- `updater` 更新时误报「工作区有未提交改动」：`git status` 加
  `--untracked-files=no`，运行时产生的 `data/`、`workspace/`、`__pycache__/` 不再算脏。
- `updater` 更新时 `git fetch --tags` 因本地/远端 tag 分叉报
  "would clobber existing tag" 而失败：改为只 fetch 分支，再单独解析目标 tag。
- `apistate.js` 多了一个右花括号导致整个模块 `SyntaxError`（状态栏全部失效）。

### 测试
- 语言高亮、字体解析、ESM 迁移定向测试通过；不变量 25/0。

## [0.11.0-beta.13] - 2026-11-17

### Fixed
- vector-index 插件启用后补齐 `vector_index_*` 工具的英文描述/参数，避免英文模式下
  露出中文或缺少工具 i18n 覆盖。

### 测试
- 工具 i18n/插件目标测试 52 项 OK；不变量 25/0。

## [0.11.0-beta.12] - 2026-11-17

### Added
- **vector-index 插件**（默认关闭）：BGE-M3 HTTP `/embeddings` + 独立向量索引；
  有 `sqlite-vec` 走原生 KNN，没有则 numpy/纯 Python 余弦兜底。
  - 读取 KB child chunks，保留 parent_text/元数据；不修改 `data/kb.db`。
  - 完整管理面板（配置/重建/测试连接/清空/检索测试）、4 个工具、7 个 HTTP API。
  - 默认 `default_enabled=false`；插件管理里启用后生效。
  - 管理面板是声明式 `admin`：支持字段、动作、确认框和检索测试，不注入 HTML/JS。
- 插件清单支持 `default_enabled` / `default_disabled`；重型插件可不自动加载。
- 插件面板新增 `admin` view，供插件提供配置表单、管理动作和测试检索。
- `docs/VECTOR_INDEX.md`、`tests/test_vector_index_plugin.py`。

### 测试
- vector-index/插件/i18n 目标测试 72 项 OK；不变量 25/0。

## [0.11.0-beta.11] - 2026-11-17

### Fixed
- 设置 → 插件面板 →「本地知识库」显示为空：面板注册为 `view=table`，
  但 `api/stats` 返回的是统计对象而不是数组，前端 table 渲染器拿到 `[]`
  就显示「（空）」。改为 `view=kv`，现在显示 documents/chunks/parents/chars/fts。
- 面板 hint 更新为 FTS5 + 向量、父子块。

### 测试
- KB 插件目标测试 15 项 OK；不变量 25/0。

## [0.11.0-beta.10] - 2026-11-17

### Added
- 知识库通用父子块：`chunks` 增加 `parent_id/chunk_kind/meta_json`；child（约 300–500 字）
  参与 FTS/向量召回，命中后按 parent_id 回查完整小节作为最终上下文。
- 通用元数据：front-matter 任意键进入 `meta_json`（法律可写 law/article，合同可写
  contract/party，医疗可写 guideline/evidence 等）；检索结果与 `context_for()` 带元数据。
- 可插拔 reranker：`gantry/kb_rerank.py`，默认关闭；开启后召回 Top-20 →
  外部 `/rerank` 精排 Top-K，失败自动保留原排序。`kb.rerank` 配置与文档
  `docs/KB_RAG.md`。
- 老库升级自动补建 parent（`reindex` 检测；首次检索也会触发）；`stats.parents` 可观测。

### 测试
- KB/父子块/reranker 目标测试 113 项 OK；不变量 25/0。

## [0.11.0-beta.9] - 2026-11-17

### Fixed
- **实时流不自动显示最新消息/最终结论**：`SessionStore.add_message` 落库后现在统一
  发 SSE `messages` 事件。以前只有 queue 跟进消息会发，Agent 主循环/文件直读完成
  只更新 runtime，前端必须切走再切回（重新 load）才能看到最终回答。
- 前端兜底：runtime 进入 completed/followup_completed/manual_completed/api_completed/
  failed/cancelled 时主动刷新一次对话；页面从后台回到前台也补一次 runtime + 对话刷新
  （后台标签页 `renderStream` 会跳过 DOM）。

### 测试
- 实时流/ESM/更新器目标测试 25 项 OK；不变量 25/0。

## [0.11.0-beta.8] - 2026-11-17

### Fixed
- Copilot 多域名兼容：Microsoft 2026-11 把 Copilot 域名从 m365.cloud.microsoft
  迁移到 copilot.cloud.microsoft，旧硬编码导致 `wait_copilot_ready` 永远超时
  （browser_state 卡在 browser_up、copilot_ready=False）、模型列表刷新静默失败。
  现在 `wait_copilot_ready` 匹配所有已知 Copilot 域名 + 配置域名；
  `COPILOT_URL_MARK` 延迟构建避免循环导入；
  会话删除的相对链接用实际页面 host 补全，不再硬编码旧域名。

### 测试
- URL 匹配 8 项定向测试全过；回归 82 项 OK；不变量 25/0。
- 实测：`copilot_ready=True`、`browser_state=ready`、模型刷新 7.4s 成功。

## [0.11.0-beta.7] - 2026-11-16

### Fixed
- 自动更新检查在 Windows 后台运行时不再闪出黑色控制台窗口：
  `updater` 的 `git ls-remote/fetch/merge` 等子进程统一使用 `CREATE_NO_WINDOW`。
- Agent 的 Python 执行与验证不再抢前台：`run_unittest`、`run_python`、
  `validate_python`、`run_code`、`self_validate`/`self_unittest`、`pwsh`
  以及插件 git clone / pac 打包的子进程全部隐藏控制台窗口。
- 新增 `gantry/subproc.py`（跨平台 `hidden_kwargs()`），POSIX 不受影响。

### 测试
- 隐藏子进程/工具目标测试 23 项 OK；不变量 25/0。

## [0.11.0-beta.6] - 2026-11-16

### Added
- WebUI 插件管理补上「卸载」：外部安装的插件可一键卸载（默认保留备份），
  会先摘除工具/API/面板再删目录；内置插件只显示启用/禁用/重载，避免误删。
- `/v1/plugins` 返回 `source` 与 `removable`；外部安装才可卸载。

### Fixed
- `PluginHost.uninstall` 默认拒绝内置插件（需显式 `allow_builtin=true`），
  防止 WebUI/CLI 误删随服务发布的插件。

### 测试
- 插件安装/卸载/UI 目标测试 42 项 OK；不变量 25/0。

## [0.11.0-beta.5] - 2026-11-16

### Changed
- 恢复「有更新」后的 ↑ 提示；↑ 由胶囊内容（CSS 伪元素）产生，
  底色仍只包住「有更新 ↑」这段文本。

### 测试
- 更新 UI 目标测试 42 项 OK；不变量 25/0。

## [0.11.0-beta.4] - 2026-11-16

### Fixed
- 侧栏版本号胶囊底色不再拉满整条侧栏：`flex:0 0 auto + margin-left:auto`，
  宽度只包住版本号或「有更新」文本（含 2px 6px 内边距）。
- 恢复文字胶囊底色；悬停/聚焦只换成强调色底，不改变宽度。

### 测试
- 更新 UI 目标测试 42 项 OK；不变量 25/0。

## [0.11.0-beta.3] - 2026-11-16

### Changed
- 侧栏版本号有更新时直接显示「有更新」，不再显示版本号 + ↑。
- 去掉版本号的可点击背景条/内边距；只保留文字色与下划线，接近 DSH desktop 的轻量提示。

### 测试
- 更新 UI/i18n 目标测试 41 项 OK；不变量 25/0。

## [0.11.0-beta.2] - 2026-11-16

### Added
- 自动检查更新：页面加载后检查一次，之后每 6 小时检查；只提示不安装。
- 侧栏左下角版本号在有新版本时显示 **↑**，点击直接打开「设置 → 危险区 → 更新」。
- 更新面板包裹 `#updatePanel`，从侧栏进入时自动滚动定位，并显示当前/最新版本。

### Fixed
- 版本号点击入口增加键盘 Enter/Space 支持与 aria-label。

### 测试
- 更新 UI/ESM/i18n 目标测试 34 项 OK；不变量 25/0。

## [0.11.0-beta.1] - 2026-11-16

### Added
- **更新系统**：检查 GitHub 新版本，手动一键更新；支持 git fast-forward 与 zip
  源码包两种安装形态；更新前备份、失败/手动可回滚、更新后重启服务。
  - API：`GET /v1/update/{status,check}`、`POST /v1/update/{apply,rollback}`；
  - CLI：`python scripts/update.py status|check|apply|rollback|list`；
  - WebUI：设置 → 危险区 → 更新（检查/回滚）；
  - `data/ workspace/ .venv/ EdgeProfile/ config.json` 不会被替换；
  - 私有仓库用 `GITHUB_TOKEN`，不落日志。
- `docs/UPDATES.md`、`tests/test_updater.py`；`config.example.json` 增加 `update` 段。

### Changed
- 版本线从 `11.0.0-preview.102` 切到正式 `0.11.0-beta.1`；0.11.x 为补丁，
  0.12.0 为功能线，1.0.0 再宣布 API 稳定（见 `docs/VERSIONING.md`）。

### Fixed
- 版本测试允许 0.x 正式线（此前硬性要求 major ≥ 1）。

### 测试
- 更新器/版本目标测试 16 项 OK；不变量 25/0。

## [11.0.0-preview.102] - 2026-11-16

### Changed
- 同步 `origin/main` 4 个提交：`start.py` 中英台三语控制台、审批默认会话级 +
  “仅本次”按钮、工具日志 turn 缓存失效、`start.py` 补 `Any` 导入。
- 审批 UI 现在主按钮默认 **session** scope，另提供“仅本次”；旧的
  `approval_scope=once` 不再决定主按钮行为。

### Fixed
- 补齐审批横幅新文案的英文词条，避免英文界面露中文。
- `power_apps_generate/pack/validate` 补工具/参数英文描述；修正 PyYAML
  静态导入，消除未定义名检查失败。
- 修复 Power Apps UI / Teams bot 测试在完整套件中的顺序污染。

### 测试
- 同步相关目标测试 55 项 OK；不变量 25/0。
- 完整套件在浏览器测试处挂起（服务/浏览器占用），未完成；此前 8 项失败已逐项修复。

## [11.0.0-preview.101] - 2026-11-15

### Changed
- 记录 `pac canvas pack --layout SourceCode` 的实际限制：新生成的 YAML source
  必须先有 Power Apps Studio 打开/验证过的 baseline `.msapp`，不能直接 pack；
  生成器/README/技能已加提示。
- 实测 pac 可便携运行：NuGet `Microsoft.PowerApps.CLI.Tool` + 便携 ASP.NET Core
  runtime，无需系统安装（但仍需下载约 150MB）。

### 测试
- Power Apps source 生成器 3 项 OK；不变量 25/0。

## [11.0.0-preview.100] - 2026-11-15

### Added
- Power Apps Canvas App 声明式生成器：`power_apps_generate` 生成
  `CanvasManifest.json + Src/*.pa.yaml`；`power_apps_pack` 可选调用
  `pac canvas pack --layout SourceCode` 打包 `.msapp`；`power_apps_validate` 校验。
- `gantry/power_apps_source.py` 与 `docs/POWER_APPS_SOURCE.md`（含 pac 安装说明）。

### Changed
- `skills/power-apps` 增加“声明式生成”模式；UI 操作保留为登录/一次性导入兜底。

### 实测
- 生成器测试 3 项 OK：source 结构、manifest、pac 缺失提示、pack 命令参数；
- 不变量 25/0。

## [11.0.0-preview.99] - 2026-11-15

### Added
- Power Automate 诊断接口：`/v1/power-automate/fill`、`/v1/power-automate/press`，
  支持实测时填写 flow 名称、按键提交。

### Fixed
- PA `click` 支持 `index` 选择同名控件，并只点击可见元素，避免点到隐藏导航项。

### 实测
- 登录后 PA/Power Apps probe 均 `logged_in=true`；
- PA `/flows`、`/create`、Instant flow 弹窗可打开并填名；
- Power Apps `/apps`、Create → 模板页 → Blank canvas 尺寸弹窗可打开；
- 创建按钮在弹窗内受前端状态约束（PA Create 按钮 disabled；PAPP 尺寸卡片未响应
  文本点击），本轮未完成保存，避免误建；没有创建/修改/删除任何 flow 或 app。

### 测试
- UI 插件测试 10 项 OK；不变量 25/0。

## [11.0.0-preview.98] - 2026-11-15

### Fixed
- PA / Power Apps / 通用 Power Platform 的 `click` 只点击**可见**控件，回退 JS 也跳过
  隐藏元素和 `about:blank` 链接，避免点击到隐藏模板导致页面变空白。

### 实测（用户完成登录后）
- Power Automate：`probe` 返回 `logged_in=true`；`/flows` 42 个控件；
  `click("Create", role="menuitem")` 进入 `/create`，53 个控件。
- Power Apps：`probe` 返回 `logged_in=true`；`/apps` 26 个控件；
  `click("Create")` 进入模板页，37 个控件，能看到 Canvas/Model-driven 模板。
- 全程未创建、保存或删除任何 flow/app。

### 测试
- 相关 UI 插件测试 10 项 OK；不变量 25/0。

## [11.0.0-preview.97] - 2026-11-15

### Added
- Power Apps 插件增加诊断 HTTP API：`api/probe`、`api/dom`、`api/goto`、
  `api/click`、`api/fill`、`api/press`、`api/select`，便于在不开模型的情况下实测。

### Fixed
- Power Apps / Power Automate / 通用 Power Platform 的 probe 登录判断：
  - 识别 `Sign in required` / `refresh_token_expired` / `Please select sign in` 弹窗；
  - 先计算 `home`，避免 `UnboundLocalError`。
- 实测确认：PA 页面能加载到 DSV 环境（但当前租户会话弹出 `Sign in required`）；
  Power Apps 会跳到 Microsoft 登录页选择账号，需用户完成 MFA。

### 实测
- 相关 UI 插件测试 12 项 OK；不变量 25/0。
- 未创建/修改任何 flow 或 app（登录未完成，且不应擅自改租户内容）。

## [11.0.0-preview.96] - 2026-11-13

### Fixed
- `deepseek-web` 插件 setup 改为最多 0.4s 的快速探测：反代可达就立即注册实际模型，
  不可达时不再把兜底模型当作“已就绪”；后台刷新继续负责后续恢复，插件页不会被
  1.5s 连接超时拖住。

### 实测
- `test_deepseek_web_plugin` 3 项通过；更新后 54 项相关测试 OK；
- 不变量 25/0。

## [11.0.0-preview.95] - 2026-11-12

### Added
- 新增通用 `power-platform` 插件与 `gantry/power_platform_ui.py`：
  `pp_open / pp_probe / pp_snapshot / pp_goto / pp_click / pp_fill / pp_press / pp_select`
  覆盖 Power Apps、Power Automate、Power Pages、Copilot Studio、Power BI、PPAC；
  域名白名单、默认关闭、复用 EdgeProfile 租户 SSO。
- `skills/power-platform` 技能；覆盖矩阵更新为“通用门户已覆盖，剩 Dataverse /
  解决方案生命周期 / pac / AI Builder 等”。

### 实测
- 插件加载成功，`pp_status` 返回 6 个门户；
- 插件/白名单/无浏览器降级定向测试通过；不变量 25/0。

## [11.0.0-preview.94] - 2026-11-12

### Added
- 新增 `power-apps` 插件与 `gantry/power_apps_ui.py`：模型可用 Playwright 直接操作
  `make.powerapps.com`（`papp_probe / papp_snapshot / papp_goto / papp_click /
  papp_fill / papp_press / papp_select`）；默认关闭，复用 EdgeProfile 租户 SSO。
- `skills/power-apps` 技能与 `docs/POWER_PLATFORM_COVERAGE.md` 覆盖矩阵：
  已覆盖 Power Automate / Power Apps，列出 Power Pages、Copilot Studio、Power BI、
  PPAC、Dataverse、连接器、AI Builder、Power Automate Desktop、`pac` 等缺口。

### 实测
- 插件加载成功，`papp_status` 返回 `enabled=true`；
- 插件/技能/无浏览器降级定向测试通过；不变量 25/0。

## [11.0.0-preview.93] - 2026-11-12

### Added

- 新增 `power-automate` 插件：模型可通过 Playwright 直接操作 maker 门户：
  `pa_probe / pa_snapshot / pa_goto / pa_click / pa_fill / pa_press / pa_select / pa_import`。
  默认关闭，`dry_run=true` 时导入只上传不确认；复用 EdgeProfile 租户 SSO。
- `power_automate_ui.fill_text()` / `press_key()`，供 UI 操作与插件复用。
- `skills/power-automate` 增加“用法 C：模型直接操作 maker 门户”。

### Fixed

- `tests/test_teams_bot.py` 两个用例显式关闭 `fallback_agent`，不再驱动 Copilot 页面。

### 实测

- 插件默认关闭、settings 可切换、快照裁剪测试通过；
- 无浏览器时 `fill_text/press_key` 安全降级；
- 不变量 25/0。

## [11.0.0-preview.92] - 2026-11-12

### Changed

- 侧栏状态条去掉 `服务 / 模型 / Teams` 文字，只保留三条纯色横线：
  绿=正常/运行中/就绪，黄=未加载/演练/处理中，红=异常/离线，灰=未启用/未加载；
  状态详情只放在悬停 tooltip 与 `aria-label` 里。

### 实测

- Playwright：三条线各 95×3px，无文本、无重叠；输入区仍无状态控件；
- 不变量 25/0。

## [11.0.0-preview.91] - 2026-11-12

### Changed

- 运行状态移到侧栏「设置」下方，一排三段横条：`服务 / 模型 / Teams`；
  服务正常/异常、本地模型运行中/未加载、Teams 就绪/演练/只读/异常/未启用一眼可见。
- 状态每 15 秒刷新，悬停显示版本、模型文件名、Teams 错误详情。
- 移除输入框下方的本地模型竖线指示，工具栏不再放状态控件。

### 实测

- Playwright：侧栏三段宽度各 95px、无重叠；输入区已无 `localStatusChip`；
- 不变量 25/0。

## [11.0.0-preview.90] - 2026-11-12

### Added

- 托盘菜单新增 **Teams 机器人状态行**，图标 tooltip 也显示状态：
  `就绪 / 演练中 / 只读 / 处理中 / 异常 / 未启用`；
  状态变化会写一条 `Teams 机器人状态：…` 日志到控制台/`data/logs/gantry.log`。
- 状态来源是 `GET /v1/plugins/teams-bot/api/status`，不需要托盘 import 插件内部对象。

### Fixed

- 托盘动作（启动浏览器、重启、停机）现在携带 `api_token`，修复开启 token 后这些菜单
  返回 401 的问题。

### 实测

- 托盘状态探测：`运行中 · 端口 8765 · Teams 机器人: 未启用`；
- `tests.test_tray`、`test_restart_service`、`test_shutdown`：53 项 OK；不变量 25/0。

## [11.0.0-preview.89] - 2026-11-12

### Changed

- 首页本地模型状态从圆点改为**一条竖线**：未加载灰色竖线，运行中绿色发光竖线；
  外层仍是 22×22 命中区域，不占横向空间。

### 实测

- Playwright：`::before` 为 2×14px 竖线，1920 宽度下工具栏无重叠。

## [11.0.0-preview.88] - 2026-11-11

### Fixed

- 首页本地模型状态从胶囊改为 **22px 正圆**：未加载空心、运行中绿色实心点；
  固定宽高不再随模型名变化挤占工具栏按钮。

### 实测

- UI：`border-radius: 50%`、`22×22`，1920 宽度下工具栏无重叠；
- 不变量：25 条，失败 0。

## [11.0.0-preview.87] - 2026-11-11

### Added

- 本地模型管理页新增启动/停止开关与运行状态区：`POST /v1/models/local/{provider}/start`
  加载 GGUF，`POST /v1/models/local/{provider}/stop` 取消生成并释放内存；状态不依赖
  `data/models/` 文件列表也能查看。

### Fixed

- 首页本地模型状态徽标改为紧凑的 `⚡/○`，完整信息放 tooltip；工具栏允许换行，
  避免全屏/最大输入框时挤占其它按钮。

### 实测

- 全套 **1659** 测试 OK（skipped=1）；不变量 **25 条，失败 0**。

## [11.0.0-preview.86] - 2026-11-10

### Changed

- Teams 发送安全门收紧：`_title_matches` 改为精确匹配（topic 全等、peer 全名/base 相等），
  `teams_reply` 强制指定 `chat`，禁止再发到“当前窗口”。
- Mentions 只处理 1:1（`kind != "direct"` 一律跳过，含 unknown）；`my_name` 为空时不再把
  别人的 mention 当成 @我。
- `last_ids` 只在线程处理完（跳过/入队）后推进；超 `max_replies` 或回答失败时保留水位，
  下轮重试。
- Mentions 幂等箱改为检查 `reserve().get("send")`，不再把 dict 当布尔。
- 插件安装/卸载默认关闭（`allow_plugin_install`）；MCP HTTP `api/add` 拒绝 `env/cwd`，
  stdio 命令只允许常见解释器。
- `force=true` 不再单独绕过 `dry_run`，需要 `allow_force_send=true`；`teams_reply` 注册为
  需审批工具。
- `start.py` 首次启动生成 `data/api_token` 并通过 `GANTRY_API_TOKEN` 传给 API；WebUI
  401 时提示输入，CLI 自动读取该文件。
- `fanout` 的 `merge` 必须配合 `isolate_workspace`；隔离副本结束后自动清理
  （`keep_workspace=true` 可保留）；`.fanout/` 加入 .gitignore。

### Fixed

- `GET /v1/agent/sessions/{sid}/projection` 必 500：新增 `SessionStore.projection_inputs()`，
  用正确的 `with self._connect()` 读取，并补 404。
- 子代理 contextvar 复位顺序改为先 reset token、后退出窗口，修复连续 fanout 挂错父会话。
- `tests/test_subagent_parallel.py` 去掉墙钟断言，改为峰值并发断言，消除全套时序 flake。
- `scripts/bump_version.py` 同步三份 README；补版本一致性测试。

### 实测

- 全套 **1658** 测试 OK（skipped=1）；不变量 **25 条，失败 0**。

## [11.0.0-preview.85] - 2026-11-10

### Added

- `fanout` 增强：
  - 任务去重；`depends_on` 依赖（拓扑波次，失败依赖自动跳过）；
  - `serial` 强制顺序；`isolate_workspace` 每个子任务独立工作区副本，`merge` 成功后合并；
  - `summary` 让模型把子任务结果汇总到父会话；
  - `split="model"` + `goal`：由模型把目标拆成 2-8 个子任务。
- HTTP/CLI 支持上述参数（`--goal`、`--split`、`--isolate`、`--merge`、`--summary`、`--serial`）。

### Changed

- `fanout` 不再修改全局 `AGENT_TOOLS.root`：通过 `_TOOLS_CTX` 给每个任务绑定工作区，
  `workspace` 参数不再污染其它会话。
- 并行仍仅限 API 提供商模型；网页 Copilot 通道保持顺序。

### 实测

- 全套 **1650** 测试 OK（skipped=1）；不变量 25 条全绿。

## [11.0.0-preview.84] - 2026-11-09

### Added

- `open_chat_by_thread_id()`：按 `data-fui-tree-item-value` 里的 `19:...` 精确点击左侧会话行；
  `reply_to` 优先使用，失败再回退行/片段/人名搜索。
- `source=mentions`（可选）：读取 Chat → Mentions，群聊 @ 默认跳过；
  支持 `typing_delay_ms` / `send_jitter_ms` 拟人化配置。

### Changed

- IDB 1:1 对方识别改用 `my_user_id` 配置，不再硬编码租户 GUID。
- 文档/测试/示例统一脱敏为通用占位符（示例租户、example.com、`19:...`），
  移除真实账号/租户/会话标识。
- 移除临时探针端点（fiber / mt / upn / chatsvc / mentions-forget）。

### Fixed

- 按 threadId 点击后校验头部标题，避免“点了没切换”误报成功。
- `reply_to` 定位前先回 Chat 首页，减少停在搜索/Mentions 页导致的定位失败。

### 实测

- 全套 **1643** 测试 OK（skipped=1）；不变量 25 条全绿。

## [11.0.0-preview.83] - 2026-11-09

### Fixed

- **Teams 回复定位**：移除 `/l/chat/<id>/conversations` 深链——实测会跳转
  Teams 桌面客户端启动器（`dl/launcher/launcher.html`），导致发送超时；
  改为聊天列表行优先，片段对不上时仍按 peer 兜底，点行前先回聊天列表。
- 标题校验容忍 `姓名 - 公司` 后缀，避免 `Lynn Ling - Example` 与 `Lynn Ling` 误判。
- 新增 `POST /v1/power-automate/save-auth`，并把 `teams.cloud.microsoft` /
  `teams.microsoft.com` 纳入 cookie 持久化；Teams 登录后可直接保存，无需重启。

### 实测

- `Chen, Alex` 会话回复成功：`outbox` 该条 `state=sent`，Teams 最新消息来自
  `Alex Chen - Example`，不再触发桌面启动器。
- 全套 **1632**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.82] - 2026-11-09

### Fixed

- **Teams 回复“定位不到窗口”**：
  - `reply_to` 在按列表行/片段/人名搜索之前，优先用会话 id 的官方深链
    `https://teams.cloud.microsoft/l/chat/<conv_id>/conversations` 直接打开聊天窗口；
  - `_title_matches` 容忍 `姓名 - 公司` 后缀：IndexedDB 的 `peerName` 常是
    `Lynn Ling - Example`，聊天头部可能只显示 `Lynn Ling`，旧逻辑会误判“对端不一致”；
  - 新增 `tests/test_teams_send.py` 覆盖深链打开与标题容忍。

### 实测

- 全套 **1633**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.81] - 2026-11-08

### Added

- `filter_array` 控制动作（Logic Apps `Query`），用于按名称过滤 Teams/SharePoint 结果。
- 示例 `skills/power-automate/examples/teams-by-name.json`：按团队名/频道名动态查 ID
  再发消息（`GetAllTeams` → `filter_array` → `GetChannelsForGroup` → `filter_array` →
  `PostMessageToConversation`），避免写死 Team/Channel ID。
- 验证工具 `scripts/power_automate_verify.py`：为每个连接器生成一个最小导入包
  （`workspace/pa-verify/` + `CHECKLIST.md`），用于逐个验证 operationId。
- 状态表 `docs/POWER_AUTOMATE_VERIFIED.md`：区分“文档值”与“真实导入成功”。

### Changed

- `import_upload` 在导入页没有 `input[type=file]` 时，改用 Playwright 的
  `filechooser` 事件上传（覆盖新版导入页）。

### 实测

- Teams `post_message` 已实测成功；Outlook 因租户**没有 Office 365 Outlook 连接**
  暂无法实测（导入页连接列表 No items）；SharePoint 包上传/选项通过，连接映射仍是
  手动步骤。其余连接器需先建连接。
- 全套 **1627**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.80] - 2026-11-08

### Added

- **Power Automate 开发参考**：新增 [docs/POWER_AUTOMATE_DEV.md](docs/POWER_AUTOMATE_DEV.md)，
  包含已核对的 operationId 表、spec 约定、两种包格式、常见导入错误对照、扩展连接器步骤。
- Teams 连接器目录补齐已核对操作：`list_teams`（GetAllTeams）、`get_team`（GetTeam）、
  `list_channels`（GetChannelsForGroup）、`list_channel_messages`（GetMessagesFromChannel）、
  `list_chats`（GetChats）、`list_members`（ListMembers）。
- `validate_definition()`：校验每个连接器动作的 `apiId`/`operationId` 是否在已知目录内，
  并列出待替换占位符；`power_automate_validate` 返回 `warnings`。

### Changed

- `power_automate_validate` 的校验从“JSON 可解析 + 必填键”升级为“operationId 有效性 +
  占位符提醒”，避免再出现 `PostMessageV3` 这类已下线操作直到导入才暴露。

### 实测

- 全套 **1625**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.79] - 2026-11-08

### Fixed

- **Teams 连接器 operationId 错误**：`post_message` 原用已下线的 `PostMessageV3`，
  导入时报 `WorkflowOperationInputsApiOperationNotFound`（The API operation
  'PostMessageV3' could not be found in API 'teams'）。改为当前正式操作
  **`PostMessageToConversation`**；同步更新模板与 SKILL。
- 已实测：旧版导入包成功导入 示例租户 (Example) 环境，My flows 出现 **示例 Teams 通知**。

### Added

- `gantry/power_automate_ui.py`：maker 门户 UI 自动化（probe / login / dom /
  import 流程）；登录态保存到 `data/pa-auth.json`（已被 `.gitignore` 的 `data/` 忽略），
  服务重启后自动注入，不用反复登录。
- 端点：`POST /v1/power-automate/{probe,login,goto,click,dom,frames,html,select,
  select-connection,import/open,import/run}`。
- 导入流程已自动完成：打开 My flows → Import → Legacy、上传 zip、Flow 选
  “Create as new”；连接选择器与最终 Import 目前仍需人工点两下（自定义 Angular
  控件对合成点击不响应）。

### 实测

- 全套 **1622**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.78] - 2026-11-08

### Added

- **Power Automate maker 门户 UI 探测**（复用现有 `EdgeProfile` 的同租户 SSO，不接 API）：
  - `gantry/power_automate_ui.py`：`probe()` 打开 `make.powerautomate.com`，判断
    登录/许可/首页状态并截图到 `data/pa-probe.png`；`login()` 自动点选“选择帐户”
    磁贴；`dom_snapshot()` 导出可见按钮/链接/输入框，供后续导入流程定位；
  - 端点：`POST /v1/power-automate/probe`、`/login`、`/dom`；
  - 实测：当前租户已进入 Entra 账号选择页（`user@example.com`），
    完成一次登录/MFA 后即可继续做导入自动化。

### 实测

- 定向 18 个测试 OK；不变量 25 条全绿。

## [11.0.0-preview.77] - 2026-11-08

### Added

- **Power Automate 工程生成器**（同租户，不调用真实 API）：
  - `gantry/power_automate.py`：连接器目录（Teams/Outlook/SharePoint/Dataverse/Approvals/
    Forms/Excel/OneDrive/Planner/Office 365 Users）、控制动作（compose/delay/condition/
    foreach/scope/变量/terminate/response/http）、definition 生成、工程写入、
    旧版导入包（Import Package (Legacy)）与解决方案 zip 打包、JSON 校验；
  - 工具：`power_automate_catalog`（查连接器/操作）、`power_automate_generate`
    （按 spec 生成工程 + 两种导入包）、`power_automate_validate`（校验工程）；
  - CLI：`scripts/power_automate_gen.py`，支持 `--target project|legacy|solution|all`；
  - 模板/示例：`skills/power-automate/templates/apis.json`、
    `examples/teams-notify.json`、`examples/outlook-daily.json`、
    `examples/sharepoint-to-teams.json`；
  - `skills/power-automate/SKILL.md` 重写，覆盖 spec 结构、连接器目录、两种导入方式。

### Changed

- 工具分组新增 `power_automate`，按关键词裁剪；`power_automate_generate` 归入变更类工具。

### 实测

- 全套 **1620**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.76] - 2026-11-08

### Added

- 参考 DSH / Claude Code 补齐的高价值工具（均为 `gantry/tool_plugins/` 独立文件）：
  - `session_search`：跨会话搜索历史消息与 Agent 步骤（`SessionStore.search_steps` 新增），
    找“上次/之前怎么解决”时不用再翻界面；
  - `session_read`：读取指定会话（默认当前会话）的消息与步骤，便于复盘；
  - `session_changes`：列出本会话被文件工具改过的文件与最后一次结果，收尾 review 用；
  - `subagent_interrupt`：协作式终止运行中的子代理（置 `cancel_requested`，终态会话不动）；
  - `list_subagent_models`：列出子代理可用的提供商/内置模型路由；
  - `notebook_read` / `notebook_edit`：读取与按索引编辑 Jupyter `.ipynb` 单元格
    （Claude Code `NotebookRead/NotebookEdit` 的对应实现）；
  - `todo_read`：读取当前 `todo_write` 清单。

### Changed

- 工具分组新增 `session` / `notebook` 两组，按关键词裁剪，避免常驻提示词；
- `notebook_edit` / `subagent_interrupt` 归入变更类工具（受只读档位与计划模式约束）。

### 实测

- 全套 **1607**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.75] - 2026-11-08

### Changed

- **文件工具拆成独立插件文件**：`gantry/tools_files.py` 里 19 个文件读写/编辑工具
  全部迁到 `gantry/tool_plugins/`，每个工具一个文件（`read_text.py`、`write_text.py`、
  `apply_patch.py`、`convert_indentation.py` …），由 `tool_plugin_loader` 在
  `ToolRegistry.__init__` 统一注册；`tools_files.py` 只保留 `FilesMixin` 兼容 shim，
  历史调用 `registry.read_text(...)` 与单测继续可用。
- `ToolRegistry.clone()` 会按克隆后的 registry 重新注册插件工具，保证
  `set_root(会话工作区)` 后文件工具仍写在正确的工作区（插件闭包不再捕获旧 registry）。

### Added

- `list_directory_tree(path, max_depth=3, include_hidden=false, max_entries=1000)`：
  递归列出目录树（扁平列表带 depth），解决模型幻觉出不存在的 `self_list_tree` 后
  只能逐层 `list_directory` 的问题；同时在提示词里明确“不存在 self_list_tree”。

### Fixed

- `gantry/tool_plugins/_files_utils.py` 统一承载 `guard_printable` / `hash_file` /
  `require_read` / `diff_payload` / `decode_b64` 等共享辅助，避免多份实现漂移。
- 工具 i18n 补 `list_directory_tree` / `delete_path` / `list_directory.since_mtime`
  英文描述与参数提示，英文模式不再露中文。

### 实测

- 全套 **1591**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.74] - 2026-11-06

### Changed

- 同步上游 `7b37865..3f33545` 共 **40 个提交**：主要是前端重构（chat 下拉菜单、
  timeline 虚拟窗口、home 品牌块、settings UI 拆分、models.js 新增、
  docs/gantry-mindmap.md/svg 等）。

### Fixed

- 同步后 `tests/test_rename.py` 两个回归：
  - `test_empty_state_monogram`：上游首页空态徽标结构从 `nc-head/big` 改成
    `gantry-brand/gantry-logo`，测试正则同步为匹配 `[<span>G</span>]` 结构。
  - `test_every_cjk_tr_key_has_english`：上游新增 `webui/js/kb.js` 和
    `webui/js/models.js` 调用 `tr('OCR 切换失败: ') / tr('下载失败: ')`，但
    `i18n.js` 英文表漏译；已补英文。
- 同步后 `tests/test_esm_migration.py` 两个回归：
  - `test_index_loads_globals_before_i18n_and_module`：`index.html` 里 `i18n.js`
    被加了 `?v=20261106`，测试硬编码匹配失败；去掉 query string（cache bust
    应走文件名 hash，不应破坏结构断言）。
  - `test_main_binds_every_exported_function`：上游新增 `models.js` 6 个导出
    未在 `main.js` 绑 window；`kb.js` 的 `wireOnce as wireKbSettings` 让
    ESM 扫描器无法识别；已把 `wireOnce` 改名为 `wireKbSettings`，并在
    `main.js` 补全 models 与 `wireKbSettings` 的 window 绑定。

### 实测

- 全套 **1587**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.73] - 2026-11-05

### Fixed

- **知识库误答**：P1 测试时"@Gantry P1 队列测试，收到请忽略"命中了
  《wifi》文档（混合分 0.35 太松），把无关内容当答案发了出去。现在：
  - `kb_min_score` 默认 **0.35 → 0.5**；
  - 新增 `kb_min_coverage`（默认 **0.34**）：命中文档必须覆盖至少 1/3 的查询词
    （中文 2-gram + 英文词，去停用词），纯向量相似但词面无关的不算命中；
  - `teams_logic.pick_hits(hits, min_score, query, min_coverage)` 向后兼容：
    只传阈值时行为不变。

### 实测

- `@Gantry P1 队列测试，收到请忽略` → 不再命中 KB（走未知兜底文案）；
- `@Gantry VPN 连不上怎么办` → 仍命中 `kb:VPN 连不上怎么办`。
- 测试：新增 `CoverageGateTests`（5 条）；全套 **1587**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.72] - 2026-11-05

### Fixed

- **发送后要验证**：`_compose_text_unlocked()` 以前点完发送按钮就返回 `sent=True`；
  实测有过"点了没反应但报成功"（第一次 P1 测试的触发消息没落地）。现在点完等 1.2s
  检查输入框：**清空才算发出**，否则补一次 Enter，仍有内容则返回错误。
- **`chats` 白名单真正生效**：文档里承诺"只盯这些会话"，但 cycle 里没实现——一旦
  `enabled=true` 会扫全部未读私聊（容易回错人）。现在 `chats` 非空时按
  对端名/标题过滤，`last_cycle` 里有 `filtered` 计数。

### Added

- `GET api/messages?id=<conv_id>`（读会话消息，服务端真值，用于核对发送）与
  `POST api/reload-teams`（重载 Teams 页面，同步 IDB/DOM）两个只读接口。
- `scripts/test_p1_live.py`：P1 端到端验证（触发消息 → cycle 入队 → worker 真发送 →
  读回确认 → 自动复位），默认只发 `Chen, Alex`。

### 实测（只发 Chen, Alex 自己的会话）

- 触发消息："@Gantry P1 队列测试，收到请忽略" → 会话里可见（`sent=true`，输入框已清空）。
- `cycle`: `scanned=1, filtered=31, candidates=1, queued=1, handled=1`；
  worker 发完 `queue_size=0, replies=1`，会话里出现机器人回复（KB 命中 wifi 文档）。
- 测试：`tests/test_teams_bot.py` 33 条（新增 chats 过滤 1 条）；全套 1582（skipped=1）OK；
  不变量 25 条全绿。

## [11.0.0-preview.71] - 2026-11-05

### Fixed

- **未登录不再"干等 300 秒"**：`teams_open()` 以前只靠 `login_wall` 选择器判定登录墙，
  Teams 登录页在 `login.microsoftonline.com` 下、选择器又随版本变，表现为"界面一直没准备好"，
  300s 才报错。新增 `_login_wall_hint()`：URL 域名 / 页面文本（sign in、登录、使用其他帐户…）
  / 选择器三重判定，**约 10s 内**抛 `TeamsAuthRequired`，随后按 `auth_backoff` 退避。
- `open_teams_for_login()` 用同一判定，`logged_in` 不再误报 true。

### Added

- `scripts/login_teams.py`：把 Teams 标签 `bring_to_front()`，每 10s 查一次登录状态，
  `--timeout` 默认 900s（MFA 慢可放宽）；`POST api/open-teams` 返回
  `{ok,url,title,logged_in,hint}`。

### 实测

- 未登录时：`login_teams.py` 打印登录页 URL + 等待提示；`idb-watch` **秒级**返回
  `auth=expired`（此前 300s 超时）。
- `tests/test_teams_bot.py` 32 条通过；全套 1581（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.70] - 2026-11-05

### Added

- **Teams 登录入口**（解决"Teams 页面不弹出、MFA 慢"）：
  - `teams_dom.open_teams_for_login(wait)`：显式把 Teams 标签导航到 `teams.cloud.microsoft/v2`
    并 `bring_to_front()`，返回 `{ok,url,title,logged_in,hint}`，**不抛登录异常**；
  - `POST /v1/plugins/teams-bot/api/open-teams`：同一能力的 HTTP 接口；
  - `scripts/login_teams.py`：调到前台后每 10s 查一次 `api/idb-watch`，登录成功自动退出，
    `--timeout` 可放宽（MFA 慢时不催）。
- `docs/TEAMS-BOT.md` 增「登录 Teams（含 MFA）」章节，解释"为什么不弹窗"（复用
  `current_page()`，可能停在 Copilot 登录墙）与手动/脚本两种做法。

### 实测

- `python scripts/login_teams.py --timeout 45` → 返回
  `{"ok":true,"url":"https://teams.cloud.microsoft/v2/","title":"Microsoft Teams","logged_in":true}`；
  随后 `api/idb-watch` **2.8s** 读到 349 个会话 / 247 私聊（此前是 500 + auth expired）。
- 测试：`tests/test_teams_bot.py` 32 条（新增 open-teams 兜底 1 条）；
  全套 1581（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.69] - 2026-11-05

### Added
- 

### Changed
- 

### Fixed
-

## [11.0.0-preview.68] - 2026-11-05

### Changed

- **P3 · 单条回答有超时**：`answer_timeout_seconds`（默认 60s）包住整条回答链路
  （KB 检索 + 模型回退）；超时返回兜底文案（`reply_when_unknown` 开）并记 `source=timeout`，
  不再让一次卡住的模型调用把整轮拖死。
- **发送前标题校验**：`header_title` 等待 `5s → 2s`（身份校验仍保留，只是更快失败）。

### 实测

- `tests/test_teams_bot.py` 31 条（新增 answer 超时 1 条）；全套 1580（skipped=1）OK；
  不变量 25 条全绿。

## [11.0.0-preview.67] - 2026-11-05

### Fixed

- **P0 · Teams 未登录不再每轮硬撞**：新增 `TeamsAuthRequired`（登录墙专用异常）；
  `GET api/idb-watch` 返回 **HTTP 200** + `{"ok":false,"auth":"expired","hint":...}`
  （此前是 500）；`api/status` 增加 `session.auth` / `retry_at`；cycle 在鉴权失败后
  按 `auth_backoff_seconds`（默认 300s）退避，期间返回 `skipped: auth_backoff`。
  实测：run#1 报"未登录（300s 后重试）"，run#2 返回 `auth_backoff, retry_in=300`。

- **P1 · 发送与轮询解耦**：cycle 只做"扫描 + 回答 + 入队"，独立 worker 串行发送；
  单条 `send_timeout_seconds` 120 → **45s**；`status` 增加 `queue_size` / `sending`；
  `out["queued"]` 记录入队数。发送失败/超时仍写 outbox（幂等不变）。

- **P2 · IDB 增量扫描**：`api_idb_watch(since=)` 只返回 `lastTime` 之后变化的会话
  （JS 侧先过滤再序列化）；插件用 `idb_watermark` 记录水位（只增不减），
  下一轮带上水位，减少跨进程传输与遍历。

### 实测

- 线上：`idb-watch` 200 + `auth=expired`；`status.session={'auth':'expired','retry_at':...}`；
  退避生效。
- 测试：`tests/test_teams_bot.py` 30 条（新增水位/第二轮带水位/鉴权退避 3 条）；
  全套 1579（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.66] - 2026-11-05

### Changed

- **`gantry/teams.py` 解耦完成**：从 3964 行的单体拆成 6 个模块，`teams.py` 只剩
  **169 行 façade**（保留 `__getattr__` 惰性取 bridge，其余全部显式 re-export，
  插件/测试/脚本零改动）：

  | 模块 | 行数 | 职责 |
  |---|---|---|
  | `teams_dom.py` | 901 | 页面/会话 DOM：开页面、标签、等渲染、头部、消息、点会话、`_SEL` |
  | `teams_send.py` | 567 | 输入框、发送、按消息片段/搜索定位会话 |
  | `teams_api.py` | 1904 | authz/令牌抓取、chatsvc 直发、全部只读排障接口、`probe()` |
  | `teams_idb.py` | 364 | IndexedDB 读取（会话/最后消息/成员映射） |
  | `teams_common.py` | 91 | bridge 句柄、页面互斥锁、异常、身份归一化 |

  依赖方向单向：`common ← dom ← send/api`；`idb` 用函数内惰性 import 拿 `teams_open`，
  避免与 façade 循环。跨模块引用用显式 import 补齐（静态扫描确认三个新模块
  **无未解析裸名**）。

### 实测

- 全套 1576（skipped=1）OK；不变量 25 条全绿；teams 相关 89 条测试通过。
- 服务重启后 `11.0.0-preview.65`→新代码：10 个插件全部 `loaded`，`teams-bot`
  仍是 `enabled=false / dry_run=true / send_enabled=false`（replies=0），无 `crash.log`。

## [11.0.0-preview.65] - 2026-11-05

### Changed

- **`gantry/teams.py` 解耦第 1 阶段**（3964 → 3432 行）：
  - 新增 `gantry/teams_common.py`（90 行）：`TEAMS_URL`、页面互斥锁
    （`_PAGE_LOCK`/`PAGE_LOCK_TIMEOUT`/`REPLY_TIMEOUT`/acquire/release/stats）、
    `TeamsError`/`TeamsBusyError`、身份归一化（`_norm_identity`/`_plain_text`/
    `verify_conversation_identity`）；
  - 新增 `gantry/teams_idb.py`（364 行）：`api_idb_watch` / `api_idb_record` /
    `api_idb_conversations` / `api_idb_enumerate` / `api_idb_probe`，
    用函数内惰性 `from .teams import teams_open` 避免循环依赖；
  - `teams.py` 反向 `from .teams_common import ...` / `from .teams_idb import ...`
    保持所有对外名字不变（插件、测试、脚本零改动）。

  后续阶段（未做）：`teams_api`（authz/chatsvc/令牌抓取）、`teams_probe`（排障抓包）、
  `teams_dom` + `teams_send`（DOM 自动化与发送），最终 `teams.py` 只剩 façade。

### 实测

- 全套 1576（skipped=1）OK；不变量 25 条全绿；teams 相关 89 条测试通过。
- `from gantry import teams` 后 `teams.api_idb_watch.__module__ == "gantry.teams_idb"`，
  `teams.acquire_page_lock.__module__ == "gantry.teams_common"`。

## [11.0.0-preview.64] - 2026-11-05

### Fixed

- **`gantry/teams.py` 里有 3 组重复定义**（并发改动留下的死代码，后者覆盖前者）：
  `api_search_probe`（966/1063）、`api_open_by_search`（988/1085）、`_jwt_claims`（1504/2458）。
  用 AST 精确删除前一组（保留带 `wait`/`exp` 处理的新实现），文件 3964 → 3850 行；
  行为不变（定义顺序上本来就只有后者生效）。

### 实测

- 全套 1576（skipped=1）OK；不变量 25 条全绿；teams 相关 89 条测试通过。

## [11.0.0-preview.63] - 2026-11-05

### Added

- **文档补"四种 embedding 后端的依赖成本"对比**（`docs/QUICKSTART.md` 第 11 节、
  `plugins/kb/README.md`、README），给出实测数字：
  - `hash`：0 包 / 0 MB；
  - `http`：Python 侧 0 包，代价是外部 `--embeddings` 服务；
  - `fastembed`：1 包 + ~10 依赖 ≈ **190 MB**（sympy 66 · numpy 50 · onnxruntime 39 ·
    pillow 15 · tokenizers 8 · hf-hub 5…）+ 模型 **91 MB**，纯 wheel 无需编译；
  - `local`（llama-cpp-python）：**25 MB** 轮子 + 一个 GGUF（bge-small 50-90 MB /
    Qwen3-Embedding-0.6B Q8 610 MB），已在跑 `providers.local` 时**不新增任何包**。
  并说明"依赖最少选 hash/http、要单进程不编译选 fastembed、已有 llama-cpp 选 local"。

### 实测

- 体积按 `importlib.metadata` 的文件清单求和（非估算）：fastembed 链路合计 190.1 MB，
  llama-cpp-python 25.1 MB；本机变更后向量 `vectorised=23/23`、模型
  `fastembed:BAAI/bge-small-zh-v1.5`（512 维）。

## [11.0.0-preview.62] - 2026-11-05

### Added

- **向量检索加 numpy 快路径**（可选优化）：`SemanticIndex.search` 在有 numpy 时用矩阵乘算余弦，
  没有就退回纯 Python；两条路径排序一致（新增 `VectorPathParityTests` 保证）。仍然**零新增依赖**：
  向量就存在同一个 `data/kb.db` 的 `chunks_vec` 表里，不需要 Chroma / Milvus / sqlite-vec。
- **`docs/QUICKSTART.md` 两节新内容**：
  - 「11. 向量库：自带的，不用另装」——表结构、增量建向量、四种 embedding 后端与各自需要什么；
  - 「12. 从旧版升级（CopilotBridge → Gantry）」——停止服务 → `git pull` → `python install.py`
    （可选 `--ocr` / `--xiaomi`）→ 可选配置段 → `kb.py index` / `embed` → 启动，
    并给出升级后自检表（version / 插件 / vector-stats / ocr / models）与三条注意事项。
- `README.md` 增「Upgrading from an older install」小节。

### 实测

- `tests/test_kb_semantic.py` 22 条（新增 numpy / 纯 Python 一致性 1 条）；
- 全套 1547（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.61] - 2026-11-05

### Changed

- **旧名清理**：`docs/quickstart-zh/zh-TW/en.png` 与 `docs/QUICKSTART.md` 里的
  "CopilotBridge Agent" 改为 **Gantry**，clone 地址改为 `github.com/ogowoo/gantry.git`、
  目录 `cd gantry`；三张卡片已重新生成。
- **OCR 改成显式可选安装**：新增 `requirements-ocr.txt`（`rapidocr`）与
  `requirements-ocr-xiaomi.txt`（torch/torchvision/transformers + rapidocr）；
  `install.py` 支持 `--ocr` / `--xiaomi` / `--all` / `--no-browser`，装完打印能力检查
  （浏览器 / RapidOCR / Xiaomi 各自 ✓✗ 与下一步命令）。纯文字知识库不需要 OCR。

### Added

- `kb_ocr.available_xiaomi()` / `effective_engine()`：`auto` 在没装 RapidOCR 时**自动改用
  Xiaomi**；两者都没有时报错直接给两条安装命令。
- `GET /v1/plugins/kb/api/ocr` 增加 `xiaomi` 与 `effective` 字段；
  示例：`{"engine":"auto","rapidocr":true,"xiaomi":true,"effective":"auto→rapidocr"}`。

### 实测

- `python install.py --help` 正常；本机 `rapidocr=True`、`xiaomi deps=True`、
  `auto→rapidocr`。
- `tests/test_kb_ingest.py` 43 条（新增可用性 3 条：effective/无 rapidocr 走 Xiaomi/两者皆无）；
  不变量 25 条全绿。

## [11.0.0-preview.60] - 2026-11-05

### Changed

- **`docs/QUICKSTART.md` 更新到 v11**：新增「10. 知识库（OCR + 向量检索 + 对话入库）」、
  「11. 本地模型（可选，不用外部 server）」、「12. 插件（按需启用）」三节，界面速览补 📚 入口，
  顶部标注覆盖版本。
- **三张一页卡片重新生成**（`quickstart-zh.png` / `quickstart-zh-TW.png` / `quickstart-en.png`）：
  「界面速览」新增 4 行（⚙→📚 知识库 / 对话里入库 / 本地模型 / Teams 机器人），
  「常用操作」新增「把内容存进知识库」；布局从"左步骤右两栏"改成"左步骤+常用操作、右界面速览"，
  避免高度差留白；顺手去掉文案里会被转义显示的 `<b>` 字面量。

### 实测

- 卡片生成：三张均成功（604 / 626 / 566 KB），画面无字面量标签、无溢出。
- 图片仍由 `python scripts/make_quickstart_card.py` 生成，改文案后重跑即可。

## [11.0.0-preview.59] - 2026-11-05

### Added

- **使用手册「快速上手」配图**：新增主界面与知识库管理页两张真实截图（`webui/img/`，
  中文/英文手册各一份，带图注），并把 `figure/figcaption` 样式补进 `dialogs.css`。
  `/ui/{asset}` 白名单扩展为 `js|css|img` + `js|css|png|webp|svg`，不变量同步。
- `scripts/make_manual_shots.py`：重新生成手册截图（Playwright，1440×900）。

### Fixed

- **`data/service.log` 归档**：它是**旧版启动器**留下的 uvicorn stdout 日志（16.3 MB，
  最后写入 2026-10-22，代码里已无任何引用），与 `data/logs/gantry.log`（结构化日志，
  `gantry.logcfg` 写入）**不是同一份文件**，只是内容有部分重叠（都是 uvicorn access 行）。
  已移到 `data/logs/legacy/service-20261022.log`，`data/` 根目录不再放日志。

### 实测

- 手册：18 节、2 张图（naturalWidth 1440 全部加载成功）、无前端异常。
- 资产：`GET /ui/img/quickstart-main.png` 200（91 KB）、`quickstart-kb.png` 200（121 KB）。
- 全套 1544（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.58] - 2026-11-05

### Added

- **OCR 预热 `kb.ocr.eager`**：设为 `true` 时插件启动后在后台线程加载引擎（`kb_ocr.warm()`），
  避免第一次表格页干等 30 秒。`config.json` 默认已开。
- **使用手册更新**（`/ui/` → 📖 使用手册）：新增两节 ——
  「知识库（OCR / 向量检索 / 对话入库）」与「内嵌本地模型（不用外部 server）」，
  中英各一份（手册从 16 节变 18 节）。

### 实测

- 预热后表格页导入 **5.6s**（此前首次 35.1s，含 ~30s 模型加载）。
- 手册渲染：18 个 h3、目录含新节、正文含 `kb_add` / `kb.ocr`，无前端异常。
- `tests/test_kb_ingest.py` 40 条（新增 `warm()` 3 条）；不变量 25 条全绿。

## [11.0.0-preview.57] - 2026-11-05

### Added

- **OCR 引擎 `auto`（按页自动选）**：先用 RapidOCR；满足任一条件就转 Xiaomi-OCR-0：
  - 一个字都没识别到；
  - 文本稀疏：`字符数 / 百万像素 < auto_sparse_chars`（默认 40，表格/表单/PPT 常见）；
  - 版面像表格：按垂直中心分行后，有 ≥ `auto_table_rows`（默认 2）行、每行 ≥2 个框。
  Xiaomi 不可用（未装 transformers/torch 或模型加载失败）时**静默回退** RapidOCR 文本；
  两项阈值可在 `kb.ocr` 里调。`config.json` 默认改为 `"engine": "auto"`。

### 实测

- 表格截图：RapidOCR 给出 4 个单元格框 → 判定表格 → 转 Xiaomi（测试用假引擎覆盖）。
- 长正文图片：保持 RapidOCR（不额外花 6 秒）。
- 引擎选择：`auto` 保留，`default`/未知值回退 `rapidocr`。
- `tests/test_kb_ingest.py` 37 条（新增 auto 5 条：富文本/稀疏/空结果/表格框/不可用回退）。

## [11.0.0-preview.56] - 2026-11-05

### Added

- **Xiaomi-OCR-0 接入为可选 OCR 引擎**（0.8B VLM，Apache-2.0；OmniDocBench v1.6 96.83、
  Real5 95.24 第 1、表格 PubTabNet 92.27、公式 UniMER 97.84）。`gantry/kb_ocr.py` 增加
  `engine=xiaomi`：输出 Markdown（表格 OTSL、公式 LaTeX），适合版面复杂的文档；
  `engine=rapidocr`（默认）仍是 0.7s/张的快速路径。配置 `config.json`：

  ```json
  "kb": {"ocr": {"engine": "xiaomi", "xiaomi_model": "SeerRay-Lab/Xiaomi-OCR-0"}}
  ```
- **对话式扩充知识库**：
  - 工具 `kb_add(text?, title?, url?, paths?, category?)`：模型在会话里整理完直接入库；
  - 每条消息新增「📚 存入知识库」按钮：不经模型，把该条消息原文存入；
  - 斜杠命令 `/kb [内容]`：填入"先整理再 `kb_add`"的指令，确认后发送。

### Changed

- 环境升级：`torch 2.10→2.14.0`、`torchvision 0.25→0.29.0`、`transformers 5.3→5.17.0`
  （Xiaomi-OCR-0 官方要求；项目代码本身不 import torch/transformers，升级不影响 Gantry）。

### 实测

- Xiaomi-OCR-0（CPU，bf16）：processor 23.7s + 模型 30.0s 首次加载；312 token 输入 →
  69 token / **6.4s**（约 10.8 tok/s）。一张"标题+两条正文+表格"的中文截图 → 正确输出
  `## 电脑蓝屏处理手册` + 编号要点 + 表格 `<fcel>现象<fcel>处理<nl>…`（OTSL）。
- `tests/test_kb_ingest.py` 32 条（新增 Xiaomi 引擎 3 条、`kb_add` 3 条）；不变量 25 条全绿。

## [11.0.0-preview.55] - 2026-11-05

### Fixed

- **知识库管理页 Esc 关不掉**：`manual.js` 的全局 Esc 处理器漏了 `closeKb()`
  （其余弹窗都加了）。补上后实测：打开 → 按 Esc → 关闭。

### Added

- **OCR 兜底**（`gantry/kb_ocr.py`）：扫描版 PDF 与图片（png/jpg/jpeg/bmp/webp/tif/tiff）
  → **RapidOCR**（ONNX，CPU，PP-OCRv6 det/rec 小模型，`pip install rapidocr`，首次运行自动下载
  约 20 MB）。PDF 只有**没有文本层的页**才 OCR（正常 PDF 不受影响）；没装引擎时报
  `pip install rapidocr`，不会静默入库空文档。

### 实测

- 中文图片两行全部识别正确（"打印机脱机时先重启 Print Spooler 服务 / VPN 连不上请换手机热点试一次"），
  首次 3.93s（含加载），**0.72s/张**（复用引擎）。
- 图片型 PDF（fpdf 嵌图、无文本层）：`extract_text` 1.25s 返回
  `## 第 1 页（OCR） 扫描件测试：打印机脱机请重启服务`。
- `tests/test_kb_ingest.py` 26 条全绿（含图片 OCR、空结果、缺引擎提示、扫描 PDF 回退、
  有文本层 PDF 不触发 OCR）。

## [11.0.0-preview.54] - 2026-11-04

### Added

- **知识库管理页**（`/ui/` → ⚙ 设置 → 📚 知识库）：拖拽/选择文件导入 `docx / pdf / xlsx /
  pptx / md / txt / csv / html`，导入 URL（抓正文），粘贴文本入库，收件箱（`data/kb/inbox/`），
  文档列表 + 删除 + 重建索引 + 检索测试（显示后端与分数）。
  前端 `webui/js/kb.js` + `webui/index.html` 的 `#kbMask`；入口按钮在设置页。
- **纯 Python 提取**（`gantry/kb_ingest.py`）：`python-docx` / `pypdf` / `openpyxl` /
  `python-pptx` / `beautifulsoup4`，不依赖外部服务；`.doc/.xls/.ppt` 明确提示另存；
  扫描版 PDF 无文本层给出可行动错误。导入落 `data/kb/imported/<slug>.md`（front-matter
  带 title/category/source/updated，同名按来源覆盖）。
- kb 插件接口：`POST api/import`（`{name,data_b64}` / `{url}` / `{text,title}`）、
  `POST api/delete`（限制在知识库目录内）、`GET api/inbox`、`POST api/inbox/scan`；
  每次增删自动重建 FTS + 向量索引。
- `tests/test_kb_ingest.py`（21 条）：docx/xlsx/pptx/pdf/html/纯文本提取、URL 抓取（假网络）、
  落盘与 front-matter、Base64 导入、粘贴、删除、越界拒绝、收件箱扫描。

### 实测

- 通过管理页上传 docx → 列表出现 `imported/upload-check.md`；检索 `打印机脱机` →
  `hybrid(local:Qwen3-Embedding-0.6B-Q8_0)`，`《printer》 › 打印服务使用说明 › 常见问题` 0.88。
- `python scripts/verify_kb_page.py`：打开/统计/列表/上传/检索/关闭全通过；`ui_smoke` 通过。
- 单测 1524（skipped=1）OK；不变量 25 条全绿（含 data-act/i18n 覆盖、静态资源白名单）。

## [11.0.0-preview.53] - 2026-11-04

### Added

- **teams-bot 回答改用混合检索**：`Bot.answer()` 不再只查 FTS，而是走
  `gantry.kb_semantic.hybrid`（0.75×余弦 + 0.25×词面覆盖率），配置读 `config.json` 的
  `kb.embedding`（`backend=local` 时用进程内 Qwen3-Embedding）；向量未建/失败自动退回 FTS。
  返回的 `via` 字段可看命中来自 `vector` / `fts` / `both`。
- `GET /v1/plugins/teams-bot/api/answer?q=`：**只算不发**，用于调知识库与阈值
  （返回 `{text, source, would_reply}`，`source` 形如 `kb:《VPN 连不上怎么办》`）。
- `docs/TEAMS-BOT.md` 增"最短路径：让它用知识库回答"（放资料 → 建索引 → 打开 → 单条验证 → 开发送）。

### 实测

- `api/answer?q=公司网络访问不了外部网站` → `source: kb:wifi`（同义改写命中，
  纯 FTS 时只有 0.138 的弱命中）；`q=VPN 连不上怎么办` → `source: kb:《VPN 连不上怎么办》`。
- `tests/test_teams_bot.py` 23 条（新增 hybrid 优先 / 空结果退回 FTS / 无向量层退回 FTS）。

## [11.0.0-preview.52] - 2026-11-04

### Fixed

- **进程内模型不再抛 `Requested tokens (10192) exceed context window of 4096`**。
  `LocalChatEngine` 增加 token 级裁剪（`_fit`）：
  - 超预算时**保留 system + 最近的对话**，丢弃较早的消息；
  - 单条消息过长则按 token 截断（用模型自己的 `detokenize`，不会切坏 UTF-8）；
  - 结果里带 `trimmed: {tokens, budget, dropped, truncated}`，便于观测；
  - `truncate: false` 时给出**可行动的错误**（带 `n_ctx` 与内存代价），而不是原始 llama.cpp 报错。
- 本地 provider 默认 `n_ctx` 4096 → **16384**（实测 +4096 窗口约 +165 MB：4096→2536 MB、
  8192→2701 MB），11k 提示可直接装下。

### 实测

- 17,500 字符（约 1 万 token）提示：修复前直接报错；修复后成功返回，
  但 **CPU 上要 103.8 秒**（prefill ~96 tok/s）——本地 2B 适合短提示的 RAG 问答，
  长系统提示的 Agent 任务建议用外部/云端模型。
- 单测 27 条（`tests/test_local_models.py`，含 6 条裁剪用例）；不变量 25 条全绿。

## [11.0.0-preview.51] - 2026-11-04

### Added

- **内嵌本地模型引擎**（`gantry/local_models.py`）：GGUF 直接跑在 Gantry 进程里，
  `python start.py` 一个进程带上模型；HTTP provider 照旧，可解耦。
  - `LocalChatEngine`：懒加载 / 单飞锁（llama.cpp 上下文非线程安全）/ 空闲卸载 /
    统计（加载耗时、调用数、tok/s）；`chat()` 与 `stream()`。
  - **推理模型兼容**：`split_think()` 拆 `<think>…</think>`；流式输出扣住可能是
    `<think`/`</think` 前缀的尾巴，标签被切成两个 chunk 也不漏出思考段。
  - `LocalEmbedder`：进程内 embedding，实现 `kb_semantic.Embedder` 协议。
  - `warm_eager()`：只预热 `eager: true` 的提供商，后台线程，不阻塞启动。
- `providers.LocalProvider`：与 `ApiProvider` 同构（`complete` / `complete_message` /
  `stream_chunks` / `models`）；`build_providers` 按 `backend: "local"` 或 `model_path` 分派；
  `/v1/models` 自动出现 `local/<model>`。
- `kb.embedding.backend: local`：知识库 embedding 可走进程内 GGUF（不再依赖 18085）。
- `tests/test_local_models.py`（21 条）。

### 实测

- `local/minicpm5-2b`（MiniCPM5-2B Q4_K_M，1.45 GB）进程内：加载 **1.12s**、
  **35.4 tok/s**（n_threads=12），回答无 `<think>` 残留。
- kb 插件 `backend: local`（Qwen3-Embedding-0.6B）：`api/vector-stats` 显示
  `local:Qwen3-Embedding-0.6B-Q8_0`。

## [11.0.0-preview.50] - 2026-11-04

### Added

- **知识库向量检索（语义召回）落地**（用户："把 1 落进仓库"）。`gantry/kb_semantic.py`：
  - `HttpEmbedder`：任意 OpenAI 兼容 `/embeddings`；本机实测 **Qwen3-Embedding-0.6B**
    （`llama-server --embeddings --port 18085`，1024 维，0.04s/请求）。
  - `HashEmbedder`：零依赖兜底（字符 n-gram hashing，L2 归一化），离线与单测可用。
  - `SemanticIndex`：向量存 `data/kb.db` 的 `chunks_vec(chunk_id, model, dim, vec, at)`；
    **只算缺失分块**，换模型/维度自动整体重建；`build(force)` / `search` / `hybrid`。
  - 混合打分：`w_vec × 余弦归一化 + w_cov × 词面覆盖率`（默认 0.75 / 0.25）。
  - `build_embedder(backend=auto|http|hash|off)`：`auto` 探一下端点，不可用返回 `None`
    （调用方退回 FTS，不抛异常）。
- kb 插件：`kb_search(..., mode="auto|fts|vector|hybrid")`（默认 auto）、新工具 `kb_embed`、
  接口 `GET api/semantic` / `POST api/embed` / `GET api/vector-stats`；配置 `embedding.*`。
- `scripts/kb.py`：`embed` / `vector-stats` 子命令，`search --mode fts|vector|hybrid`。
- `tests/test_kb_semantic.py`（21 条）：hashing 后端、增量/强制重建、余弦打分、混合公式、
  后端选择（off/hash/http/auto 探测失败）、插件 mode 分发与 `kb_embed`。

### 实测

- 真实数据（12 分块 / Qwen3-Embedding 1024 维，0.28s 建完）：
  `公司网络访问不了外部网站` 纯 FTS 只有 1 条弱命中（0.138），混合检索 **0.603** 命中
  《Wi-Fi 802.1X 认证失败 › 症状》；`企业微信登录不上` FTS 0 条，混合仍有可解释结果。
- 单测全绿；`api/vector-stats` 显示 `vectorised=12 chunks=12 complete=true`。

## [11.0.0-preview.49] - 2026-11-04

### Added

- **本地知识库独立成插件 `plugins/kb/`**（用户："本地知识库怎么做成插件"）。原来
  `kb_search` / `kb_reindex` 挂在 `teams-bot` 里，现在拆成通用插件：
  - 工具：`kb_search`（带 `cite` 出处）、`kb_reindex`、`kb_stats`；
  - 接口：`GET api/search?q=&n=`、`POST api/reindex`、`GET api/stats`、`GET api/docs`；
  - 面板 `kb-status`；配置 `dir` / `max_results` / `min_score` / `auto_reindex`。
  - `KnowledgeBase` 支持 `kb_dir=` 覆盖目录（索引库默认 `data/<目录名>.db`）。
  - 索引为空时首次搜索自动建索引（`auto_reindex`）。
- `plugins/kb/README.md`：切块/分词/打分/引用/配置说明，含"什么时候该上向量检索"。
- `tests/test_kb_plugin.py`（12 条）：清单、注册、检索/重建/统计工具、四个接口、自动建索引。

### Changed

- `plugins/teams-bot/plugin.json` 的 `contributes.tools` 去掉 `kb_*`（避免与 kb 插件撞名），
  内部仍用 `gantry.kb.KnowledgeBase` 做"知识库优先"作答。

### Fixed

- **`force=True` 重建索引必炸**：原来先 `DELETE FROM chunks` 再删 FTS 行，子查询已经为空
  → FTS 留孤儿行 → 重新插入复用 rowid 时 `sqlite3.IntegrityError: constraint failed`。
  改成**先删 FTS 行（先取 rowid）再删 chunks**；补 `ForceReindexTests` 两条回归。

### 实测

- `tests/test_kb_plugin.py` + `tests/test_kb.py`：33 条全绿；`kb_reindex(force=True)` 连跑两次
  分块数不变、检索仍可用。

## [11.0.0-preview.48] - 2026-11-04

### Fixed

- **沙箱越界报错不再"只讲规则"**：现场 `task-mw1cb7ue`（"用 python 做一个扫雷"，
  `fflm/deepseek-r1-0528:8b`）模型写 `write_text_b64` 到 **`/src/minesweeper.py`**，
  在 Windows 上解析成 `C:\\src\\...`，落在工作区外 → `FS_SANDBOX_ESCAPE`。
  旧报错只说"改用工作区内相对路径"，小模型不会自己把 `/src/x.py` 换算成 `src/x.py`，
  于是原地卡住。现在 `_sandbox_denied()` 会**直接给出可照抄的写法**：

  ```
  建议: 把 path 改成工作区内的相对路径，例如 path="src/minesweeper.py"（会写到 …\workspace\src\minesweeper.py）
  ```

  规则：`/src/a.py` → `src/a.py`；`C:\\tmp\\a.py` → `tmp/a.py`；`..\\..\\evil.py` → `evil.py`。

- **拦掉"能解码但不是文本"的 b64 载荷**：同一个会话里模型给的 `content_b64` 能通过
  Base64 解码，但内容是 `Support do e(eval,path istable are friend a messembos user handle…`
  这种无意义拼接——路径一旦合法就会写出垃圾文件。现在 `_decode_b64` 解出后做控制字符
  比例检查（> 2% 判为伪文本），直接报错并提示"改用 write_text，不要把内容做 Base64"。

### 实测

- `tests/test_sandbox_errors.py`：9 → **13 条**（越界建议 5 条 + 载荷守卫 4 条），全绿。
- 手动核对：中文/代码/换行制表符通过；控制字符 78% / 100% 的载荷被拦。

## [11.0.0-preview.47] - 2026-11-02

### Added

- **Teams 写侧打通**（B 路线完成）：按"最后一条消息原文"搜索 → 点 "Recent messages" 结果
  → 直接打开目标聊天，再走输入框 + 发送按钮。
  - 关键点：**必须用真实按键** `keyboard.type()` 输入（`fill()` 不触发 autosuggest，
    建议列表一直是空的）；
  - 按**人名**搜会打开**联系人名片**而不是聊天（实测 `Lynn Ling` → `Ling, Lynn lynn.ling@…`），
    所以用 IDB 里的 `lastText` 片段来搜，命中的是消息结果，点开即聊天。
  - `teams.api_open_by_snippet()` / `compose_text()` / `reply_to()`；
    实测返回 `{"opened": true, "how": "snippet", "header": "Lynn Ling - Example …",
    "sendButton": true, "cleared": true, "sent": false}`（演练不发送）。
- 插件发送路径改走 `teams.reply_to(peer, answer, send=True, snippet=lastText)`。

### Changed

- 写侧两道闸：`dry_run`（默认 true，只记录）与新增 `send_enabled`（默认 false，写侧总闸）。
  两个都打开才会真发送。

### 实测

- 打开会话：按片段搜索 → 点消息结果 → 头部变为 `Tony Zhao - Example` / `Lynn Ling - Example`。
- 输入框：输入 22 字符 → `sendButton: true` → 清空（`cleared: true`），**未发送**。
- 单测 1396+（teams_bot 18）全绿。

## [11.0.0-preview.46] - 2026-11-02

### Added

- **Teams 机器人改用 IndexedDB 读会话**（B 路线第一步，可用了）：
  `gantry/teams.py` 新增 `api_idb_watch()` —— 从 `Teams:conversation-manager` 的
  `conversations` 表读会话，配合 `Teams:profiles` 把私聊标注成人名。
  实测：**351 个会话、248 个私聊**，`Lynn Ling - Example` / `Tony Zhao - Example` 等都能正确命名。
  - 私聊判定用 **id 形态**（`19:<guid>_<guid>@unq.gbl.spaces`），不能用成员数：
    实测 `memberProperties` 是**单个**成员对象（键固定 `relationshipState`/`role`），
    按它的键数判断会把 289 条误判成私聊。
  - 私聊 id 里的两个 GUID 有一个是 **Skype 租户**（从库名 `skypexspaces-<guid>` 取），
    另一个才是对方 → `profiles` 换人名。
- `gantry/teams_logic.py`：新增 `is_direct_id()` / `peer_guid()`（可离线测）。
- 插件读侧改为 `source: idb`：扫最近 50 个会话里的私聊，按 `lastId`/`lastMessageTimeUtc`
  去重，只处理"含 @ 且不是自己发的"消息，答案仍走"知识库优先 → 模型 → 兜底"。

### Changed

- 插件新增 `send_enabled`（默认 **false**）：写侧（切到目标会话再发）还没打通，
  当前只把"本来会回什么"写进 `status.last_cycle.would[]`。
- 排障接口积累（全部**只读**）：`api/probe-api`、`api/hook-capture`、`api/gtm`、
  `api/idb-watch`、`api/idb-enum`、`api/open-search`、`api/open-url`、`api/cookies-probe` 等。

### Fixed

- `_cfg` 优先级修正：**运行时覆盖 > 插件配置 > 默认值**（之前 config 压过 overrides，
  导致 `api/settings` 改了不生效，`run` 一直 `skipped=disabled`）。
- `max_replies_per_cycle` 在 dry_run 下不生效（用"已发送数"计数，dry_run 永远是 0）→ 改为
  "已处理数"。

### 未完成（写侧）

- 切到指定会话三条路都失败：点会话项（命中头像/资料卡）、搜索框（`AUTOSUGGEST_INPUT`
  填了不弹建议）、深链（4 种 URL 形式都不切换）。
- chatsvc/IC3 直连不可行：令牌能铸（`authz` 200 + skypeToken），但 `chatsvcagg` 五种头风格
  全 401；service worker 的请求 CDP 也抓不到（`new_cdp_session(worker)` 不支持，
  `Target.sendMessageToTarget` 已废弃）。

### 实测

- 单测 **1400+**（含 `tests/test_kb.py` 21、`tests/test_teams_logic.py` 40、
  `tests/test_teams_bot.py` 18）；不变量待跑。
- 真机：`api/idb-watch` 返回 50 个最近会话（27 个私聊），扫描周期 0 错误。

## [11.0.0-preview.45] - 2026-11-02

### Added

- **Teams 网页版应答机器人 + 本地知识库**（用户："最近做了个插件用来做 Teams web 版的机器人……
  失败了，估计得你来重新设计；有人单对单聊天并 @我 时用 Gantry 的 API 回复，并优先使用本地知识库"）。
  - `gantry/kb.py`：`data/kb/**/*.md` → SQLite **FTS5 trigram** 索引（中文整句可搜，
    默认 unicode61 不切中文），按 `#`/`##` 标题切块、带出处；增量重建（mtime+size）；
    打分改成 **0.75×查询词覆盖率 + 0.25×bm25 名次**（旧算法所有命中都接近 1.0，阈值失效）。
  - `gantry/teams.py`：Teams 网页自动化（`teams_open` / `list_chats` / `open_chat` /
    `recent_messages` / `send_message` / `probe`），复用桥接浏览器的 SSO；选择器多级兜底。
  - `gantry/teams_logic.py`：纯逻辑（@ 识别含全角、问题抽取、去重键、KB 答案拼装、
    `should_answer` 带"为什么没回"的原因）。
  - `plugins/teams-bot/`：轮询循环 + 工具（`teams_status`/`teams_reply`/`teams_probe`/
    `kb_search`/`kb_reindex`）+ 接口（status/run/reply/probe/reindex/settings）+ 面板；
    **默认 `enabled=false` + `dry_run=true`**，先在 `status.last_cycle.would[]` 里看"本来会回什么"。
  - `scripts/kb.py`：`sample` / `index` / `search` / `stats`；样例文件与说明自动写入 `data/kb/`。
  - `docs/TEAMS-BOT.md` + `plugins/teams-bot/README.md`（含校准流程与已知边界）。

### Fixed

- **Teams 就绪判定**：`/v2` 的 app shell 早就渲染、但聊天区可能还停在
  "We're setting things up for you…"，旧判定把这种状态当 ready → 抓不到会话/输入框。
  现在必须等到**会话项或输入框真的出现**，并在初始化期间打日志说明在等什么。
- **选择器按真机校准**（2026-11-02 实测，teams.cloud.microsoft/v2 已登录）：
  会话项 `chat-pane-item`、消息 `chat-pane-message`、作者 `message-author-name`（同级元素，
  按文档顺序配对）、输入框 `ckeditor`、发送按钮 `sendMessageCommands-send`（优先点按钮，
  比 Enter 稳）。`probe()` 增加 DOM 统计（data-tid/role/列表容器/iframe），
  不再 dump 整页 HTML（会被截断）。

### 实测

- Teams 网页在自动化浏览器里**已登录可用**（标题 `(3) Chat | …`）：会话 10 个、消息 6 条、
  输入框与发送按钮都能定位；`/v1/plugins/teams-bot/api/status` 返回知识库 2 篇 / 4 块 / FTS=true。
- 知识库：`python scripts/kb.py search "VPN 连不上"` → 命中《VPN 连不上怎么办 › 排查步骤》
  得分 1.000，症状段 0.755；无关 query（"火星怎么去"）返回空。
- 单测 **1375**（skipped=1；新增 `tests/test_kb.py` 21 条、`tests/test_teams_logic.py` 23 条、
  `tests/test_teams_bot.py` 14 条）；不变量待跑。


## [11.0.0-preview.44] - 2026-11-02

### Fixed

- **"8B 连搜新闻都做不到"其实是 web_search 工具在返回 0 结果**（用户带着截图反馈）。
  实测（同一台机器、同一个 query）：
  - `html.duckduckgo.com` **间歇性返回 0 结果**（反爬，有时直接 202）：同一句
    "small language model news" 前一次 3 条、后一次 0 条；
  - `lite.duckduckgo.com` 一律 **HTTP 202 空页**（解析不到任何结果块）；
  - Bing（HTML 与 `format=rss` 都试了）**相关性不可用**：`small language model news`
    → 《Small》期刊、Smallpdf；`今天 AI 新闻` → FedEx 物流 —— 所以**没有**拿它当兜底；
  - **Google News RSS 正常**：100 条、相关性对得上（"Small language models in medicine - Nature"）。
  修法（`plugins/web-search/plugin.py`）：
  - DDG 空结果**重试一次**（限流是间歇的，隔 1.2 秒往往就有）；
  - 仍为空则**回退 `gnews`**（Google News RSS，免 key，中英文 query 按语言选 hl/gl/ceid）；
  - `auto` 后端顺序变成：BRAVE/TAVILY/SERPER（有 key）→ ddg → gnews；
  - `web_search` 返回的 `errors` 里保留每次尝试的原因，模型能据此换策略而不是瞎猜。

### 实测

- 服务里 `GET /v1/plugins/web-search/api/search` 三个 query（含"今天 AI 新闻"）**全部有结果**
  （`backend=gnews, count=3`）。
- 用用户原话重新问 8B（`fflm/deepseek-r1-0528:8b`，Agent 模式）：209 秒、**2 步**，
  两次 `web_search` 都成功，最终答案是**真实新闻标题+来源**（CNN / Washington Post / Engadget），
  不再是"截至2024年7月"的凭记忆编造。
- 另外确认：**普通对话模式本来就没有工具**（`/v1/chat/completions` 不加载工具），
  所以那个模式永远不会联网——这不是模型的问题，要看新闻得用 Agent 模式（或 Copilot 网页模型）。
- 单测 **1317**（skipped=1，新增 `tests/test_web_search_plugin.py` 7 条：DDG 解析、gnews 解析、
  回退顺序、ddg 重试成功、全空时带 errors）；不变量 25 条全绿。

## [11.0.0-preview.43] - 2026-11-02

### Fixed

- **`hang.txt` 会无限增长**（我自己上一个版本带进来的）：`GANTRY_FAULTHANDLER=1` 用
  `faulthandler.dump_traceback_later` + **append**，而重启会**继承环境变量**，于是每个进程
  每 60 秒往同一个文件追加一份全线程栈（实测每小时约 600KB，且混着好几天前的会话）。
  - 改为**每次启动覆盖写**（`w`），一份文件只对应这一次进程；
  - 自己起守护线程每 60 秒 `dump_traceback(file=handle, all_threads=True)`；
  - 文件超过 2MB 就从头截断——只保留最近一次卡住的栈。

### 实测

- 开关默认关闭：干净重启后 `data/logs/hang.txt` **不会**生成（已验证）；
  需要排障时 `GANTRY_FAULTHANDLER=1 python start.py` 才会开。
- 单测 **1310**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.42] - 2026-11-02

### Added

- **接入 FastFlowLM（NPU 本地推理，DeepSeek-R1 8B）**（用户："再加一个
  http://127.0.0.1:52625/v1 FastFlowLM 的，里面有 deepseek 8B 的，试下"）。
  `config.json` / `config.example.json` 新增 `providers.fflm`：`base_url` 指向 52625 的
  OpenAI 兼容层，`models: ["deepseek-r1-0528:8b", "deepseek-r1:8b"]`，`json_mode: json_object`
  （实测支持），`max_tokens: 4096`、`timeout_seconds: 600`（R1 会先思考）。三语 README 补说明。
  注意：**服务不会自己起来**，需要 `flm serve deepseek-r1-0528:8b`（默认端口 52625）；
  本次已用它起在后台（日志 `%TEMP%\fflm-out.log`）。

### Fixed

- **进程"卡死"没有任何痕迹**：`GANTRY_FAULTHANDLER=1` 时每 60 秒把所有线程栈写进
  `data/logs/hang.txt`。2026-11-02 重启后进程停在 uvicorn 的 "Waiting for application startup"，
  后台模式没有 stderr、`crash.log` 也是空的（excepthook 只在异常时触发），只能干瞪眼。

### 实测

- FastFlowLM 两个 8B 都能用（NPU，约 10 tok/s）：`deepseek-r1-0528:8b` 单轮 **25.5s**、
  `deepseek-r1:8b` 首轮 94s（含 15s 加载）；两者都**同时返回 reasoning 和 content**
  （R1 是思考型但不吞正文），`response_format: json_object` 也支持（25s 返回合法 JSON）。
- 经 Gantry 跑：`/v1/chat/completions` → 27s，`1+1 等于 2。`；
  **Agent 任务**（列出工作区文件并汇报）→ **70s、1 步完成**，`list_directory` 参数正确、
  用的是真实列表（总条目 10 对得上；把"6 目录 / 4 文件"数成了 7/3，小模型的算术抖动）。
  对比 Ollama 那个 4B：8 步连挂、还编造文件名——**8B 在 NPU 上明显可用**。
- `GET /v1/models` 出现 `fflm/deepseek-r1-0528:8b`、`fflm/deepseek-r1:8b`（available）。
- 单测 **1310**（skipped=1）OK（test_tray 26 条，+2 条卡死监控）；不变量 25 条全绿。

## [11.0.0-preview.41] - 2026-11-01

### Added

- **本地 Ollama 作为提供商接好了**（用户："本地有 ollama，帮忙看看配置一下做下测试"）。
  `config.json` 新增：

  ```json
  "providers": {
    "ollama": {
      "base_url": "http://127.0.0.1:11434/v1",
      "api_key": "ollama",
      "models": ["fredrezones55/Qwen3.5-Uncensored-HauhauCS-Aggressive:4b"],
      "json_mode": "json_object",
      "max_tokens": 4096,
      "timeout_seconds": 600
    }
  }
  ```
  模型 ID 是 `ollama/<模型名>`；`config.example.json` 与三语 README 都补了 Ollama 段。

### Fixed

- **OpenAI 协议从来没发过 `max_tokens`**（只有 anthropic 分支用）：思考型模型（Qwen3.5 等）
  会把服务端默认预算全烧在 reasoning 上，`content` 直接为空。本地 Ollama 实测：
  默认预算下只回 reasoning；**配 `max_tokens: 4096` 后正常出正文**。
  现在 OpenAI 请求体按配置带 `max_tokens`，显式写 `0` 表示**不发**该字段
  （有些网关不认它）；`max_tokens` 缺省 8192。
- **只拿到 reasoning 时报错可行动**：以前 `content` 为空就直接返回空字符串，agent 侧只看到
  "模型不返回动作"。现在报"只返回了思考过程（reasoning），正文为空……把
  providers.<名字>.max_tokens 调大（当前 N）"，`reasoning` / `reasoning_content` 两种字段名都认。

### 实测

- `GET /v1/models` 出现 `ollama/fredrezones55/Qwen3.5-…:4b`（`available: true`）；
  `python scripts/provider_selftest.py --provider ollama` → 经代理/直连都 HTTP 200（0.4–0.6s）。
- `POST /v1/chat/completions`（经本服务）→ 25 秒，`1+1 等于 2。`，正文正常。
- **Agent 工具循环这个 4B 思考模型撑不住**（如实记录）：8 步连续失败——自己编
  `recursive`/`max_depth`/`extensions` 参数、两次空工具名、甚至直接编造 final 结果不调用工具。
  单轮 20–60 秒。建议 Agent 任务换 8B 以上的指令模型（`qwen3:8b` / `llama3.1:8b`）。
- 单测 **1308**（skipped=1）OK（新增 `tests/test_provider_max_tokens.py` 7 条）；不变量 25 条全绿。

## [11.0.0-preview.40] - 2026-11-01

### Fixed

- **「重启服务」之后服务再也没起来，而且没有任何日志**（2026-11-01 21:36 实测）：
  点了重启，uvicorn 优雅停机、生命周期 `exec` 重启都跑了，然后……什么都没有。日志最后一行
  是"正在重启服务"，新进程连"日志已就绪"都没打，只能靠猜。
  - `start.py` 的 UTF-8 设置改成 `_utf8_stdio()`：**逐流判空 + 兜异常**
    （`pythonw` / `DETACHED_PROCESS` 下 `sys.stdout` / `sys.stderr` 可能不可用，
    直接 `.reconfigure()` 会在"日志还没配好"的时刻抛异常，进程静默死掉）。
  - 新增**崩溃日志** `data/logs/crash.log`：`sys.excepthook` + `main()` 启动期兜底，
    把 traceback 写文件——后台模式没有 stderr，不留痕就等于没发生。
  - 托盘「重启服务」不再"睡 1.5 秒就说已重启"：现在**等 `/health` 真的 ok**（最多 60 秒），
    等不到就弹"60 秒内没起来，看 data/logs/crash.log"并在日志里警告。

### Added

- `scripts/smoke_restart_action.py`：直接调用 `Tray._a_restart()` 走**菜单点下去**的同一条
  代码路径（打桩 balloon/http），断言"先 POST /v1/restart → 再轮询 /health → 才报成功"。
- `tests/test_tray.py` 增 4 条：崩溃日志真的写出来（含 traceback）、托盘重启必须等 /health、
  三语言都有超时提示且指向 crash.log、start.py 装了 excepthook。

### 实测

- 托盘重启动作端到端：耗时 4.6 秒、3 次 HTTP（restart → health → …）、气泡
  "正在重启服务…" → "服务已重启"，`data/logs/crash.log` 未产生。
- 后台启动：`pythonw3.13.exe start.py`（无控制台）跑 preview.39/40，`/health` 200。
- 单测 **1301**（skipped=1）OK；不变量 25 条全绿。
## [11.0.0-preview.39] - 2026-10-30

### Fixed

- **「重启服务」会弹出控制台窗口**：`lifecycle.exec_restart()` 的 `Popen` 加
  `creationflags=8`（`DETACHED_PROCESS`），重启出来的进程不再附着/新建控制台。
- **重启后可能不再是托盘模式**：重启改为显式传 `GANTRY_TRAY_CHILD=1`
  + `stdin/stdout/stderr=DEVNULL` + `close_fds=True`（原来靠环境继承，从别处启动时会丢）。
- **托盘状态不刷新**：新增状态刷新线程（每 8 秒 `NIM_MODIFY` 更新 tooltip），
  不用等下次点开菜单才看到"运行中 / 未响应"和版本号。

## [11.0.0-preview.38] - 2026-10-30

### Fixed

- **Windows 控制台中文日志乱码**：`start.py` 在 `main()` 开头把 stdout/stderr 强制成 UTF-8
  （代码页不是 65001 时，`日志已就绪…`、`托盘已就绪…` 这类中文会打成乱码）。
  注：这行后来补了判空（见 preview.40），否则 pythonw 下 `sys.stdout` 不存在时会直接崩。

## [11.0.0-preview.37] - 2026-10-29

### Changed

- **浏览器标签页的 favicon 也换成 G**（用户："浏览器里的 favicon 呢"）。原来 index.html 里是
  一段**内联 SVG**（桥形线条），跟托盘那个 G 图标不一致，而且内联 data URI 没法被托盘复用。
  - 图标**单源**到 `webui/favicon.ico`（8 个尺寸）：`index.html` 用
    `<link rel="icon" href="favicon.ico">`，托盘 `start.py` 也从同一文件读；
    `assets/gantry.ico` 删除（原来那份副本会和 favicon 漂移）。
  - `/ui/{asset}` 白名单补 `favicon.ico`（不变量"页面引用 ⊂ 白名单"会核对）。
  - `scripts/make_tray_icon.py` 输出改到 `webui/favicon.ico`，预览图仍在
    `data/ui-audit/tray-icon.png`。

### 实测

- `GET /ui/favicon.ico` → 200、`image/x-icon`、20 002 字节；
  浏览器里 `link[rel=icon]` 的绝对地址是 `http://127.0.0.1:8765/ui/favicon.ico`。
- 探针 `scripts/smoke_favicon.py` 断言"页面 favicon 与托盘同一份"；
  单测 **1297**（skipped=1）OK；不变量 25 条全绿。
- 注意：浏览器会缓存 favicon，第一次可能需要 Ctrl+F5 才会看到新的 G。

## [11.0.0-preview.36] - 2026-10-29

### Changed

- **托盘图标改成字母 G**（用户："图片用 G 字吧"）：品牌绿圆角底 + 白色粗体 G，与界面空状态
  那个「G」品牌块一致；原来那版是"桥拱"线条。
  - `scripts/make_tray_icon.py` 改用 Segoe UI Bold（缺失时退 Arial Bold / PIL 默认字体），
    并按实际包围盒居中（不同字体 G 的左右留白不同，用 anchor 会偏）。
  - 16/20/24 小尺寸字号给到 0.92 倍（大尺寸 0.78），避免小图标里 G 又小又细；缩放后仍是 8 个尺寸。
  - 脚本顺带渲染预览图 `data/ui-audit/tray-icon.png`（各尺寸 1:1 + 16px 放大 6 倍），
    换图标时肉眼可核对，不用等它出现在托盘里。

### 实测

- `assets/gantry.ico` 重新生成（20 002 字节 / 8 个尺寸），预览图确认 16px 下仍可辨认。
- 重启后 `python start.py --tray-selftest` 通过（Shell_NotifyIconGetRect 返回图标矩形）。
- 单测 1296（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.35] - 2026-10-29

### Added

- **系统托盘 + 后台运行**（用户："做一个系统托盘图标吧，还是一个启动器 start.py，
  但可以不跑 login.py 就启动托盘，通过托盘菜单启动自动化浏览器；start.py 之后能关掉终端，
  日志也要留档"）。
  - `python start.py` 现在**默认派生后台进程**（同目录 `pythonw.exe` +
    `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`），终端随即可以关掉；前台仍是
    `--foreground`。子进程带 `GANTRY_TRAY_CHILD=1`，所以「重启服务」之后依然是托盘模式。
  - `gantry/tray.py`：**纯 ctypes**（user32/shell32）实现托盘——消息窗 + `Shell_NotifyIconW` +
    `TrackPopupMenu`，不引入 pystray/Pillow 之类依赖。菜单每次弹出重建（状态是活的）。
  - 菜单（**三语言**：简体 / 繁體 / English，用户："菜单要多语言，不要那么宽"）：
    打开控制台 · 启动自动化浏览器 · 打开日志 · 打开数据目录 · 重启服务 · 语言 ▸ ·
    退出托盘 · 停止服务并退出。状态/版本/端口移到**图标 tooltip**，菜单首行只留版本号，
    标签去掉括号注解（宽度问题就是那次反馈）。
  - 托盘**不依赖** `scripts/login.py`：菜单里的「启动自动化浏览器」直接调
    `POST /v1/agent/browser`（按需拉起，登录态沿用 `EdgeProfile`）。
  - 语言来源：`config.json` 的 `ui.language` > `GANTRY_LANG` > Windows 界面语言，默认中文；
    菜单里切换会写回 `config.json`，下次启动保持。
- `gantry/logcfg.py`：日志落盘 `data/logs/gantry.log`（5 MB × 7 滚动，`GANTRY_LOG_DIR` /
  `GANTRY_LOG_LEVEL` 可改）。后台模式没有终端，uvicorn 启动/访问日志与托盘动作
  （"托盘图标已添加""托盘：启动自动化浏览器"）都进这个文件。
- `assets/gantry.ico`（8 个尺寸）+ `scripts/make_tray_icon.py`；`--print-menu` /
  `--tray-selftest` / `--lang` 三个开关（后两个便于排障与自动化验证）。
- `tests/test_tray.py`（19 条）：菜单动作都有实现、**标签必须短**、三语言词条齐全、
  语言切换写回 config.json、`--print-menu` 可用、派生命令用 pythonw + `--tray-child`、
  uvicorn 不在模块顶层 import、日志落盘且 handler 不重复。

### Changed

- `start.py`：`uvicorn` 改成函数内 import（`--help` / `--print-menu` / `--tray-selftest`
  不再被它拖住）；日志统一由 `logcfg` 配置（`log_config=None`，否则每条日志打两遍）；
  单实例：启动前先探 `/health`，已在运行就只打印地址。
- `config.example.json` 增加 `ui.language`；`AGENT.md` 与三语 README 的快速开始补一句
  "默认后台运行"；新增 `docs/TRAY.md`。

### 实测

- `python start.py` → 4.6s 返回，服务在 **pythonw3.13**（无控制台）里跑，
  `GET /health` 200；日志里有「日志已就绪（控制台=False）」「托盘图标已添加（pid=…）」
  「Uvicorn running on …」；再执行一次只提示"服务已在运行"，不重复派生。
- 托盘图标注册用 `Shell_NotifyIconGetRect` 验证（返回 40×40 矩形），不靠肉眼看折叠区。
- `POST /v1/restart` 后进程仍是 pythonw、托盘自动重建（pid 变化，日志有新的一条"托盘图标已添加"）。
- 「启动自动化浏览器」实测：调用返回 `browser_state=ready, copilot_ready=true`。
- 单测 **1296**（skipped=1）OK；不变量 25 条全绿。

## [11.0.0-preview.34] - 2026-10-29

### Fixed

- **「继续对话」输入框里打 `/` 没有菜单**（用户："我按了 / 没出来提示，不知道工具有没有生效"）。
  斜杠菜单原本只挂在「新任务」框上：`#task` 有 `data-act-input/key` 且 `slash.js` 里
  把 `#task` / `#slashMenu` 写死了，跟进框既没有这两个属性、也没有自己的菜单容器，
  所以按 `/` 什么都不会出现（按 Enter 还会把 `/xxx` 当普通消息发出去）。
  - `slash.js` 改成"成对目标"模型（`SLASH_PAIRS`：`task→#slashMenu`、
    `followup→#slashMenuFollow`）；`slashUpdate/slashPick/slashKey` 通过 `_pair()` 取当前输入框与菜单，
    `slashOpen()` 看所有菜单，`slashRun()`/Esc 关掉全部；
  - `index.html` 给 `#followup` 加 `data-act-input="slashFollowInput"` /
    `data-act-key="slashFollowKey"`，并新增 `#slashMenuFollow`（`.atmenu.slashmenu`，绝对定位在输入框上方）；
  - `settings.js` 的 ACTIONS 增加两个入口，并让 `taskInput` 也把元素传下去（否则菜单分不清是谁弹的）；
  - `composer.js` 的 Enter 处理**先问斜杠菜单**：菜单开着时 Enter 是"补全/执行命令"，
    不再把 `/xxx` 发出去。

### Added

- `tests/test_slash_followup.py`（7 条）：跟进框属性与菜单容器、ACTIONS 注册、
  `_pair()` 取代写死的 `#task`、`slashOpen`/`slashRun` 覆盖全部菜单、Enter 先问菜单再发送。
- 浏览器冒烟 `scripts/smoke_slash.py`：跟进框打 `/` 弹出 9 条命令 → ↓ 换选中项 →
  Enter 补全为 `/fanout ` 且菜单收起；新任务框的菜单未受影响。

### 实测

- 单测 **1277**（skipped=1）OK；不变量 25 条全绿；`cross_module_refs.py` OK；
  截图 `data/ui-audit/slash-followup.png`。

## [11.0.0-preview.33] - 2026-10-29

### Fixed

- **未选会话时出现两个输入框**（用户截图："两个输入框会让人感到困惑"）：中间是「新任务」框、
  底部还挂着「继续对话」框，看不出该用哪个。
  根因是启动时 `syncComposer()` **没执行**：它在 `settings.js` 的**模块顶层**以
  `try{syncComposer()}catch(e){}` 调用，而 `syncComposer` 只由 `main.js` 绑到 window，
  绑定发生在所有 import 之后 → import 阶段 `ReferenceError`，被空 catch 吞掉；
  空状态又是"默认可见"、不产生 `style` 变化，`MutationObserver` 也不触发，于是没人算。
  - 启动同步挪到 `main.js` 的 `bootInit()`（直接用 import 的函数，不靠 window）；
  - 删掉 `settings.js` 里那条必然抛错的裸调用（留注释说明为什么不能放这里）；
  - 观察器从只看 `style` 扩到 `style` / `hidden` / `class`（class 切换时也不会漏）。

### Added

- **跨模块检查新增 E 类**（`scripts/cross_module_refs.py`，也并入不变量第 25 条）：
  "模块顶层调用只靠 window 绑定的函数"——这类调用在 import 阶段必然 ReferenceError，
  若外面裹了 try/catch 就是**静默不执行**。判定收窄到"语句开头 + 非箭头回调 + 本模块没声明/没 import"，
  避免把 `addEventListener(...,()=>f())`、`setInterval(f,1500)` 误报。
  同一类坑已经咬过两次（`mountTeamCard`、这次的 `syncComposer`）。
- `tests/test_esm_migration.py` 增 6 条回归：真违规要抓到（`try{f()}catch(e){}`、裸语句），
  回调/引用/函数体/已 import 都不许误报。
- 浏览器冒烟 `scripts/smoke_composer.py`：按"**真正可见的 textarea 数量**"判定——
  空状态 1 个、选中会话 1 个、点「＋ 新任务」回到空状态又 1 个。

### 实测

- 单测 1270（skipped=1）OK；不变量 25 条全绿；`cross_module_refs.py` OK；
  浏览器三种状态可见输入框数均为 1、无 JS 异常；截图 `data/ui-audit/composer-empty.png` /
  `composer-session.png`。

## [11.0.0-preview.32] - 2026-10-29

### Fixed

- **拉取远端之后侧栏版本号与页签标题消失**（远端 `daf8b49 feat: update ui route` 把
  `GET /` 改成 302 → `/ui/`，而前端 `loadVersion()` 仍把根路径当 JSON 用：
  `fetch('/')` 跟随后拿到 HTML → `r.json()` 抛错 → 被 catch 吞掉 → 版本号静默不显示）。
  - `/health` 现在带 `name` + `version`（界面本来就每 8 秒轮询它，等于零额外请求）；
  - 前端新增 `fetchMeta()`：先 `/health`，再兜底 `/`（老部署根路径仍是 JSON），
    并按 `content-type` 跳过被重定向成 HTML 的响应；
  - `root()` 里 `return RedirectResponse(...)` 之后那段**不可达**的 JSON dict 已删
    （留着会让人误以为根路径还是 API）；显式 `status_code=302`。
  - 探针 `scripts/smoke_version.py`：页签 `Gantry - v11.0.0-preview.32`、侧栏 chip 可见。

### 说明

- 本次一并追平远端 6 个提交（`daf8b49`…`9804a5d`：UI 根路由、tool plugin 加载器与内置插件、
  Windows 短路径 root 的 `relative_to` 修复、两个新 skill、`webui/js/composer.js` 追加）。
  拉取后本地跑通：单测 **1265**（skipped=1）OK、不变量 25 条全绿、JS 语法全通过。
- 远端 `preview.28`–`preview.31` 当时只 bump 了版本号、CHANGELOG 是**空占位**；
  现已按这几个提交的实际 diff 补齐（28 的根路由/下载重试/斜杠命令、29 的纯版本推进、
  30 的插件机制与短路径修复、31 的发布 skill）。

## [11.0.0-preview.31] - 2026-10-29

### Added

- 新 skill `skills/self-upgrade-github-release/SKILL.md`：自升级完成后按**实际改动**总结提交信息，
  再走 `bump_version.py` → commit → tag → push GitHub 的完整流程（前置条件：`self_validate`
  与 `self_unittest` 都 passed=true，并先看 `git status --short` / `git diff`）。

## [11.0.0-preview.30] - 2026-10-29

### Added

- **工具插件机制**：`gantry/tool_plugin_loader.py` —— 扫描 `gantry/tool_plugins/` 下的模块，
  调它的 `register(registry)` 注册工具；支持 `config.json` 的 `tool_plugins.disabled` 禁用列表、
  重名检测与失败隔离（一个插件坏了不影响其它）。
- 4 个内置插件工具：`batch_analyze`（批量读取/分析多个文件）、`command_capabilities`
  （探测环境里命令的能力：类型/属性/路径）、`workspace_inspect`（查看工作区结构与大小）、以及
  `tool_plugins/init.py`（包声明）。
- `plugins/coding-harness-tools/`：外部插件示例（`plugin.json` + `plugin.py`），
  配 `skills/gantry-tool-plugin/SKILL.md` 说明怎么写插件。
- 新工具的中英文描述与参数提示（`tool_i18n.py`）。

### Fixed

- **Windows 短路径 root**（如 `ADMINI~1`）：`atrefs._resolve()` 与 `tools_self._self_rel()`
  用短路径 root 对已 resolve 成长路径的 candidate 做 `relative_to`，直接 `ValueError`，
  表现是 **@ 引用与自升级搜索全空**。两处改成先 `resolve()` 再比较。
- `copilot_file` 只允许写**当前工作区**（显式 `relative_to` 校验，越界报"只能写入当前工作区"）。
- 自升级白名单补 `plugins/`（`tools.py` 与 `tools_self.py` 双处），否则插件目录始终改不了。
- `bridge.py` 多余空行。

## [11.0.0-preview.29] - 2026-10-29

### Changed

- 仅版本号推进（该提交只改了 `CHANGELOG` / `README` / `version.py` / `pyproject.toml`，无功能改动）。
- 同一版本窗口内还落了 Windows 短路径 root 的修复（`8392931`），随 preview.30 一起发布，
  详见下一节。

## [11.0.0-preview.28] - 2026-10-29

### Added

- `copilot_file` 取下载结果时**重试等待**：模型刚生成完就去点下载，目录里往往还是空的；
  现在 30 秒内每 0.5 秒轮询一次，拿到就返回（原来的行为是一次没找到就直接放弃）。
- 「继续对话」输入框也支持**斜杠命令**：以 `/` 开头且 `slashRun` 认领的命令不再当普通消息发出去。

### Changed

- **`GET /` 改为 302 → `/ui/`**：访问 `http://127.0.0.1:8765/` 直接进控制台
  （原来返回 `{name, version, docs, models, agent}` 元信息）。
- `AGENT.md` 补三条执行约定：保持实现简单（不为单次用途加抽象）、改动可追溯
  （只改与目标直接相关的部分，无关问题只报告）、以可检查的成功条件驱动执行。

## [11.0.0-preview.27] - 2026-10-29

### Fixed

- **「保存」误报"没有改动"**（用户实测："我对 teamscope 进行了设置然后点保存，提示没有更新，
  实际上是生效的"）。根因：`saveSettings()` 只用 `collectSettings()` 收 `[data-cfg]`
  （**服务端 config** 字段）来算"有没有改"，而动画控件是 `data-anim`（本地 localStorage），
  于是 values 恒为空 → 直接命中 `toast('没有改动')` 早退分支。主题/语言同理（它们一直中招，
  只是变化即时可见、没人注意到提示）。
  - 打开设置时给**本地设置**拍快照（主题 / 语言 / 动画参数），保存时对比；
  - 只有本地改动 → `本地设置已保存（N 项）`；服务端 + 本地都改 → `设置已保存（服务端 N 项 · 本地 M 项）`；
    两边都没改才说 `没有改动`；
  - 保存后刷新快照，所以"连着点两次保存"第二次会如实说没有改动。
  - 复现探针 `scripts/smoke_save_toast.py`：只改动画 → "本地设置已保存（1 项）"；
    再点一次 → "没有改动"；关掉重开直接点 → "没有改动"。

### 实测

- 单测 **1265**（skipped=1）OK（新增 4 条 SaveToastTests）；不变量 25 条全绿；
  探针三种情形的 toast 文本均正确，无 JS 异常。

## [11.0.0-preview.26] - 2026-10-29

### Added

- **设置 → 外观 → 动画：示波器与输入框呼吸都能调了**（用户："把 teamscope 能调的参数弄出来放设置里，
  还有输入框边框呼吸的参数"）。这正是 task-mvs4un2x 想做但半途而废的功能——那次只往
  `settings.js` 塞了 4 行「读元素」的代码，元素从没加进界面，ui_refs 不变量当场报红。

  | 分组 | 控件 | 默认值 = 调参前的原始观感 |
  | --- | --- | --- |
  | 示波器 | 开关（沿用老的 `gantry-teamscope-heartbeat`） | 开 |
  | | 振幅 40%–160% | 100%（半高的 80%） |
  | | 线宽 0.6–4 px | 1.8 px |
  | | 透明度 15%–100% | 100% |
  | | 速度 0.3–2.5× | 1.0×（波形横向流动） |
  | 输入框呼吸 | 开关 | 开 |
  | | 时长 0.6–4.0 s | 1.8 s |
  | | 强度 0–100% | 100%（边框混 88% 强调色 + 18px 光晕） |

- 新模块 `webui/js/animprefs.js`：参数读写/区间钳制（手改 localStorage 写坏成 `abc` 也不会让动画
  变 NaN 静默消失）、把呼吸参数写成 `<html>` 上的 CSS 变量、改完派发 `gantry-animprefs` 事件让
  示波器丢缓存。**拖动即时生效**（不用等「保存」），保存按钮也会落库；刷新后保持。
- 首屏启动就 `applyAnimPrefs()`，CSS 变量缺失时关键帧自带 fallback（默认值 = 旧观感），
  所以「不打开设置页」时视觉与以前完全一致。

### Changed

- `css/composer.css` 的 `composer-breathe` 关键帧参数化：`--breathe-dur / -hi / -ring / -ring-a /
  -glow / -glow-a`，并新增 `:root[data-breathe="off"]` 关掉动画；`prefers-reduced-motion` 兜底保留。
- 使用手册「界面」一节（中英）补一条说明。

### 实测

- 浏览器探针实测（不是只看代码）：振幅 0.4→1.6 时示波器墨迹跨度 4px→14px、线宽 1.8→4 时
  厚度 3→5px、透明度 1→0.25 时峰值 alpha 255→64；拖滑杆后 localStorage 与 `--breathe-dur/
  --breathe-hi/--breathe-glow` 同步变化；关呼吸后 `data-breathe="off"`。
- 英文/繁中模式下设置页这 6 行**零中文残留**；截图 `data/ui-audit/anim-settings.png`。
- 单测 **1261**（skipped=1）OK（新增 `tests/test_anim_settings.py` 15 条）；不变量 25 条全绿；
  `ui_layout_audit --stress`（7 视口）/ `ui_contrast_audit` / `ui_i18n_audit`（三语言 446 条）通过。

## [11.0.0-preview.25] - 2026-10-29

### Fixed

- **自升级任务 task-mvs4un2x 的失败复盘 → 四类根因逐个修掉**（用户："检查一下失败原因，修正"）。
  那次任务 120 步里 44 步是异常，逐条看过原始 raw_tail 后，**没有一条**是"模型不会用工具"：

  | 现象 | 次数 | 真因 | 修法 |
  | --- | --- | --- | --- |
  | `self_read_text() got an unexpected keyword argument 'line_start'` | 1 | 普通 `read_text` 支持按行读，`self_read_text` 只支持字符偏移 | 加 `line_start`/`line_count`（返回带行号 + `total_lines`），`offset`/`limit` 保留 |
  | `invalid_action`（动作解析失败） | 10 | ① 字符串值里未转义的 `"`（`type==="bool"`）；② 正则里的 `\(` 不是合法 JSON 转义 | 新增 `_escape_inner_quotes`（按"结束引号后必须紧跟 `,}]:`"判定），`_repair_json_escapes` 扩到所有非法转义（`\(` `\[` `\d` `\s` `\w` `\|` …，补一个反斜杠以保留正则语义） |
  | `self_replace_text 未找到要替换的原文本` | 6 | 模型凭记忆拼 `old`，差一个空格就失败，只能反复重读 | 宽容匹配（CRLF/LF、行首尾空白差异）；失败时用 difflib 返回**最接近的真实行 + 行号**，让它一步改对 |
  | `list_directory('..') [sandbox: FS_SANDBOX_ESCAPE]` | 1 | 自升级模式下普通文件工具仍锁在工作区，报错没告诉它该用哪套工具 | 沙箱报错补第 ④ 条：服务安装目录请用 `self_*` 工具（并列出具体名字） |

- **启动时的"待生效自升级"自检门**（这次事故的直接来源）：任务被取消后，半成品改动留在盘上
  ——`webui/js/settings.js` 多了 4 行读 `setTeamScopeAmp`/`setTeamScopeLine`/`setTeamScopeOpacity`/
  `setComposerBreatheDur`，而这 4 个元素从没被加进设置页；旧逻辑在启动时只把
  `data/.self_upgrade_pending` 改名 `.applied` 并打印"已加载上一轮自升级改动"，
  **等于把坏代码无声当成成功**，之后"前端 id 引用完整性"不变量直接报红。
  现在 `mark_self_upgrade_applied()` 先跑确定性自检（文件存在性 / `.py` 编译 / ui_refs），
  不过就**保留**待办标记并在 `GET /v1/agent/self/status` 的 `pending_invalid` 里说明原因。
  本次已把那份半成品改动回滚（`webui/js/settings.js` 复原）并把旧标记归档为
  `.self_upgrade_pending.abandoned`。

### Added

- `tests/test_self_upgrade_recovery.py`（12 条）：用该会话**真实的失败原文**做用例——
  未转义引号、正则反斜杠、合法 JSON 不被改坏、按行读、CRLF+缩进宽容替换、失败时给最近原文、
  沙箱提示只出现在自升级模式、待生效标记的自检门（语法错/文件缺失/元素 id 缺失都不许归档）。

### 实测

- 单测 **1246**（skipped=1）OK（新增 12 条）；不变量 25 条全绿（此前因半成品改动红了一条）。
- 两条真实样本现在都能解析：`type==="bool"` 与 `startScope\(|stopScope\(` 均恢复为可执行动作。

## [11.0.0-preview.24] - 2026-10-29

### Changed

- **样式按组件族重排**（用户：「动它」）：上一版把样式切成 11 段时，最后那段
  `refinements.css`（650 行）是历史上十几轮打磨累积下来的"杂物箱"。这次按组件摊开：
  - 新增 **`rows.css`（473 行）** —— 底部四条横条（待办 / 子代理 / 调用记录 / 状态）的行高、
    内边距、hover、展开区，以及底部块的滚动布局（226 条规则）；
  - 新增 **`changes.css`（46 行）** —— 任务完成卡片 + diff 浮层着色（28 条）；
  - 其余并入 `shell.css`（侧栏页脚/窄屏抽屉 16 条）、`chat.css`（正文可读性/文件卡片 25 条）、
    `dialogs.css`（toast 置顶 5 条）、`layout.css`（离屏跳过、对话区两栏定稿、示波器 5 条）、
    `composer.css`（发送/停止按钮、@ 弹层 11 条）；
  - `refinements.css` 删除，链接顺序仍把它原来的位置留给 rows/changes（层叠位置基本不变）。

### Added

- **`scripts/css_style_diff.py`：改 CSS 的"行为不变"探针**。记录 `/v1/**` 响应 → 用同一份数据
  驱动同一个页面 → 在 12 个场景（默认/会话/展开四行/设置/手册/插件/新任务 × 暗/浅 ×
  1400/900/480 宽）里**逐元素比对约 85 个布局与颜色属性**，并比对 DOM 结构。
  自检：不改 CSS 连跑两遍 = 0 差异；拆分与重排两步实测都是 **0 差异**（约 9800 条元素记录）。
- `docs/CSS-SPLIT.md` 补上重排后的 12 文件映射表、"改样式后必须做的事"（含探针命令）。

### Fixed

- **重排时差点踩中的层叠事故**：第一版搬运脚本用正则切块，撑不住嵌套的 `@media`，
  媒体查询外壳被吃掉 → 窄屏的"浮动齿轮"页脚规则跑到宽屏生效（页脚变成 34px 固定圆钮）。
  探针报出 540 处属性差异后改用"按大括号深度切顶层语句"，`@media`/`@keyframes` 整体搬运。

### 实测

- 计算样式对比：12 场景 **0 差异**（DOM 结构也一致）；
- 单测 **1234**（skipped=1）OK；不变量 25 条全绿；
- `ui_smoke` / `ui_layout_audit --stress`（7 视口，无溢出/重叠/裁剪）/ `ui_contrast_audit`（全达标）通过。

## [11.0.0-preview.23] - 2026-10-29

### Changed

- **样式也拆了：`webui/style.css`（2340 行 / 136 KB）→ `webui/css/*.css`（11 个文件）**。
  只按**原有章节边界**切段搬家，不重排、不合并选择器：11 个文件的正文按顺序拼接与原文件
  **逐字节相同**（136375 字符 / 2341 行，拆分脚本内部断言 + 独立复核），所以层叠零变化。

  | 文件 | 行 | 内容 |
  | --- | --- | --- |
  | tokens | 28 | 设计令牌（`var(--…)` 的唯一来源） |
  | shell | 267 | 侧栏 / 主区 / 任务条折叠 / KPI + 媒体查询 |
  | chat | 194 | Markdown、时间线、工具结果、diff/JSON、语法高亮 |
  | dialogs | 45 | 遮罩、确认框、删除结果、页面内通知 |
  | themes | 134 | 7 套主题令牌 + 原生控件跟随 |
  | overlays | 148 | 手册、横幅、浮层分车道、子代理面板、插件弹窗 |
  | composer | 363 | 新会话视图、工作区、斜杠、目标/待办条、插件面板 |
  | layout | 219 | 主列 flex、输入框浮动层、窄屏抽屉、会话行、步骤页高度 |
  | settings | 217 | 设置页与相关打磨 |
  | alerts | 76 | 中断提醒、限流遮罩 |
  | refinements | 650 | 累积的收尾打磨（完成卡片、侧栏页脚、toast、四条横条统一） |

- `index.html` 改为 11 个并列 `<link>`（**顺序 = 层叠顺序**），不用 CSS 的 import 指令
  （会串行阻塞首屏）；`/ui/{asset}` 白名单去掉 `style.css`，正则改为
  `(?:js|css)/<名字>.(?:js|css)`。

### Added

- `gantry/ui_src.py` 新增 `ui_css()` / `css_rule()`：测试统一从这里取样式
  （18 个原本直接读 `style.css` 的测试已切换，避免"改在 A 文件、断言在 B 文件"的假覆盖）。
- `tests/test_css_split.py`（8 条）：老文件已删除、11 个文件齐全且顺序与 `CSS_ORDER` 一致、
  `index.html` 全量引用、无 import 指令、每个文件带自己的头注释、令牌/主题/媒体查询仍在。
- `docs/CSS-SPLIT.md`：文件映射表 + 三条规则（顺序即层叠 / 不许 import / 新规则放对文件）。
- 不变量 #15 扩展：认识 `css/` 目录，并**反向**检查"css/ 下有页面未引用的死文件"。

### Fixed

- 使用手册与 skill 里的自助示例还写着 `webui/style.css`（文件已不存在）→ 改为
  `webui/css/tokens.css` 的 `.app`（侧栏宽度 318px 就在那儿）。

### 实测

- 单测 **1234**（skipped=1）OK；不变量 25 条全绿；
  `/ui/css/*.css` 11 个全部 200（2.3–42.3 KB），`/ui/style.css` 404（预期）。
- 浏览器：无 JS 异常、会话可打开；`ui_layout_audit --stress`（7 视口）无溢出/重叠/裁剪，
  `ui_contrast_audit` 全部达标，`ui_i18n_audit` 三语言 446 条无泄漏。

## [11.0.0-preview.22] - 2026-10-28

### Changed

- **app.js 拆完退役（ES Modules 迁移收尾）**：`webui/app.js`（原 5139 行单体）删除，
  业务逻辑全部在 `webui/js/*.js`（30 个 ES 模块），`js/main.js` 是唯一入口。
  `index.html` 现在只加载 `js/globals.js`（经典脚本，共享状态）+ `i18n.js` + 模块入口。
- **新增 `webui/js/globals.js`（跨模块共享状态）**：ES 模块顶层的 `var/let` 是**模块私有**，
  别的模块裸名访问会 ReferenceError（严格模式），而各处 `try/catch` 一吞，界面只表现为
  "空白/不刷新"。经典脚本顶层的 `var` 既挂 window 又在全局词法环境 → 模块可裸名读写，
  与拆分前语义一致。共收口 43 个状态 + 4 个被 `window.X` 误当全局用的私有变量。
- **常量/函数改走真正的模块边界**：分享常量（THEMES/SLASH_COMMANDS/MANUAL_HTML/
  SETTINGS_GROUPS/PHASE_LABEL/HL_LABEL…）改为 owner 模块 `export` + 消费方 `import`；
  函数仍 `export` 并在 `js/main.js` 绑 `window`（老调用点一行不改）。
- **`/ui/{asset}` 白名单**去掉 `app.js`（`js/<名字>.js` 正则已覆盖所有模块与 globals.js）。

### Added

- **跨模块共享检查进不变量（第 25 条）**：`scripts/cross_module_refs.py` 静态分析
  ① 共享状态是否只在 globals.js、② 跨模块函数是否 export+window 绑定、
  ③ 同名函数是否被两个模块各声明一份、④ `window.X` 是否指向模块私有变量；
  发现问题既是独立脚本（退出码 1）也直接进 `invariants.py`。
- 浏览器探针 `scripts/smoke_interact.py`：真的点开一个会话，断言时间线/工具记录/
  状态栏有内容且无 console 错误（只查 window 绑定查不出"列表空白"这类问题）。

### Fixed

- **会话列表整片空白**（迁移中途的真实回归）：`drawSessions` 抛 `ReferenceError`
  被 `refreshSessions` 的 `try/catch` 吞掉 —— `expandedSess/showSubagents/subagentCount`
  等状态在模块里各有一份私有声明。收口到 globals.js 后恢复（实测 21 个会话正常渲染）。
- **任务条点击空白处收起失效**（老 bug，迁移时暴露）：`header.topbar>.trow` 的 click
  处理器被绑了两次（原 app.js 里就有两份），切两次等于没切。删掉重复绑定。
- **视图缓存/权限档位两份状态**：`renderedSid/lastSessionObj/skipDetailOnce`（steps.js 私有，
  followload.js 却写 `window.*`）与 `sandboxMode`（themeboot.js 私有，settings.js 走
  `window.sandboxMode`）→ 收口到 globals.js，切回旧会话不再命中错缓存。
- `gantry/ui_refs.py` 改为扫描**全部**前端 JS（原只看 app.js）；`invariants.py` 里
  读 app.js 的四处（ACTIONS 表、手册中英对照、tr() 调用统计、子代理 parent 检查）
  同步改为读模块目录。
- 测试：`tests/test_esm_migration.py` 重写为**终态**回归（app.js 必须不存在、
  globals 必须在 i18n 之前、共享状态不许在模块里再声明、导出必须绑 window）；
  其余 30 个读 app.js 的测试改用 `gantry/ui_src.py` 的 `ui_js()/fn_body()`
  （按原 app.js 顺序拼接，避免"按函数名切段"切空）。

### 实测

- 单测 1226（skipped=1）OK；不变量 25 条全绿；`ui_smoke.py` /
  `ui_i18n_audit.py`（3 语言 449 条）/ `ui_layout_audit.py --stress`（7 视口）全部通过。
- 浏览器真交互：点开会话 `task-mvs4un2x` → 39 步、4 条消息、调用记录 62 行、状态条
  `completed · 步 39 · Token 19073`，无 console 错误（截图 `data/ui-audit/esm-final.png`）。

## [11.0.0-preview.21] - 2026-10-28

### Added

- **app.js 拆成 ES 模块（第 1 步）**（用户选了真模块化）：脚手架 webui/js/ —
  state.js（共享可变状态的家）、main.js（入口，把拆出去的全局函数绑到 window）、
  第一块 **scope.js**（示波器浮层，约 131 行、零跨块依赖，整体搬出）。
  - 增量策略：拆出去的块把老代码仍在调用的函数绑到 window，事件路径的调用点不用动；
  - 路由 /ui/{asset:path} 放行 js/<名字>.js（带穿越防护）；
  - 顺手修了两个积压：oot.js（localStorage 迁移）**从没被加载**（死代码）→ 现在
    index.html 里第一个加载；白名单不变量适配新路由形态（精确名单 + js/*.js 正则）。
  - 实测：浏览器里 startScope/stopScope/scopeFrame 都是 function、无 JS 错误、
    boot.js 迁移真的跑了；单测 1226（skipped=1）OK。

## [11.0.0-preview.20] - 2026-10-28

### Added

- **前端 id 引用完整性检查**（用户："加上"）：`gantry/ui_refs.py` —— 扫
  `webui/index.html` 与 `webui/app.js`，JS 里 `getElementById/querySelector` 引用的
  元素 id 必须在 index.html 的 `id=…` 或 JS 动态生成（innerHTML 模板/`el.id=…`）里真实存在。
  - 进了 `self_validate`（自升级验收硬门之一，结果带 `ui_refs` 字段）；
  - 也进了不变量（`invariants.py`，现在 24 条）；
  - 白名单 `ALLOWED_MISSING` 只有 `sid`（旧字段的防御性兜底），不许静默膨胀。
  专门拦"改了 JS 逻辑却忘了加元素"这类假完成（task-mvs4un2x 实测的坑）。

### Added（测试）

- `tests/test_ui_id_refs.py`（7 条）：缺漏检出、动态生成 id 认可、行号回报、
  现网零缺漏、白名单不膨胀、`self_validate` 包含本检查。

## [11.0.0-preview.19] - 2026-10-28

### Added

- **心跳/示波器动画的设置开关**（用户用自升级命令做的功能，收尾补全）：设置 → 外观
  → "任务进行时的心跳动画（卡片上沿的示波器）"，默认开；关掉后 `startScope` 立即返回，
  不再产生动画帧（实测关后 rAF=false、开后 rAF=true）。

### Fixed

- **自升级任务"完成得太早"**：自升级代理（task-mvs4un2x）加了 `startScope` 的开关判断
  和 `saveSettings` 的持久化，却**忘了把复选框元素加进设置页**就宣布完成
  （它的验证只有 py_compile + unittest，覆盖不了"元素存在"）。我补上了外观区的复选框
  与 i18n，现在设置页真能看见了。

## [11.0.0-preview.18] - 2026-10-28

### Fixed

- **自升级回滚列不出快照**（用户：`python scripts/rollback.py --list --scope self`
  只得到"没有可回滚的服务自身代码快照记录"）。两个原因：
  1. **从来没写过**：agent.db 里 `self_replace_text` / `self_write_text_b64` 的历史
     调用是 **0 次**（只有 self_read_text / self_search_text），没有写操作自然没有原像；
  2. **真 bug**：`snapshots._dir()` 为防 `.`/`..` 把"非字母数字开头"的名字加了 `s`
     前缀，连带把自升级作用域 `_self_<sid>` 改成 **`s_self_<sid>`** —— 而
     `rollback.py --scope self` 与 `rollback_self_upgrade(use_last)` 都按 `_self_`
     前缀找 → 永远匹配不到（只有 `--sid` 能恢复，因为它走 `_dir` 同一条路）。
     修：`_dir()` 只拦危险开头（`.`/空），`_` 开头原样保留；前缀匹配处**两套都认**
     （`_self_` 与旧 `s_self_`）；CLI 的空提示补一句"只读排查不会留快照"。

- **单测卡死（真机实测）**：上游"修重启"把 `exec_restart` 从 `os.execv` 改成
  `Popen + os._exit(0)`，但 `tests/test_restart_service.py` 仍按旧契约（patch execv、
  期待 SystemExit）写 → 测试里**真的 spawn 了** `python start.py -s -v`，
  父进程 `os._exit(0)` 立刻退出、spawn 的服务还活着 → 外部看起来"跑不完/卡住"。
  修：测试改成新契约（patch Popen + os._exit）；`_entry_argv()` 不再透传任何参数
  （start.py 不解析 argv，透传只会把 `-s -v`/`discover`/`tests` 带进去）。

### Verified

受控实验（只在 `docs/` 下建临时文件，不碰真实代码）：
`self_replace_text` → 快照目录 `_self_probe-self-snap2` → CLI `--list --scope self`
列出 → CLI `--sid … --yes` 回滚成功（还原 1、失败 0）→ 文件回到原内容。

### Added（测试）

- `tests/test_self_snapshot_scope.py`（5 条）：`_self_` 不加前缀、`scopes("_self_")`
  能列出、`.`/`..` 仍被挡、旧 `s_self_` 仍被认、CLI 两套前缀。

## [11.0.0-preview.17] - 2026-10-27

### Added

- **发送按钮运行中变"强行停止"**（仿 DSH）：任务在跑时发送键变成红色方块，点一下
  走 `actions/cancel` 停掉当前任务；停止态/发送态由 runtime.busy 实时切换。
- **聊天框 `@` 唤起工作区文件选择**（DSH 的 @ 体验）：输入 `@` 弹出文件列表
  （`/v1/agent/workspace/files?q=`，工作区守卫、跳过 .git/__pycache__/data），
  ↑↓/Enter 选择插入 `@路径`；发消息时后端把 `@路径` 展开成文件内容随消息一起发
  （`gantry/atrefs.py`：围栏内不展开、越界不认、单文件 ≤20k、合计 ≤60k、最多 4 个），
  新任务和跟进消息都支持。

## [11.0.0-preview.16] - 2026-10-27

### Fixed

- **长期记忆"消失了"**（用户实测好久没更新）。根因不是坏了，是**模型从不调
  `memory_write`**：全库历史步骤里它只被调用过 1 次（其余记忆是评测基线/手动塞的）。
  提示词那句"任务收尾判断要不要记"是软提示，模型忙起来永远忽略。

### Added

- **记忆提醒（memory_nudge）**：与 noop_guard 同一模式——任务**实质产出 ≥3 个动作**
  且本任务一条 `memory_write` 都没记过时，第一次返回 final 拦一次，提醒
  "若有跨任务价值的事实请记一条；没有就明说没有"；**只拦一次**（fail-open），
  之后放行。写 1~2 个文件的小任务不打扰（阈值 ≥3，实测批量写两文件不被拦）。
- 设置 → 执行 → "收尾提醒写记忆" 开关（默认开，`agent.memory_nudge`）。

### Added（测试）

- `tests/test_memory_nudge.py`（4 条）：拦截块存在、fail-open 标记、设置页开关、
  产出工具清单。

## [11.0.0-preview.15] - 2026-10-27

### Added

- **Telegram 插件**（用户想要"手机端操作 Gantry"，类似 Hermes 的 bot 交互）：
  `plugins/telegram/`（manifest + plugin.py + README + 15 条测试）。
  - 长轮询 `getUpdates`，不需要公网地址（@BotFather 建 bot 拿 token 即可）；
  - **白名单 chat_id 才受理**（bot 是公开的，必须限制）；token/白名单从 `.env`
    （`TELEGRAM_BOT_TOKEN` / `TELEGRAM_ALLOWED_CHAT_IDS`）或插件配置读；
  - 一个 chat 映射一个会话 sid（`/new` 强制开新），普通文字继续当前会话（agent 跑），
    完成把回答整段发回，进行中按节流发进度；
  - 命令：`/new /status /sessions /todo /cancel /pause /resume /model [id] /answer /help`；
  - `GET /v1/plugins/telegram/api/status` 面板看健康状态；
  - 无 token 时插件待命不报错。

## [11.0.0-preview.14] - 2026-10-27

### Changed

- **代码明文单次写入上限 1500 → 6000**（用户："1500 是不是太少了"）。
  1500 是"防 Copilot 网页输出截断"的保守值；实测它的回答能装下远不止 1500，
  真正踩坑的是 10KB+ 的大块。6000 仍在安全区，小文件不再被逼着走 Base64 分块。
  - 上限仍可在 config.json 里改（`plain_code_limit`），现在也进了设置页
    （设置 → 执行 → 代码明文单次写入上限）；
  - `AGENT_PROTOCOL`（给模型看的规则）里的数字同步；
  - 超限错误信息不变（仍指路到 `write_text_b64`/`append_text_b64` 分块）。
- 测试里的"超限用例"载荷从 2400/3000/2000 字符调到 8400/7000/7000
  （>6000 才真超限），断言数字同步。

## [11.0.0-preview.13] - 2026-10-27

### Added

- **`.env` 密钥文件**（用户提议）：密钥放 `.env`（已入 `.gitignore`），
  `config.json` 里用 `"${VAR}"` 引用。
  - 读取优先级：**系统环境变量 > .env > config.json 字面量**（用户明确要求：
    系统已有的环境变量**不会**被 .env 覆盖——`load_env_file` 只补缺）；
  - 支持 `#` 注释、`export` 前缀、单/双引号、行内注释；
  - 引用了但没设置的 `${VAR}` 保留原样并记 warning（不静默置空，避免把 token 抹成空串）；
  - config.json 里仍有明文敏感字段（key/token/secret/password）时启动日志提醒。
  - 模板：`.env.example`；`config.example.json` 的 api_token 示例改为 `${GANTRY_TOKEN}`。
- **config.json 从 git 脱钩**（`git rm --cached`）：它历史上被跟踪过，这是密钥泄漏的
  唯一通道（`.gitignore` 忽略了它但已在跟踪里照样入库）。文件保留在盘上，只是不再入库。

### Added（测试）

- `tests/test_envfile.py`（6 条）：系统优先、注释/引号/export 解析、占位符解析与
  未设置保留、明文敏感字段点名、加载顺序（.env 先于 config.json）。

## [11.0.0-preview.12] - 2026-10-27

### Fixed

- **危险区开关拨了没用**（全链路实测）：`allow_self_upgrade` 历史位置是 config.json 的
  **agent 段**（`tools.py` 从 `AGENT_CFG` 读、提示文案也写 `agent.allow_self_upgrade`），
  而 schema 键被我误写成顶层 → UI 写顶层、注册表读 agent 段 → 开关永远不生效。
  修法：schema 键改为 `agent.allow_self_upgrade`（danger 组），live-apply 写回 `AGENT_TOOLS`；
  撤掉此前加的"顶层并入 agent 段"（它把用户配置漏进了测试环境，炸了 13 个测试）。
- **`self_find_files`/`self_search_text` 调不动**：只注册了描述，没进分发表
  （`self._tools`）和工具分组（`TOOL_GROUPS["self"]`）→ 模型一调就报错，误判成
  "没提供自升级工具"，退回工作区乱翻。三处（描述/分组/分发）现在由测试钉住一致性。
- **自升级任务跑去工作区**（用户实测"你去到我的 wgime 项目里去了"）：
  协议默认"路径相对于当前工作目录"，模型据此把工作区当目标。现在任务文本含
  `[自升级任务]`/`自升级` 时额外注入一段强提示：目标代码在安装目录、不要碰工作区、
  搜不到就停下来问。英文模式有译本（`prompt_lang.EN.self_upgrade_lead`）。
- **英文模式下自升级段仍是中文**：`_self_upgrade_rules` 没走 `localize`，
  实测把英文模式的中文占比顶到 6.00% 压线。补了 `prompt_lang.EN["self_upgrade"]` 译本。
- **self_* 工具缺英文描述**：开关开着后它们进了工具清单，`tool_i18n` 没条目
  → 英文界面露中文工具说明。补齐 9 条描述 + 16 条参数。

### Verified

- 模糊任务实测（不提文件名）：`self_search_text` 直接命中 `gantry/agent.py`，
  随后 `self_read_text` 读源码，**零工作区工具**、零乱猜路径，13 秒完成。
  回答正确定位到限流处理分支、`retry_resume_at`、suspended 状态。

### Added（测试）

- `tests/test_self_upgrade_wiring.py`（3 条）：键必须在 agent 段、只有一个 agent.* 分支、
  开关开着时 self_* 工具必须可调用。
- `test_self_search.py` 新增注册一致性（描述/分组/分发表三处必须齐全）。

## [11.0.0-preview.11] - 2026-10-27

### Fixed

- **改名后自升级"按文件夹名猜路径"**：模型去找 `gantry-main` 这类不存在的目录
  （用户实测）。`global_root` 本就由 `__file__` 反推、与文件夹名无关，但提示词没告诉
  模型——现在自升级规则里**注入真实安装目录**（"文件夹名可能还是旧的，不要按名字猜路径"），
  `/self-upgrade` 模板加"不记得文件名就先 self_search_text 定位、报给你确认后再改"。

## [11.0.0-preview.10] - 2026-10-27

### Changed

- **四行展开高度调大**（待办/子代理/调用记录/状态）：级联底部一路压小的旧规则
  （最小到 11vh/132px）由末尾的 ROWS-TALLER 覆写块统一抬到 min(38vh, 400px)、
  调用记录 min(38vh, 420px)，卡片总高 min(74vh, 860px)。
  950px 视口实测：三行各 361px、调用记录 361px、卡片 703px；布局审计无溢出。

## [11.0.0-preview.9] - 2026-10-27

### Added
- 

### Changed
- 

### Fixed
-

## [11.0.0-preview.8] - 2026-10-27

用户："我不记得具体的文件和路径，模糊的说法（让 Agent 自升级）不成功吗？"

诚实答案：之前**不行**——自升级工具只有 read/write/replace/validate/unittest/rollback，
**没有搜索/列举**，agent 拿到模糊描述连"代码在哪个文件"都不知道。本版补齐。

### Added

- **`self_find_files(pattern)`**：glob 列举服务目录（如 `gantry/*.py`）——"先定位"第一步；
- **`self_search_text(query, path, max_results)`**：在服务目录里搜文本/正则，返回
  file:line + 内容——"那个按钮/那个报错"先搜出来再改；
- `/self-upgrade` 模板加"**不记得文件名就先调 self_search_text 搜**，把定位报给你确认后再改"。

### Fixed

- **白名单在 `allow_self_upgrade=False` 时构造为空**（`tools.py:265`）：危险区开关即时生效，
  但运行时把开关打开会遇到"允许了却什么文件都不让碰"。现在白名单**始终构造**，
  与开关解耦（`_self_path` 本就先查开关）。

### Added（测试）

- `tests/test_self_search.py`（5 条）：搜索/列举在开关打开时可用、关闭时被拒、
  黑名单（config.json）搜不到、新工具已注册进工具列表。

## [11.0.0-preview.7] - 2026-10-27

### Added

- **设置 → 危险区：「允许 Agent 修改服务自身代码（自升级）」开关**（用户要求）。
  原有 `allow_self_upgrade` 只能手改 config.json；现在进了设置页（默认关），
  且**即时生效**（`/v1/config` 保存时直接写回 `AGENT_TOOLS`，不用重启）。
- **斜杠命令 `/self-upgrade`**（别名：自升级/改服务）：一键把中文自升级任务模板
  填进输入框并切到 Agent 模式（手册里原有的英文模板做成了"方便直接填"的命令）。
- **维护端点 `POST /v1/agent/copilot/cleanup-marked`**：本地记录删了之后，也能按
  会话标记清理远端 Copilot 会话（`scan_only` 先列后删；`delete_matching` 逐行删）。
  侧栏扫描支持**滚动**（虚拟列表只渲染可视行，不滚会漏——实测删一轮还剩残留）。

### Fixed

- **浏览器启动失败（`ERR_ABORTED`，页面停在 about:blank）**：首次启动的
  `page.goto(..., wait_until="domcontentloaded")` 没有容错——企业租户的 SSO 会在
  domcontentloaded 之前就重定向走，Playwright 报 `ERR_ABORTED`。复用窗口/新窗口两处
  goto 都有兜底，唯独首次启动漏了。现在 ERR_ABORTED 视为正常（交给就绪检测接手）。
  `tests/test_browser_boot_aborted.py`（2 条）钉住三处 goto 都必须容错。

## [11.0.0-preview.6] - 2026-10-26

处理 GitHub issue #2 / #3 / #4：

### Added

- **issue #2 `power-automate` 技能**：新目录 `skills/power-automate/`
  （`SKILL.md` + `templates/flow-definition.json` + `templates/connections.json`）。
  教 Agent 生成 Power Automate 工程：同租户 automate 环境（make.powerautomate.com）、
  `definition.json` 结构（triggers/actions/parameters/runAfter 状态机）、
  同租户内置连接器引用（Office 365 Outlook / SharePoint / Teams / Dataverse）、
  交付目录 `flows/<flow-name>/`，并要求生成后跑 `json.load` 校验。
  明确禁止真实 API 调用（没有凭据）——技能只负责"产出正确工程"。
- **issue #3 README 三语版**：默认 `README.md` 改为**英文**；新增 `README.zh-CN.md`
  （简体）与 `README.zh-TW.md`（繁体，台湾惯用字），每份顶部有语言切换行。
  翻译由 4 个子代理分段完成，规则：代码块/命令/API 路由/config 键名/路径/URL/表格
  结构原样保留，只翻译散文与表格单元格。

### Verified

- **issue #4 Copilot 多任务并发检验**：临时把 `agent.copilot_windows` 开到 2，
  并发发两个任务（"只回一个词：ALPHA/BETA"）：两条都成功、耗时几乎相同
  （138.0s vs 138.8s，串行的话后者应 ~2×）、回答与各自提示词一致、`windows=2`，
  收工后把窗口数收回 1 并清理诊断会话。结论：**并发正常**。

### Added（测试）

- `tests/test_readme_langs.py`（5 条）：三份 README 存在、互指、标题统一、围栏成对、
  默认版前 30 行全英文。
- `tests/test_skill_power_automate.py`（4 条）：技能可发现/可读、模板 JSON 可解析、
  SKILL.md 覆盖同租户环境与交付目录。

## [11.0.0-preview.5] - 2026-10-26

### Fixed

- **「重启服务」因路径问题失败**（用户报障）。三个坑：
  1. **入口解析用 `sys.argv[0]`**：用 `python -m gantry.cli serve` 或 `uvicorn app:app`
     启动时，`sys.argv[0]` 是**包内的 `gantry/cli.py`**；`os.execv` 把它当脚本重跑 →
     `from .brand import env` 立刻 `ImportError: attempted relative import with no known
     parent package`，重启后的进程直接死掉，WebUI 等 90 秒报"未恢复"。
     现在入口**固定**为项目根的 `start.py`（由包位置反推绝对路径），只在没有 `start.py`
     （装成纯包）时退回 `-m gantry.cli serve`；`serve` 这类子命令不再被当参数带过去。
  2. **cwd 依赖**：`exec` 不改变工作目录，而 `start.py` 的 `uvicorn.Config("app:app")`、
     `config.json`、`data/` 都相对 cwd。现在 `exec_restart()` 先 `os.chdir(项目根)`，
     派生兜底也用 `cwd=项目根`；`start.py` 还额外把项目根插入 `sys.path`。
  3. **`gantry serve --port N` 静默无效**：只写了环境变量，`start.py` 从不读它。
     现在端口优先级 = `GANTRY_PORT`（兼容 `CBP_PORT`）> `config.json` > 8765。

### Added

- `tests/test_restart_paths.py`（8 条）：入口必须是项目根的绝对 `start.py`、绝不能是包内
  `.py`、模拟 `-m gantry.cli serve` 启动、无 `start.py` 时退回模块启动、
  `exec_restart()` 必须 `chdir`、端口必须优先取环境变量。

实测（临时端口 8799，不动在跑的 8765）：`POST /v1/restart` → 200 → 90 秒内
`/health` 恢复、版本一致；`gantry serve --port 8798` 确认绑定 8798。

## [11.0.0-preview.4] - 2026-10-26

### Fixed

- **issue #1 `Locator.press: Timeout 30000ms exceeded`**（用户中午提的 issue）。
  日志显示 locator 已解析到 Lexical 编辑器
  `<span data-lexical-editor="true" id="m365-chat-editor-target-element">`，
  但 `elementHandle.press("Enter")` 等满 30 秒超时。

  根因：`send()` 在 `fill()` 之后继续用**同一个句柄**按键，而 Copilot 的 Lexical
  编辑器在输入后会重渲染，旧 `<span>` 脱离 DOM —— Playwright 的可操作性检查
  永远等不到元素，30 秒后抛错（表现为任务卡半分钟后失败）。

  修法（三级兜底，且每级都缩短超时，失败要快而不是干等 30s）：
  1. 当前句柄 `press(keys, timeout=6s)`；
  2. 失败 → 重新 `input_box()` 取新句柄再按；
  3. 再失败 → `page.keyboard.press(keys)`（走当前焦点元素，不依赖旧句柄）。

  `Control+A` / `Enter` / `Control+Enter` 全部改走 `_press_box()`；提示词写入改走
  `_type_prompt()`（`fill` → 重新取句柄逐字 → `keyboard.type`）。

### Added

- `tests/test_press_fallback.py`（5 条）：句柄失效时必须在**新句柄**或
  `page.keyboard` 上重试，且 `send()` 不得再用可能失效的句柄直接 `press`。

## [11.0.0-preview.3] - 2026-10-26

审核遗留项收尾（用户确认"都改完"并给 token 加了 `workflow` scope）：

### Changed

- **安装名也改成 Gantry**：`pyproject.toml` 的 `name` 从 `copilotbridge-agent` 改为
  `gantry`（`import gantry` 与 CLI 入口 `gantry` 本来就已经是 gantry）；
  补 `[project.urls]`（Homepage / Repository / Changelog）。
  迁移：`pip uninstall copilotbridge-agent` → `pip install -e .`（或 `pip install gantry`）。
- **CI 发布产物改名**：`.github/workflows/release.yml` 的暂存目录、压缩包、artifact、
  Release 标题全部 `CopilotBridge_*` → `Gantry-*`。
- **发布前加 fail-closed 校验**：`tag == gantry/version.py 的 VERSION`，且
  `CHANGELOG.md` 必须有同名小节（`docs/VERSIONING.md §6` 要求 1:1）。
  位置在"解析版本"之后、构建之前；用 `pwsh` 写（整个 job 是 `windows-latest`，
  最初的 bash 写法在 Windows runner 上会直接失败——这是审核指出的另一处）。

### Fixed

- `release.yml` 的校验 step 最初被追加到文件末尾（构建之后）且语法是 bash，已改正。

## [11.0.0-preview.2] - 2026-10-26

改名收尾（多 agent 交叉审核发现的问题，逐条修）：

### Fixed

- **搜索高亮丢样式**（真实回归）：CSS 只定义 `mark.cbp-hit`，而 app.js 生成
  `class="gantry-hit"` —— 改名时只扫了 `.py/.js/.html/.md`，漏了 `.css`。
  现在类名/动画名统一为 `gantry-*`。
- **旧 Copilot 会话删不掉**：删除时用新标记 `[GANTRY-AGENT][sid]` 做归属校验，
  改名前的旧会话只有 `[CBP-AGENT][sid]` → 被判"不属于本会话"，必现误拒。
  现在 `brand.marker_prefixes()` 同时给出两套前缀，归属校验与对账终验都认两套。
- **旧请求头被覆盖**：`routes_sessions` / `routes_core` 只读新头 `X-Gantry-Lang`，
  旧客户端带 `X-CBP-Lang` 时会被重新设成 zh；改用 `a._lang_of()`（两套都认）。
- **`GANTRY_*` 环境变量此前是死代码**：`brand.env()` 无人调用。现已接入
  `cli.py`（URL/TOKEN/PORT）、`agentrun.py`（EVENT_SOURCE）、插件与脚本；
  `GANTRY_*` 优先、`CBP_*` 回落。`gantry serve --port` 现在同时写两个变量名。
- **升级后丢 token / 语言 / 主题**：前端只读 `gantry-*`，没有旧键回落。
  `boot.js` 增加一次性迁移（`cbp-*` → `gantry-*`，带 `gantry-migrated` 标记），
  `apiToken()` 也回落 `cbp-token`。
- **英文界面仍有中文**：19 个 `tr()` key 没有英文条目（`版本`/`调用`/`回答`/`已复制`…），
  `等待模型回答…` 完全没走 `tr()`；已补齐。
- **繁体漏字**：S2T 表缺 `实→實`、`东→東`（"实時流"、"不能改任何东西"），已补。
- 界面残留旧名：页签标题兜底、导出 JSON 的 `app` 字段、`--help` 描述、包 docstring、
  自升级提示词、出站 `User-Agent`、首页徽标（`CB` → `G`）。

### Changed

- 启动日志现在带品牌与版本：`Gantry v11.0.0-preview.2 已启动（…）`。
- 文档/CI 元数据：README 版本行与克隆地址、`docs/TECHNICAL.md` 标题与标记名、
  `PROVIDER-deepseek-web.md` 项目名、`MULTI-WINDOW.md` 过期版本头、
  `release.yml` 产物/artifact/Release 名称；`requires-python` 与 CI 统一到 3.11。
- `bump_version.py` 现在也能同步 README 里 `**x.y.z**` 形态的版本行
  （此前只匹配全角括号，README 从没被同步过）。

### Added

- `tests/test_rename.py`（14 条）钉住上述回归：类名一致性、旧标记双认、
  `brand.env` 优先/回落、localStorage 迁移、首页徽标、英文覆盖率、启动横幅。

## [11.0.0-preview.1] - 2026-10-26

### Added

- **项目更名为 Gantry**（原 CopilotBridge Agent）：包名 `cbp/` → `gantry/`，
  界面/文档/启动日志统一品牌；`GET /` 返回 `name=Gantry`。
- 兼容层 `gantry/brand.py`：新名字优先、旧名字仍可用——
  - Copilot 会话标记新写 `[GANTRY-AGENT][sid][Cnnn]` / `[GANTRY-TURN:…]`，
    **读**时同时认旧的 `[CBP-AGENT]` / `[CBP-TURN]`（否则旧会话删不掉、对不上账）；
  - 环境变量 `GANTRY_*` 优先，回落 `CBP_*`；
  - 请求头接受 `X-Gantry-Lang/Token`，同时兼容 `X-CBP-Lang/Token`；
  - 前端 localStorage 用 `gantry-*`，读不到时回落旧键 `cbp-*`。

### Changed

- **BREAKING**：Python 包名从 `cbp` 改为 `gantry`。外部脚本若 `import cbp`、
  或写死了 `cbp/api.py` 之类的路径，需要改成 `gantry`。
  由环境变量/请求头/标记驱动的调用不受影响（上面的兼容层）。
- `pyproject.toml` 的包名仍为 `copilotbridge-agent`（安装名），CLI 入口 `gantry`。

## [10.3.0-preview.3] - 2026-10-26

### Added

- **文件直读 + 文件卡片**：说「给我看下 docs/x.md」时由本地读出并渲染成卡片
  （文本带行号可折叠、图片直显、二进制给下载），支持简中/繁中/英文动词，
  也支持「原文 / 这个文件 / 刚才那个」指代上次展示过的文件。
- **回合流**：调用记录按回合展示「发送 → 回答 → 工具调用」，提示词正文落库
  （`turn_results.prompt`），新增 `GET /v1/agent/sessions/{sid}/turns`。
- **版本管理**：版本号单一来源 `gantry/version.py`、`scripts/bump_version.py`、
  本 CHANGELOG、`docs/VERSIONING.md`、`.gitattributes`（统一 LF）。

### Changed

- 待办 / 子代理 / 调用记录 / 状态四行合并进同一个 `#teamCard`；去掉分隔线，
  任务进行中改由**示波器浮层**（canvas、鼠标穿透、不占布局、跟随主题色）呈现。
- 调用记录改为行内展开（原浮层弹窗），默认只画最近 20 回合，可「显示更早的」。
- 会话记忆：Agent 提示词附带本会话最近 6 条对话。
- 对话区保底高度；`#teamCard` 不再强制最小高度（消除收起时的空白）。
- 模型下拉可用性改为**并集**：菜单扫描只做"新增可用"，不再把没扫到的模型判成不存在。

### Fixed

- **跟进消息从未进入提示词**：`pending.append(task)` 曾被误缩进到 `except` 里，
  导致追加指令不生效、模型一直在旧任务上打转（会话 task-mvn6jjrt 实录）。
- **把上一次的最终答复当成新回答**：去掉 `generation_seen` 后门，并用
  `[CBP-TURN:…]` 标记切分，只取本回合文本。
- **`gantry.bridge` 缺 `_focus_box`** 导致任务起不来；输入框聚焦加三级兜底
  （短超时点击 → 关浮层再点 → `el.focus()`）。
- **「重试远程并强制清理本地记录」按钮无反应**：本地已删后 `current` 为空，
  按钮静默返回；现在记住 `_sid/_urls`，并支持本地不存在时仅重试远端删除。
- `noop_guard` 改为按**最新一条指令**判断，纯分析请求不再被逼着产出文件。
- 状态条 `failed` 时不再显示上一句"已完成"；空回答不再渲染「回答（空）」。
- 英文模式下的状态详情不再露中文（前端 `DETAIL_EN` 覆盖 28 条后端模板）。
- 清理诊断遗留消息、修正会话 `last_view_file` 字段的存储白名单。

## [10.3.0-preview.2] - 2025-10-24

### Added

- 多窗口并行：`agent.copilot_windows` 1~4，`WindowPool` / `_PageProxy` / 窗口池复用。
- 提供商模型接入（DeepSeek / Kimi / Grok / OpenAI 兼容），`plugins/deepseek-web`。
- 托盘/自动化浏览器稳定性改进（新窗口就绪等待、SSO 未完成不误判）。

### Changed

- 底部四条横条统一为 `.urow` 行样式（36px 等高、图标 + 标签 + 计数 + 折叠箭头）。
- 设置面板按执行/模型/界面重排；i18n 覆盖扩展到所有设置页。

## [10.2.1] - 2025-10-20

- 归档版本：tag `v10.2.1-archive`、分支 `archive/10.2.1-stable`。
  多窗口合并前的最后一条稳定线。
