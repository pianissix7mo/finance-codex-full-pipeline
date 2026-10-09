# Finance Video Studio V2

Windows 10 / Windows 11 x64 本地 Finance Long-only 视频批量制作工具。基于成功 V1 提交 `689c435c7787211c12869c146809cc5ae56380e3`；统一生产分支为 `main`，旧开发分支保留回退。

流程：最终 ZIP 验证 → 预制四段 Fish Manifest → 配音缓存 → 清理与固定随机语速 → 四卡绑定 → Remotion → 完整媒体 QA → E 盘 MP4 → 直接 YouTube resumable 上传 → Processing 和可见性确认 → 下一条。

没有模型规划、模型 fallback、内容重写、Metadata 补充或云端 CPU credits。队列最多 30 条，顺序执行，原任务恢复安全机制保留。凭据沿用 Windows Credential Manager，upload session 使用 DPAPI。

- [中文使用说明](docs/使用说明.md)
- [V2 ZIP 制作契约](docs/V2_ZIP_SCHEMA.md)
- [架构审计与测试状态](docs/V2_AUDIT_AND_TESTS.md)

Windows 构建工作流支持 `main` 和两个 V2 分支；执行 focused cache regression 检查并打包。下载完整 `FinanceVideoStudio-Windows-x64-LOCAL-TEST` artifact，解压后运行 EXE。本次静态审查提交使用 `[skip ci]`，不启动测试或构建；见 [静态审查记录](docs/PIPELINE_STATIC_AUDIT_2026-10-09.md)。

