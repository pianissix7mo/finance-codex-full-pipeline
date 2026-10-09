# Finance Video Studio — Windows MVP

Windows 桌面 MVP 已实现，开发仅限 `feature/windows-local-oneclick-no-llm`。

默认首页选择 Fish API 账号、声音、真实 YouTube OAuth 频道、Unlisted/预约公开时间、GPU 模式和 ZIP。后台复用迁入的 Long-only 生产控制器，无 LLM API。

[中文使用说明](docs/使用说明.md)。[Windows 构建工作流](.github/workflows/windows-studio.yml)。

## 当前实现

- 预生成 `stage2_plan.json` SHA256 和结构验证、当前请求 hash 适配、原有 manifest 验证；缺失即阻断。
- Windows 原生文件锁、独立任务恢复、Windows Credential Manager 版本化凭据。
- 显式目标频道检查，保留 resumable upload、防重复和 Processing QA。
- Toronto 时区和 DST 检查；Schedule Public 立即制作上传 private + publishAt。
- NVIDIA H.264 编码路径、CPU 回退、实际编码日志和系统 GPU 采样。
- 独立最终 MP4 保存；Tkinter 响应式首页；拖入 ZIP。
- PyInstaller portable EXE、捆绑 Python/Node/Remotion/字体/Chromium/FFmpeg，Windows CI 和 EXE 窗口检查。

## 验证边界

本地 441 项离线测试执行（本地通过 438 项，3 项需 Windows），禁止网络连接。Windows EXE 以 Actions 实际构建结果为准。
真实 Fish、真实 YouTube 上传、RTX 3070 速度/质量和 ANGLE 三模式对比尚未实测。
这是可测试 MVP，不是已经证明完成真实电脑端到端验收的生产发行版。

原始生产仓库未修改。首次账号配置需要用户自己的合法凭据，EXE 不含账号密钥。
## Read next

- [Windows implementation plan](docs/WINDOWS_LOCAL_ONE_CLICK.md)
- [Portable complete ZIP / Stage 2 plan contract](docs/PRECOMPUTED_STAGE2_ZIP.md)
- [Implementation brief for ChatGPT Work](docs/WORK_IMPLEMENTATION_BRIEF.md)
- [Migration provenance](docs/MIGRATION_PROVENANCE.md)

Source runtime contracts remain under `skills/finance-remotion-video/`; the Work skill was migrated as reference, not as instructions to run this incomplete fork.

All desktop development stays inside this **experimental repository**. Never copy source OAuth tokens or credentials, real user video ZIPs or paid-run checkpoints into Git.

## Local GPU acceleration requirement

The Windows application must support hardware H.264 encoding using Remotion's `--hardware-acceleration` option (v4.0.534) and benchmark Chromium `--gl=angle` on NVIDIA RTX hardware. Default mode should auto-detect supported GPUs, verify actual usage, and fall back safely to CPU when necessary. GPU acceleration is **not yet implemented or performance-tested**. See the GPU P1.5 section in `docs/WINDOWS_LOCAL_ONE_CLICK.md`.

## Public release scheduling requirement

The home page must let the user select **Unlisted** (default) or **Schedule Public** with an absolute local date/time and `America/Toronto` timezone. In either case rendering and uploading run immediately. Schedule Public uses the current controller `--publish-at` to upload **private** and let YouTube automatically make it **public** at the specified time. The schedule freezes per run and must not silently advance or accidentally publish if it expires before upload. Do not confuse upload time with public release time. This feature is **specified but not yet implemented in the Windows GUI**; see `docs/WINDOWS_LOCAL_ONE_CLICK.md`.

