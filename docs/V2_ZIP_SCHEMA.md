# Finance Video Studio V2 ZIP 输入契约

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

Scene 按原稿顺序连续编号。背景和缩略图必须为可读 16:9 图片；缩略图小于 2 MB。

原稿 TXT 采用 UTF-8，原始完整标题置于首个非空行；每页包含明确的 `Slide 1｜标题` 等标题。保留原稿全部字节及情绪标签。开头总标题和副标题以及全部 Slide 标题仅在 Manifest 的 `excluded_heading_lines` 中列出，不能进入 TTS 或字幕。正文不能被排除。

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

独立 HOOK 可选：原稿有 `【HOOK】` 时必须额外提供 `hook.mp4` 并在输入描述中声明 `"hook":"hook.mp4"`，Manifest 开头有一个 `scene_id:"hook"` 的预制分段，随后每页仍四段。HOOK 视频必须覆盖其实际音频时长。

### Visual Cards：每张卡必须是对应 Fish 音频段的视觉摘要

**制作输入 ZIP 时**，先根据原稿确定最终 `fish_manifest.json` 的四段 `display_text`，再逐段生成 `visual_cards.json`。严格按索引一一对应：同一 Scene 内第 1/2/3/4 张卡分别总结第 1/2/3/4 个 Fish beat；不能从整页随机摘句，也不能用 Slide 标题冒充内容。

每张卡应是观众无需回听也能快速看懂的**一条信息摘要**，而不是泛泛关键词：尽量用「主体 + 关键行为/因果/结论」，必要时第二行放最重要的原文数字或对比。保留对理解最有帮助的信息，1–2 行、短而具体、适配字号，避免原句长篇复制、与朗读内容错位、空泛悬念或四卡重复同一结论。音频信息复杂时优先突出关键事实，不求覆盖每个细节。

所有人物、数字、单位、时间、涨跌方向及因果关系都必须有**该卡对应 beat 的 `display_text`** 支撑；不得借用同页其他 beat 的数字来凑卡，不得编造或扩大原文结论；原始 `original_narration.txt` 和 Fish 文本不允许为适配卡片而改写。生成后逐一核对 `card i ↔ beat i` 的语义对应和音频时序，再封装 ZIP。

示例：Fish beat「董事会批准将股票回购总授权提高至351.6亿美元，其中新增约330亿美元。」
好的卡片：
```text
回购授权提高至351.6亿美元
新增额度约330亿美元
```
不好的卡片：「重磅利好 / 回购值得关注」（没有解释观众要理解的事实）。

**注：** V2 软件把 ZIP 卡片视为最终权威文字，负责校验、定时及渲染，不会自动替用户重写卡片。因此这条语义摘要规则属于**ZIP 生成阶段**的强制要求。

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
