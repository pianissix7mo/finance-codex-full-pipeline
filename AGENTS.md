# Finance Codex Full Pipeline Agent Contract

This repository is an experimental Finance pipeline. On branch `remotion-long-only`, the current target is Long video only. Do not add Short generation, Short metadata, or Short publishing unless the user explicitly asks for it.

## Default execution mode

When the user supplies or clearly identifies a complete narration and asks to produce the package, use `AUTO_CONTINUE`: complete each stage and immediately continue to the next stage without asking whether to proceed. Only stop when genuinely blocked by missing source narration, unavailable required image-generation capability, or a hard validation failure that cannot be repaired from the supplied facts.

Never modify the existing production repository as part of work in this repository.

## Source of truth

The approved complete narration from the user/current conversation is authoritative. Save it byte-for-byte as `work/prezip/original_narration.txt`, including every Fish Audio emotion tag. Freeze it before producing assets:

`python scripts/prezip/freeze_narration.py work/prezip/original_narration.txt`

After the source lock exists, never rewrite, normalize, translate, clean, or reformat `original_narration.txt`.

All numbers in generated assets may come only from:
1. the original complete narration; or
2. facts/numbers explicitly verified in the current task context.

Never invent, infer, extrapolate, round into a different truth, or add unsupported financial numbers. Equivalent display formatting is allowed only when meaning is unchanged.

## Pre-ZIP execution order

Read and follow `docs/PREZIP_WORKFLOW.md`.

1. Generate one independent 16:9 Clean / Remotion background per Slide, in Slide order.
2. Generate one independent 16:9 YouTube Thumbnail.
3. Create authoritative `visual_cards.json` with exactly four cards per Scene.
4. Create `long_title.txt` and `long_description.txt` (description requires at least 8 hashtags).
5. Perform one final semantic and visual QA pass. Write `work/prezip/qa_report.json` only after the checks actually pass.
6. Run deterministic validation:
   `python scripts/prezip/validate_prezip.py work/prezip`
7. Package only the allowlisted final files:
   `python scripts/prezip/package_prezip.py work/prezip dist/final_package.zip`

Do not regenerate successful images merely for aesthetics or packaging. Re-generate an image only for a clear failure: wrong aspect ratio, wrong title/text, wrong number, obvious generation failure, or severe layout violation.

## Image rules

Use an image-generation capability for Clean backgrounds and Thumbnail. Never use Python, matplotlib, plotting libraries, SVG chart fabrication, or programmatic drawing to create the requested visuals. Python/Pillow may be used only for deterministic file inspection, validation, or non-compositional compression/format conversion of an already-approved Thumbnail.

If real complete market data is not supplied, do not create charts that look like real measured financial time series with fabricated values, axes, scales, or price paths. Use conceptual visualizations instead.

## Visual Cards

`visual_cards.json` is authoritative copy. Downstream code may assign deterministic geometry, fixed color, Fish timing, animation, and rendering, but may not rewrite card text.

Each Scene must contain exactly four cards in narration order. Card text must be one or two displayed lines only. Two-line cards use exactly one explicit `\n`. Allowed font sizes are 38, 36, 34, 32, 30, 28, 26, 24. Never use a third line, font size below 24, clipping, overflow, or cropping to make text fit. Compress copy instead while preserving numeric truth and financial meaning.

Card fields are only `text`, `fontSize`, `emphasis_terms`, and `count_up`. Every emphasis term must be an exact substring of `text`.

## Narration editing

If the task includes drafting or editing narration before it is approved/frozen, follow `docs/NARRATION_EDITOR.md`. Once frozen, the narration is immutable for the pre-ZIP workflow.

## Fail closed

Do not substitute unsupported shortcuts for a missing capability. In particular, if image generation is unavailable, do not silently replace it with Python-created graphics. If numeric truth cannot be verified, remove the unsupported number from generated copy/visuals rather than guessing.
