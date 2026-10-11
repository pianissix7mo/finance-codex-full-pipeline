# Finance Video Studio V2

Windows 10 / Windows 11 x64 本地 Finance Long-only 视频批量制作工具。基于成功 V1 提交 `689c435c7787211c12869c146809cc5ae56380e3`；唯一生产与构建分支为 `main`，旧开发分支已删除。

流程：最终 ZIP 验证 → 预制四段 Fish Manifest → 配音缓存 → 清理与固定随机语速 → 四卡绑定 → Remotion → **渲染完成即启动下一条 ZIP 的 Fish/制作**；上一条仍在后台执行媒体 QA → E 盘保存与 YouTube resumable 上传并行 → YouTube Processing 独立只读核对，确认后清理。三个视频控制器的并发上限、单次一条 YouTube 上传、每任务单独状态及中断安全检查均保留。

没有模型规划、模型 fallback、内容重写、Metadata 补充或云端 CPU credits。队列最多 30 条，顺序执行，保留底层防重复上传／扣费检查点，不再提供 GUI 手动恢复。凭据沿用 Windows Credential Manager，upload session 使用 DPAPI。

- [中文使用说明](docs/使用说明.md)
- [V2 ZIP 制作契约](docs/V2_ZIP_SCHEMA.md)
- [架构审计与测试状态](docs/V2_AUDIT_AND_TESTS.md)

`main` 正式版界面风格选项为 **科技感**（内部 `style1`，Finance/AI 深色科技卡片）与 **写实感**（内部 `style2`，浅色研究卡片）；仅 Visual Cards 皮肤改变，不生成新背景或论文，ZIP 格式不变。为精简桌面端，已删除单任务预约修改、本地 MP4 打开、YouTube 页面打开和「恢复所选任务」按钮及其专属处理方法。Publish Mode 已替换为靠左的「视觉风格」；未排期的 ZIP 默认 Unlisted，确认应用批量排期后改为 Scheduled，原单任务日期时间控件也已删除。科技感卡片渐变底色现改为深蓝灰色，避免浅色背景透过卡片导致白字失去对比（保留四色强调及动态柔光）；YouTube resumable 上传块由 8 MiB 调整为 32 MiB，维持现有上传回执和恢复安全机制。新增唯一的「紧急停止并清空全部」（进程结束后一次删除运行缓存与整个任务队列；下次需要重新导入 ZIP，若中断上传可能重新收费/重复上传）以及单独的「清空本地 MP4」（仅空闲时可用，只清理 `E:\\FinanceVideo` 内的 `.mp4`）。此前静态审查见 [静态审查记录](docs/PIPELINE_STATIC_AUDIT_2026-10-09.md)。

