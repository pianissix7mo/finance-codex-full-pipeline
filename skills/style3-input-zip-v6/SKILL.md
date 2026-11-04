---
name: style3-input-zip-v6
description: From the user's narration alone, use Image Generation to create every missing Slide image and thumbnail, author metadata, and deliver a validated Finance Video Studio Style 3 ZIP. Non-math Long videos only; EXE handles Fish Audio and rendering.
---

# Style 3 Input ZIP Producer — V6

**Use for:** user supplies **only a Long video script** and requests the EXE input ZIP, a group of ZIPs, or an image test. **The user does not need to provide images, MP4s, metadata or a thumbnail.** We must create every missing asset ourselves. **Never use for math Style 4.**

**Authoritative rules:** `docs/WORK_AUTO_V6.md`. Before making assets, read latest `main` copies of that file, `docs/使用说明.md` (Style 3 section), `scripts/pipeline/slideshow.py`, `scripts/pipeline/slideshow_fish.py` and `studio/validate_zip.py`. Source validator overrides outdated examples. V5 Clean/four-Card rules are legacy and DO NOT apply.

## Execute automatically (no stage-by-stage questions)

**MANDATORY responsibility split:** This Skill creates `original_narration.txt`, **calls Image Generation for each Slide lacking user media**, authors `metadata.json`, creates thumbnail, packs and officially validates the ZIP. The EXE itself automatically turns each Slide into **one Fish segment**, builds/validates the Fish Manifest, performs TTS pronunciation processing, invokes Fish Audio, computes real per-Slide timing, overlays captions and renders the video. The Skill never runs paid Fish, Remotion or YouTube. User-provided per-Slide images/MP4s take precedence over generation for those specific Slides only.


1. **All scripts, all Slides.** Parse each user's full manuscript. First non-empty line is complete video title; remaining `Slide 1`, `Slide 2` ... are sequential. Before freezing, normalize only purely presentational Markdown/escape formatting and explicitly nonspoken page labels; do not rewrite a spoken word, number, punctuation mark or Fish tag. Freeze `original_narration.txt`. Keep original slide headings for text source, not for forced image text.
2. **Generate Slide images using Image Generation — REQUIRED by default.** Map any explicitly user-supplied image/MP4 to its corresponding Slide and preferentially use that asset. For **every Slide without user-provided media, actually invoke Image Generation to render one independent 16:9 image** (recommended near 1920×1080); writing a prompt or requesting that the user supply images is not task completion. Never make all Slides by cropping one collage or reusing one image. Images are the default; only use MP4 for a Slide when the user provides one (do not pretend generated stills are MP4s). Name media `slide1.png`, `slide2.png`, ... or `slideN.mp4`. No four Cards, left-side reserved 40%, forced top title or separate Hook. Subject drives the scene and consecutive visuals must vary.
3. **Check factual visuals.** Verify numeric claims and source data before depicting charts. For exact data charts, Python verified reference -> Image Generation visual rendition -> inspect *all* values/axes/proportions; never accept a pretty inaccurate AI chart. No fake historic/news documentary image. Use source-backed licensed media where possible. For a failed image, redo only that page.
4. **Thumbnail — we create it.** When no acceptable user-supplied thumbnail exists, **invoke Image Generation ourselves** to make a distinct professional `thumbnail.jpg`/`thumbnail.png`; do not require a user-uploaded cover. For finance/news use accurate news-photo-like treatment and a relevant verified public figure when applicable. Do not present generated composites as true event photography.
5. **Write Metadata ourselves.** Generate accurate YouTube title and description from the narration, rather than asking the user to supply them. `metadata.json` is REQUIRED: `{"long":{"title":"...","description":"..."},"language":"zh"}` (language optional `zh` or `en`). `title` length 1–100; description ≤5000. Optionally supply `fish_pronunciation.json` ONLY if special Fish words need a verified override; EXE will prepare its own per-Slide Fish Manifest and perform automatic number/model pronunciation.
6. **ZIP root only.** Include only frozen `original_narration.txt`, `metadata.json`, the exactly-one-per-Slide `slideN.png`/`jpg`/`webp`/`mp4`, optional `thumbnail`, and optional `fish_pronunciation.json`. Do NOT produce or pack `fish_manifest.json`, `visual_cards.json`, `finance_input.json`, `clean-NNN.png`, `hook.mp4`, source notes, work files or QA receipts. Compress with `zipfile`, verify ZIP CRC and member list.
7. **Official free validation (mandatory):** `python studio/validate_zip.py "视频标题.zip" --root . --visual-theme style3`. Confirm actual exit status zero and JSON `ok: true`. If validation environment unavailable, disclose that it was not run; **never claim a valid Final ZIP without it**. Fix a failed input and retry rather than asking for confirmation.
8. **Deliver.** One video = one validated input ZIP. Several scripts = one outer collection ZIP containing individually validated inner video ZIPs; the outer package is just for distribution. A single-image test means deliver only the image.

## Must not do

Do not call paid Fish Audio, Remotion, YouTube or Short workflows. Do not invent Fish duration or create hand-authored Fish Manifest for Style 3. Do not run `scripts/v5_producer.py`. Do not change/attempt to migrate mathematics Style 4. Do not alter the frozen manuscript, falsify source verification, or claim unseen visual output passed QA.

**Success criterion:** starting with just the user's narration, **we actually generate every missing Slide image with Image Generation, create metadata and a thumbnail**, then deliver a source-matching, fact-reviewed Style 3 input ZIP that the official validator reports `ok:true`. Provide the real downloadable artifact; never claim a ZIP exists without creating it.
