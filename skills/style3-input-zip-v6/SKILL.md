---
name: style3-input-zip-v6
description: Build validated Finance Video Studio Style 3 Long input ZIPs from user narration and one image/MP4 per Slide. Handles Chinese/English finance, technology, politics, history, science, social and story videos; not math, not rendering or Fish API.
---

# Style 3 Input ZIP Producer — V6

**Use for:** user supplies a Long video script and requests the EXE input ZIP, a group of video ZIPs, or an image/video-material package. **Never use for math Style 4.**

**Authoritative rules:** `docs/WORK_AUTO_V6.md`. Before making assets, read latest `main` copies of that file, `docs/使用说明.md` (Style 3 section), `scripts/pipeline/slideshow.py`, `scripts/pipeline/slideshow_fish.py` and `studio/validate_zip.py`. Source validator overrides outdated examples. V5 Clean/four-Card rules are legacy and DO NOT apply.

## Execute automatically (no stage-by-stage questions)

1. **All scripts, all Slides.** Parse each user's full manuscript. First non-empty line is complete video title; remaining `Slide 1`, `Slide 2` ... are sequential. Before freezing, normalize only purely presentational Markdown/escape formatting and explicitly nonspoken page labels; do not rewrite a spoken word, number, punctuation mark or Fish tag. Freeze `original_narration.txt`. Keep original slide headings for text source, not for forced image text.
2. **Plan and make media.** For each Slide, create exactly one independently authored source image (recommended 16:9, near 1920×1080) or provided MP4. File names `slide1.png`, `slide2.png`, ... or `slideN.mp4`. No four Cards, no left-side reserved 40%, no forced top title, no separate Hook. Subject drives visual: factual finance, technical systems, real politics, credible archives, science diagrams, etc. Be visually varied across the whole video.
3. **Check factual visuals.** Verify numeric claims and source data before depicting charts. For exact data charts, Python verified reference -> Image Generation visual rendition -> inspect *all* values/axes/proportions; never accept a pretty inaccurate AI chart. No fake historic/news documentary image. Use source-backed licensed media where possible. For a failed image, redo only that page.
4. **Thumbnail.** By default deliver a separate professional `thumbnail.jpg`/`thumbnail.png`, with accurate news-photo-like treatment; finance/news should feature a directly relevant verified public figure where applicable. Do not present composites as true event photography.
5. **Write Metadata.** `metadata.json` is REQUIRED: `{"long":{"title":"...","description":"..."},"language":"zh"}` (language optional `zh` or `en`). `title` length 1–100; description ≤5000. Optionally supply `fish_pronunciation.json` ONLY if special Fish words need a verified override; EXE will prepare its own per-Slide Fish Manifest and perform automatic number/model pronunciation.
6. **ZIP root only.** Include only frozen `original_narration.txt`, `metadata.json`, the exactly-one-per-Slide `slideN.png`/`jpg`/`webp`/`mp4`, optional `thumbnail`, and optional `fish_pronunciation.json`. Do NOT produce or pack `fish_manifest.json`, `visual_cards.json`, `finance_input.json`, `clean-NNN.png`, `hook.mp4`, source notes, work files or QA receipts. Compress with `zipfile`, verify ZIP CRC and member list.
7. **Official free validation (mandatory):** `python studio/validate_zip.py "视频标题.zip" --root . --visual-theme style3`. Confirm actual exit status zero and JSON `ok: true`. If validation environment unavailable, disclose that it was not run; **never claim a valid Final ZIP without it**. Fix a failed input and retry rather than asking for confirmation.
8. **Deliver.** One video = one validated input ZIP. Several scripts = one outer collection ZIP containing individually validated inner video ZIPs; the outer package is just for distribution. A single-image test means deliver only the image.

## Must not do

Do not call paid Fish Audio, Remotion, YouTube or Short workflows. Do not invent Fish duration or create hand-authored Fish Manifest for Style 3. Do not run `scripts/v5_producer.py`. Do not change/attempt to migrate mathematics Style 4. Do not alter the frozen manuscript, falsify source verification, or claim unseen visual output passed QA.

**Success criterion:** an actually created, source-matching, fact-reviewed Style 3 input ZIP that the official validator reports `ok:true`; provide the real downloadable artifact.
