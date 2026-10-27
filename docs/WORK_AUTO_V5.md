# Finance Image Pipeline (Long-only) — Work AUTO V5

**生产权威：**`main/docs/V2_ZIP_SCHEMA.md` 与当前 `main` 代码；本文件仅优化生成端的步骤和质量门禁，不修改 V2 JSON / ZIP 契约，不修改 Windows Studio。若有冲突，以 V2 契约为准；本规范明确允许**冻结前**无语义变更的排版清理，**冻结后**仍严格遵守原稿绝对不可修改。

## 目标和不可变约束

FULL_AUTO_CONTINUE，一次制作 Long 视频可直接导入的**唯一合格 Final ZIP**；没有合格包时只报告阻断原因。绝不生成 Short，不调用 Fish API，不执行 Remotion，不上传 YouTube；不得凭猜测替换研究事实，不提前伪造音频时长。独立 HOOK 一律需要用户提供有效 MP4，无 MP4 不交付。允许先执行下述**冻结前排版清理**（自动授权，不需向用户确认），随后冻结 `original_narration.txt`；从冻结时起其文件字节及 SHA256 必须不变。每个普通 Slide 仍四段 Fish / 四张 Cards、一页一张独立 ImageGen Clean，封面另行独立生成。Clean 左侧约40%供动态 Cards，右侧约60%自然写实主体、顶部居中本页标题。原有文字、视觉、科学与 Metadata 要求全部保留。

## 冻结前排版清理：已获默认授权，不再询问

**核心判据：不得改变实际口播的意思和内容。** 用户提供的稿件可能含 Markdown、复制粘贴转义和同时给编辑看的页面材料。先从输入稿区分“实际口播”与“纯排版/非口播辅助材料”，在写入最终 `original_narration.txt` **之前**自动完成无语义变更的清理；这一步不算冻结后修改。**碰到下列明确情形，直接做、继续 FULL_AUTO_CONTINUE，禁止为这类清理中断询问用户。**

- **可清理的纯格式：** 多余的 Markdown 标题标记 `#` / `##`、粗体标记 `**`、缩进、列表排版符号、冗余空行；因粘贴或 Markdown 转义产生的 `\\#`、`\\*`、行末孤立 `\\` 等**确认为转义/续行**的反斜杠；将这种转义换行恢复为实际换行，并把无歧义的 Slide 标题规范化为连续 `Slide N｜标题`。仅清除标记，不删除标记包裹的实际口播文字。反斜杠若属于内容本身（例如路径、公式、代码、单位），不能删除。
- **混合页面文字与口播稿：** 如同一 Slide 同时有独立的 `页面文字` 段落、页面项目符号摘要和明确标注的 `口播稿` 段落，**以口播稿段落为唯一口播来源**。移除 `页面文字` 区块及其项目符号、`口播稿` / `页面文字` 等非口播标签，保留 Slide 标题和口播正文。不可将页面摘要重复拼入旁白，也不可误删口播段内的列表内容；界限必须清楚。
- **绝对不可借机改写：** 保留全部实际口播文字、字词顺序、数字、单位、事实、正文标点及 Fish 情绪标签（如 `[confident]`、`[emphasis]`）的文本与位置。不得同义改写、润色、删句、补充论点、修改数据或把口播中的列表当作页面摘要删除。可以调整非语义空格、仅用于排版的换行与标题标记；不得把原稿的实际文字作为“排版”删掉。
- **歧义处理：** 先优先采用能完整保留口播文字的非破坏性清理；若无法可靠判断某段是否口播、某个反斜杠是否内容，**保留原样**，仅处理其他无歧义处。只有确实无法形成可校验的 V2 输入时才按既有阻断规则报告具体问题；不要为了常见排版符号反复征求许可。
- **冻结与核验：** 清理完成后再写入 UTF-8 `original_narration.txt` 并计算 SHA256；Manifest 的 `source_sha256`、`source_body_text`、Fish 切片和最终 V2 校验均严格基于**这份冻结后的完整文件**。原始输入与清理记录可留在 ZIP 外作为核对资料，不能混入 Final ZIP；冻结后不得再做任何清理或回写。

以上只改变**输入预处理许可**，不放宽 Fish 四段、Cards、图片独立生成、原稿哈希、V2 官方验证、质量检查或最终 ZIP 条件。

## 顺序与并发调度

1. **冻结前检查和自动排版清理：**确认完整中文主标题、Slide 连续编号、是否存在独立 HOOK 和对应 `hook.mp4`；按上节规则自动清理无歧义的排版/转义符号、剔除明确非口播的页面文字区块，不另行询问。确认实际口播内容、标点、Fish tags 未改变后才冻结 TXT 并写 SHA256。冻结后 TXT 原字节不可变；严禁为了改善 Manifest 或图片而回改原稿。
2. **先规划四段，再按原文切片：**按完整句、自然段和语义停顿选择每页3个切点。可用 `scripts/v5_producer.py manifest-from-cuts` 从冻结原文切出每页4段（Unicode 字符 offset，相对本页标题后的源文本，含原始换行和 Fish tags）。`display_text` 只去 tags，`tts_text` 原样保留 tags；如需发音替换，用声明的、语义等价的 `tts_replacements`。切点不能切开词、数字、单位或 Fish tags，不合理分四段就停止。
3. **Cards：**严格逐一只概括本 Segment `display_text`，不跨段，最多两行；优先38号，文案先缩短再调字号。Metadata 可以根据已冻结内容并行准备。
4. **免费文字预检：**在任何生图前调用 `python scripts/v5_producer.py preflight WORKDIR`，检查 SHA、排除行号、原文重建、标签和读音、四段顺序、四卡结构与适配。错误只修改未冻结的 Fish / Cards；如果确实不能四等合理段，停止并报告，不损坏原稿。
5. **图片复用优先：**根据**本页原文字节对应文本、标题、完整视觉 Prompt、Prompt 版本、视觉风格、生成参数和 QA 规则版本**构建每个 `clean-XXX.png` 的独立 cache key；封面另用完整语义来源与封面 Prompt 构建 key。先尝试 `cache-get`，经内容哈希确认且已审核通过的素材才复用；缓存缺失时按页独立调用 Image Generation。
6. **有界并行生成：**Clean 与 Thumbnail 可以并行排队，每张须独立 Image Generation，禁止九宫格切割、Python 绘画、裁剪拼贴。不得超出工具当前并发额度；若出现限制则降低并发，不能反复盲目重试。先完成的图片立即进行16:9尺寸/格式检查和视觉语义检查。失败仅重做该图；通过后 `cache-put --qa-approved` 记录哈希（在最终ZIP以外）。
7. **可独立复核：**每张 Clean 核对中文标题、左右构图、左侧干净、画面自然、事实和科学确定性；每张 Card i 对照 Fish Segment i 核对主体、数字、单位、因果、范围及明确程度并检查 text-fit；封面检查中文可读、标题不超过15字、不夸大；Metadata 必须至少8个不同相关 hashtag、无 Fish tags。外部 AI 图是合成画面，不声称真实新闻或实验实拍。机器只能做格式尺寸等检查，语义和视觉仍需审阅确认。
8. **HOOK：**生成端必须检查视频可解码、1920×1080。完整可用的 ZIP 还需实际 HOOK 音频时长与视频时长比对；没有实际测量结果时不得以估计时长冒充认证。
9. **QA 留痕和打包：**在**工作区外**生成 QA 回执（每图 SHA/4项视觉检查、每 Card 事实与适配检查、Metadata 与可选 HOOK），不得作为 ZIP 成员。制作 `finance_input.json`，ZIP 根目录仅允许原稿、Fish、Cards、封面、Metadata、descriptor、连续 Clean，及有 HOOK 时的 `hook.mp4`。
10. **官方验证是最后一道门：**调用 `python studio/validate_zip.py "完整中文主标题.zip" --root .`，确认返回 `ok:true`，并完成实际语义/视觉复核后才交付**一个完整 Final ZIP**。未执行官方程序、QA 有缺项、HOOK 未核实或普通错误无法修复时，不能称通过、不能交付不合格包。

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

`spec.json` 每图唯一，示例：

```json
{
  "name":"clean-001.png",
  "source_slice":"此处放本页真实完整源文本",
  "scene_heading":"此处放本页原始标题",
  "visual_prompt":"完整生图指令（包括左40%留白、右60%主体与本页题材）",
  "prompt_version":"clean-v5.0",
  "generator":"Image Generation",
  "generation_parameters":{"aspect_ratio":"16:9"},
  "style":"realistic",
  "qa_profile":"long-clean-v1"
}
```

`qa-report.json` 留在 ZIP 外，示例仅一页：

```json
{
  "source_sha256":"必须填原稿实际SHA256",
  "images":{
    "clean-001.png":{"sha256":"图片实际SHA256","title_ok":true,"composition_ok":true,"topic_ok":true,"science_ok":true},
    "thumbnail.png":{"sha256":"封面实际SHA256","title_ok":true,"composition_ok":true,"topic_ok":true,"science_ok":true}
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

`true` 必须是实际审核结论，不能自动造假。若有独立 HOOK，`hook` 改为 `{ "actual_audio_seconds":实测秒数, "video_seconds":实测秒数, "validated":true }`；没有实测 Fish 音频则不能保证完整 HOOK 时长门禁，按项目规则停止完整交付。

## 性能优化的边界

- 生图**实际执行**仍需 ChatGPT Image Generation / Work；本脚本只管理预检、文字切片、复用、QA 与最终打包，**不自带**图片生成 API / Fish API、不能承诺后台排队，也不会改变 Image Generation 并发上限。
- 已审核素材以 cache spec + 图片 SHA 双重确认；旧规格/旧 Prompt/旧 QA 策略不自动命中。单图失败不会清空别图的缓存，ZIP 根目录不夹带内部 Receipt。
- 不为速度降低文字科学准确性，不跨 Segment 借事实；官方验证只能证明结构/程序校验通过，语义/视觉审阅不能免除。
- ZIP 始终用原稿中文完整主标题命名，只替换 Windows 不合法字符；`scene-001`、`clean-001.png` 连续对应。Windows Studio 依旧作为最终导入者，不自动创作素材。