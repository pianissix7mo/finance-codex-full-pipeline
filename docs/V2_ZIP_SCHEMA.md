# Windows Studio ZIP 接口技术参考（schema_version: 2）

> **不是第二套生产标准。** Finance Image Pipeline 的唯一权威制作、质量、打包和交付规范为 [WORK_AUTO_V5.md](WORK_AUTO_V5.md)，该文档已完整并入下面的接口内容。这里保留旧文件路径以兼容历史链接和阅读习惯；`schema_version: 2` 是 Windows Studio 现行 JSON 数据接口版本号，并非与 V5 并列的工作流程。生产执行端应按 V5 一次完成、批量默认全做，继续使用 Studio 官方验证；不得修改 JSON 的 `schema_version` 为 5。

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

原稿 TXT 采用 UTF-8，原始完整标题置于首个非空行；每页包含明确的 `Slide 1｜标题` 等标题。**此处“原稿”特指按 `docs/WORK_AUTO_V5.md` 允许的无语义变更规则清理排版、剔除明确非口播页面材料后，完成冻结的 `original_narration.txt`。**冻结前可自动清理纯 Markdown/转义符号以及 `页面文字` / `口播稿` 等非口播标记，无需向用户再次确认；绝不能改写实际口播字词、数据、标点或 Fish tags。**冻结后**须保留 TXT 全部字节和情绪标签，`source_sha256` 与 `source_body_text` 均以该冻结文件为准；原始未清理稿不可替代冻结稿参与哈希比对。开头总标题和副标题以及全部 Slide 标题仅在 Manifest 的 `excluded_heading_lines` 中列出，不能进入 TTS 或字幕。正文不能被排除。此预处理许可不改变任何 V2 ZIP / JSON 字段或官方校验规则。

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
