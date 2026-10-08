# Finance Codex Full Pipeline Agent Contract

This repository is a Long-only Finance pipeline. On branch `remotion-long-only`, do not add Short generation, Short metadata, Short rendering, or Short publishing.

Never modify the existing production repository. It may be read only to migrate proven Long-only behavior.

## Default behavior: AUTO_CONTINUE

Normal execution is `AUTO_CONTINUE`. Once a job starts, move through the stage graph without asking the user to approve each stage.

User attention is exception-only: surface only a genuine missing source, an unavailable required capability, a non-recoverable validation error, or an ambiguous external request that requires reconciliation. Internal model-artifact handoffs are not user consent checkpoints.

Resume an existing valid checkpoint before starting a new run. Never regenerate a completed stage merely for aesthetics or convenience.

## Production narration entry

**This pipeline expects user-approved final narration as input. It does not rewrite or polish narration.**

The user supplies the complete final narration, correct Slide / Scene order, final Fish emotion tags, final numbers and views, and final closing. Codex production begins from that final input; it does not perform narration rewrite, narration polish, de-AI rewriting, conversational rewriting, automatic expansion, structure changes, added opinions, Slide reorganization, or numeric-expression rewriting.

`docs/NARRATION_EDITOR.md` is historical/manual reference only. It is not a production stage and must not be invoked by `scripts/run_long_pipeline.py`.

The production source is:

`work/prezip/original_narration.txt`

It must be the user-approved input bytes. Do not normalize line endings, punctuation, tags, whitespace, numeric formatting, headings, or closing text.

Normal entry:

`INPUT_FINAL_NARRATION -> FREEZE_NARRATION -> AUTO_CONTINUE`

Do not add `FINALIZE_NARRATION`, `EDIT_NARRATION`, `POLISH_NARRATION`, or equivalent stages to the controller.

## Existing Finance ZIP input

If a user uploads an already-finished Finance Long-only ZIP, start with:
```bash
python scripts/import_finance_zip.py <zip_file>
```

Use `python scripts/run_long_pipeline.py --dry-run --prezip <printed-directory>` first for a no-external-call smoke check. Then run this repo's own Long-only controller with `--execute --prezip` pointing to the printed task-local directory only when the task authorizes Fish Audio and YouTube publishing. Reuse the supplied narration (byte-for-byte), Clean backgrounds, thumbnail, visual cards and Long metadata. Do not force Luna to recreate existing assets. If `fish_manifest.json` or `qa_report.json` are absent, produce them via the existing governed model handoff rather than inventing completed QA evidence.

The imported ZIP may contain additional media, but a leading HOOK and `hook.mp4` are currently fail-closed because Codex's independent HOOK timing path is not implemented. Do not silently omit the HOOK.

At the Fish boundary, use `scripts/tts_normalization.py` for source-anchored years, finance numbers and supported Big-O mathematical notation. These pronunciation transformations must affect neither frozen narration nor captions, and the normalized Fish text must be included in segment identity to keep resume safe.

## Frozen narration

Freeze the authoritative narration with:

```bash
python scripts/prezip/freeze_narration.py work/prezip/original_narration.txt
```

`source_lock.json` binds the exact file bytes through SHA256 and byte length and records the Scene structure. After Freeze, never rewrite, normalize, translate, clean, reorder, reformat, or otherwise mutate the narration. The controller must re-check the source lock before every later stage and block if the bytes changed.

All numbers in generated artifacts must come from the frozen narration or facts explicitly verified in the current task context. Never invent financial values. TTS pronunciation replacements may change only the spoken pronunciation layer; they must not change display truth or numeric truth.

## Structural headings are not narration speech

The frozen authoritative source may contain lines such as:

```text
【Slide 1｜英伟达突然跌了 8%】
【Slide 2｜市场真正担心什么】
Scene 3｜估值怎么理解
```

These lines are structural metadata. Preserve them in `original_narration.txt` and use them for:
- Scene splitting;
- Scene IDs / pipeline mapping;
- Clean / Remotion background titles.

For a background title, remove only the structural `Slide N｜` / `Scene N｜` prefix and brackets so the visual title is the real heading text.

Structural heading lines are **not spoken content**. They must never enter:
- Fish `display_text`;
- Fish `tts_text`;
- Fish Audio request text;
- final narration speech;
- timing caption text;
- subtitles / SRT / VTT;
- Remotion caption layer.

Fish planning must split the frozen source into heading + body and segment only the body. `scripts/validate_manifest.py` must reconstruct exactly those body slices before Fish. `scripts/fish_tts.py` validates the manifest before reading credentials or sending any request. Remotion captions must be built only from the same body-derived `display_text` carried through timing.

Do not treat this as a post-render visual-QA cleanup problem. Prevent headings from becoming Fish/caption inputs in the derivation code.

## Two-pass model budget

Use one Luna 5.6 Max controller. Do not create extra Luna agents.

### Pass 1

Read the already-final narration once and coordinate all semantic preparation without editing the source:
- image planning;
- strictly sequential Clean image generation, one Slide at a time;
- Thumbnail;
- authoritative `visual_cards.json`;
- `long_title.txt`;
- `long_description.txt`;
- body-only `fish_manifest.json`, exactly four ordered Fish beats per Scene;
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
- only Scene body text is segmented; Slide / Scene heading lines are excluded;
- narration body complete and in order;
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

Remotion captions are derived from body-only timing `display_text`. Do not derive captions from raw `original_narration.txt` headings or source-lock titles.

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

Final visual QA is a hard upload gate for visual/media correctness, not the mechanism for removing narration headings. Heading exclusion belongs upstream in Fish/caption derivation.

Stage 17 must revalidate the visual-QA receipt against the current `final.mp4`, `remotion-job.json`, and deterministic visual evidence before any publisher POST.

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

## Mandatory remote YouTube completion gate

A Publisher video ID is only `UPLOAD_CONFIRMED`. Stage 18 must call the authenticated read-only `GET /processing/{video_id}` endpoint via `scripts/pipeline/processing_gate.py`, checking the original Finance channel ID, terminal Processing success, positive duration consistent with `final.validation.json`, and matching remote original file size where YouTube supplies it. A 0-second placeholder, upload receipt alone, missing API endpoint, or failed Processing can never produce `PIPELINE_COMPLETE`.

Pending Processing is recoverable: preserve MP4, `pipeline_state.json`, original upload receipt and video ID; resume Stage 18 on the same run. Never replay stages 9–17 merely to wait for processing. A Finance OAuth token with read-only YouTube scope and a deployed Publisher processing route are required for remote completion. Do not claim verified completion when either is unavailable.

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
