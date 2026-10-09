# Finance Video Studio V2

Windows 10 x64 本地 Finance Long-only 视频批量制作工具。基于成功 V1 提交 `689c435c7787211c12869c146809cc5ae56380e3`，所有改动仅在 `feature/windows-local-oneclick-v2`。

流程：最终 ZIP 验证 → 预制四段 Fish Manifest → 配音缓存 → 清理与固定随机语速 → 四卡绑定 → Remotion → 完整媒体 QA → E 盘 MP4 → 直接 YouTube resumable 上传 → Processing 和可见性确认 → 下一条。

没有模型规划、模型 fallback、内容重写、Metadata 补充或云端 CPU credits。队列最多 30 条，顺序执行，原任务恢复安全机制保留。凭据沿用 Windows Credential Manager，upload session 使用 DPAPI。

- [中文使用说明](docs/使用说明.md)
- [V2 ZIP 制作契约](docs/V2_ZIP_SCHEMA.md)
- [架构审计与测试状态](docs/V2_AUDIT_AND_TESTS.md)

GitHub Actions 在 V2 分支 push 时构建完整 Windows 运行包，并执行离线测试、打包 EXE 界面测试及真实合成素材 Remotion 渲染 QA。下载完整 `FinanceVideoStudio-Windows-x64` artifact，解压后运行 EXE。
