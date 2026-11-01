# V2 架构历史审计及验证边界（2026-10-11，非现行生产标准）

本页仅保留 **2026-10-11 历史审计** 与当时的验证状态，**不得用作当前制作或交付标准**。当前唯一权威规范和完整 ZIP 输入契约统一见 [WORK_AUTO_V5.md](WORK_AUTO_V5.md)；Windows 操作见 [使用说明](使用说明.md)，历史来源见 [迁移记录](MIGRATION_PROVENANCE.md)。

审计日期：2026-10-11。基线为当时最新 `main`：`015cb87f863d23c4a3cdb213d6bd5a9ccc432e6b`。修改保留在 `audit-v2-ui-offline-20261011`，尚未合并或构建 EXE。

## 全链路与实际边界

| 环节 | 调用关系 | 已有保护及实际行为 |
|---|---|---|
| 桌面与冻结配置 | FinanceVideoStudio.py → App → Profiles／Vault → TaskQueue | 1–30 ZIP；开始每条时冻结账号、声音、频道、排期、风格、GPU、并发与 runtime；原 V1 vault 服务名和旧任务凭据引用保留 |
| ZIP 与输入 | Engine.validate → studio/validate_zip.py → extract_input_zip.extract → contract.load_input → validate_manifest | 校验原稿 SHA、标题／正文、连续 Scene、四卡与四段、唯一 ID、Fish 标签、等值读音、图片／Metadata／可选 HOOK；收费前完整验证，阶段间再次验证冻结输入 |
| 调度与锁 | TaskQueue._run_pipelined → ThreadPoolExecutor → Engine.spawn/run | 队列全生命周期持有跨实例生产锁与电源租约；每视频独立 Run ID／状态／job lock；最多三个控制器 |
| Fish | execute_stage(4) → job_slot(4) → fish_tts | Fish 阶段单槽，单任务最多四段并发；身份含文字／模型／声音，缓存按 SHA 验证；pending 与成功 receipt 防重；不确定请求不重放 |
| 声音与时间 | stage 5 → process_voice → stage 6 bind_cards | 原 MP3 不改写；边缘静音处理、拼接和实际 atempo 时长建立统一时钟；新冻结语速 1.100–1.120，旧冻结范围／倍率保留；display_text 与 TTS 分离 |
| Remotion 交接 | stage 7/8 → rendering → io.run_streamed → Engine.on_render_confirmed → render_done Event | stage 8 输出 SHA 和 completed state 写入后才发 RENDER_OK；Event 允许启动下一条，Future 仍等待前条后处理；不是靠注释或预计时间交接 |
| GPU 与进度 | studio.gpu + rendering + Engine._render_owner | Auto／GPU Preferred／CPU Only、并发4/6/8上限、现有 CPU 回退和 owned child 终止保留；只有当前渲染者更新实际帧数，不让前条 QA 清掉后条进度 |
| QA、Save／Upload | stage 9 validate_final → stage 11 save_and_upload → retain_mp4 与 publish_finance | 完整视频解码、媒体／timing SHA 保留；Save 与 Upload 的两个 Future 并行并等待两者成功；上传 job_slot(11) 单槽，32 MiB 分块，固定源文件及已保存 session |
| 后台 Processing | App._processing_loop → Engine.finalize_processing → finalize_processing.finalize_run | 每轮只读核对已有 video ID；processing lock + per-run lock；频道、时长、Processing 和发布／预约状态通过后才完成；重启不重新上传 |
| 完成与停止 | cleanup_completed／App emergency／close → process registry → cache | 完成才删除 tts、public 及工作 MP4，保留 QA／状态／回执及 E 盘正式视频；紧急清空须确认、终止全部相关进程并取得生产／核对锁后才能删缓存和整个队列 |

Stage 8 交接、三控制器上限、单槽上传、Save／Upload 并行和后台 Processing **基线已具备**，本轮保留原模型。普通失败阻止尚未启动的后续任务，已启动任务收尾；紧急停止中断全部已启动任务。原稿、ZIP Schema、音频算法、视频卡片布局、科技感与写实感主题、E 盘输出、凭据格式及核心依赖版本均未改变。

## A. 审计结果与优先级

确认 **11 个生产行为／安全缺陷**（8 个 P0、3 个 P1），另有 1 个 TypeScript 静态检查错误、3 组过期／平台测试问题、6 份文档陈旧。确认删除 7 项无用代码／测试构造和 1 个重复 Workflow 语法检查步骤；整文件删除 0 个。性能改动单独列入 D，不计入安全缺陷数量。

| 编号 | 优先级 | 证据及最小处理 |
|---|---|---|
| 1 | P0 | ZIP 只检查文件、允许 Windows 路径别名及缓存 marker 冲突；现预检全部成员／目录、重名、非法字符和 link／junction，冷／暖缓存均检查，失败先于解压／替换 |
| 2 | P0 | descriptor 绝对路径或含父级但最终落回包内可以通过，与已有相对路径契约冲突；明确拒绝 |
| 3 | P1 | 原稿 Slide 数量相符但跳号／重复号仍可通过；检查从 1 连续编号，保持原文不修正 |
| 4 | P0 | Fish ProxyError 被当作确定未发送并重试、5xx 清 pending；只允许 ConnectTimeout 的有界重试，明确客户端拒绝才清标记；非有限音频时长拒绝并保留不确定证据 |
| 5 | P0 | YouTube insert 的 ProxyError 被当成未创建 session；保留 uncertain 状态，禁止自动再次 insert |
| 6 | P0 | malformed Range 被当 0、服务端偏移可回退或跳过未发送字节；校验 durable floor、媒体大小、单块单调范围，冲突停止而不创建新 session |
| 7 | P0 | 上传回执恢复直接完成 Stage 11，可能绕过失败的 E 盘 Save；确认回执后先补齐按 SHA 验证的保存，失败保留状态，不调用上传 |
| 8 | P0 | Processing 停止与晚启动有竞态，communicate 异常可丢进程引用，关闭可过早释放 GUI 锁；增加启动 latch、Job Object／finally 终止、终止失败保留 registry，等待监控退出后才关闭或清理 |
| 9 | P0 | 清理 runtime 后才发现 tasks 路径非法，且根 junction 未拒绝；先检查两根目录与两资源锁，再开始删除 |
| 10 | P1 | Engine 已完成／已清理任务返回 None，被真实流水线队列误判失败；返回已确认 result，禁止重播 |
| 11 | P1 | 紧急清空设置 processing_stop 后没有恢复监控，新任务可能永久停在转码中；成功清理后在 UI 线程启动新的只读监控；失败不解除 abort |

静态问题：`src/root.tsx` 的 metadata callback 参数隐式 any，补充已有 VideoJob 类型；生产 workflow 原本仅在预览分支执行类型检查，现所有白名单构建分支都检查，触发范围不扩大。

## B. 修改文件、理由与验证

| 文件 | 实际修改 | 验证 |
|---|---|---|
| scripts/extract_input_zip.py | Windows 成员／目录／缓存安全预检，拒绝别名、marker 冲突及不安全根 | 输入正反例、Unicode、冷／暖缓存回归 |
| scripts/pipeline/contract.py | 相对路径与原稿编号检查，复用同次背景 SHA | ZIP／正文／四段／snapshot、路径与跳号回归 |
| scripts/fish_tts.py | 请求异常分类、明确402响应、有限正时长 | Fish 缓存、ConnectTimeout、Proxy／读超时／5xx／音频异常 Mock |
| scripts/publish_finance.py | insert Proxy 安全分类、严格恢复和块确认偏移 | retry／diagnostics／Processing／偏移回归 |
| scripts/run_pipeline.py | 已上传回执先恢复 E 保存；新上传路径跳过无意义对账哈希 | 保存失败／成功均不重上传、既有恢复／Stage 8 测试 |
| studio/engine.py | Processing 启停／关闭／进程异常保护、确认结果返回、删除死 helper／env | 启动 latch、异常终止、registry、完成返回、handoff Mock |
| studio/cache.py | 两根路径统一预检、junction 拒绝 | 两资源锁、非法 tasks、保留先前 runtime、缓存回归 |
| studio/task_queue.py | 日志／帧通知不写队列，只有实际字段改变才写 | 单／多视频、失败阻断、交接、单槽；2000 通知 I/O 计数 |
| studio/app.py | 六区浅色布局、主要按钮顺序、增量刷新、停止／关闭线程配合、最近路径更新 | 无 display 的控件 Mock／线程顺序／主线程事件测试；原生视觉待验证 |
| studio/theme.py（新增） | 小型原生 ttk 主题、字体、DPI 请求、控件状态和尺寸缩放 | Python 语法；原生 Win10 DPI 待验证 |
| scripts/pipeline/concurrency.py | 删除无引用常量／依赖安装锁 helper | 全仓引用核查、既有锁／队列测试 |
| .env.example | 删除无调用 PIPELINE_INPUT_DIR | 配置／代码／打包／workflow 引用核查 |
| src/root.tsx | 仅补 calculateMetadata 参数类型 | 固定版本 tsc --noEmit；视频实现未改 |
| packaging/smoke_windows.py | 校准真实中文控件与前三按钮顺序断言 | 语法和实际 App 文案静态检查；原生 smoke 未执行 |
| .github/workflows/windows-studio.yml | 添加本轮回归、主／预览均类型检查、去掉重复 compileall | YAML／触发／打包白名单静态检查；未触发运行 |
| tests/test_v2_offline_audit.py（新增） | 18 个针对实际问题的回归，服务／原生 API Mock | 全部通过，包含细分错误及路径 subtests |
| tests/test_numeric_pronunciation_matrix.py | 删除8个调用已移除音量扩张 API 的测试；加强不确定 pending 断言，402 使用真实 HTTPError 类型 | 保留58个现行完整性／数值／标签／Fish 安全测试通过 |
| tests/test_v2_async_processing.py | Linux DPAPI fixture 使用明确 Mock，并断言调用 | 10项通过；不称原生 DPAPI 已通过 |
| README.md | 统一流水线、中文风格名称、操作顺序和发布边界 | 文档链接／代码对照 |
| docs/使用说明.md | 删除矛盾串行描述、重复编号和过时按钮，统一后台核对／停止 | 操作与代码对照、链接检查 |
| docs/V2_AUDIT_AND_TESTS.md | 原正式审计页更新架构、清单、证据和未验证边界 | 本轮日志与 Diff 对照 |
| docs/PIPELINE_STATIC_AUDIT_2026-10-09.md | 加历史快照说明和当前正式文档入口 | 保留溯源正文和引用 |
| docs/MULTICHANNEL_SCIENCE_PREVIEW.md | 统一科技感／写实感及实际卡片说明，移除旧发布控件指引 | 对照当前主题／video 源码，视频代码未改 |
| docs/MIGRATION_PROVENANCE.md | 区分生产／预览构建分支，更新本地流水线与审计基线 | workflow／bundle／build 白名单对照 |

## C. 实际删除与保留依据

没有删除生产模块、整文件、图片、字体、有效依赖或历史审计文件。以下删除前已核对生产调用、EXE 打包、Workflow、测试、文档和恢复用途：

| 删除项 | 可安全删除的原因 |
|---|---|
| Engine.newest() | GUI 手动 Resume 已移除，无调用；底层按明确任务状态恢复仍保留 |
| App.zip_var | 队列／多文件导入已替代，值未读写 |
| concurrency._LOCK_POLL_SECONDS 及未使用 time import | 现有锁实现不读取该常量，也不使用 time |
| concurrency.dependency_install_lock() | 完整包提供依赖；该 helper 在生产、字体恢复和打包路径均无调用，删除不改变已有执行路径 |
| Engine.environment 的 FINANCE_OUTPUT_DIR 赋值 | 无消费者，正式 E 盘路径由 output 模块硬性检查 |
| .env.example 的 PIPELINE_INPUT_DIR | 无消费者，输入由明确 ZIP／input-dir 提供 |
| VoiceMathFreshTests 的8个旧测试及专属 numpy import | 对应扩张／smoothstep API 已不存在；现行音频／暂停／语速／数值测试保留 |
| 预览分支专属重复 compileall 步骤 | 同一 workflow 前面已经执行涵盖 studio／scripts／tests 的检查 |

保留 `FinanceVideoStudio.v1` vault 服务、版本化旧 secrets、旧冻结速度、旧回执字段及共享锁目录兼容处理，它们仍被恢复／打包／测试使用。名称含旧版本不构成删除依据。没有找到可证明完全废弃的独立资源或整个 workflow；唯一现存 Windows 生产 workflow 保留。

## D. 性能审计

| 环节 | 当前实现 | 潜在瓶颈 | 修改建议／已实施 | 风险 | 是否值得实施 |
|---|---|---|---|---|---|
| ZIP 验证 | warm 解压核对原包、阶段间 snapshot 校验 | 对相同素材重复读 | 保留安全边界；仅复用同次背景两字段 SHA | 缓存跨阶段复用会漏掉改动 | 同次复用已实施，跨阶段不实施 |
| Stage 11 SHA | 基线在不存在回执时也先计算恢复 identity，随后正式上传再核验 | 每新视频多一次全 MP4 扫描 | 仅有待对账回执时计算恢复 identity | 必要媒体认证必须保留 | 已实施；减少一次无用途扫描，无实机耗时比例 |
| E 盘保存 | 基线已流式复制并计算目标 SHA，Save／Upload 两 Future 并行 | 磁盘／网络争抢 | 保留现有实现 | 更少认证或无条件复用目的文件会损坏一致性 | 不另改，相关 Mock 通过 |
| 队列 JSON | 基线日志／render_progress 每次 save＋queue 通知 | 高锁竞争、临时 JSON 和磁盘写 | 只在状态／标题／URL 实际变更时持久化 | 不能漏掉起止与成功回执 | 已实施；2000个日志／进度通知测试仅3次起止／状态保存 |
| GUI 队列表 | 基线每通知删除并重建全部行 | 全量重绘、选择／滚动丢失 | 稳定锁内快照、增量行更新、同轮合并 queue 通知 | Tk 操作必须在主线程 | 已实施；只改1行时只更新1行，30通知合并1次刷新 |
| GUI 日志／路径 | 基线逐行 insert、日志及重复URL累积 | 主线程工作和内存持续增加 | 单轮批量插入；最多200事件／12ms取事件；最近2000行、最新结果地址 | 窗口日志被截断，检查点不截断 | 已实施；Mock 验证合并与不累积地址 |
| Stage receipts | 原子 state 写入后才发交接 | 检查点同步写 | 保留 | 延迟写会提前触发收费制作 | 不实施异步化 |
| Fish 调度 | 单视频阶段单槽、最多4段 | 网络响应是主耗时 | 保留收费安全和并发上限 | 扩大并发／重试可能重复收费 | 不改 |
| Remotion | 现有4/6/8选择和CPU边界 | CPU／GPU／内存争抢 | 保留；待同素材 RTX3070 实测 | Linux／2核CI不能替代目标硬件 | 不改上限，不宣称提速 |
| 上传32MiB | 单槽、至多一块在提交 | 单块内存和网络 | 保留32MiB与恢复机制 | 更大块无硬件收益证据 | 不改 |
| 视频间并行 | Stage8持久化交接、最多3控制器 | 前条QA读盘与后条render争抢 | 保留已成熟模型 | 改资源调度扩大业务风险 | 不改；既有并行测试通过 |
| Processing | 后台30秒间隔、每轮只读查询 | 网络延迟／轮询 | 仅修复关闭及清空后的监控生命周期 | 不能把 pending 当完成 | 已修生命周期，不改间隔 |
| 最终清理 | 远端确认后删除中间媒体 | 大目录删除成本 | 保留后台和锁约束 | 提前删除会丢核对依据 | 不改时机 |

以上证据是代码路径、计数和 Mock 行为，**没有整条生产提速百分比**。现有并行 Save、32MiB 上传和流水线并非本轮新增。媒体／timing SHA、完整 QA、pending、回执及检查点没有为了速度被关闭。

## E. Windows GUI 精修

原生 Tk／ttk，没有新增 UI 框架或图片。暖灰白背景 #F7F7F5、白面板、#202124主字、#777777辅助字、#E8E8E5分隔；深色开始按钮、浅暗红危险按钮、灰色免费验证。六个区域为顶部状态、生产设置、主要操作、视频队列、实际渲染进度、运行日志。三个主要按钮从左至右严格按开始 → 紧急清空 → 免费验证；导入／删除／移动等归入次级工具栏。

字体优先兼容中文的 Microsoft YaHei UI，并使用 Segoe UI 标题；字号23／14／11／10，基于8px的间距与DPI缩放。表格与日志有滚动条，状态低饱和配色，Hover／Focus／Disabled统一；无新增渐变、阴影或装饰动画。选择框显示 **科技感／写实感**，内部兼容标识 `style1/style2` 与视频主题不变。

二次确认仍完整说明紧急清空后果。耗时终止／线程等待／清理在后台，Tk 控件只由 tick 处理事件；关闭待后台监控完全退出后释放 GUI 锁。原生窗口与DPI视觉尚未执行，不能将源码／Mock当作Win10截图验收。

## F. 测试结果与未执行项

基线8个受影响模块共151项：1失败、9错误。8个错误来自已删除扩张音频API的陈旧测试，1个错误为Linux执行Windows DPAPI fixture；失败为陈旧断言要求 RuntimeError 清 pending，与已有安全行为相反。此轮删除无效API测试，并加强真实收费不确定状态保护；没有降低现行防重断言。

最终选择14个相关模块，socket.connect／connect_ex／create_connection全部封禁，真实 API 环境变量清除：**191项，其中190通过、1明确跳过，0失败、0错误**。18个本轮回归均通过。跳过的是 `test_voice_parallel` 中真实 FFmpeg 音频等价测试，避免本轮原生媒体产物；其排序、失败传播、冻结速度测试已通过。

| 模块 | 项数 | 本轮结果 |
|---|---:|---|
| test_v2.py | 14 | 通过：契约、1/5/30队列、排序、超限、冻结、旧速度、失败、排期 |
| test_v2_async_processing.py | 10 | 通过：保存／上传异常、后台核对、重启、媒体身份等；DPAPI为Mock |
| test_v2_cache_regression.py | 5 | 通过：缓存／输出／停止安全 |
| test_render_handoff_pipeline.py | 5 | 通过：Stage8交接、上传期间下一制作、上传单槽、失败阻断、三控制器上限和共享abort |
| test_direct_production.py | 20 | 通过：媒体／上传身份、恢复、已有音频处理与进度输出保护 |
| test_youtube_preflight_retry.py | 12 | 通过：收费前验证和安全重试 |
| test_youtube_upload_diagnostics.py | 19 | 通过：session／回执／诊断，不含真实上传 |
| test_numeric_pronunciation_matrix.py | 58 | 通过：文本、等值数字、标签和Fish安全 |
| test_v2_offline_audit.py | 18 | 通过：本轮具体缺陷、进程／锁／GUI与I/O计数 |
| test_youtube_processing.py | 12 | 通过：已有视频只读核对、状态／权限／大小与时长 |
| test_runtime_credentials.py | 4 | 通过：stdin冻结凭据替换旧继承环境，不含真实凭据 |
| test_final_media.py | 4 | 通过：完整解码必要性和QA绑定，解码为Mock |
| test_caption_card_light_voice.py | 6 | 通过：现有字幕／卡片／音量行为保护 |
| test_voice_parallel.py | 4 | 3通过、1原生FFmpeg测试跳过 |

静态验证包括全部 Python AST／compileall、固定版本 TypeScript `tsc --noEmit`、本地 import／删除引用、YAML 触发配置／打包白名单、文档链接及 `git diff --check`。仅安装少量临时测试／类型依赖，未修改 requirements、package.json、package-lock 或核心版本。

**未执行**：真实 Fish、YouTube上传／Processing查询、Image Generation、GitHub Actions、EXE构建、视频／Chromium／FFmpeg生成、完整未受影响测试套件。现有 production workflow 并不自动执行 packaging/smoke_windows.py；它仍是需另行授权执行的原生工具，本轮只更新断言。过去文档记载的194项及4/6/8实渲时长属于旧轮次，未在本轮复现，不能作为此次通过证据。

**Windows 10／RTX3070待验证**：100%／125%／150% DPI和常见窗口尺寸下的三个主按钮、中文字体／下拉框／弹窗／滚动；真实进程树／Job Object／电源保持／跨实例锁；Credential Manager／DPAPI；E盘及junction；NVENC失败回退、4/6/8同素材资源占用；实际声音边界、HOOK／字幕／最后卡片与媒体QA。不能以Linux Mock替代。

## G. 剩余风险与外部 Skills

- 不确定 Fish、insert 或服务器偏移冲突会更保守地停止，必须人工核对外部结果；本轮没有自动猜测成功、重放收费或创建新session。
- 用户确认的紧急清空会删除未完成任务的防重资料，重做仍可能再次收费／重复视频；原确认明确保留该提示。磁盘权限或文件占用也可能导致部分删除失败，abort不自动解除。
- 旧任务继续引用已冻结 runtime，不自动获得本轮新安全补丁；不要通过删除待对账回执强行迁移。后台只读Processing也使用对应冻结版本。
- 远端服务、过期 session、令牌／权限、预约时间已过去、原始输入或工作媒体损坏都可能需要核对，不能用推测性重试修复。
- GUI及原生API本轮没有实机验收；DPI切换、嵌套Job Object和系统电源策略仍需Windows验证。未构建，因此此前下载的EXE没有本轮变化。
- 仓库基线81个文件中没有 AGENTS.md、SKILL.md 或项目 Skill 目录。Work 项目外部 Skills 本轮不可访问，**未检查／未清理**。需要其维护者同步：中文科技感／写实感显示、V2连续Scene和四段契约、相对及Windows安全素材路径、无自动重写／Metadata补齐、1.100–1.120新语速及旧冻结保留、Stage8交接／三控制器／单上传、后台只读Processing、排期默认Unlisted、当前三个主按钮及紧急清空风险。本轮未宣称这些外部文件已更新。

## H. Git交付与合并建议

基线SHA和独立分支记录在本文开头；本轮共24个变更文件，完整逐文件清单见B及PR Diff。提交信息包含 `[skip ci]`；现有workflow只监听main／预览push和手动触发，独立审计分支及PR不触发该构建。没有移动main、改变默认分支或执行workflow_dispatch。

提供草稿PR供审查，最终commit与PR链接由交付消息记录，避免在提交内形成自引用SHA。建议先审查P0边界，再完成Win10原生GUI／停止／锁／凭据及目标硬件验收；资源限制解除且用户明确批准后再合并与另行安排构建。本轮不自动合并。
