# Multi-Genre Clean Visuals — V5 implementation skill

This skill is only execution guidance; **docs/WORK_AUTO_V5.md is the sole authoritative production standard**. Use it after frozen text/Fish/Cards preflight. Do not ask for stage-by-stage confirmation.

## Editorial decision tree (content first)

For each independent Slide read its original heading, all spoken text and corresponding Fish beats. Choose exactly ONE subject (`finance`, `technology`, `politics`, `history`, `social`, `science`) and an explanatory question/hero fact without changing spoken words.

- **Finance**: verified earnings comparisons, market price/trend, industry-chain flows, macro policy chart, corporate editorial when figures are insufficient. Think analyst notebook and audited data rather than decorative money graphics.
- **Technology**: authentic industrial/engineering references, semiconductor structure diagrams, system architecture, product comparison. No blanket neon circuit-board backgrounds.
- **Politics**: documented institutions, election process, geopolitical maps and power relationships. No fictional arrests, meetings, speeches or photograph-like staged history.
- **History**: historically sourced documents, newspaper clippings with genuine provenance, historical timeline and cartography, accurate archive imagery when rights allow. When references are missing, use clearly conceptual, non-documentary representations rather than fabricated news photos.
- **Society**: grounded social context, people/systems relationships, public statistics, honest visual metaphors, real documentary material only when verifiable.
- **Science**: verified schematic, physical process, observable objects, sourced measurements. No imaginary experimental photographs.

Choose a visual language according to the subject: conceptual_editorial, data_visualization, technical_drawing, document_spread, cartography, typographic_evidence, verified_news_photo, verified_archive. Source-based visuals require actual verified references and rights/permission to reuse; photos that are merely reference_only cannot be pasted into a generated image. Maintain provenance records OUTSIDE the Final ZIP. Source fact check and copyright review are mandatory.

## Composition and diversity BEFORE ImageGen

1. Every Slide has a separate `clean-001.json` ... `clean-NNN.json` spec in an external planning directory, with subject-specific format/style and visual_plan: `format`, `subject`, `question`, `hero_fact`, `render_method`, `chart`, `visual_language`, `palette`, `composition`, `motifs`, `sources`. See the official V5 document for exact fields.
2. Preserve exact 16:9. The frozen full Chinese Slide title remains unchanged in `scene_heading` and `original_narration.txt`. Put a separate **meaning-preserving, possibly shortened** `display_title` (the ONLY title drawn on Clean) into the spec. When source titles are too long, proactively rewrite the **visual-only** title concisely without changing topic, names, numbers, dates, causality, or factual claims; never edit the frozen original. The `display_title` must be **ONE LINE ONLY** with at most 80 visual halfwidth units (wide Chinese chars count 2), centered within 1920×1080 `x=80–1840, y=24–160` including shadow/decoration; never wrap, crop, use ellipses, or push down. Prioritize concise, legible text with adaptive font size (normally 30–60px). The four Cards start at `y=224`, so reserve **64px** clearance. Keep left 40% quiet below title. All Clean visual prompts MUST include `visible title: <display_title>`, `single-line title`, `x=80-1840px`, `top 0-160px`, `cards y=224px`, and `64px`; explicitly render only display_title, not the lengthy source heading.
3. Create genuinely different neighboring layouts and palette families, not just swap object names. Avoid repeated deep-navy+gold, streaks of light, anonymous silhouettes, the same background photograph, generic synthetic skyscrapers, collage panels, geometric grids or identical figure staging. Include the main subject in the prompt; do not demand `financial editorial` or `non-photorealistic` universally.
4. Before image generation, run `python scripts/v5_producer.py visual-plan-check --spec-dir PLANS --narration WORKDIR/original_narration.txt`. Correct only the failed visual plan, not the frozen narration or Fish. A single image test may use one spec; do not start full ZIP production.
5. Generate one independent ImageGen background for every Slide. For a sourced image, verify real identities, date, event, location, factual visual details and right to reuse the reference. A generated picture must never be passed off as actual documentary photography. Never hallucinate real corporation logos or precise numbers.
6. Only verified numeric bar/line charts may use deterministic `scripts/finance_chart_overlay.py` onto that slide's independent base. For other types, do not invent numeric charts. Preserve all evidence/overlay receipts outside the ZIP.
7. Inspect that every Clean title is truly one unbroken line, complete, readable, inside its title safe zone, and cannot overlap any of the four Cards. Explicitly attest `single_line_title_ok`, `title_cards_clearance_ok`, and `title_semantics_ok` (same meaning/numbers/actors/dates as frozen source) only after inspecting the actual rendered image. Reject a failed slide and its old cache; never claim a Prompt alone proves the pixels are correct. Inspect rendered slides individually **AND AS A SEQUENCE**. If any consecutive pair repeats the same look despite different metadata, redo only offending images and update spec/prompt/cache key. Per-slide QA `cross_slide_diversity_ok` is an attestation, not machine pixel recognition.
8. Final Clean images and verified chart overlay bases MUST be exactly 1920×1080. The cache and Final ZIP gates reject any other size even if 16:9. For near-16:9 ImageGen rounding, `python scripts/v5_producer.py normalize-clean --input IN.png --output clean-001.png` produces an uncropped 1920×1080 PNG; if source differs by >2% regenerate instead. View text/geometry after normalization. Do not normalize an already frozen or approved image without a matching changed cache spec.

## Fact and source safeguards

Charts: bar needs >=2 observations, line >=3; every real number needs a confirmed source, unit, date and valid proportions. Do not use AI to invent missing series; no misleading stock candles, misleading baselines, false maps or historical timelines. Do not imply composite AI scenes are historical photos.

Thumbnail is a separate track requiring an identifiable real related public figure with verified identity and photographic editorial quality. Keep Thumbnail QA unchanged.

Final ZIP remains one per video; batches aggregate already validated inner ZIPs. No Short, Fish API, Remotion or YouTube. The original narration remains byte-frozen after allowed pre-freeze cleanup. Official Studio validation still required.
