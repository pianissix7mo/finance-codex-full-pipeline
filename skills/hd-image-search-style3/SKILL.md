---
name: hd-image-search-style3
description: 搜图project 的前置搜图 Skill：严格逐 Slide 搜索原生高清真实图片，按 slideN 对应原稿；搜图完直接移交现有 V6 Skill，由 V6 自动补缺图、制作封面、metadata 和最终 EXE Style 3 ZIP。
---

# 搜图优先 → V6 自动补图与打包

**只做前置搜图，不重复实现 V6。** 先读本 Skill，然后把搜到的图片和完整口播稿移交 [V6 Skill](../style3-input-zip-v6/SKILL.md)；需要的制作细节由 [V6 总规范](../../docs/WORK_AUTO_V6.md) 负责。**禁止修改 V6 文件。**

## 本 Skill 只负责搜图

1. **逐 Slide 搜索**：严格对应原稿 Slide 1、2、3……，每页最多选一张；**只用图片搜索工具**，不使用浏览器浏览网页。用户已提供合格媒体的 Slide 可以沿用。
2. **必须是真实原生高清**：下载并验证**原始图片**实际尺寸至少 **1920×1080**，不能把搜索预览、缩略图、截图或放大/超分图片冒充高清。不能验证原图即视为没找到。
3. **16:9 全屏**：真实图片需能作为视频完整铺满 16:9，主体清楚，无 PPT 框架、拼版、边框、水印、明显留白或画面只占一小块；禁止拉伸变形。需要裁切时，只能在保持主体与有效分辨率的前提下等比裁切、缩小，不能放大。
4. **视觉质量与内容匹配并重**：在真实、准确、符合授权使用要求的图片中，优先宏大、震撼、绚丽、有电影感和点击吸引力的画面；人物、新闻事件、时间、场景必须与该页口播一致。
5. **搜不到绝不凑数**：无合格原图的 Slide 保持缺图，记录 Slide 编号及原因。**不在搜图阶段自行生图，也不拿低清或无关图顶替。**

## 搜完立刻交给 V6

- 保留完整口播稿与原有 Slide 编号、标题、顺序，**不改写或删减正文**；搜到的合格媒体按页编号为 `slide1.jpg`、`slide2.jpg` 等（实际扩展名可为 `jpg/png/webp`），与对应 Slide 一一匹配。
- 将**原稿 + 已找到的各页图片 + 缺图 Slide 编号**直接交给 [`skills/style3-input-zip-v6/SKILL.md`](../style3-input-zip-v6/SKILL.md)。V6 **必须保留已经合格的搜图素材，只对没有图片的 Slide 使用 Image Generation 补齐**；不要把全部 Slide 再生图一遍。
- **全部后续步骤统一由 V6 负责**：按 V6 规范生成独立 16:9 `thumbnail.jpg/png`（即使所有 Slide 都搜齐也要生成）、编写 `metadata.json` 和 YouTube Description、制作 `original_narration.txt`、检查图像、打包并官方验证 Style 3 ZIP。多篇稿分别制作小 ZIP，再由 V6 汇总大 ZIP。
- 移交时简短附带用户的发布偏好：**Description 可有真实新闻来源，但不要每张配图来源；末尾有相关 Hashtags，文案自然去 AI 味。** 此条仅作为给 V6 的交接要求，**本 Skill 不制作或编辑 metadata/description**。
- **所有文章处理完才统一报告**：列出哪些 Slide 使用了 V6 补图，以及最终仍然无法完成的 Slide 编号和原因；不得把缺图或未通过验证的 ZIP 冒称可直接导入 EXE。

**唯一流程：先高清搜图 → 按 Slide 命名 → 交给 V6 自动补缺图、做封面与 Metadata、打包校验。**

**EXE 仓库：** https://github.com/pianissix7mo/finance-codex-full-pipeline
