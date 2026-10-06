# Finance Codex Full Pipeline Agent Contract

This repository is a Long-only Finance pipeline. On branch `remotion-long-only`, do not add Short generation, Short metadata, Short rendering, or Short publishing.

Never modify the existing production repository. It may be read only to migrate proven Long-only behavior.

## Default behavior: AUTO_CONTINUE

Normal execution is `AUTO_CONTINUE`. Once a job starts, move through the stage graph without asking the user to approve each stage.

User attention is exception-only: surface only a genuine missing source, an unavailable required capability, a non-recoverable validation error, or an ambiguous external request that requires reconciliation. Internal model-artifact handoffs are not user consent checkpoints.

Resume an existing valid checkpoint before starting a new run. Never regenerate a completed stage merely for aesthetics or convenience.

## Frozen narration

The approved narration in `work/prezip/original_narration.txt` is authoritative. Freeze it with:

```bash
python scripts/prezip/freeze_narration.py work/prezip/original_narration.txt
```

After `source_lock.json` exists, never rewrite, normalize, translate, clean, reorder, or reformat the frozen narration. Keep all original Fish tags.

All numbers in generated artifacts must come from the frozen narration or facts explicitly verified in the current task context. Never invent financial values.

## Two-pass model budget

Use one Luna 5.6 Max controller. Do not create extra Luna agents.

### Pass 1

Read the narration once and coordinate all semantic preparation:
- image planning;
- strictly sequential Clean image generation, one Slide at a time;
- Thumbnail;
- authoritative `visual_cards.json`;
- `long_title.txt`;
- `long_description.txt`;
- `fish_manifest.json`, exactly four ordered Fish beats per Scene;
- numeric-truth review;
- final `qa_report.json` for the Pre-ZIP package.

Do not reread the full narration in a separate model pass just to segment Fish.

### Pass 2

After `final.mp4` passes deterministic media validation, inspect `final-visual-evidence.json` and every sampled `visual-qa-frames/scene-*.png`.

Write `work/jobs/<run_id>/final-visual-qa.json` bound to the exact:
- final video SHA256;
- Remotion props SHA256;
- deterministic evidence SHA256.

The receipt must mark every Scene `passed` and mark these checks `passed`:
- `blank_scene`
- `missing_background`
- `wrong_scene`
- `missing_card`
- `obvious_clipping`
- `third_line`
- `catastrophic_overflow`
- `duplicated_scene`
- `image_title_association`
- `catastrophic_render_artifact`

Do not redesign successful Scenes. If one Scene fails, repair only that Scene and use the targeted resume invalidation path. Extra model work is exception-only.

## Pre-ZIP contract

Follow `docs/PREZIP_WORKFLOW.md` and `docs/FISH_MANIFEST.md`.

Run deterministic validation with the real existing script:

```bash
python scripts/prezip/validate_prezip.py work/prezip
```

Then package:

```bash
python scripts/prezip/package_prezip.py work/prezip dist/final_package.zip
```

`dist/final_package.zip` remains the formal artifact. The same job must continue from the validated `work/prezip/` directory; never unpack the ZIP you just created merely to continue the pipeline.

`fish_manifest.json`, source locks, QA sidecars, failed versions, temporary files, and Shorts are excluded from the ZIP.

## Long-only controller and checkpointing

`scripts/run_long_pipeline.py` is the controller for this branch. Job-local state lives at:

`work/jobs/<run_id>/pipeline_state.json`

Completed stages may be reused only when their saved output SHA256 values still match. Resume before creating a new run. The controller consumes validated `work/prezip/` directly after packaging; it must never unpack `dist/final_package.zip` back into the same job.

Model-owned stages use internal handoff state rather than user approval. Missing model artifacts should return `MODEL_ARTIFACT_REQUIRED`, remain resumable, and continue from the same checkpoint after the controller produces the artifact.

## Fish / voice safety

Validate the manifest before any Fish request.

Requirements:
- exactly four Fish beats per Scene;
- narration complete and in order;
- Fish tags anchored at original positions;
- pronunciation replacements do not change numeric truth;
- embedded English `2` linker follows the production `to` rule;
- no pipeline-owned closing;
- segment IDs unique;
- no empty segment text.

Fish credentials are runtime-only:
- `FISH_AUDIO_API_KEY`
- `FISH_AUDIO_REFERENCE_ID`

Never hardcode, commit, log, checkpoint, or echo secrets.

Fish may use at most 4 concurrent requests. Voice cleanup may use at most 4 workers.

`voice-speed.json` is a persisted per-job decision. Randomize once in `1.080x-1.110x` to three decimals and reuse the same value for retry, resume, timing rebuild, and rerender. The same speed must drive `atempo`, segment timing, and final duration.

Never repeat an uncertain Fish request blindly. Resume verified segment receipts first.

## Cards / Remotion

`visual_cards.json` is authoritative copy. Card i binds deterministically to Fish Beat i. Models do not re-decide timing downstream.

Every Scene has exactly four cards, fixed geometry, at most two visible lines, font size >=24, preserved emphasis/count-up behavior, and no downstream copy rewrite.

Production render input is the generated `remotion-job.json`. Never render production media from the dummy `src/job.ts` default. The render command must include `--props <generated remotion-job.json>`.

Codex runtime recovery may:
- install the exact pinned npm dependencies from `package.json`;
- restore pinned `@fontsource/noto-sans-sc@5.3.0`;
- use a local Chrome/Chromium when available;
- run Remotion browser ensure when no local browser exists;
- apply the minimal `remotion_network_compat.cjs` workaround for known sandbox network-interface failures.

Do not migrate Short runtime code.

Studio never opens a system browser. Use the Codex wrapper (`npm run studio`), which starts `remotion studio src/index.ts --no-open` and retries watcher/EMFILE failures with `--webpack-poll 1000`.

## Final validation and upload gate

Deterministic final media validation must pass before visual QA.

Final visual QA is a hard upload gate. Stage 17 must revalidate the visual-QA receipt against the current `final.mp4`, `remotion-job.json`, and deterministic visual evidence before any publisher POST.

Metadata is frozen from the validated Pre-ZIP:
- `long_title.txt`
- `long_description.txt`

Do not ask a downstream model to rewrite metadata.

Publisher scope is only Finance / Long / `unlisted`.

Publisher credentials are runtime-only:
- `YOUTUBE_CLOUD_PUBLISHER_URL`
- `YOUTUBE_CLOUD_PUBLISHER_KEY`

External request rules are fail-safe:
- recover an already confirmed receipt before sending anything;
- retry only a definite pre-POST transport failure;
- never blind-retry an ambiguous POST;
- never mutate media after an ambiguous or confirmed upload attempt without explicit reconciliation;
- require upload identity to match run ID + media SHA + metadata SHA + thumbnail SHA + request identity.

## Targeted repair

A single Scene failure must not restart the full pipeline.

After fixing only the affected artifact, resume with:

```bash
python scripts/run_long_pipeline.py --execute --resume \
  --state work/jobs/<run_id>/pipeline_state.json \
  --repair-scene scene-003 --repair-kind background
```

Repair scopes:
- `background`: preserve Fish, voice, timing, card binding; rebuild Pre-ZIP validation/package and Remotion downstream;
- `cards`: preserve Fish/voice/timing; rebuild card binding and downstream render/QA;
- `render`: rerun only render and downstream validation/QA.

The controller verifies that only the allowed producer artifact changed before accepting targeted repair. Repair is forbidden after a confirmed upload or while an upload POST outcome remains ambiguous.

## Images

Never use Python/matplotlib/SVG to generate production Clean images or Thumbnail. Image generation must use the image capability.

Pillow/Python may be used for deterministic inspection, QA frame analysis, compression of an already approved Thumbnail, hashing, validation, or other non-compositional infrastructure.

Do not fabricate real-looking financial charts when complete real data is unavailable.
