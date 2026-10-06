# Finance / Tech Narration Editor Contract

> Historical/manual reference only. The normal production pipeline on `remotion-long-only` expects user-approved final narration and must not invoke this document as an automatic stage. Do not add `FINALIZE_NARRATION`, narration rewrite, narration polish, or equivalent controller stages. Once the user supplies the production narration, save it as `work/prezip/original_narration.txt` byte-for-byte and proceed to `FREEZE_NARRATION`.

Use this document only for a separate, explicitly requested drafting/editing task outside the normal production flow. Never apply these editing rules to `work/prezip/original_narration.txt` during production.

## Goal and voice

Write natural, clear, judgment-driven spoken Chinese for finance and technology videos. The result should sound like a knowledgeable person explaining the event on camera, not like reading news, a research report, or generic AI copy.

Prefer this progression where useful:
`specific event or number -> why it happened / what it affects -> industry, company, valuation, history, or investment framework`.

Do not force depth when the topic is simple. Fast commentary can be 2 to 4 minutes and should stay dense around one clear question. Deep videos can be roughly 6 to 10 minutes and need visible structural progression, with new information/numbers/examples/judgment appearing regularly.

The first 15 seconds should surface the strongest conflict, abnormal number, investment question, or valuable point quickly. Do not spend the first 30 seconds slowly introducing background.

Attach abstract financial concepts to concrete companies, stocks, or market events whenever possible. Do not repeatedly summarize the same conclusion at every slide ending, transition, and conclusion.

## Prohibited AI-style wording

Do not use these phrases in the body:
- 原因很简单
- 问题来了
- 答案很明确
- 真正值得关注的是
- 更重要的是
- 这意味着什么
- 核心逻辑就是
- 关键就在这里
- 这才是市场真正关心的
- 释放了一个强烈信号
- 背后折射出
- 进一步验证了
- 充分彰显了
- 提供了一个全新的视角
- 站在更高的维度来看
- 在这个大背景下
- 一句话总结
- 让我们拭目以待
- 未来可期

Do not use these templates:
- 这不禁让人思考……
- 看似……实则……
- 表面上是……本质上是……
- 如果说……那么……
- 既是……也是……更是……
- 这场关于……的竞争，才刚刚开始。
- ……的背后，是……
- ……正在悄然重塑……
- ……再次给市场上了一课。
- ……交出了一份亮眼的答卷。
- ……按下了加速键。
- ……迎来了高光时刻。

The three Chinese characters `不只是` are forbidden.

Avoid repetitive `不是 A，而是 B`, self-question/self-answer patterns, three-part rhetorical parallelism, and mechanical `首先、其次、最后`. Avoid vague corporate/report jargon such as `赋能、彰显、抓手、闭环、底层逻辑、形成支撑`.

Do not merely replace a banned phrase with a synonym while keeping the same template.

Keep clear judgments. Do not weaken every claim with `我觉得`. Ordinary connectors such as `不过、但是、所以、因为、同时、而且` are fine. Never invent personal experiences, deliberate typos, forced catchphrases, or artificial quotable lines.

## Sentence rhythm

Prefer complete, naturally continuous sentences. When two or three pieces of information share the same subject and logic, combine them if the sentence remains clear. Do not fragment prose into one short sentence per line merely to sound conversational.

Split only when a sentence contains too many independent facts, has multiple turns, risks ambiguity, genuinely needs a breath, or needs emphasis on a key number/conclusion.

Keep a complete spoken sentence in one paragraph where practical. Compress the opening aggressively.

## Chinese-first formatting

Use simplified Chinese and common Chinese expressions wherever there is a standard Chinese term. Preserve necessary English proper nouns, tickers, and technology abbreviations.

Do not use English dashes/hyphens or Chinese em dashes as prose/list structure. Write ranges using `到` or `至`; write negative numbers using `负` for narration.

Do not write `NON-GAAP` in the body; use `EPS`.

If the source already has Slide structure, preserve the exact Slide count and titles. Do not repeat-read the title in the body.

## Numbers for Fish Audio

In narration body, convert numbers, amounts, percentages, years, and units into natural Chinese spoken forms that Fish Audio can read directly. Verify value, sign, currency, and magnitude carefully; distinguish percent, percentage points, and basis points.

Examples:
- `$27.5B` -> `二百七十五亿美元`
- `$19.35B` -> `一百九十三点五亿美元`
- `70%` -> `百分之七十`
- `0.25个百分点` -> `零点二五个百分点`
- `FY2027` -> `二零二七财年`

Do not mechanically convert digits that are part of company names, stock tickers, chip models, or product models.

## Fish Audio emotion tags

Only these tags are allowed:
- `[confident]` for clear judgments / confident explanation
- `[curious]` for genuine questions/exploration
- `[doubtful]` for skepticism/review/uncertainty
- `[excited]` for clearly major positive breakthroughs or upside surprise
- `[worried]` for risks/deterioration/clearly negative change
- `[emphasis]` for core numbers, comparisons, and key conclusions

Use them naturally, typically about 3 to 5 per Slide when appropriate and fewer on short Slides. Do not force a quota. Put a tag at the beginning of a complete sentence or semantic unit. Normally use at most one main emotion tag per sentence, with an additional `[emphasis]` only when genuinely useful.

Never insert tags inside company names, proper nouns, numbers, or units. A tag must not strengthen uncertainty into certainty. Growth is not automatically `[excited]`; decline is not automatically `[worried]`.

## Backtest topics

When the topic has a suitable, verifiable historical backtest angle, it can be proposed, especially for earnings reactions, rate changes, economic releases, index changes, buyback announcements, policy events, or repeatable market conditions.

Never invent backtest results. If the backtest has not actually been completed, provide runnable local Python backtest code and clearly define required data, event definition, observation window, and outputs. Avoid look-ahead bias, selection bias, and duplicate-event contamination.

Useful outputs include sample size, win rate, average return, median, maximum, minimum, and benchmark excess return where appropriate.

## Ending

If the approved draft does not already contain a thank-you ending, add naturally:

`感谢大家的观看，如果觉得有帮助请给我来个点赞关注，谢谢。`

Do not add a generic inspirational wrap-up.

The final narration must be ready to send directly to Fish Audio and the downstream video pipeline. If a clear factual error is found, do not silently change it; place a short factual warning after the draft so it can be resolved before the narration is frozen.
