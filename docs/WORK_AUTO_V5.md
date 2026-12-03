# Finance Image Pipeline (Long-only) — V5 历史四卡制作标准

> **历史文档，仅供已冻结 Style 1/2 四卡任务及旧素材生产链参考。**
> 当前 Windows Studio 的**新任务只允许 Style 3（图片+视频）和 Style 4（数学板书）**。
> 不要依照本页的四卡、Clean 背景、独立 HOOK、手工 Fish Manifest 或 `v5_producer.py` 规则制作新 Style 3 ZIP。
> 新任务的输入格式与免费校验要求以 [当前使用说明](使用说明.md) 和对应源码校验器为准；不要为适配旧规范关闭校验。

**历史范围：**以下 V5 规则只描述旧版四卡制作及归档资产，不再作为所有 Long 视频的唯一生产标准。已冻结任务按原有快照安全恢复，现有 Style 3/4 新任务则采用各自独立的输入格式。

**历史使用原则：**仅处理旧 V5 四卡素材时才阅读 `scripts/v5_producer.py` 及本页后续步骤；新 Style 3/4 任务不应进入旧 producer。

**批量视频默认规则：**如果用户一次提交多篇独立视频稿而没有另行限制，则自动**全部制作**，禁止反复询问「做一篇还是全部」。每篇分别制作一套可导入 Studio 的独立 Final ZIP、分别运行文本预检、图片 QA 和 Studio 官方 ZIP 验证；全部合格后将这些独立 ZIP 原封不动装进**一个外层合集 ZIP**，只向用户交付这个合集 ZIP。外层合集只用于分发，不是 Studio 可直接导入的视频 ZIP；解压后分别导入内层各包。任何一篇不能通过门禁时，不得谎称全批完成，也不得以不合格包凑数；明确报告阻断原因。

## 目标和不可变约束

FULL_AUTO_CONTINUE，一次制作 Long 视频可直接导入的**唯一合格 Final ZIP**；没有合格包时只报告阻断原因。绝不生成 Short，不调用 Fish API，不执行 Remotion，不上传 YouTube；不得凭猜测替换研究事实，不提前伪造音频时长。独立 HOOK 一律需要用户提供有效 MP4，无 MP4 不交付。允许先执行下述**冻结前排版清理**（自动授权，不需向用户确认），随后冻结 `original_narration.txt`；从冻结时起其文件字节及 SHA256 必须不变。每个普通 Slide 仍四段 Fish / 四张 Cards、一页一张独立 ImageGen Clean，封面另行独立生成。Clean 按财经、科技、政治、历史、社会、科学六类内容决定最佳视觉，左侧约40%供动态 Cards，顶部居中本页语义一致的单行展示标题（过长须精简，但冻结原稿标题不变）；右侧画面可用经核实新闻档案、专业图解、工业视觉、地图和代码绘制的精确数字图表，不强制统一财经插画或非写实画法。连续页面必须进行真实的视觉多样性检查，严禁伪造纪实现场或金融数据。**Thumbnail 则必须采用专业新闻摄影质感的人物肖像：每张至少一位与本期真实主题直接相关、身份真实可核验、面部清晰可辨的公众人物，配合符合该题材且已核实的视觉元素与短标题。**两种图片分别走独立视觉 QA 与缓存标准。原有文字、科学与 Metadata 要求全部保留。

## YouTube 合成内容视觉安全门（2026-11-01；Clean 与 Thumbnail 分轨）

**目的：**避免捏造新闻纪实场景，同时让 Thumbnail 具备真实财经媒体的摄影质感和清晰的人物肖像。合成内容的使用不等于真实新闻照片；遇到 YouTube 要求披露的逼真合成内容必须如实披露，不允许为了避免标记而虚假选择 No。机器预检不能代替人工辨认人物身份与视觉事实。

**Clean Slide 硬规则（多题材视觉版 multigenre-clean-v5，继承多题材自由构图并新增单行标题／Cards 防重叠门禁）：**

1. **内容决定风格，不强套财经：**按财经（finance）、科技（technology）、政治（politics）、历史（history）、社会（social）、科学（science）逐页选择专业视觉。财经适合可核验图表和企业产业链；科技适合真实设备参考、工业结构和技术示意；政治适合可核验制度图、真实政经新闻资料；历史适合可信档案、报纸、历史地图和时间线；社会事件适合真实场景来源与制度/人物关系图；科学适合准确的技术、实验原理图。选项是语义分类而非必须以一种同类美术处理全片。不要把韩国民主或美丽岛事件强制画成金融报表。
2. **真正自由的视觉构图：**以 16:9 为目标、允许下述 5% 尺寸与比例容差；顶部居中的本 Slide 单行展示标题（允许不改语义地精简原稿标题）、左侧约40%无主要视觉信息的 Cards 安全区。其余配色、材料、画面角度、摄影／档案／图解／地图／时间线／文字主导构图根据内容变化。不能默认连续深蓝金色、金色光带、人物背影剪影、虚拟楼群、模板化右侧拼贴和玻璃卡片。

   **单行标题 + Cards 防重叠硬门禁（Clean 独有，所有题材通用）：**以 1920×1080 为**比例坐标基准**（最终 Clean 可有 ≤5% 的尺寸偏差，标题与 Cards 安全区按实际尺寸映射并复核），区分两个标题：`scene_heading` 必须保留**冻结原稿完整 Slide 标题**（内容审计／缓存所用，绝不修改）；`display_title` 是**实际画在 Clean 图上的短标题**，允许删去赘词或压缩句式，但不得更改原意、主体、数字、日期、立场、因果或事实强度。原稿过长时应**自动精简展示标题，不用向用户询问**，绝不能为了塞进一行而修改冻结原稿。`display_title` 必须完整显示为**一行**，绝对禁止两行／自动换行／叠行／裁切／省略号；生成前限制视觉宽度为最多 80 个半角单位（中文宽字符计两个单位），渲染后仍须实际审图。展示标题必须完全处在 `x=80–1840、y=24–160` 的顶部标题安全区内（包括字形、描边、阴影和装饰）；**第一张 Card 从 y=224 开始**（四张 Card 坐标由 `scripts/pipeline/visual_cards.py` 定义），标题与 Cards 预留至少 **64px** 垂直净距。先简化展示文案，再自适应字号（一般 30–60px）；不得通过降到难以阅读的字号、将标题移入 Cards 区域或改成双行来解决。若展示标题不符合安全区或仍与 Cards 重叠，该 Clean 判定不合格，仅修复这一页图片。Thumbnail 不受本规则约束。
3. **跨页多样性强制预检：**在**文本 Fish/Cards 预检后、生图前**，为每个 Slide 单独建立 visual_plan，包括 subject、format、question、hero_fact、visual_language、palette、composition、motifs、sources、render_method、chart；运行 `visual-plan-check` 检查连续编号、对应冻结稿标题、相邻重复配色和构图、重复通用元素与复用新闻照片来源。生成后仍须整片联系人审图：机器检查不能代替实际画面判断；相邻页面视觉相似时仅重做失败图，不降低标准。
4. **真实的专业新闻视觉：**优先合法可用的真实、已核验新闻/档案/人物/建筑/设备资料；来源必须核实人物、日期、地点、事件、版权和许可。允许摄影质感，但**不能**把 ImageGen 合成的场景、暴力事件、会面、集会、口供或新闻事件充当纪实照片；不能凭空造史料、Logo 或未经发生的政治动作。真实照片/史料需要在 ZIP 外保留来源、合法使用依据和视觉审阅记录。没有合法可用照片时选清楚标注的编辑示意与可核验地图／时间轴，不要生成伪纪实。
5. **数值图表严格真实：**财报、行情、宏观事实所需的精确 bar／line 由已验证来源与数值通过 `scripts/finance_chart_overlay.py` 计算画在独立 ImageGen Clean 底图的右侧；不得让 ImageGen 猜测刻度、收益率或涨跌方向。至少两组数值用于柱状图、三个真实时间点用于折线，标注单位、统计日期和来源。暂不支持的图型不能标记为已验证图表。单独允许该右侧数字图程序叠加，不许九宫格切割、跨页拼图、任意 Python 插画。
6. **逐图 Prompt/QA：**spec 的 style 必须与本题材的 format 对应，Clean `qa_profile=multigenre-clean-v5`。Clean spec 额外必须有 `display_title`，其语义须与原稿 `scene_heading` 一致但可更简洁。Prompt 必须包含 `visible title: <display_title>`，**只渲染该展示标题**，不能无意把长篇 `scene_heading` 全部画上去；实际成图文字应由人核对一致性。Prompt 包含 `16:9`、`top title`、`left 40%` 及 `no fabricated documentary` 等实际语义约束，不强制 `financial editorial` 或 `non-photorealistic`。逐图 QA 保留原有标题、构图、主题、科学真实性和无伪纪录字段，另核对 `subject_visual_fit_ok`、`source_provenance_ok`、`verified_figures_ok`、`chart_geometry_ok`、`legibility_ok`、`no_generic_ai_art_ok`、`cross_slide_diversity_ok`、`single_line_title_ok`、`title_cards_clearance_ok`、`title_semantics_ok`（人工核对精简展示标题未改变原稿事实与含义）。必须真实审图，不得程序自动打全 true。旧 finance-clean-v3 与 multigenre-clean-v4 的 Clean 缓存均失效，只有新版 spec 及真实单行标题安全区审核均通过才可复用。
7. **尺寸与单图测试：** **1920×1080 是推荐目标，不是精确像素硬门禁。**最终 Clean PNG 的宽、高分别允许相对 1920、1080 **上下偏差不超过 5%（含边界）**，而且宽高比相对 16:9 的偏差也不超过 5%。这类图可直接 `cache-put` 并通过 Final ZIP 验证，**不必为了轻微尺寸差异重新生图或强制放大缩小**；标题／Cards 坐标须按实际画面及 Remotion 的 contain 显示效果审核，仍保证单行、可读、无重叠。超出最终尺寸容差但原始图清晰、宽高比相差不超过 5% 的素材，优先通过 `normalize-clean` 不裁切转换为 1920×1080，再审图，只有比例误差过大、转换后文字变形或实际视觉质量不合格才重生。其它格式、Fish／Cards／真实事实审核门禁不变。只要求单张 Clean／Thumbnail 测试时只交付该图；完整视频仍执行全部预检和官方 ZIP 验证。
8. **制作 Skill：**`skills/multigenre-clean-visuals/SKILL.md` 为实现指引，任何冲突以本 V5 文件为准。外部 Skills 只是素材设计方法参考，不自动安装不可信工具，不添加第二份权威规范。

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
- **绝对不可借机改写：** 保留全部实际口播文字、字词顺序、数字、单位、事实、正文标点及 Fish 情绪标签（如 `[confident]`、`[analytical, confident, measured]`）的文本与位置。不得同义改写、润色、删句、补充论点、修改数据或把口播中的列表当作页面摘要删除。可以调整非语义空格、仅用于排版的换行与标题标记；不得把原稿的实际文字作为“排版”删掉。
- **歧义处理：** 先优先采用能完整保留口播文字的非破坏性清理；若无法可靠判断某段是否口播、某个反斜杠是否内容，**保留原样**，仅处理其他无歧义处。只有确实无法形成可校验的 Studio 输入时才按既有阻断规则报告具体问题；不要为了常见排版符号反复征求许可。
- **冻结与核验：** 清理完成后再写入 UTF-8 `original_narration.txt` 并计算 SHA256；Manifest 的 `source_sha256`、`source_body_text`、Fish 切片和最终 Studio 校验均严格基于**这份冻结后的完整文件**。原始输入与清理记录可留在 ZIP 外作为核对资料，不能混入 Final ZIP；冻结后不得再做任何清理或回写。

以上只改变**输入预处理许可**，不放宽 Fish 四段、Cards、图片独立生成、原稿哈希、Studio 官方验证、质量检查或最终 ZIP 条件。

## 顺序与并发调度

1. **冻结前检查和自动排版清理：**确认完整中文主标题、Slide 连续编号、是否存在独立 HOOK 和对应 `hook.mp4`；按上节规则自动清理无歧义的排版/转义符号、剔除明确非口播的页面文字区块，不另行询问。确认实际口播内容、标点、Fish tags 未改变后才冻结 TXT 并写 SHA256。冻结后 TXT 原字节不可变；严禁为了改善 Manifest 或图片而回改原稿。
2. **先规划四段，再按原文切片：**按完整句、自然段和语义停顿选择每页3个切点。可用 `scripts/v5_producer.py manifest-from-cuts` 从冻结原文切出每页4段（Unicode 字符 offset，相对本页标题后的源文本，含原始换行和 Fish tags）。`display_text` 只去 tags，`tts_text` 原样保留 tags；如需发音替换，用声明的、语义等价的 `tts_replacements`。切点不能切开词、数字、单位或 Fish tags，不合理分四段就停止。
3. **Cards：**严格逐一只概括本 Segment `display_text`，不跨段，最多两行；优先38号，文案先缩短再调字号。Metadata 可以根据已冻结内容并行准备。
4. **免费文字预检及视觉规划预检：**在任何生图前调用 `python scripts/v5_producer.py preflight WORKDIR`，检查 SHA、排除行号、原文重建、标签和读音、四段顺序、四卡结构与适配；**如有独立 HOOK，在这一步直接检查 MP4 格式、1920×1080 和完整视频解码**，不要等生图后才发现视频无效。随后按整片逐页创建独立视觉 spec，调用 `python scripts/v5_producer.py visual-plan-check --spec-dir PLANS --narration WORKDIR/original_narration.txt`，拦截模板化配色、布局、通用光带/剪影等重复模式。错误仅修改未冻结的 Fish / Cards 或视觉规划；不能回写冻结稿。
5. **图片复用优先：**`visual-plan-check` 先逐字对照冻结稿每页正文与 Clean spec 的 `source_slice`（包括正文标点、Fish tags 与换行），以及 `scene_heading` 中原稿完整 Slide 标题；`display_title` 另作为展示内容和缓存键的一部分，不更改冻结源；标题相同但正文变化必须阻断，禁止用旧规划或旧缓存继续生产。随后根据**本页原文字节对应文本、标题、完整视觉 Prompt、Prompt 版本、视觉风格、生成参数和 QA 规则版本**构建每个 `clean-XXX.png` 的独立 cache key；封面另用完整语义来源与封面 Prompt 构建 key。先尝试 `cache-get`，经内容哈希确认且已审核通过的素材才复用；缓存缺失时按页独立调用 Image Generation。
6. **有界并行生成：**Clean 与 Thumbnail 可以并行排队，每张须独立 Image Generation；题材决定是否采用可信的新闻素材、历史档案参考、摄影质感或编辑图解，只有经核验的 Clean 数值图表可用指定代码绘图／右侧叠加，禁止九宫格切割、任意 Python 插画、不同 Slide 拼贴。不得超出工具当前并发额度；若出现限制则降低并发，不能反复盲目重试。先完成的图片立即进行格式、5% 尺寸及比例容差、视觉语义检查。失败仅重做该图；通过后 `cache-put --qa-approved` 记录哈希（在最终ZIP以外）。
7. **可独立复核：**每张 Clean 核对**精简后的 `display_title` 与冻结原稿标题语义一致、画面一行完整显示、位于 y=24–160、与 y=224 开始的 Cards 至少相隔64px**、左右构图、左侧干净、题材与视觉选型相符、事实和来源可追溯、精确数字图表比例正确、没有伪造纪实现场；审核每张图及连续多页的实际配色／光带／剪影／背景／拼贴重复度，失败只修该图；每张 Card i 对照 Fish Segment i 核对主体、数字、单位、因果、范围及明确程度并检查 text-fit；每张 Thumbnail 核对至少一位与新闻相关的真实公众人物头像、人物身份与肖像准确度、摄影质感、中文标题不超过15字、不夸大、不伪造新闻现场；Metadata 必须至少8个不同相关 hashtag、无 Fish tags。合成封面不能冒充真实新闻照片。机器只能做格式尺寸等检查，语义和视觉仍需审阅确认。
8. **HOOK：**上述免费预检已提前核验 HOOK MP4，最终官方 Studio ZIP 验证仍会独立复查，不在生产器 QA 阶段重复解码同一视频。HOOK 只验证视频可解码、1920×1080 和视频文件有效；**不测量、不要求、不比对 Hook 的 Fish 实际音频时长**，不得以未取得 Fish 音频时长为由阻断 ZIP。
9. **QA 留痕和打包：**在**工作区外**生成 QA 回执（每图 SHA/全部规定的视觉检查、跨页实际视觉审核、每 Card 事实与适配检查、Metadata 与可选 HOOK），不得作为 ZIP 成员。制作 `finance_input.json`，ZIP 根目录仅允许原稿、Fish、Cards、封面、Metadata、descriptor、连续 Clean，及有 HOOK 时的 `hook.mp4`。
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
    {"id": "scene-001", "clean_background": "clean-001.png"}
  ]
}
```

Scene 按原稿顺序连续编号。**最终 Clean 背景须是 PNG，遵循上文的 5% 尺寸与宽高比容差；最终包使用 `clean-001.png` 等连续文件名。**本 V5 打包器要求 `thumbnail.png` 为 PNG 且精确 16:9，大小允许 **≤50,000,000 字节**，不采用旧 2 MB 限制。Studio 自身接受的其他图片格式不等同于 V5 Final ZIP 生产要求。

原稿 TXT 采用 UTF-8，原始完整标题置于首个非空行；每页包含明确的 `Slide 1｜标题` 等标题。**此处“原稿”特指按 `docs/WORK_AUTO_V5.md` 允许的无语义变更规则清理排版、剔除明确非口播页面材料后，完成冻结的 `original_narration.txt`。**冻结前可自动清理纯 Markdown/转义符号以及 `页面文字` / `口播稿` 等非口播标记，无需向用户再次确认；绝不能改写实际口播字词、数据、标点或 Fish tags。**冻结后**须保留 TXT 全部字节和情绪标签，`source_sha256` 与 `source_body_text` 均以该冻结文件为准；原始未清理稿不可替代冻结稿参与哈希比对。开头总标题和副标题以及全部 Slide 标题仅在 Manifest 的 `excluded_heading_lines` 中列出，不能进入 TTS 或字幕。正文不能被排除。此预处理许可不改变任何 Studio ZIP / JSON 字段或官方校验规则。

最终 Fish Manifest：

```json
{
  "schema_version": 2,
  "source_sha256": "冻结后original_narration.txt文件字节的SHA256",
  "excluded_heading_lines": [1, 3],
  "source_body_text": "原稿删除所列标题行后，其余行以换行连接的完整正文",
  "closing_appended": false,
  "segments": [
    {"id":"s1-b1","scene_id":"scene-001","display_text":"第一段。","tts_text":"[calm, engaging storytelling]第一段。","tts_replacements":[]},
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

# 按整篇逐页规划后进行跨页视觉多样性预检，不得跳过
python scripts/v5_producer.py visual-plan-check --spec-dir PLANS --narration WORKDIR/original_narration.txt

# 仅在尺寸超出允许范围时选择无裁切规范化；5% 以内合格 Clean 无须转换或重生
python scripts/v5_producer.py normalize-clean --input BASE.png --output clean-001.png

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

Clean spec **每张单独规划，保留在 Final ZIP 外**。历史／政治（只有正确史料才可使用 photo/archive 模式）示例：

```json
{
  "name":"clean-001.png",
  "source_slice":"从冻结稿逐字提取的该页正文",
  "scene_heading":"Slide 1｜原稿真实完整标题",
  "display_title":"精简后的单行展示标题",
  "visual_prompt":"16:9 historical editorial concept; top visible title: 精简后的单行展示标题; single-line title inside x=80-1840px and top 0-160px, no wrapping; cards y=224px, keep at least 64px clear gap and left 40% empty for Cards; right 60% historical timeline; no fabricated documentary scenes or invented newspaper photos; render ONLY the visible title as text and preserve factual meaning",
  "prompt_version":"clean-v5.6-short-title", 
  "generator":"Image Generation",
  "generation_parameters":{"aspect_ratio":"16:9"},
  "style":"historical_editorial",
  "qa_profile":"multigenre-clean-v5",
  "visual_plan":{
    "subject":"history",
    "format":"historical_timeline",
    "question":"运动如何在镇压后继续？",
    "hero_fact":"仅填写本页已核实的真实历史事实",
    "render_method":"imagegen_only",
    "chart":null,
    "visual_language":"document_spread",
    "palette":"warm_archival",
    "composition":"timeline",
    "motifs":["typed_records","archival_map"],
    "sources":[]
  }
}
```

如采用真实可使用的照片／档案，visual_language 可设为 `verified_news_photo` 或 `verified_archive`，sources 至少一项须有 HTTPS URL、kind（photo/document）、rights（licensed/public_domain/owned/permission）、description；单纯 `reference_only` 只能核实参考，不可直接复制。无合规来源则使用非纪实概念图。

**精确财经数字例：**当 subject=finance、format=earnings_comparison、style=financial_chart、visual_language=data_visualization、render_method=verified_chart_overlay 时，chart 须包含：

```json
"chart":{
  "kind":"bar","title":"经核实的季度业绩对比","unit":"亿美元",
  "labels":["上一年Q3","本年Q3"],"values":[10.4,14.7],
  "source_label":"公司正式财报（仅演示）",
  "source_url":"https://example.com/ir/report",
  "as_of":"2026-10-30"
}
```

**重要：**10.4／14.7 和 example.com 仅用于说明 JSON 字段，实际运行禁止当作真实市场数据；必须先核实来源、数值和日期，不能把示例报表冒充真财报。

```bash
# 经 ImageGen 生成独立底图后，仅在本页右侧叠加真实图表
python scripts/finance_chart_overlay.py --spec PLANS/clean-001.json --base BASE/clean-001-base.png --output WORKDIR/clean-001.png --receipt OUTSIDE_ZIP/render-clean-001.json
python scripts/v5_producer.py cache-put --cache CACHE_DIR --spec PLANS/clean-001.json --image WORKDIR/clean-001.png --render-receipt OUTSIDE_ZIP/render-clean-001.json --qa-approved
```

`visual-plan-check` 会在生图前检查 `source_slice` 与冻结稿每页正文完整一致（标题不变但正文变更也必须拒绝），并检查 `scene_heading` 与原稿完整标题一致、`display_title` 是否符合单行长度门禁，Prompt 是否包含 `visible title: <display_title>`、`single-line title`、`top 0-160px`、`cards y=224px`；`x=80–1840` 的横向安全区和由 `160→224` 推得的 `64px` 间距属于**实际画面审核标准**，不再要求在每条 Prompt 中重复照抄英文坐标字样；生图后由独立逐图人工视觉 QA 核实实际文字是否为单行及其与 Cards 的净距。不能靠 Prompt 自称通过。`visual-plan-check` 使用 PLANS 目录内 `clean-001.json` ... `clean-NNN.json`，其 name 与冻结稿标题必须对应。只把最终 Clean PNG 打包，底图、spec、照片来源、审核记录和 render receipt 都留在 ZIP 外；`true` 仅在真实 QA 完成后填写。**单图试做只交付图片，不需要构建 Final ZIP。**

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
    "clean-001.png":{"sha256":"图片实际SHA256","title_ok":true,"composition_ok":true,"topic_ok":true,"science_ok":true,"no_fake_documentary_ok":true,"subject_visual_fit_ok":true,"source_provenance_ok":true,"verified_figures_ok":true,"chart_geometry_ok":true,"legibility_ok":true,"no_generic_ai_art_ok":true,"cross_slide_diversity_ok":true,"single_line_title_ok":true,"title_cards_clearance_ok":true,"title_semantics_ok":true},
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

- 生图**实际执行**仍需 ChatGPT Image Generation / Work；生产器管理预检、逐页视觉多样性规划、文字切片、复用、QA 与最终打包，数值图可由独立的 Pillow 右侧叠图工具从经验证数据渲染，**不自带**图片生成 API / Fish API、不能承诺后台排队，也不会改变 Image Generation 并发上限。
- 已审核素材以 cache spec + 图片 SHA 双重确认；旧规格/旧 Prompt/旧 QA 策略不自动命中。单图失败不会清空别图的缓存，ZIP 根目录不夹带内部 Receipt。
- 不为速度降低文字科学准确性，不跨 Segment 借事实；官方验证只能证明结构/程序校验通过，语义/视觉审阅不能免除。
- ZIP 始终用原稿中文完整主标题命名，只替换 Windows 不合法字符；`scene-001`、`clean-001.png` 连续对应。Windows Studio 依旧作为最终导入者，不自动创作素材。