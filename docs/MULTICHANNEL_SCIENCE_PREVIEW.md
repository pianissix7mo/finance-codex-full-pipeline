# 同一个 EXE、两种命名视觉风格

该方案已合并到 `main` 正式版；历史预览分支仅供对照。Visual Cards 的内部标识仍为 `style1` / `style2`，界面采用中文风格名称，以便今后增加更多风格。

## 两个选项

| EXE 选项 | 频道 | 变化 |
|---|---|---|
| **科技感**（`style1`，默认） | Finance、AI／科技 | **完全保留原 Finance Remotion 框框**（深色 HUD、四色、现有描边微光） |
| **写实感**（`style2`） | 心理学、食品／运动／健康 | **共用同一套框框**：纸张浅底、深色字、柔和四色、细边框、当前卡片轻量描边高亮，无旋转炫光 |

**仅卡片外观改变**。卡片文字依旧来自 `visual_cards.json`，其顺序不变，不自动改写或添加证据内容。卡片四张、布局与尺寸、左向右飞入、Fish 语音时间绑定、字幕、Highlight 结束时间（含最后五秒无高亮）都照旧。

## ZIP 保持原样

仍使用已支持的 V2 ZIP：`finance_input.json`、`original_narration.txt`、`fish_manifest.json`、`visual_cards.json`、`thumbnail.png`、`metadata.json` 和每页 Clean 图片。**不用增加 style.json，也不用改任何路径、文件名或 schema**。

Clean 背景仍由你在视频制作阶段生成。心理学和食品健康可使用写实生活场景 + 真实论文／研究证据图像，保证左侧约 40% 预留四卡。生成或引用真实研究材料时，不能伪造论文标题、引用、图表或研究结果。EXE 只负责渲染，不生成背景。

## 回家测试

1. 打开 [正式版 Windows Actions](https://github.com/pianissix7mo/finance-codex-full-pipeline/actions/workflows/windows-studio.yml)。
2. 选择**最新成功**（绿色）构建的运行，在 Artifacts 下载 `FinanceVideoStudio-Windows-x64-LOCAL-TEST`。
3. **解压完整文件夹**，运行其中的 `FinanceVideoStudio.exe`（不能只拿 EXE 文件）。
4. 在界面 YouTube Channel 选择目标账号；右侧「视觉风格」选择 **科技感** 或 **写实感**，然后导入同一个格式的 V2 ZIP。
5. 点击「验证全部 ZIP（免费）」确认兼容，正式测试时先选 `Unlisted`。**点击开始全部制作会实际调用 Fish 和上传 YouTube**。
6. 不同视觉风格的任务请分批运行；风格在任务开始时冻结到恢复状态中。**写实感只代表已有浅色卡片主题**，不会自动生成写实背景；Clean 背景必须由 ZIP 提供。

构建和本机运行是两道独立检查。即使 GitHub Actions 成功，也需要本机检查实际视频外观和账户归属。
