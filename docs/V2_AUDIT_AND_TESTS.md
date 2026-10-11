# V2 架构审计及验证边界

## 生产模块取舍

| 部分 | V2 处理 | 原因 |
|---|---|---|
| desktop profiles / Credential Manager / DPAPI | 保留 | 复用 V1 安全授权，冻结任务凭据 |
| 旧 Work 模型请求/响应、规划适配器、语义审核 | 删除 | ZIP 已提供最终文字与四段 Manifest |
| 自动角色猜测、Metadata 补全 | 删除 | 明确 finance_input.json 契约，缺失直接报错 |
| 旧云端 controller / concurrency wrapper / CPU credits | 删除 | 本地只执行一条视频；保留任务与生产互斥锁 |
| Fish 请求、成功 receipt、pending 标记、四段并发 | 保留 | 防止不确定结果重复收费 |
| 音频清理及固定语速 | 保留并调整范围 | 新视频 1.100–1.120，旧已冻结倍率保持不变 |
| 四卡绑定、Remotion 1080p、字体、NVENC | 保留 | V1 核心生产已由用户实测成功 |
| 最终完整媒体 QA / SHA256 | 保留 | 上传绑定确切视频和 timing 字节 |
| direct YouTube resumable upload / Channel ID | 保留 | 上传重试查询原 session，避免重复上传 |
| Processing 与可见性 gate | 保留 | 确认转码和原定公开状态后完成任务 |
| 旧历史文档和淘汰 controller 测试 | 删除并换为 V2 文档/测试 | 不保留互相矛盾的生产规则 |

## 本地新增机制

本地原子 JSON 队列与任务快照，不使用云服务。开始某条任务时冻结所选账号、声音、频道、GPU、并发和公开配置。已完成任务仍通过底层回执防重机制避免再次执行；桌面端移除手动恢复入口和专属重试逻辑。普通明确失败和不确定的 Fish、upload 或 Processing 请求均停止后续队列；不确定请求保留资料待核对。单程序实例锁及跨 controller 生产锁限制为一条生产。

E 盘最终副本必须与 QA SHA256 相同。完成后可删除临时音频/public 文件及工作 MP4，保留原输入、最终 E 盘视频、QA、状态及上传回执。尚未完成任务保留核对资料，不提供 GUI 手动恢复。

## 测试区分

离线 tests/test_v2.py 覆盖输入、标签/数值安全、四段映射、1/5/30 队列、超限、排序/删除、配置冻结、旧速度、中断任务待对账、失败停止队列、批量排期／默认 Unlisted 和已完成不重播。保留原独立读音、媒体 QA、凭据、音频清理、YouTube 重试/诊断测试。

Windows CI：原生依赖安装、所有离线契约测试、PyInstaller 完整包、EXE 真实可见窗口、批量队列 GUI 检查，以及分发包内 Python/Node/Chromium/FFmpeg/中文字体的合成素材 Remotion Smoke Test。

尚无 Windows 10 实机环境；不宣称 Windows 10 实测。无真实 Fish / YouTube 凭据；不执行付费配音或真实上传。无 RTX 3070；NVENC 优先及回退可用 Mock 验证，但没有实机基准。ANGLE 保持默认关闭，不宣称图形加速提速。8 并发是用户指定机器的初始值，需同素材 4/6/8 对比后确定最优。

## 已取得的实际验证证据

2026-10-09 本地离线测试 194 项全部通过。Linux 环境真实合成素材 1080p H.264/AAC Remotion 渲染：4 并发 31.389 秒，6 并发 21.454 秒，8 并发 19.388 秒，三次完整媒体 QA 均通过。4 并发包含首次构建缓存开销，因此不以此断言速度比例，也不将其当作用户主机的基准。

Windows CI 已证实原生 EXE 可见启动、1/5/30 队列以及超过上限提示。CI 构建机仅 2 核，Remotion 会明确拒绝 4/6/8；最终包内媒体 Smoke Test 使用 1/2 并发，不伪造 Windows 上的 8 并发实测。Windows 10、RTX 3070 及真实 Fish/YouTube 验证仍需用户实机进行。
