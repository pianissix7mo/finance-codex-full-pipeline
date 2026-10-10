# 多频道科普主题：Windows V2 实验分支

实验分支：`feature/multichannel-science-themes-20261010`。正式 `main` 不改；不要将本分支合并到正式版前就认为已完成本机验收。

## 使用方式（同一 V2 ZIP）

1. 继续提供**完全相同**的 V2 ZIP：`finance_input.json`、`original_narration.txt`、`visual_cards.json`、`fish_manifest.json`、`metadata.json`、每页 Clean 背景及 Thumbnail。**无新必填字段，无 ZIP 改名。**
2. 在做 ZIP 前，给心理或健康内容生成对应**写实风 Clean 背景**，保持 1920×1080、顶部中文标题、左侧约 40% 干净空白、右侧约 60% 主题图片。此阶段 EXE **不负责生成图片**。
3. 打开实验 EXE，在 Publish Mode 同行选择 **Finance / Tech**（默认）、**Psychology / Research** 或 **Food / Health**。批次开始时冻结主题；需要两个不同主题时分两批导入。
4. 使用「验证全部 ZIP（免费）」先确认输入格式；选择你确实有权限的 YouTube 频道。点击「开始全部制作」会调用 Fish，生成 MP4 并上传，建议先选 Unlisted。**不是免费本地预览按钮**。

## 主题行为

| 项目 | Finance / Tech | Psychology / Research | Food / Health |
|---|---|---|---|
| 卡片底色 | 原深色 HUD | 浅纸张／米白／蓝紫灰 | 浅纸张／自然绿／浅蓝／暖米 |
| 字体 | 现有粗体数字、颜色强调 | 深色清晰排版、柔和强调 | 深色清晰排版、柔和强调 |
| 边框高亮 | 保留旋转微光与高亮 | 当前卡片轻量描边及柔和光晕 | 当前卡片轻量描边及柔和光晕 |
| 小图标 | 现有效果 | 留白允许时显示研究／书本符号 | 留白允许时显示自然／叶片符号 |
| 动态逻辑 | Fish 四段四卡 | 原飞入、渐显、语音绑定 | 原飞入、渐显、语音绑定 |
| 卡片文字 | ZIP 原文 | ZIP 原文，不篡改 | ZIP 原文，不篡改 |

卡片内容组织应在生成 `visual_cards.json` 时处理，而不是由渲染器擅自改写已经冻结的用户文案。建议心理学四卡按「现象／机制／研究证据／启发」组织，健康四卡按「观察／机制／证据／实用建议」组织；不是强制每个 Slide 都用同样顺序。

写实 Clean 背景提示词建议：
- 心理学：真实生活人物 / 认知行为实验场景 / 大脑或神经科学，淡米白和柔和蓝紫；右侧主视觉可辅以真实研究图解风格，纸张层次，避免赛博网格和霓虹线条。
- 食品健康：真实食物、厨房、运动、人体科普，柔和自然光、浅绿米白；右侧点缀医疗研究、实验或营养图示，避免科幻 HUD。
- 研究背景**不得虚构论文标题、作者、DOI、研究数字、图表结果**；使用真实论文时核对原文，纯装饰的纸张纹理不要伪装成真实证据。

## 保证不变的项目

- V2 ZIP 契约与全部路径命名；原始 narration UTF-8 字节
- 四卡数量与固定几何、Fish 音频/字幕/数字一致性校验
- 现有动画时序、高亮区间（含最后五秒取消高亮）
- 旧 ZIP 且未选主题时使用原 Finance 风格
- 任务断点恢复：视觉主题跟随原任务快照，不因下次 GUI 选择变化而改变

## Windows 获取测试版

GitHub → Actions → Finance Video Studio Windows local-test build → 选中实验分支最新运行 → 下载 `FinanceVideoStudio-Windows-x64-SCIENCE-PREVIEW` artifact → 完整解压后执行 `FinanceVideoStudio.exe`。

此预览分支不是上线承诺。GitHub 静态类型检查和构建通过后，仍需在 Windows 本机使用一套心理学、一套健康 ZIP 分别检验文字适配、视频画面、配音和上传归属。正式版 main 保持不变。
