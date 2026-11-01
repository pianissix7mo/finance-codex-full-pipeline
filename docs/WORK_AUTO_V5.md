# Finance Image Pipeline (Long-only) — V5 唯一生产与交付标准

**唯一规范：**本文件 `main/docs/WORK_AUTO_V5.md` 是 Long 视频制作、素材验收、ZIP 格式和交付的唯一权威标准，涵盖生产流程、卡片/Fish、图片、元数据、ZIP 输入契约、官方验证和批量交付。仓库不保留第二份独立生产标准。Windows Studio 的实际解析/验证代码仍须兼容；文档与验证器不一致时，应修订并统一本标准，**不能通过跳过验证或降低质量要求解决冲突**。

**使用原则：**每次执行前读取最新版 `main/docs/WORK_AUTO_V5.md`、`scripts/v5_producer.py` 及 Studio 实际验证代码，按 FULL_AUTO_CONTINUE 一次执行完毕。冻结前允许无语义变更的排版清理；冻结后原稿不可修改。Studio JSON 中现行 `schema_version: 2` 仅表示数据接口版本，必须保持兼容，不代表另有一套制作标准。

**批量视频默认规则：**如果用户一次提交多篇独立视频稿而没有另行限制，则自动**全部制作**，禁止反复询问「做一篇还是全部」。每篇分别制作一套可导入 Studio 的独立 Final ZIP、分别运行文本预检、图片 QA 和 Studio 官方 ZIP 验证；全部合格后将这些独立 ZIP 原封不动装进**一个外层合集 ZIP**，只向用户交付这个合集 ZIP。外层合集只用于分发，不是 Studio 可直接导入的视频 ZIP；解压后分别导入内层各包。任何一篇不能通过门禁时，不得谎称全批完成，也不得以不合格包凑数；明确报告阻断原因。

## 目标和不可变约束

FULL_AUTO_CONTINUE，一次制作 Long 视频可直接导入的**唯一合格 Final ZIP**；没有合格包时只报告阻断原因。绝不生成 Short，不调用 Fish API，不执行 Remotion，不上传 YouTube；不得凭猜测替换研究事实，不提前伪造音频时长。独立 HOOK 一律需要用户提供有效 MP4，无 MP4 不交付。允许先执行下述**冻结前排版清理**（自动授权，不需向用户确认），随后冻结 `original_narration.txt`；从冻结时起其文件字节及 SHA256 必须不变。每个普通 Slide 仍四段 Fish / 四张 Cards、一页一张独立 ImageGen Clean，封面另行独立生成。Clean 采取财经数据优先的视觉选型：左侧约40%供动态 Cards、右侧约60%用于明确投资问题对应的财报、市场、宏观数据图或产业链信息图，顶部居中本页标题。精确数字由已核验数据的程序图层绘制并合成到该页独立 ImageGen 底图，禁止让 ImageGen 猜测图表比例。**Thumbnail 则必须采用写实财经新闻肖像风：每张至少一位与本期主题直接相关、身份真实可核验、面部清晰可辨的公众人物，配合真实准确的财经符号和短标题。**两种图片分别走独立视觉 QA 与缓存标准。原有文字、科学与 Metadata 要求全部保留。

## YouTube 合成内容视觉安全门（2026-11-01；Clean 与 Thumbnail 分轨）

**目的：**避免捏造新闻纪实场景，同时让 Thumbnail 具备真实财经媒体的摄影质感和清晰的人物肖像。合成内容的使用不等于真实新闻照片；遇到 YouTube 要求披露的逼真合成内容必须如实披露，不允许为了避免标记而虚假选择 No。机器预检不能代替人工辨认人物身份与视觉事实。

**Clean Slide 硬规则（财经专业版 finance-clean-v3；原来非写实风格标准已取代）：**
1. **先判断信息的工作，不凭空配图：**每个 Slide 必须明确一个投资分析问题 question、一个能够从本页原稿或经核验财务资料支持的主结论 hero_fact，并按 earnings_comparison（财报）、market_trend（市场走势）、industrial_chain（产业链）、macro_policy（宏观政策）、news_context（新闻背景）五类选型。视觉内容要能够帮助理解增长、估值、供需、风险、时间与因果，而非仅仅出现科技元素。
2. **图表必须对得上数据：**对于时间序列、盈利比较、市场涨跌等具体数量，采用已核验数值的确定性图表。至少两组观察才画柱状图，至少三个真实按时间排序的数据点才画折线；准确注明单位、时间、来源、口径和实际／预期区别，柱形长度、坐标轴及涨跌方向与数据一致。没有核实数据时不得绘制或让 ImageGen 想象出带数字的股票曲线、财报柱、成交量及指数走势。
3. **保留 Image Generation，允许仅数值图表使用代码：**每页必须先独立用 ImageGen 做 16:9 Clean 底图，顶部居中精确标题、左侧约40%干净留给 Cards，右侧约60%作为主体。只有已核验财务数字图表可使用 scripts/finance_chart_overlay.py 将程序按实际数值绘制的图层合成到其右侧；这项明确例外覆盖原来对 Python 绘图／裁剪拼贴的全面禁止，但**不能**用于拼接不同 Slide、伪造真实照片、删除标题或改写旁白。最终仍每页仅一张 Clean PNG，不向 ZIP 加额外图层。程序叠图需要在 ZIP 外留存 render receipt。代码当前支持 bar / line 两种严格图层，其余图表只有实际实现并经测试才允许。
4. **专业财经视觉语言：**不再用廉价 AI 插画作为默认。使用机构研报／财经编辑图的安静底色、清晰信息层级、可读单位、准确公司与产业关系；不使用无关的机器人／太空城市／漂浮金币／滥用发光芯片。市场图适当学习 TradingView 的坐标和数值表达，数据图学习 Atlassian 的精简标注，信息图学习 EpicInfographics 的非模板化构图，禁止复制其品牌素材。
5. **真实性与可读性：**禁止虚构纪实现场或使用未经核验且版权不明的照片；拒绝错误公司 Logo、错字、曲线与真实数据不符、刻度扭曲、手机／1080p 不可读的标签。非图表叙事图应明确为编辑信息图，保持 non-photorealistic。
6. **Prompt、缓存与 QA：**Clean 必须使用 style=financial_chart／market_chart／supply_chain_diagram／macro_infographic／financial_editorial 之一，qa_profile=finance-clean-v3，Prompt 包含 non-photorealistic、financial editorial、left 40%，spec 增加明确的 visual_plan（format/question/hero_fact/render_method/chart）。纯 ImageGen 模式 chart=null，禁止 earnings_comparison 和 market_trend 假装有数字图；verified_chart_overlay 模式必须有带 HTTPS 来源、as_of、单位、真实 label/value 的数值集合及 render receipt。逐张 QA 必须确认 financial_visual_selection_ok、verified_figures_ok、chart_geometry_ok、legibility_ok、no_generic_ai_art_ok 及原有共通和安全字段。旧 yt-nonphotoreal-v2 缓存不可复用。仅将通过复核的最终独立 PNG 写入缓存。
7. **产图 Skill：**仓库 skills/finance-clean-visuals/SKILL.md 提供执行指导，不是第二套权威标准；当其与本文件冲突以本文件为准。外部 Skill 仅作设计方法参考，不安装未审计运行时代码。
**Thumbnail 硬规则（改为写实真人肖像，区别于 Clean）：**
1. **必须有人：**每张独立封面至少一位**现实中真实存在、身份可核验、与本期新闻或财经主题有直接关联**的公众人物（例如相关企业 CEO、央行行长或政治人物），采用清晰可识别的面部特写／半身肖像；人物应占据显著视觉面积。不得以虚构 AI 模特、无关路人、卡通形象、剪影或纯 Logo／芯片／抽象科技图替代。
2. **高质量写实新闻封面：**16:9，优先真实摄影质感的财经新闻杂志式排版，皮肤、五官、眼睛、表情、光影与服装自然，不要塑料脸、游戏角色、动漫或过度科幻特效。可搭配经过核实的公司 Logo、股票走势、市场数字、产业物件和短中文标题；标题不超过15字，布局以手机端易读、强主题相关性为先。封面**不适用 Clean 左40%留白规则**。
3. **真人肖像真实性：**优先在允许合法使用的前提下采用经过核验的真实人物肖像作为参考；使用 Image Generation 制作合成写实肖像时，必须人工核对人物身份、五官辨识度与主题关联，不能把合成人像描述为真正的现场新闻照片。身份核对失败、肖像失真或人物无关时只重做该封面，不以普通虚构人物顶替。
4. **严禁伪造新闻事件：**写实人像可以是新闻封面的编辑合成肖像，但不能把未发生的握手、同框、发布会、采访、事故、疾病或犯罪行为做成仿真实拍；不虚构人物话语或表情暗示其正式立场，不制作可能被误认作真实事件记录的合成现场。必要时使用纯图形背景或明确的分割版式，并按平台规则披露合成内容。
5. **Prompt / 缓存 / QA：**Thumbnail 的 `style` 固定为 `photoreal_editorial_portrait`、`qa_profile` 固定为 `yt-editorial-portrait-v1`，`visual_prompt` 必须包含英文 `photorealistic` 与 `portrait`，明确真实相关人物、中文标题、画面排版及不得伪造事件。旧非写实封面缓存不符合新规则，不能复用。人工逐张验收 `real_person_portrait_ok`、`identity_accuracy_ok`、`portrait_relevance_ok`、`photographic_quality_ok`、`no_fake_documentary_ok` 及共通 QA 字段，真实通过才允许缓存或打包。
6. **全片说明：**独立 HOOK／第三方视频仍需单独核实真实性、版权与披露义务；Windows 播放器的「写实感」卡片主题不改变 Clean 规则，也不自动替整片做 YouTube 披露决定。

## 冻结前排版清理：已获默认授权，不再询问

**核心判据：不得改变实际口播的意思和内容。** 用户提供的稿件可能含 Markdown、复制粘贴转义和同时给编辑看的页面材料。先从输入稿区分“实际口播”与“纯排版/非口播辅助材料”，在写入最终 `original_narration.txt` **之前**自动完成无语义变更的清理；这一步不算冻结后修改。**碰到下列明确情形，直接做、继续 FULL_AUTO_CONTINUE，禁止为这类清理中断询问用户。**

- **可清理的纯格式：** 多余的 Markdown 标题标记 `#` / `##`、粗体标记 `**`、缩进、列表排版符号、冗余空行；因粘贴或 Markdown 转义产生的 `\#`、`\*`、行末孤立 `\` 等**确认为转义/续行**的反斜杠；将这种转义换行恢复为实际换行，并把无歧义的 Slide 标题规范化为连续 `Slide N｜标题`。仅清除标记，不删除标记包裹的实际口播文字。反斜杠若属于内容本身（例如路径、公式、代码、单位），不能删除。
- **混合页面文字与口播稿：** 如同一 Slide 同时有独立的 `页面文字` 段落、页面项目符号摘要和明确标注的 `口播稿` 段落，**以口播稿段落为唯一口播来源**。移除 `页面文字` 区块及其项目符号、`口播稿` / `页面文字` 等非口播标签，保留 Slide 标题和口播正文。不可将页面摘要重复拼入旁白，也不可误删口播段内的列表内容；界限必须清楚。
- **绝对不可借机改写：** 保留全部实际口播文字、字词顺序、数字、单位、事实、正文标点及 Fish 情绪标签（如 `[confident]`、`[emphasis]`）的文本与位置。不得同义改写、润色、删句、补充论点、修改数据或把口播中的列表当作页面摘要删除。可以调整非语义空格、仅用于排版的换行与标题标记；不得把原稿的实际文字作为“排版”删掉。
- **歧义处理：** 先优先采用能完整保留口播文字的非破坏性清理；若无法可靠判断某段是否口播、某个反斜杠是否内容，**保留原样**，仅处理其他无歧义处。只有确实无法形成可校验的 Studio 输入时才按既有阻断规则报告具体问题；不要为了常见排版符号反复征求许可。
- **冻结与核验：** 清理完成后再写入 UTF-8 `original_narration.txt` 并计算 SHA256；Manifest 的 `source_sha256`、`source_body_text`、Fish 切片和最终 Studio 校验均严格基于**这份冻结后的完整文件**。原始输入与清理记录可留在 ZIP 外作为核对资料，不能混入 Final ZIP；冻结后不得再做任何清理或回写。

以上只改变**输入预处理许可**，不放宽 Fish 四段、Cards、图片独立生成、原稿哈希、Studio 官方验证、质量检查或最终 ZIP 条件。

## 顺序与并发调度

1. **冻结前检查和自动排版清理：**确认完整中文主标题、Slide 连续编号、是否存在独立 HOOK 和对应 `hook.mp4`；按上节规则自动清理无歧义的排版/转义符号、剔除明确非口播的页面文字区块，不另行询问。确认实际口播内容、标点、Fish tags 未改变后才冻结 TXT 并写 SHA256。冻结后 TXT 原字节不可变；严禁为了改善 Manifest 或图片而回改原稿。
2. **先规划四段，再按原文切片：**按完整句、自然段和语义停顿选择每页3个切点。可用 `scripts/v5_producer.py manifest-from-cuts` 从冻结原文切出每页4段（Unicode 字符 offset，相对本页标题后的源文本，含原始换行和 Fish tags）。`display_text` 只去 tags，`tts_text` 原样保留 tags；如需发音替换，用声明的、语义等价的 `tts_replacements`。切点不能切开词、数字、单位或 Fish tags，不合理分四段就停止。
3. **Cards：**严格逐一只概括本 Segment `display_text`，不跨段，最多两行；优先38号，文案先缩短再调字号。Metadata 可以根据已冻结内容并行准备。
4. **免费文字预检：**在任何生图前调用 `python scripts/v5_producer.py preflight WORKDIR`，检查 SHA、排除行号、原文重建、标签和读音、四段顺序、四卡结构与适配。错误只修改未冻结的 Fish / Cards；如果确实不能四等合理段，停止并报告，不损坏原稿。
5. **图片复用优先：**根据**本页原文字节对应文本、标题、完整视觉 Prompt、Prompt 版本、视觉风格、生成参数和 QA 规则版本**构建每个 `clean-XXX.png` 的独立 cache key；封面另用完整语义来源与封面 Prompt 构建 key。先尝试 `cache-get`，经内容哈希确认且已审核通过的素材才复用；缓存缺失时按页独立调用 Image Generation。
6. **有界并行生成：**Clean 与 Thumbnail 可以并行排队，每张须独立 Image Generation；仅允许在经核验的 Clean 数值图表上用指定代码绘图／右侧叠加，禁止九宫格切割、任意 Python 插画、不同 Slide 拼贴。不得超出工具当前并发额度；若出现限制则降低并发，不能反复盲目重试。先完成的图片立即进行16:9尺寸/格式检查和视觉语义检查。失败仅重做该图；通过后 `cache-put --qa-approved` 记录哈希（在最终ZIP以外）。
7. **可独立复核：**每张 Clean 核对中文标题、左右构图、左侧干净、财经问题与可视化形式相符、精确数据来源与时间、图表比例与坐标、文字可读、没有通用 AI 科幻装饰、非照片级图解风格与没有伪造纪实现场；每张 Card i 对照 Fish Segment i 核对主体、数字、单位、因果、范围及明确程度并检查 text-fit；每张 Thumbnail 核对至少一位与新闻相关的真实公众人物头像、人物身份与肖像准确度、摄影质感、中文标题不超过15字、不夸大、不伪造新闻现场；Metadata 必须至少8个不同相关 hashtag、无 Fish tags。合成封面不能冒充真实新闻照片。机器只能做格式尺寸等检查，语义和视觉仍需审阅确认。
8. **HOOK：**生成端必须检查视频可解码、1920×1080。此阶段只验证 HOOK MP4 可解码、1920×1080 和视频文件有效；**不测量、不要求、不比对 Hook 的 Fish 实际音频时长**，不得以未取得 Fish 音频时长为由阻断 ZIP。
9. **QA 留痕和打包：**在**工作区外**生成 QA 回执（每图 SHA/4项视觉检查、每 Card 事实与适配检查、Metadata 与可选 HOOK），不得作为 ZIP 成员。制作 `finance_input.json`，ZIP 根目录仅允许原稿、Fish、Cards、封面、Metadata、descriptor、连续 Clean，及有 HOOK 时的 `hook.mp4`。
10. **官方验证是最后一道门：**调用 `python studio/validate_zip.py "完整中文主标题.zip" --root .`，确认返回 `ok:true`，并完成实际语义/视觉复核后才交付**一个完整 Final ZIP**。未执行官方程序、QA 有缺项、HOOK MP4 未通过媒体检查或普通错误无法修复时，不能称通过、不能交付不合格包。

## Studio 输入契约（并入 V5；`schema_version: 2` 仅为兼容字段）

本节完整纳入当前 Windows Studio 使用的 ZIP/JSON 格式约束。所有制作与验证步骤仍统一属于 **V5**；不得为了名称统一而将 JSON 的 `schema_version: 2` 擅自改成 5，因为当前 Studio 按版本 2 读取。

ZIP 根目录必须包含 `finance_input.json`。所有路径为 ZIP 内相对路径，不能使用绝对路径、反斜杠或 `..`。必须提前提供完整最终素材；软件不生成或补齐内容。

```json
{
  "schema_version": 2,
  "narration": "original_narration.txt",
  "fish_manifest": "fish_manifest.json",
  "visual_cards": "visual_cards.json",
  "thumbnail": "thumbnail.png",
  "metadata": "metadata.json",
  "scenes": [
    {"id": "scene-001", "clean_background": "clean1.png"}
  ]
}
```

Scene 按原稿顺序连续编号。背景和缩略图必须为可读 16:9 图片；缩略图不得超过 50 MB（50,000,000 字节，符合 YouTube Data API `thumbnails.set` 当前上限）。小于或等于该上限的原始 PNG/JPEG 直接上传，不再按旧 2 MB 限制强制压缩。

原稿 TXT 采用 UTF-8，原始完整标题置于首个非空行；每页包含明确的 `Slide 1｜标题` 等标题。**此处“原稿”特指按 `docs/WORK_AUTO_V5.md` 允许的无语义变更规则清理排版、剔除明确非口播页面材料后，完成冻结的 `original_narration.txt`。**冻结前可自动清理纯 Markdown/转义符号以及 `页面文字` / `口播稿` 等非口播标记，无需向用户再次确认；绝不能改写实际口播字词、数据、标点或 Fish tags。**冻结后**须保留 TXT 全部字节和情绪标签，`source_sha256` 与 `source_body_text` 均以该冻结文件为准；原始未清理稿不可替代冻结稿参与哈希比对。开头总标题和副标题以及全部 Slide 标题仅在 Manifest 的 `excluded_heading_lines` 中列出，不能进入 TTS 或字幕。正文不能被排除。此预处理许可不改变任何 Studio ZIP / JSON 字段或官方校验规则。

最终 Fish Manifest：

```json
{
  "schema_version": 2,
  "source_sha256": "原始TXT文件字节的SHA256",
  "excluded_heading_lines": [1, 3],
  "source_body_text": "原稿删除所列标题行后，其余行以换行连接的完整正文",
  "closing_appended": false,
  "segments": [
    {"id":"s1-b1","scene_id":"scene-001","display_text":"第一段。","tts_text":"[emphasis]第一段。","tts_replacements":[]},
    {"id":"s1-b2","scene_id":"scene-001","display_text":"第二段。","tts_text":"第二段。","tts_replacements":[]},
    {"id":"s1-b3","scene_id":"scene-001","display_text":"第三段。","tts_text":"第三段。","tts_replacements":[]},
    {"id":"s1-b4","scene_id":"scene-001","display_text":"第四段。","tts_text":"第四段。","tts_replacements":[]}
  ]
}
```

`source_body_text` 是现有 Fish/字幕完整性校验器的必要字段；必须从原稿直接提取。ID 全局唯一，仅含英文字母、数字、下划线、连字符，长度 1–80。每页严格四段，对应同页四张卡片。不要提供猜测的 duration 或时间；实际时间只能在 Fish 音频生成并测量后形成。`display_text` 不含 Fish 标签；`tts_text` 保留原标签及其位置。读音变更使用 `tts_replacements` 声明 `{ "original":"原写法", "spoken":"读法", "kind":"pronunciation" }`，数字替换须通过等值验证。英文内嵌 2 连读使用 `spoken_link`，英文连字符数字使用 `english_number`。没有替换使用空列表。

独立 HOOK 可选：原稿有 `【HOOK】` 时必须额外提供 `hook.mp4` 并在输入描述中声明 `"hook":"hook.mp4"`，Manifest 开头有一个 `scene_id:"hook"` 的预制分段，随后每页仍四段。HOOK MP4 必须通过格式、分辨率与解码检查；**无需提供 Hook 的 Fish 实测音频时长，ZIP 生产与验收均不得进行音视频时长比较**。

四卡格式沿用成功渲染器：

```json
{"schema_version":1,"scenes":[{"id":"scene-001","cards":[
  {"text":"卡片一","fontSize":38,"emphasis_terms":[],"count_up":false},
  {"text":"卡片二","fontSize":38,"emphasis_terms":[],"count_up":false},
  {"text":"卡片三","fontSize":38,"emphasis_terms":[],"count_up":false},
  {"text":"卡片四","fontSize":38,"emphasis_terms":[],"count_up":false}
]}]}
```

卡片每张 1–2 行。几何、颜色、飞入及实际音频绑定由渲染器负责，软件不重新生成卡片文字。Metadata 必须完整：

```json
{"long":{"title":"YouTube标题，最多100字符","description":"完整Description，最多5000字符"}}
```

无需旧模型规划文件。所有 Manifest、原稿、Metadata、卡片和图片验证在收费 Fish API 调用前完成；缺失或不一致时直接失败。


---

## CLI 用法

在仓库根目录执行：

```bash
# 可选：用原文切点生成 Fish Manifest；cuts.json 是生产工作区的输入，不打包
python scripts/v5_producer.py manifest-from-cuts --narration WORKDIR/original_narration.txt --cuts-json cuts.json --output WORKDIR/fish_manifest.json

# 在调用 ImageGen 前完成文字层失败拦截
python scripts/v5_producer.py preflight WORKDIR

# 单张素材的缓存参数由完整 spec.json 定义，包括标题、对应原文、Prompt、版本等
python scripts/v5_producer.py cache-get --cache CACHE_DIR --spec spec.json --output WORKDIR/clean-001.png
python scripts/v5_producer.py cache-put --cache CACHE_DIR --spec spec.json --image WORKDIR/clean-001.png --qa-approved

# 核对最终根目录白名单和 QA 哈希，再打包并实际调用官方验证
python scripts/v5_producer.py package WORKDIR --qa-report qa-report.json --output-dir FINAL_DIR
```

`cuts.json`：

```json
{
  "scenes": [{"id":"scene-001","cuts":[45,91,136]}],
  "tts_replacements": {}
}
```

切点是每页标题之后的原始文本（含换行与 Fish tags）的**零基 Unicode 字符位置**，示例数字不可直接套用。切点由语义规划确定，程序只切片不重写；不同 Slide 必须有各自条目。

Clean 的 spec.json 每图唯一。无足够实测数据时只能做非定量财经叙事图（不得画虚构财报数字或曲线）：

```json
{
  "name":"clean-001.png",
  "source_slice":"此处放本页真实完整源文本",
  "scene_heading":"此处放本页原始标题",
  "visual_prompt":"non-photorealistic financial editorial infographic; left 40% empty for cards, right 60% factual financial context; no invented numerical graphs or fake documentary scenes; 本页真实主题与标题",
  "prompt_version":"clean-v5.3-finance",
  "generator":"Image Generation",
  "generation_parameters":{"aspect_ratio":"16:9"},
  "style":"financial_editorial",
  "qa_profile":"finance-clean-v3",
  "visual_plan":{"format":"news_context","question":"本页究竟发生了什么？","hero_fact":"本页真实核心事实","render_method":"imagegen_only","chart":null}
}
```

经来源核验并具备充分实测数值，才允许将 style 设为 financial_chart、format 设为 earnings_comparison、render_method 设为 verified_chart_overlay，同时提供 chart：

```json
"chart":{
  "kind":"bar", "title":"季度营收比较", "unit":"亿美元",
  "labels":["2025 Q3","2026 Q3"], "values":[10.4,14.7],
  "source_label":"公司投资者关系公告（示例）",
  "source_url":"https://example.com/investors/earnings", "as_of":"2026-10-30"
}
```

注意上面 10.4／14.7 仅为 schema 演示，**绝不能直接当作真实营收用**；实际制作必须替换成经核对的真实数值、来源与日期。来源与原稿对不上时停止画量化图，改用合格的非定量叙事视觉选型，不得冒填审计结果。

每张图单独调用 Image Generation 制作底图。对 verified_chart_overlay：

```bash
python scripts/finance_chart_overlay.py --spec spec.json --base WORKDIR/clean-001-base.png --output WORKDIR/clean-001.png --receipt OUTSIDE_ZIP/render-clean-001.json
python scripts/v5_producer.py cache-put --cache CACHE_DIR --spec spec.json --image WORKDIR/clean-001.png --render-receipt OUTSIDE_ZIP/render-clean-001.json --qa-approved
```

只把最终 clean-001.png 放进 ZIP，底图、render receipt、spec 和来源证据均留在 ZIP 外。news_context/industrial_chain 等非量化模式仍用纯 ImageGen，但必须遵守 finance-clean-v3 的选型和 QA。**不要**用未验证的数字图冒充已渲染核验。
`thumbnail.png` 应使用**不同于 Clean** 的独立 `spec.json`，例如：

```json
{
  "name":"thumbnail.png",
  "source_slice":"本期冻结原稿完整主题与相关事实依据",
  "scene_heading":"本期完整中文视频标题",
  "visual_prompt":"photorealistic financial-news editorial portrait of a specific verified real public figure relevant to the story; recognizable accurate face, clear close-up, natural photographic skin and lighting; compelling Chinese headline no longer than 15 characters; verified relevant market data and logos; no fabricated news event, meeting or documentary photo",
  "prompt_version":"thumbnail-v5.2-real-person",
  "generator":"Image Generation",
  "generation_parameters":{"aspect_ratio":"16:9"},
  "style":"photoreal_editorial_portrait",
  "qa_profile":"yt-editorial-portrait-v1"
}
```

`qa-report.json` 留在 ZIP 外，示例仅一页：

```json
{
  "source_sha256":"必须填原稿实际SHA256",
  "images":{
    "clean-001.png":{"sha256":"图片实际SHA256","title_ok":true,"composition_ok":true,"topic_ok":true,"science_ok":true,"non_photorealistic_ok":true,"no_fake_documentary_ok":true,"financial_visual_selection_ok":true,"verified_figures_ok":true,"chart_geometry_ok":true,"legibility_ok":true,"no_generic_ai_art_ok":true},
    "thumbnail.png":{"sha256":"封面实际SHA256","title_ok":true,"composition_ok":true,"topic_ok":true,"science_ok":true,"real_person_portrait_ok":true,"identity_accuracy_ok":true,"portrait_relevance_ok":true,"photographic_quality_ok":true,"no_fake_documentary_ok":true}
  },
  "cards":{
    "s1-b1":{"facts_ok":true,"fit_ok":true},
    "s1-b2":{"facts_ok":true,"fit_ok":true},
    "s1-b3":{"facts_ok":true,"fit_ok":true},
    "s1-b4":{"facts_ok":true,"fit_ok":true}
  },
  "metadata_ok":true,
  "hook":null
}
```

`true` 必须是实际审核结论，不能自动造假。若有独立 HOOK，`hook` 改为 `{ "validated":true }`，表示已审核 Hook MP4 且由打包器再次验证其媒体文件。**不调用 Fish Audio，不要求 `actual_audio_seconds`、`video_seconds`，不设置任何 Hook 音视频时长比较门禁；历史 QA 回执中的旧时长字段仅为兼容而忽略，不参与验收。**

## 性能优化的边界

- 生图**实际执行**仍需 ChatGPT Image Generation / Work；生产器管理预检、文字切片、复用、QA 与最终打包，数值图可由独立的 Pillow 右侧叠图工具从经验证数据渲染，**不自带**图片生成 API / Fish API、不能承诺后台排队，也不会改变 Image Generation 并发上限。
- 已审核素材以 cache spec + 图片 SHA 双重确认；旧规格/旧 Prompt/旧 QA 策略不自动命中。单图失败不会清空别图的缓存，ZIP 根目录不夹带内部 Receipt。
- 不为速度降低文字科学准确性，不跨 Segment 借事实；官方验证只能证明结构/程序校验通过，语义/视觉审阅不能免除。
- ZIP 始终用原稿中文完整主标题命名，只替换 Windows 不合法字符；`scene-001`、`clean-001.png` 连续对应。Windows Studio 依旧作为最终导入者，不自动创作素材。