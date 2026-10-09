# Finance Pipeline 审计与测试重建

审计日期：2026-10-09 UTC（多伦多 10 月 8 日晚）。两个生产分支独立维护，无合并、无强制更新。

审计输入 HEAD：`main` = `1f6f95b6d0fa7d24c1b8a0af7006d9595a8362a9`；`remotion-video-pipeline` = `93d44bf60915177a6ff89df81dad56814db85e4e`。

## 结论

可继续日常生产。最有价值的修复是冷安装依赖时的真实死锁，以及恢复上传会话时的重试预算叠乘。已保留全部视频、口播、Fish 标签、四卡、音频速度、编码和最终 QA 契约。

没有生产运行日志或真实素材计时样本。本次只测离线正确性和确定的重试/等待行为，不能据此声称真实渲染变快、上传成功率提高了某个百分比。

## 优化清单

| 优先级 | 位置 / 函数 | 原行为、证据与影响 | 实施 / 收益 | 风险与决定 |
|---|---|---|---|---|
| P0 | `scripts/pipeline/concurrent_runner.py::install` → `run_pipeline._ensure_remotion_dependencies` | 外层获取 `dependency-install.lock` 后调用内部再次获取同一路径的 `flock`；补齐冷安装 fixture 后，两分支测试均卡在该路径，需终止进程 | 删除重复包装，保留内部锁及双重 ready 检查；修复无限等待 | 低风险；没有取消共享安装互斥。子进程超时测试防止复发 |
| P0 | 同上 | 外层只检查 CLI 存在，跳过内部对 `remotion`、`@remotion/cli` 版本的检查；旧 CLI 可掩盖版本未升级 | 使用原有完整版本检查，缺失/旧版本修复一次，暖路径不安装 | 低风险；不调整 Remotion 版本或渲染参数 |
| P0 | `scripts/publish_finance.py::_upload_direct_to_youtube` | 首次检查未来时间，但 401 刷新/503 backoff 后的后续 `videos.insert` 不再检查；时间过期可能被提交 | 每次新建会话之前检查冻结时间；已有会话、已有视频仍原样恢复 | 低风险；既不推迟时间，也不改为立即公开。过期且尚未创建会话的任务保留并停止 |
| P0 | `scripts/run_pipeline.py::_recover_saved_upload` | 已确认但缩略图未完成时，先返回再检查 run/media identity；错误 run 的证据不能立即被识别 | 先核验 identity，再决定是否只重试缩略图；删除后面的重复核验 | 低风险；不降低 thumbnail 门槛，不接受缺少 identity 的旧证据 |
| P0 | `scripts/pipeline/display.py::_normalize_display_text` | `30来万人民币` 在数量规则中被变成 `30来10000人民币`；main 基线有失败，另一分支同样存在 | 在数量转换入口保护“多/余/来”近似量前缀 | 低风险；只修正错误字幕显示，不修改原稿、Fish 或卡片 |
| P1 | `scripts/publish_finance.py::_put_resumable_video` → `_query_resumable_offset` → `_preflight_request` | 持续 HTTP 503 下，外层 5 次乘内层 5 次；离线重放旧代码实测 25 次查询、90 秒计划 backoff | 删除外层会话探测 retry；内层仍保留 5 次。修复后 5 次查询、15 秒计划 backoff | 低风险；耗尽后保留 session、MP4、checkpoint，下一次仍查同一会话。没有创建新视频 |
| P1 | Long+Short `scripts/cleanup_completed_job.py::cleanup` | Long gate pending 会在探测 Short 前退出；两条视频分别拥有 120 秒轮询预算，可能连续等待 | 两条 ID 均核验，共享 120 秒轮询预算；即使预算耗尽，第二条仍进行一次只读探测；明确失败优先于 pending | 低风险；两条都完成才清理，不绕过任何媒体检查。OAuth/HTTP 在途耗时可能额外超过轮询预算，120 秒不是整个函数严格 wall-clock 上限 |
| P1 | `.github/workflows/finance-youtube-regressions.yml` | 原 CI 只在部分 PR 路径触发，并且只跑 `test_youtube*.py`；Controller、排期、Fish、视觉及其他生产路径变更可漏检 | 两生产分支 push/PR 均可触发完整网络禁用离线套件；安装全部 Python 测试依赖 | 低风险；无 Node 安装、无媒体生产、无 Fish/YouTube 操作；新增检查耗时仅报告本地实测 |
| P2 | Long+Short `scripts/publish_finance.py` | hosted publisher 的旧响应验证、发送函数和常量已无任何生产调用，只被历史测试引用 | 删除未使用实现及对应历史测试；有效契约迁移至直接 YouTube 上传、rollback 和严格 receipt 测试 | 低风险；当前 checkpoint 没有引用这些函数的可恢复执行路径，现有 direct session/receipt 格式不变 |
| P2 | `skills/finance-remotion-video/SKILL.md`、README | 文档同时出现三次/五次预算、过去时间可立即公开，以及仅 ID 就清理等过时描述 | 与已存在或本轮修复的生产机制对齐 | 文档变更不修改输入、不增加模型交接或审批 |

收益数据是离线故障重放结果，75 秒为移除的计划 backoff，不能视作平均每条视频节省时间。无故障正常上传路径没有新增等待。

## 各阶段审计

| 阶段 | 生产路径 / 当前机制 | 审计结论 |
|---|---|---|
| ZIP | `extract_input_zip.extract`：完整 ZIP SHA、输入身份目录、抽取锁、CRC 解压、安全成员检查、2 GiB/500 文件限额、成功 marker | 同一 ZIP 不重复解压；保留。marker 后缺失文件由 discovery/resume 拦截。incoming 是共享源输入，不能随单个 job 随意删除 |
| Preflight | `preflight.inspect/remote_branch_status`：新任务验证生产 HEAD；依赖延迟到需要的 stage | 保留远端核验；入口单独 preflight 再 execute 会有两次最多 12 秒的远端核验，但中间分支可能更新，不缓存过时 HEAD |
| Input | `pipeline.io.discover`、`run_pipeline._validate_resume_input_snapshot`：识别原稿/图片/卡片/metadata/Hook/Short，建立 hash；resume 使用已保存映射 | 不重新扫描 ZIP，不重新生成素材。逐文件复核有 I/O 成本但保护源内容一致性，未用 mtime 替代 SHA |
| Manifest | `stages.manifest/handoff`：四段 Fish beat、原稿完整性、标签顺序、冻结 metadata、卡片语义检查 | 新任务一个模型交接；旧任务保留旧的分开 review fallback，以免破坏 resume。标题剥离和原稿完整性测试保留 |
| Manifest validation | `stages._ensure_manifest_validation`、`validate_manifest.main` | exact manifest SHA 相同且成功才复用。Fish 再核对 receipt 是付费/外发前必要门槛，不删除 |
| Fish | `fish_tts.main/generate_segment`：每 job 最多 4 segment；同一共享锁目录仅 1 job；identity+音频 SHA 缓存；pending 保护不确定请求 | 5 次仅针对明确 pre-connect 的 ConnectTimeout/ProxyError，最长 connect/read 30/600 秒；保留。普通 ConnectionError/DNS 可能缺少足够证据，不能一概重试 POST。成功分段在中断后复用 |
| Voice | `process_voice.clean_segments/resolve_voice_speed/main`：独立 FFmpeg 最多 4 workers、按原顺序聚合、每视频随机固定 1.080–1.110 | 已并行，保留滤波、音量和一次 atempo；失败可重跑此阶段，但不重做 Fish。没有改变音频质量 |
| Timing/Card | `stages.bind_visual_cards`、`visual_cards.bind_cards` | 已确定性实现，4 beats ↔ 4 cards；字号/geometry/overflow/源值校验保留，无模型或付费调用 |
| Render preparation | `rendering.prepare_remotion` | 执行小 JSON/hash 检查，生成 props；背景复制用于独立 job 渲染，保留，不改成易受源删除影响的 symlink |
| Remotion | `rendering.render`、`concurrency.render_slot` | 4 共享 CPU credits，2 credits/任务，固定 concurrency=2；同沙盒最多两渲染。修复依赖锁；7200 秒渲染 timeout、300 秒 browser/font recovery 未盲目缩短。保留窄范围网络接口兼容 fallback |
| QA | `validate_final`、`stages.execute_stage(9)`、`publish_finance.validate_before_upload` | 保留完整视频 decode、音轨、语音窗口、duration、分辨率、same media/timing receipt；上传复用成功 QA，不重复整套 decode。完整离线 QA 契约测试通过 |
| Metadata | `stages.metadata/frozen_metadata` | 在 Fish 前冻结，后面只写出；原稿和现有标题描述不重写，不引入模型阶段 |
| Long 上传 | `stages.execute_stage(11)`、`publish_finance` | 同共享目录 1 upload slot；8 MiB chunks；5 次 initiation、5 次 read-only preflight、5 次 thumbnail；chunk read timeout 900 秒，上传 subprocess 5400 秒。修复 nested probe 和 retry schedule；其他 timeout 保留 |
| Short | `pipeline.short.prepare/materialize/build`、`stages.short_images/short_render/execute_stage(15)` | 单独三图、固定 runtime/blob pin、BGM、10.5 秒 1080×1920 H.264/AAC/30fps 校验；直接使用同 OAuth/session 上传实现；stage 13 与 Long 共用 render credits。没有把 Short 替换成 Long-only |
| Processing | `youtube_processing.check_processing_once`、`processing_gate.require_processing_complete` | 已区分上传确认与 Processing 完成；positive duration、同源 duration/可用 file size 才通过。fileDetails 403 有一次只读降级，保留。失败/一小时零秒/两小时无 duration 不清理。不以 ID 或 0 秒占位视频报成功 |
| Cleanup | `cleanup_completed_job.completion_status/cleanup` | exact upload identity、必要 thumbnail 和全部 Processing 均成功后，先写小 receipt，再删 job/public；upload_events 留存。pending/failed/stalled 留媒体。新的双视频预算和独立探测只在 Long+Short 分支使用 |
| Final report | `run_pipeline.emit_terminal_summary/main` | 成功摘要使用终态 receipt；pending 不生成 receipt。排期是请求的计划，不代表观察到 public。两视频各有独立 Processing 记录；真实 public 状态需单独只读核验 |

## Work 中断和权限

同一沙盒/保留目录中，成功 stage 的 outputs SHA、Fish segment receipt、upload URL/ID、thumbnail 状态、processing snapshot、冻结 publish_at 支持同 run 恢复。新测试实际经过 controller，验证中断在 QA 前不会再做 Fish/Voice/Render，上传中断只查询原会话，Processing pending 后只核验和清理。

不可自动重试的情况：Fish POST 响应不确定；`videos.insert` POST 响应不确定且没有 session URL；会话 404/410；缺少可信旧上传身份。它们需要实际结果对账，盲目重试会重复收费或创建视频。401 token refresh、明确拒绝的 transient initiation、thumbnail retry 已有代码恢复。

平台强制网络/OAuth/授权 challenge 无法由仓库取消。代码的 `AUTO_CONTINUE` 只描述运行策略，不等于绕过平台授权。Work 会话退出和沙盒整体被销毁是不同故障；若 job、原始输入和 session 状态目录全被平台删除，当前代码不能恢复它们。没有新增云队列、对象存储、全局跨沙盒锁或审批体系。

进程退出会释放 `flock`；不同 run 不争整条流水线锁。相同仓库的本机 clones/worktrees 共用资源目录；不同 Work 沙盒文件系统独立，锁不会跨沙盒限制 Fish/上传吞吐。

中断发生在媒体文件写完、stage checkpoint 尚未保存的极小窗口，Render/Voice 仍可能需要重做；仅凭存在的 MP4 无法认定完整，不添加猜测式自动采用。终态 receipt 在清理前保存，保护视频 ID；极端部分目录删除仍可能需要手动清理，但不能重新上传。

## 排期边界

`--publish-after` 在创建 checkpoint 时转成绝对 UTC；有 `--publish-requested-at` 时以用户消息时间为锚点。缺少锚点的 fallback 会明确发出事件。resume 不重新计算延迟，两视频使用同一个冻结值；已开始上传后不能新增排期。时区偏移和输入时区缺失、过去的 absolute 时间、冲突旗标均有测试。

时间已经过去且没有创建会话时，Uploader 拒绝新 `videos.insert`，不推迟、不立即公开。已创建的 session/已上传的 ID 可继续处理/缩略图恢复；平台可能已经按原计划公开它们，代码无法保证旧排期中的 Long 会等待 Short。因此共同 publish_at 保留，并不代表两条视频同时完成上传/转码，也不代表实际同时公开。

## 测试重建与覆盖迁移

入口：`python scripts/test_offline.py`。完整 unittest discovery，在当前测试进程禁用 network sockets；外部 HTTP 与媒体引擎使用离线 fixtures。子进程用本地 fixture Git 仓库，依赖安装路径使用 fake installer，不调用真实 Fish/YouTube。

保留有效的数值、TTS、Fish 标签、卡片、QA、锁及身份约束测试，未逐一换成无意义的新测试。更新过时 schema、五次预算、thumbnail 证据、源 SHA、`display_text` 参数和依赖版本 fixture。删除仅验证被 Mock 函数自身调用的测试，将正常运行和失败恢复迁移到真实 controller/stage 路径。

| 有效契约 | 当前覆盖 |
|---|---|
| 正常 ZIP→handoff→manifest→Fish→Voice→Card→Render→QA→upload→Processing→cleanup | `test_controller_lifecycle`，两个分支分别执行；不 Mock controller 或整个 `execute_stage` 的结果 |
| 每 Stage 失败/恢复 | 上述模块动态生成 main 12 项 / Long+Short 16 项 stage failure 测试；先失败再 resume，断言较早完成阶段不重跑 |
| Work 中断后的昂贵阶段缓存 | `test_work_exit_after_render_keeps_expensive_completed_stages`，SystemExit 后检查 running/completed checkpoint，随后恢复 |
| Fish 部分成功缓存、失败/不确定结果 | lifecycle 部分成功失败；`test_numeric_pronunciation_matrix`、`test_direct_production`、`test_production_audit_smoke` |
| Voice 顺序、语速固定、滤波契约 | `test_voice_parallel`、`test_pipeline_concurrency`、`test_pipeline_optimization` |
| Render 恢复、依赖锁不死锁、旧版本不被 CLI 隐藏 | lifecycle Stage 8；`test_audit_recovery` 的有界子进程 cold install 和 stale version 测试 |
| 上传断连/session 查询/分块/不重复创建/404/410/401/thumbnail | lifecycle、`test_direct_production`、`test_youtube_upload_diagnostics`、`test_youtube_preflight_retry`、`test_publish_recovery_matrix` |
| Processing pending/failed/completed/0 秒、duration/file size、独立 ID | lifecycle、`test_youtube_processing`、`test_youtube_processing_gate`；双视频共享 fake-clock deadline、Short failure 优先测试 |
| 并发、job/依赖/Fish/render/upload 锁 | `test_pipeline_concurrency`、`test_youtube_upload_slot`；实际文件锁与线程执行 |
| 排期、时区、冻结、resume、过期 retry | `test_publish_schedule`、`test_audit_recovery`、lifecycle 共同排期测试 |
| 终态报告、receipt、清理/no replay | lifecycle terminal CLI resume、`test_publish_schedule`、`test_batch_helpers`、`test_production_audit_smoke` |
| Short 原 pinned contract、artifact 和素材不可替换 | Long+Short `test_short_materialization`、`test_pipeline`、lifecycle Stage 12–15 |
| 原稿/标签/数值不改、标题剥离、四卡视觉契约、全 decode QA | 保留 `test_tts_normalization`、各数字/英文/链接/TTS 模块、`test_visual_cards`、`test_semantic_card_review`、`test_final_media` 等 |

历史迁移：旧 batch cleanup 的“保留 checkpoint/MP4”断言替换为当前 processing-gated 整个 job 删除；旧 Long-only lifecycle、被跳过的 dual terminal fixture 和 mock-only 恢复测试由共享 lifecycle 接替；旧 hosted Publisher 的安全连接重试、ambiguous outcome、marker/identity 检查由 direct uploader 的真实发送路径接替。不是删除失败来制造成功；有效断言已迁移到当前生产路径。

结果（本轮最终源代码，Python 3.12.14；本地）：

| 分支 | 基线 | 完整网络禁用离线测试 | 耗时 |
|---|---|---|---|
| main | 398 total：375 passed / 7 failed / 16 errors / 0 skipped | 421 total：421 passed / 0 failed / 0 skipped | 3.621 秒 |
| remotion-video-pipeline | 421 total：402 passed / 5 failed / 13 errors / 1 skipped | 450 total：450 passed / 0 failed / 0 skipped | 4.021 秒 |

基线中的 `test_batch_helpers` import 失败按 unittest 一个 error 计数，不能把其未导入的测试算成 passed。初次缺 requests 的环境失败已通过安装项目 Python 依赖解决；这里的基线统计是在依赖齐全后的真实结果。冷安装死锁由完善 fixture 后实际触发，不能归类为测试错误。

离线覆盖验证 Controller/协议行为，不证明真实 Fish、Remotion/FFmpeg 渲染速度、在线 OAuth 可用性或真实 YouTube 成功率。实际字体画面/全片质量没有重新渲染评测；本轮没有更改渲染质量参数、React 视觉或音频生产滤波。

## 暂不实施与后续优先级

| 优先级 | 位置 | 原因 / 后续证据需求 |
|---|---|---|
| P3：优先测量 | `pipeline.io.digest`、resume/receipt/QA 多次 hash | 可能重复读大 MP4；不同读取发生在不同安全边界。没有 I/O profile，不能用 mtime cache 换掉 exact bytes 验证；有生产 hash 耗时再考虑单次调用复用 |
| P3：优先测量 | `rendering.render`、Voice decode、Final QA | 真正媒体引擎耗时可能最大，但无生产日志/素材，没有提高 concurrency 或取消全 decode；先采样 stage elapsed/CPU/RAM 再调整 |
| P3 | `concurrent_runner.execute` 的 Long→Short 顺序 | 跨 job 已并行，job 内 Short 可理论上提前，但改 stage graph 和独立失败聚合会影响旧 checkpoint。暂不为了小幅缩短短片时间重构 |
| P3 | Fish `generate_segment`、Uploader 的网络错误归类 | 明确 pre-connect 错误可重试；普通 DNS/ConnectionError 需要嵌套异常证据才能安全识别，未把整个 ConnectionError 当“没发送” |
| P3 / 平台 | Work、OAuth、网络授权、跨沙盒锁、完整沙盒丢失 | 仓库不能取消平台审批或协调彼此隔离沙盒；没有引入外部持久队列/云协调 |
| P3 | `work/incoming` 与 upload_events | 共享源输入不能随单 job 删除；事件用于诊断。需要明确的保留策略和使用中引用信息再统一 GC，不能增加误删风险 |
| P3 / 维护 | Short pinned GitHub artifact | 只读核验 artifact `10471676490` 当前未过期，digest 与 lock 匹配；54,576,462 bytes，2026-12-15T22:20:44Z 到期。需要在到期前维护 artifact；本轮不改变素材、BGM 或 pin |
| P3 | `processing_gate` | token refresh/channel verification 和单次 HTTP 时限可能超过“轮询预算”；没有盲目缩短 OAuth timeout。若生产日志表明等待显著，做全函数 deadline 设计而不是声称现在严格 120 秒完成 |

## 日常生产评价

Long-only：冷安装卡死已修复，完整离线合同通过；同 run 文件仍在时恢复稳定，可继续生产。

Long+Short：独立媒体/上传/Processing 合同通过，解决了 Long pending 阻断 Short 核验；仍依赖 pinned Short artifact，外部依赖略多，可继续生产并留意 artifact 到期。

执行效率：已减少故障路径重复会话查询和双视频轮询等待；正常渲染/媒体处理速度没有实测，不提供百分比。

上传风险：已有会话/视频优先恢复，严格拒绝 ambiguous insert 和 410 的盲目重建；网络/OAuth/YouTube 服务风险仍存在，不能把离线通过当成功率保证。

提交采用分支 HEAD 检查和 `expected_sha`，`force=false`；不覆盖其他任务变更。完整离线命令可在每个生产分支重复执行。GitHub 最终 commit SHA 见本次交付消息和提交历史。
