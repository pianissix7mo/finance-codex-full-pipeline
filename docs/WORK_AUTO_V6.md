# WORK AUTO V6 · 非数学长视频的视觉生产与 Style 3 交付

本文件管理输入、冻结和导入契约。[V6 制作入口](../skills/style3-input-zip-v6/SKILL.md)管理执行顺序，[高清搜图](../skills/hd-image-search-style3/SKILL.md)管理合格非 AI 网络搜图配额和交接。批次以 main 同一提交为准。常规生产按需读取对应章节；首次接入、换 EXE 版本或与规范不一致时，对照[使用说明](使用说明.md)、[分镜解析](../scripts/pipeline/slideshow.py)、[分段与读音](../scripts/pipeline/slideshow_fish.py)、[音频导入](../scripts/pipeline/stages.py)和[官方校验器](../studio/validate_zip.py)。实际导入行为以源码为准。

## 0. 范围与定稿

用户只提供完整口播即可开工，搜图项目先走真实图交接。每页恰好一份媒体；GPT 负责验收、必要补搜、生成缺图、独立封面、发布资料及内包验证。EXE 按每页一段建立 Manifest，复用已有配音或对普通稿配音，依据实测时长处理音频、字幕与渲染。V6 素材制作不调用付费 Fish、Remotion、YouTube 或 Short。数学 Style 4、历史 V5 四卡和冻结任务仍走各自入口。

收到完整分镜做图片或打包时默认定稿。保留所有正文、标题、页序和 Fish 标签，文件保留原字节。普通粘贴稿按原文保存 UTF-8；明确属于制作备注的内容可写进发布资料，归属不确定的文字不静默删改。只有明确请求编辑的中文草稿适用 §1 的旧有编辑字数规范；定稿不做字数返工、不另加开场或结语。

## 0A. 已配音 ZIP

- 按内包识别。由用户说明或音频、Manifest、回执、时长文件等发现已配音时，在输入端记录必须复用 TTS。先检查原 ZIP 安全性与 CRC，记录冻结成员的相对路径及 SHA-256。原稿（含 BOM 和换行）、音频、发音配置、原 Manifest、时长、回执和依赖逐字节保留。只更新视觉和未被校验绑定的发布字段，保留音频语言设置。源包完整保留，生产用副本。
- 当前 EXE 递归寻找唯一的 `original_narration.txt` 或 `narration.txt`。FishAudioZIPStudio 也接收其他 TXT、MD 及嵌套原稿。若只是文件名不被识别，可在原稿同级增加逐字节相同的 `original_narration.txt`，保留原文件；已有唯一可识别文件就直接用。当前主 EXE 解析时兼容加粗 Slide 标题和独立 Markdown 横线，仍要求有连续分镜。解析失败保留原件并报告，不能编辑已配音文本来过关。
- 保留原稿同级的 `tts/`，其中恰含 `manifest.json`、`manifest-validation.json`、`rendered_segments.json` 和每段原 MP3 与匹配的 `.receipt.json`。例如 `001-seg-001.mp3` 及 `001-seg-001.receipt.json`。渲染清单内的音频相对路径为 `tts/<原 MP3 文件名>`。不往此目录加文件，不转码、重新配音、猜测时长或补造回执。
- Stage 3 根据原稿、语言及分段验证 Manifest；Stage 4 调用 `import_precomputed_tts` 核对 Manifest、回执哈希、模型和规范化文本、分段映射、音频 SHA-256、成员集合及 ffprobe 正时长（声明与实测误差不超过 0.02 秒）。以当前导入器对旧版读音的兼容规则为准，不为旧包重新签名。导入成功后 Stage 5 处理已有音频。存在但不合格的 TTS 阻断；整个目录缺失时，普通执行可走付费分支，所以 §3 显式校验最初的复用要求。
- 输出前从最终内包读回所有冻结成员，按原路径比对源包字节／SHA-256。冻结依赖是根目录白名单的特例。若目标版本无法验证或依赖缺失，保留源包及已完成素材，注明阻断或「素材保留包，TTS 复用未验证」；不可作为已验证成品或交给普通配音回退。

## 1. 普通 Style 3 ZIP 契约（冻结 TTS 见 0A）

普通未配音 ZIP **根目录直接**包含这些文件（不要外包一层文件夹）：

```text
视频标题.zip
├── original_narration.txt       [必须，UTF-8]
├── metadata.json               [必须]
├── slide1.png                  [Slide 1：已有媒体或独立补图]
├── slide2.jpg                  [Slide 2：可为已验收实拍]
├── slide3.mp4                  [Slide 3：仅示例；用户提供视频时可使用]
├── ...
├── thumbnail.jpg               [V6 成品包含独立封面；EXE 支持缺省回退]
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
[analytical, confident, measured]本页完整原始口播，不删改数字与 Fish tags。

### Slide 2｜第二页标题
[clear, explanatory, measured pace]第二页完整原始口播。
```

新写或明确要求编辑的中文稿使用 `s3-pro-free` 英文方括号语气指令。交稿前逐页核对至少一条，通常 1–3 条，段首或段中按语意放置；复合指令整条保留。收到定稿按 §0A 核对原字节与位置，不按新稿检查补标或换标。

第一非空行是视频主标题（最多 100 字符）。Slide 标题必须从 1 连续编号，正文必须非空。**进入改稿环节的中文草稿，每个 Slide 的朗读正文须独立符合 80–120 汉字（含上下限）**：只统计正文里的汉字，排除主标题、Slide 标题、编号、Fish Audio 标签、标点、阿拉伯数字、英文字母和空白；不能用某页超长补另页过短。本 V6 限制取代旧 200–400 字标准。Slide 标题不会进入配音；所有应当被朗读的内容必须在对应 Slide 正文内。总标题与 Slide 1 之间不得夹有无归属的口播正文；整理前先分辨日期/制作标记与真正口播内容。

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

`long.title` 必须是 1–100 字符；`long.description` 必须是字符串且不超过 5000 字符。`language` 可省略，让 EXE 根据**口播正文**自动识别 `zh` / `en`；中英混杂或自动识别可能含糊时，应显式设置。Metadata 必须提前制作。搜图项目的简介末尾必须有相关 Hashtags；可列已核实的新闻来源，逐图来源留在输入 ZIP 外。

可选 `fish_pronunciation.json` 格式：

```json
{"slides":{"1":[{"original":"NVIDIA","spoken":"英伟达","kind":"pronunciation"}]}}
```

仅用于确需修改 Fish 发音的词；保留原文与字幕中的原写法。`spoken_link`、`english_number` 等常见规则 EXE 已自动处理，不要重复或添加会改变数字含义的替换。所有自定义替换必须通过官方免费验证。

## 2. 视觉规范按任务读取

| 当前决定 | 权威入口 |
| --- | --- |
| 搜图、60% 计算、来源与上游移交 | [高清搜图](../skills/hd-image-search-style3/SKILL.md) |
| 题材、系列和跨题材页面，包括财经编辑标准 | [频道选材与封面切入点](../skills/style3-input-zip-v6/references/channels.md) |
| 全篇节奏、逐页表达、参考图、语言与图像验收 | [画面选择与验收](../skills/style3-input-zip-v6/references/art-direction.md) |
| 独立封面的概念、财经肖像与手机测试 | [封面设计](../skills/style3-input-zip-v6/references/thumbnail.md) |

## 3. 打包、验证与交付

每篇在独立工作目录完成。普通内包按 §1 根目录契约；已配音包按 §0A 保留嵌套路径。普通包不手工生成 Fish Manifest，不带 V5 的四卡、Clean、HOOK、规划回执或临时图。最终发布资料、封面、连续逐页媒体要齐全；简短相关 hashtags 放在搜图项目简介末尾。来源、署名交接、证据和视觉预览留包外。校验最终 ZIP 成员、安全路径和 CRC。

每个内包执行官方免费校验：

```bash
python studio/validate_zip.py VIDEO.zip --root . --visual-theme style3
```

退出码须为 0 且 JSON 为 `ok: true`。目前官方校验也在原稿同级存在 `tts/` 时实际调用导入器，输出 `precomputed_tts`。普通输入允许为 false；已配音输入必须为 true。按输入模式另运行以下[制作端校验](../scripts/check_style3_delivery.py)；只选本篇对应的一条：

| 输入模式 | 附加命令 |
| --- | --- |
| 搜图，普通稿 | `python scripts/check_style3_delivery.py VIDEO.zip --approved-photos APPROVED_DIR` |
| 搜图，已配音 | `python scripts/check_style3_delivery.py VIDEO.zip --approved-photos APPROVED_DIR --require-precomputed-tts` |
| 独立 V6，已配音 | `python scripts/check_style3_delivery.py VIDEO.zip --require-precomputed-tts` |
| 独立 V6，普通稿 | 只运行官方校验，并人工确认独立封面和逐页视觉 QA |

制作端成功也须退出 0 且 `ok: true`。`--approved-photos` 为兼容保留的参数名；该目录只含最终采用的编号合格非 AI 网络图（按搜图 Skill 可包括摄影、历史档案、科学图、专业非 AI 复原图），工具核对配额、尺寸和打包字节；带复用标记时还须得到 `precomputed_tts_imported: true`。结构校验不能验证画面含义、授权或冻结成员与输入包的逐字节一致性，这些分别在搜图、视觉 QA 与 §0A 核对。

一篇交付一个已验证内包，多篇把通过验证的内包原样放入分发用外层 ZIP。Studio 逐个导入内包。未完成或未获校验的篇另列页码和原因；不把阻断包混入可导入合集。只做单张试图时仅交该图。
