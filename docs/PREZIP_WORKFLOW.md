# Pre-ZIP Finance Long Workflow

This is the authoritative production contract for all work before the Long Remotion package is handed downstream.

## Working directory and filenames

Use `work/prezip/` for task-local artifacts.

Required final files:
- `original_narration.txt`
- `clean_scene_001.png` (or jpg/jpeg/webp), continuing sequentially for every Slide
- `thumbnail.png` (or jpg/jpeg/webp)
- `visual_cards.json`
- `long_title.txt`
- `long_description.txt`

Task-control files that are required for validation but MUST NOT be included in the final ZIP:
- `source_lock.json`
- `qa_report.json`

No Short assets or Full-image variants belong in this workflow.

## General rules

Normal behavior is AUTO_CONTINUE. Finish one stage and immediately enter the next until the final ZIP is produced.

When making images, Visual Cards, Title, or Description, ignore Fish Audio emotion tags, tone tags, and pure spoken filler. The final `original_narration.txt` must remain byte-for-byte unchanged and retain all Fish Audio tags.

All numeric content must come from the original narration or numbers explicitly verified in current task context. Do not add unsupported numbers. If complete real data is not available, do not create a fabricated financial chart with specific values, axes, scales, or a fake market path.

Never use Python to draw or generate visuals.

---

# Stage 1: Clean / Remotion backgrounds

Generate one independent 16:9 image for each Slide, strictly in Slide order. Never generate a contact sheet or combined image and crop it.

### Title

Use the exact original Slide title with only the `Slide/Scene N｜` prefix removed. Keep the title at the top, centered, and allow it to span the full image width. Do not show page numbers, Slide/Scene labels, `01/02`, or chapter numbering.

### Fixed layout

The left approximately 40% is reserved as natural continuation of the background. Except for the top title, the left side must not contain information boxes, data cards, charts, logos, people, products, buildings, chips, explanatory text, key numbers, or other major visual objects.

The right approximately 60% may freely visualize the Slide using relevant people, charts, logos, products, chips, buildings, numbers, text, or other visual elements. However, the right side may NOT use cards, info cards, data cards, long framed boxes, bordered information modules, or a modular card layout. Text/numbers/graphics should be naturally integrated into the scene.

### Generation and retry rules

Generate every image separately. After a successful image, continue to the next Slide immediately. Do not regenerate successful images for aesthetics.

Only regenerate the current image for a clear failure:
- generation failure;
- wrong size/aspect ratio;
- clearly wrong title/text;
- wrong number;
- serious layout violation.

### Data rules

Use only supported numbers. If the narration has no exact value, express direction/concept only. If full real data is absent, use a conceptual diagram rather than a chart that looks like real measured financial data. The same datum must remain consistent throughout the episode.

---

# Stage 2: Thumbnail

Generate one separate 16:9 YouTube Thumbnail.

Requirements:
- final file under 2 MB;
- 5 to 10 Chinese characters of prominent Hook text;
- readable on mobile;
- composition is free and is not subject to the Clean image left-40% rule;
- no page number, Slide/Scene number, or chapter number;
- no Python drawing or combined-image workflow;
- no invented numbers or fabricated real-looking financial path.

Do not regenerate a successful Thumbnail. If it is already under 2 MB, keep the original file. If it exceeds 2 MB, only compress or convert format without changing content/composition. The deterministic compression helper may be used for this purpose.

---

# Stage 3: Visual Cards

Create `visual_cards.json`.

Every Long Scene must contain exactly four cards, ordered Card 1 to Card 4 according to the narration's information order. Scene order must exactly match the narration and Clean background order.

Prioritize the four most useful directly visible points: core numbers, conclusions, company/ticker/product/technology names, comparisons, changes, causal relationships, and risks.

The downstream color mapping is fixed and is NOT stored in JSON:
- Card 1 yellow
- Card 2 red
- Card 3 light blue
- Card 4 light green

When information order and Fish alignment are not materially harmed, negative/risk/deterioration content can prefer Card 2 and positive/improvement content can prefer Card 4. This is a preference, not a requirement.

`visual_cards.json` is authoritative card copy. Downstream pipeline code may handle Fish beat alignment, timing, fixed position, fixed color, animation, text fit, and render. It must not redesign or rewrite the copy.

## Card fields

Each card contains exactly:
- `text`
- `fontSize`
- `emphasis_terms`
- `count_up`

Do not output x/y/width/height, position, colors, entry direction, motion, Fish IDs/timing, or renderer parameters.

### text

Final displayed text must be one line or two lines only. A one-line card has no newline. A two-line card uses exactly one explicit `\n`. Never allow a third line, including renderer auto-wrap.

Check text length, font size, emphasis enlargement, actual width, and actual height against the approximately 684 x 148 fixed card region. No overflow, clipping, truncation, or third line.

If it does not fit:
1. choose a smaller allowed font size;
2. if still necessary, compress the copy;
3. recheck text fit.

Copy compression must preserve facts, values, sign/direction, units, financial meaning, and numeric truth.

### fontSize

Default preference is 38. Allowed values only:
`38, 36, 34, 32, 30, 28, 26, 24`.

Never use below 24. If 24 still does not fit in at most two lines, compress the copy and recheck.

### emphasis_terms

Use for short high-value terms, company names, conclusions, and key numbers. Every item must be an exact substring of `text`. Use `[]` when there is no appropriate emphasis. Text-fit review must account for enlarged emphasis.

### count_up

Boolean. Use `true` only for an important numeric value that genuinely benefits from a numeric animation. Otherwise use `false`.

## Numeric truth

Semantically equivalent display conversion is allowed, for example Chinese-spoken percentages to `%`, Chinese number words to Arabic numerals, or `上涨百分之六` to `+6%`. It must not alter value, direction, percentage meaning, currency, magnitude, bp/bps, multiple, date/year/fiscal year, count, or any quantity-bound meaning.

The model must perform a semantic numeric-truth review against the corresponding Scene. Do not keep awkward Chinese-spoken number formatting merely to make string matching easier.

## JSON shape

```json
{
  "schema_version": 1,
  "scenes": [
    {
      "id": "scene-001",
      "cards": [
        {
          "text": "Card text",
          "fontSize": 38,
          "emphasis_terms": ["emphasis"],
          "count_up": false
        },
        {
          "text": "Card text",
          "fontSize": 38,
          "emphasis_terms": [],
          "count_up": false
        },
        {
          "text": "Card text",
          "fontSize": 38,
          "emphasis_terms": [],
          "count_up": false
        },
        {
          "text": "Card text",
          "fontSize": 38,
          "emphasis_terms": [],
          "count_up": false
        }
      ]
    }
  ]
}
```

---

# Long Title and Description

Create `long_title.txt` and `long_description.txt`.

Do not change narration facts, numbers, company names, tickers, products, technology names, or views. Ignore Fish Audio emotion tags and spoken filler when writing metadata.

`long_description.txt` must contain at least 8 hashtags.

---

# Final QA

Perform one complete final check only after all assets are complete. Check original narration, cards, all Clean images, Thumbnail, Long Title, and Long Description.

### Numeric QA

Verify all percentages, money, dates, years, fiscal years, rates, FX, index levels, bond yields, price moves, stock prices, financial/valuation data, multiples, bp/bps, counts, and other numeric information against the narration or explicitly verified context. Equivalent formatting is allowed only if semantic value is unchanged. Keep repeated data consistent.

If a clear production error is found:
- Title/Description: fix directly;
- `visual_cards.json`: fix the incorrect card;
- image: regenerate only the affected image if the image itself contains a wrong number/text;
- original narration: never modify it.

### Card QA

Every card must be confirmed as:
- exactly one or two lines;
- no third line;
- font size at least 24 and from the allowed set;
- emphasis enlargement still fits;
- no overflow/clipping/truncation;
- numeric truth correct.

### qa_report.json

After the checks genuinely pass, create:

```json
{
  "schema_version": 1,
  "original_narration_unchanged": "passed",
  "numeric_truth": "passed",
  "clean_images_visual_qa": "passed",
  "thumbnail_visual_qa": "passed",
  "cards_text_fit_visual_qa": "passed",
  "metadata_qa": "passed"
}
```

Do not write `passed` before performing the check.

---

# Final ZIP

Run deterministic validation and package the allowlisted final files only. The ZIP contains:
- original complete narration;
- every Clean / Remotion background;
- Thumbnail;
- `visual_cards.json`;
- Long Title;
- Long Description.

It must not contain Short images/metadata/hashtags, Full images, temporary images, failed versions, duplicate versions, source lock, QA report, or intermediate tests.

Packaging must use already-approved assets and must never trigger image generation or redesign Cards.
