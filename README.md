# Finance Video Studio V2

Windows 10 / Windows 11 x64 本地 Finance Long-only 视频批量制作工具。基于成功 V1 提交 `689c435c7787211c12869c146809cc5ae56380e3`；唯一生产与构建分支为 `main`，旧开发分支已删除。

流程：最终 ZIP 验证 → 预制四段 Fish Manifest → 配音缓存 → 清理与固定随机语速 → 四卡绑定 → Remotion → 完整媒体 QA → E 盘 MP4 → 直接 YouTube resumable 上传 → Processing 和可见性确认 → 下一条。

没有模型规划、模型 fallback、内容重写、Metadata 补充或云端 CPU credits。队列最多 30 条，顺序执行，原任务恢复安全机制保留。凭据沿用 Windows Credential Manager，upload session 使用 DPAPI。

- [中文使用说明](docs/使用说明.md)
- [V2 ZIP 制作契约](docs/V2_ZIP_SCHEMA.md)
- [架构审计与测试状态](docs/V2_AUDIT_AND_TESTS.md)

`main` 正式版界面风格选项为 **科技感**（内部 `style1`，Finance/AI 深色科技卡片）与 **写实感**（内部 `style2`，浅色研究卡片）；仅 Visual Cards 皮肤改变，不生成新背景或论文，ZIP 格式不变。为精简桌面端，已删除单任务预约修改、本地 MP4 打开及 YouTube 页面打开三个按钮及其处理方法。新增「紧急停止并清空缓存」（当前进程终止后所有队列任务从头重做，可能重新收费/重复上传）与「清空本地 MP4」（只在空闲状态可用，只清理 `E:\\FinanceVideo` 内的 `.mp4`）。此前静态审查见 [静态审查记录](docs/PIPELINE_STATIC_AUDIT_2026-10-09.md)。

