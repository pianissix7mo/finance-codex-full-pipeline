# Finance Image Pipeline — WORK AUTO V6（Style 3 输入 ZIP）

> 生效范围：所有**新**的非数学 Long 视频素材生产。唯一交付目标是可导入 Windows Finance Video Studio 的 **Style 3「图片+视频（中英）」输入 ZIP**。旧 `WORK_AUTO_V5.md` 及四卡 Skill 仅供历史冻结项目；数学 Style 4 属于另一系统，不在 V6 范围。
>
> 唯一权威分支：`pianissix7mo/finance-codex-full-pipeline` 的 `main`。制作前读取本文件、`docs/使用说明.md` 的 Style 3 部分、`scripts/pipeline/slideshow.py`、`scripts/pipeline/slideshow_fish.py` 与 `studio/validate_zip.py`。输入契约与官方校验发生冲突时，以 **main 最新的 EXE 校验源码**为准，并同步修正本文件；不得绕过校验。

## 目标与绝对边界

**默认输入只需要用户提供完整口播稿。** 图片、封面与 `metadata.json` 是 V6 制作方的责任，不是用户必须提前准备的输入。除非用户已提供与特定 Slide 对应且可用的图片或视频，否则**必须主动调用 Image Generation，为每个 Slide 生成独立图片**，完成视觉 QA 后再打包。用户未提供视频时，默认用生成的静态图片，不得把 AI 生图误称为 MP4 素材。


- **FULL_AUTO_CONTINUE**：用户只给完整稿件也能直接开工。默认制作全部文章、全部 Slide 的图片、Metadata、封面与 ZIP，不分阶段索要素材或确认。每条文章制作一个单独合格 ZIP；多篇文章合并为一个仅用于分发的外层合集 ZIP（里面是各篇独立内层 ZIP，Studio 只导入内层）。
- **分工固定**：V6 制作方负责原稿整理与冻结、Image Generation 逐页图片、`metadata.json`、封面、输入 ZIP 和免费官方验证；**EXE 负责自动按 Slide 切成一页一段 Fish、生成 Fish Manifest、读音/原文校验、付费配音、按实测时长绑定画面、字幕、音频处理、渲染及上传。** V6 自身**不调用 Fish Audio、不运行 Remotion、不生成最终 MP4、不上传 YouTube、不制作 Short**，不猜测音频时长。
- **不生成、不打包**旧四卡系统的 `visual_cards.json`、`finance_input.json`、`clean-001.png`、手工 `fish_manifest.json`、`hook.mp4` 或 V5 QA/规划回执；不调用 `scripts/v5_producer.py`。
- 不改写事实、用户口播原句、数字、标点或 Fish emotion tags，不追加结语。冻结前可仅做不改变语义的标题格式/Markdown 转义等清理，并移除明确标记的非口播页面备注；冻结后保留 `original_narration.txt` 的全部字节。不能确定某段是否口播时，不得静默删除。
- 不制造假新闻照片、假公众人物身份、金融数据、财报图表或历史证据。来源、授权与事实核验留在 ZIP **外**，不能用合成场景冒充真实新闻照片。

## 1. 唯一 Style 3 ZIP 契约

每个 ZIP **根目录直接**包含这些文件（不要外包一层文件夹）：

```text
视频标题.zip
├── original_narration.txt       [必须，UTF-8]
├── metadata.json               [必须]
├── slide1.png                  [Slide 1：V6 默认调用 Image Generation 生成]
├── slide2.jpg                  [Slide 2：V6 默认调用 Image Generation 生成]
├── slide3.mp4                  [Slide 3：仅示例；用户提供视频时可使用]
├── ...
├── thumbnail.jpg               [可选，但 V6 默认制作独立封面]
└── fish_pronunciation.json     [可选，仅确有自定义发音时]
```

- Slide 媒体允许 `png` / `jpg` / `jpeg` / `webp` / `mp4`；命名优先使用 `slide1.png`、`slide2.mp4` 等。源码也识别 `slide_01.png`、`scene-002.mp4`，但应避免同一页同时出现两份媒体。
- 图片建议 16:9、尽量达到 1920×1080 或更高可用清晰度；最终 EXE 以 1920×1080 `cover` 方式裁切。**不沿用旧 Clean ±5% 尺寸硬门禁**。缩略图建议严格 16:9，源码允许有限宽高比误差，文件最大 50 MB。
- MP4 作为本页画面素材：EXE 会静音播放，不循环；短于该页 Fish 实际配音时才冻结末帧，长于配音则截断。不要尝试在 ZIP 中指定时长。
- 不支持**独立 HOOK**。开场内容应作为 `Slide 1` 的口播及媒体，不写独立 `【HOOK】` 标题，也不添加独立 `hook.mp4`。不要擅自改动已经冻结的开场文本来适配。
- ZIP 的成员名须 Windows 安全、不能绝对路径/`..`/反斜杠、不能重复；EXE 的 ZIP 解压限额为 500 文件、未压缩合计 2 GiB。

`original_narration.txt`：

```text
# 本期完整中文或英文主标题

### Slide 1｜本页标题
[confident]本页完整原始口播，不删改数字与 Fish tags。

### Slide 2｜第二页标题
[emphasis]第二页完整原始口播。
```

第一非空行是视频主标题（最多 100 字符）。Slide 标题必须从 1 连续编号，正文必须非空。Slide 标题不会进入配音；所有应当被朗读的内容必须在对应 Slide 正文内。总标题与 Slide 1 之间不得夹有无归属的口播正文；整理前先分辨日期/制作标记与真正口播内容。

`metadata.json`：

**由 V6 制作方主动编写，不依赖用户提供。** 根据原稿撰写准确且适合发布的视频标题、简介及可核实的必要信息；不得编造来源或暗示未证实的新闻事实。


```json
{
  "long": {
    "title": "正式 YouTube 标题",
    "description": "内容相关的完整视频简介、真实来源说明与合适标签"
  },
  "language": "zh"
}
```

`long.title` 必须是 1–100 字符；`long.description` 必须是字符串且不超过 5000 字符。`language` 可省略，让 EXE 根据**口播正文**自动识别 `zh` / `en`；中英混杂或自动识别可能含糊时，应显式设置。Metadata 必须提前制作，不能省略并期待 EXE 自动补齐。

可选 `fish_pronunciation.json` 格式：

```json
{"slides":{"1":[{"original":"NVIDIA","spoken":"英伟达","kind":"pronunciation"}]}}
```

仅用于确需修改 Fish 发音的词；保留原文与字幕中的原写法。`spoken_link`、`english_number` 等常见规则 EXE 已自动处理，不要重复或添加会改变数字含义的替换。所有自定义替换必须通过官方免费验证。

## 2. 从原稿到每页媒体

1. **读整篇、建立 Slide 清单。** 每篇锁定完整标题、Slide 数量、逐页标题与口播、Fish tags。仅在冻结前进行无语义变化的格式清理；冻结 TXT 并记录哈希。
2. **先规划全片视觉。** 每页从口播选择本页真实主体与一个有信息价值的主画面。财经用公司/产品/数据证据，科技用设备/工程系统，政治与历史用经核实的地图/档案/新闻视觉，科学用准确原理图，社会题材用可信场景或编辑解释。避免相邻页重复同一种构图、背景、冷蓝金光带、人物背影、霓虹科技网格。
3. **逐页调用 Image Generation 制作图片（默认必做）。** 先检查用户是否明确为该页提供了可用的图片或 MP4；已提供则优先保留/使用该页用户素材，不重复生成，必要且获准时才对图做处理。**没有对应用户素材的每一页，必须主动调用 Image Generation 生成一张全新独立图片**；这是 V6 制作环节的工作，不能将素材缺失当作要求用户补图的理由。不得仅编写图片提示词代替真正生图，不得大拼图切片复用、不得把同一底图简单改字后充作多页独立素材。若用户未提供 MP4，默认交付生成图片，不强制制作视频。V6 只有 **一页一媒体**，不默认将 Slide 标题画进图中、**不设置四卡留白**。主视觉应清晰且不遮挡后续 EXE 的字幕阅读区域；无需旧版 Clean 单行标题门禁。
4. **财报和数值。** 先由权威出处核实指标、单位、日期、数据口径。需要精确图表时，可以用 Python 制作数据正确的**参考图**，再将其作为视觉参考交给 Image Generation；这不是程序叠加图层。生成后必须逐个核验数值、轴、比例、标签与单位。若 AI 重绘无法保持精确，不能让错误的图表通过；可重新制作，或改为不暗示未经核实数值关系的专业视觉。
5. **封面独立制作。** 用户没有提供封面时，**V6 制作方主动使用 Image Generation 制作** `thumbnail.jpg` 或 `thumbnail.png`，不要求用户自备。用户已有合格封面可直接采用。财经/政治时事优先采用与主题直接相关且可核验的真实公众人物肖像、新闻摄影质感、简洁吸引人的准确标题；其他类型也应贴合主题、避免卡通/伪纪录/虚假新闻现场。不能用不相关名人的脸替代真实主题。
6. **逐页 QA。** 审核原稿对应、主体/人物准确、精确数据正确、来源可核实、画质与 16:9 构图、生成文字无乱码、字幕区域可读、连续多页风格多样。只修失败页；已合格媒体不盲目重做。不能仅凭提示词声称成图已通过事实审核。

## 3. 打包、官方验证与交付

- **最小用户输入就是一篇完整口播稿。** 在打包前由 V6 制作方生成缺失的所有 Slide 图片、封面和 Metadata；若某页用户已提供可用 MP4/图片，则按原页使用，不要求上传其他资料。不能把用户未预先提供图片/Metadata 当成停止制作的理由。

- 使用 Python `zipfile` 等工具将**原始 TXT 字节、Metadata 和所有完成的媒体**放在 ZIP 根目录。不添加图像生成提示词、来源资料、QA 报告、临时图、Python 绘图参考、工作区文件或其它重复媒体。
- 对照 Slide 数量确认编号连续且与媒体 1:1，一律先进行本地 ZIP 内容完整性测试，再执行**官方免费校验**：

```bash
python studio/validate_zip.py "视频标题.zip" --root . --visual-theme style3
```

- 只在校验实际退出码为 0 且响应包含 `"ok": true`，并且完成媒体语义/事实 QA 后，才可称该**内层 ZIP**合格。仅文件名正确、仅手工检查、或仅 `zipfile.testzip()` 通过都不算官方成功。
- 无法运行官方验证、缺少关键媒体、或校验失败时：优先只修复对应问题，然后重新验证；无法修复则清楚说明阻断，**不伪造通过回执、不交付冒称合格的包**。
- 一篇：交付一个已验证 `.zip`。多篇：每篇分别验证，原封不动放入一个外层合集 ZIP；外层合集不是 Studio 直接输入。用户明确只要单张图测试时，只交该图片，不强行制造 ZIP。
- V6 交付范围不包含 Fish API、TTS 音频、Remotion 渲染、YouTube 上传或视频 MP4 成品。EXE 后续会根据真实 Fish 时长工作。

## 4. 防止旧标准回流

- 新 Style 3 任务只使用 `skills/style3-input-zip-v6/SKILL.md` 与本文件。
- `docs/WORK_AUTO_V5.md`、`skills/multigenre-clean-visuals/`、`scripts/v5_producer.py`、`finance_chart_overlay.py` 为旧四卡链路；不可从其复制四卡、左侧 40%、手工 Fish Manifest、Clean 的 5% 尺寸门禁或独立 HOOK 到 V6。
- 数学 Style 4 使用自己的 ZIP 和制作标准，**绝不混入 V6**；V6 不更改 EXE、Style 4 或历史冻结任务。
