# Finance Video Studio V2

Windows 10 / Windows 11 x64 本地 Long-only 视频批量制作工具。`main` 是生产维护分支；历史科技／研究主题预览分支仍在构建白名单内。完整运行包包含 Python、Node、字体、Chromium 和 FFmpeg，不应只复制 EXE。

生产流程：最终 ZIP 验证 → 自动生成每页 Fish Manifest（数学板书保留独立契约）→ 配音缓存 → 音频清理与固定语速 → 按 Fish 实测时长绑定画面 → Remotion/FFmpeg。新任务不再采用四卡；旧四卡已冻结任务仍可安全恢复。视频 A 的 Stage 8 渲染输出和 SHA256 检查点持久化后，视频 B 可以立即开始制作；A 继续媒体 QA → E 盘保存与 YouTube 上传并行 → 后台只读 Processing 核对 → 确认后清理中间媒体。队列支持 1–100 个 ZIP，最多三个视频控制器同时执行，YouTube 上传保持单槽。

原稿和完整输入是内容权威。软件不规划、重写或补齐文案、Metadata、卡片或背景。新任务语速为 1.100–1.120，冻结后全视频固定；旧已冻结倍率保持原值。凭据使用 Windows Credential Manager，上传会话使用 DPAPI。

首页主要操作从左至右为：**开始全部制作 → 紧急停止并清空全部 → 验证全部 ZIP（免费）**。视频视觉风格只显示 **图片+视频（中英）** 和 **数学板书**；桌面浅色主题独立于视频卡片外观。未应用批量排期的任务默认 Unlisted，确认应用后按冻结的 UTC 时间预约公开。

点击开始会调用收费 Fish Audio 并上传 YouTube。普通停止只阻止后续未启动任务；紧急清空在二次确认、所有相关进程退出后清除缓存和整个队列，保留原始 ZIP、授权、YouTube 视频和 `E:\FinanceVideo` 正式 MP4。清空防重回执后重新制作可能再次收费或重复上传。首次制作失败时，仅在没有不确定 Fish 请求或 YouTube 上传痕迹的条件下，清理该视频生成缓存并从头制作一次（最多两次完整执行）；第二次失败即停止，保留原始 ZIP、已选频道与预约时间。外部结果不确定的任务不自动重放，GUI 不提供手动 Resume；已确认上传的 Processing 在重启后仅继续只读核对。

- [当前 Style 3 制作与交付标准 V6](docs/WORK_AUTO_V6.md)
- [Style 3 输入 ZIP V6 Skill](skills/style3-input-zip-v6/SKILL.md)
- [中文使用说明](docs/使用说明.md)
- [历史 V5 四卡生产标准（仅限旧 Style 1/2）](docs/WORK_AUTO_V5.md)
- [2026-10-11 历史架构审计（非现行生产标准）](docs/V2_AUDIT_AND_TESTS.md)
- [历史双卡片视觉风格说明（非现行 Style 3/4）](docs/MULTICHANNEL_SCIENCE_PREVIEW.md)
- [历史静态审查记录](docs/PIPELINE_STATIC_AUDIT_2026-10-09.md)

2026-10-11 审计记录反映当时状态，不代表当前 `main` 的构建或测试结果。最新构建与自动化测试状态以 GitHub Actions 的 `main` 工作流为准。新 Style 3（非数学）素材生产与 ZIP 交付遵循 `docs/WORK_AUTO_V6.md`、`skills/style3-input-zip-v6/SKILL.md`：**用户只需提供完整口播稿，制作方默认调用 Image Generation 生成未提供的每页图片和封面，并自行编写 metadata.json、打包验证 ZIP；EXE 自动完成每页一段 Fish、TTS、时长绑定和渲染。** 用户已提供对应页的图片/视频则优先使用。输入契约以 `docs/使用说明.md` 与实际源码校验器为准。数学 Style 4 单独遵循自身规则，不适用 V6；`docs/WORK_AUTO_V5.md` 只作为冻结四卡任务的历史参考。

Style 3 bilingual (Chinese/English) image-only slideshows use a caption-sampled FFmpeg hybrid path: the same 6% full-frame push-in, original Remotion subtitle pixels and Fish timing, with full Remotion fallback for MP4 slides or failed hybrid QA/encoding. Short MP4 clips extract a final hold frame only when the voice runs longer than the clip. Set FINANCE_STYLE3_HYBRID=0 for a baseline comparison. The Windows desktop launcher holds a process-scoped SystemRequired/ExecutionRequired power request throughout its UI lifetime (including idle queue and Processing), without requesting DisplayRequired: the monitor may power off, and explicit user-initiated sleep/shutdown or critical-battery hibernate is not overridden.

Style 3 now appears as **图片+视频（中英）**. Every new Style 3 ZIP must include `metadata.json` with `long.title` and `long.description` in addition to the narration and one image/video per slide; missing metadata fails free preflight before any paid Fish request. Chinese narration uses the existing Fish TTS pronunciation normalization at request time; English narration stays untouched. The optional `"language":"zh"` or `"language":"en"` metadata field overrides automatic inference. New tasks accept only image/video Style 3 and math-board Style 4. Retired Style 1/2 jobs retain their frozen recovery paths.
