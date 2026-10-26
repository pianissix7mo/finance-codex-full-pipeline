# Finance Image Pipeline (Long-only) — Work AUTO V5

**生产权威：**`main/docs/V2_ZIP_SCHEMA.md` 与当前 `main` 代码；本文件仅优化生成端的步骤和质量门禁，不修改 V2 JSON / ZIP 契约，不修改 Windows Studio。若有冲突，以前者及项目要求的原稿绝对冻结为准。

## 目标和不可变约束

FULL_AUTO_CONTINUE，一次制作 Long 视频可直接导入的**唯一合格 Final ZIP**；没有合格包时只报告阻断原因。绝不生成 Short，不调用 Fish API，不执行 Remotion，不上传 YouTube；不得凭猜测替换研究事实，不提前伪造音频时长。独立 HOOK 一律需要用户提供有效 MP4，无 MP4 不交付。原稿文本在允许的最小标题格式修复后即冻结，`original_narration.txt` 与 SHA256 必须不变。每个普通 Slide 仍四段 Fish / 四张 Cards、一页一张独立 ImageGen Clean，封面另行独立生成。Clean 左侧约40%供动态 Cards，右侧约60%自然写实主体、顶部居中本页标题。原有文字、视觉、科学与 Metadata 要求全部保留。

## 顺序与并发调度

1. **冻结前检查：**确认完整中文主标题、Slide 连续编号、标题容错是否能无歧义修复、是否存在独立 HOOK 和对应 `hook.mp4`。无歧义才做结构层微修。冻结后的 TXT 原字节不可变；写 SHA256。严禁为了改善 Manifest 或图片而回改原稿。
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