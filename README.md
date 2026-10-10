# Finance Video Studio V2

Windows 10 / Windows 11 x64 本地 Finance Long-only 视频批量制作工具。基于成功 V1 提交 `689c435c7787211c12869c146809cc5ae56380e3`；唯一生产与构建分支为 `main`，旧开发分支已删除。

流程：最终 ZIP 验证 → 预制四段 Fish Manifest → 配音缓存 → 清理与固定随机语速 → 四卡绑定 → Remotion → 完整媒体 QA → E 盘 MP4 → 直接 YouTube resumable 上传 → Processing 和可见性确认 → 下一条。

没有模型规划、模型 fallback、内容重写、Metadata 补充或云端 CPU credits。队列最多 30 条，顺序执行，原任务恢复安全机制保留。凭据沿用 Windows Credential Manager，upload session 使用 DPAPI。

- [中文使用说明](docs/使用说明.md)
- [V2 ZIP 制作契约](docs/V2_ZIP_SCHEMA.md)
- [架构审计与测试状态](docs/V2_AUDIT_AND_TESTS.md)

正式版仍只在 `main` 构建；实验分支 `feature/multichannel-science-themes-20261010` 可单独构建 `FinanceVideoStudio-Windows-x64-SCIENCE-PREVIEW`，不影响正式版本。预览版 ZIP 格式不变，桌面端在 Publish Mode 同行选择 **Style 1**（Finance / AI 科技原样）或 **Style 2**（心理学 + 食品／运动／健康共享的浅色研究卡片）；一批任务共用一个 Style，默认 Style 1。只有 Visual Cards 皮肤改变。Clean 背景仍由原 ZIP 提供，软件不生成写实图或论文。见 [多频道科普视觉试验](docs/MULTICHANNEL_SCIENCE_PREVIEW.md)。此前静态审查的记录见 [静态审查记录](docs/PIPELINE_STATIC_AUDIT_2026-10-09.md)。

