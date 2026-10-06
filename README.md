# Finance Codex Full Pipeline

Experimental repository for migrating the Finance video workflow into one Codex-controlled pipeline. The existing production repository remains untouched.

## Current branch: `remotion-long-only`

The branch currently contains two connected layers:

1. **Pre-ZIP production**
   - freeze the approved original narration
   - generate Clean / Remotion backgrounds
   - generate Thumbnail
   - create authoritative Visual Cards
   - create Long Title / Description
   - final semantic + visual QA
   - deterministic validation and allowlist-only ZIP packaging

2. **Long Remotion visual core**
   - `FinanceVideo` composition
   - fixed four-card layout
   - card reveal / count-up rendering
   - 1920x1080 Long render

Short generation and publishing are intentionally not part of this branch yet.

## Codex instructions

Codex should read `AGENTS.md` first.

Detailed contracts:
- `docs/PREZIP_WORKFLOW.md`
- `docs/NARRATION_EDITOR.md`
- `schemas/visual_cards.schema.json`

## Pre-ZIP commands

The approved narration must first be saved unchanged as `work/prezip/original_narration.txt`.

```bash
npm run prezip:freeze
npm run prezip:validate
npm run prezip:pack
```

`prezip:validate` requires Pillow for image inspection. `scripts/prezip/compress_thumbnail.py` also uses Pillow only for compression/format conversion of an already-approved Thumbnail. Pillow is never used to draw or generate video visuals.

The final package is written to `dist/final_package.zip` and contains only:
- original narration
- Clean scene images
- Thumbnail
- `visual_cards.json`
- Long Title
- Long Description

Control files, Shorts, Full images, failed versions, temporary files, and QA sidecars are excluded by the packager.

## Remotion

```bash
npm install
npm run studio
npm run render
```

The next migration boundary is deterministic ingestion of the pre-ZIP package into the existing Long Remotion layer.
