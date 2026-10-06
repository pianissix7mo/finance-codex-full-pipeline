# Finance Codex Full Pipeline

Long-only Finance video pipeline for Codex Cloud. The existing production repository is read-only reference material; this branch does not create Shorts.

## End-to-end flow

`Narration -> Clean images -> Thumbnail -> Cards / Long metadata / Fish 4-beat plan -> Pre-ZIP validation -> dist/final_package.zip -> Fish -> voice processing / timing -> deterministic card binding -> Remotion props -> Long render -> deterministic media validation -> final visual QA -> frozen metadata -> Finance unlisted upload receipt`

The working branch is `remotion-long-only`.

## Install

Python:

```bash
python -m pip install -r requirements.txt
```

Node / Remotion:

```bash
npm install
```

The Remotion, React, and Noto Sans SC versions in `package.json` are exact pins. During an executed Codex job, Stage 13 can recover missing pinned npm dependencies, the bundled Noto Sans SC font, and the Remotion browser runtime when needed.

## Codex Remotion Studio

```bash
npm run studio
```

The wrapper starts Studio with:

```bash
remotion studio src/index.ts --no-open
```

It never opens a system browser. If a watcher / `EMFILE` failure is detected, it automatically retries with:

```bash
remotion studio src/index.ts --no-open --webpack-poll 1000
```

Known Codex `os.networkInterfaces()` sandbox failures use the minimal `scripts/remotion_network_compat.cjs` preload.

## Run modes

Dry-run never calls Fish and never POSTs to the publisher:

```bash
python scripts/run_long_pipeline.py --dry-run
```

Execute / AUTO_CONTINUE:

```bash
python scripts/run_long_pipeline.py --execute
```

Resume the same job:

```bash
python scripts/run_long_pipeline.py \
  --execute \
  --resume \
  --state work/jobs/<run_id>/pipeline_state.json
```

Every run owns:

```text
work/jobs/<run_id>/pipeline_state.json
```

The checkpoint records input identity, per-stage outputs and SHA256 values, Fish state, persisted voice speed, final video SHA, metadata SHA, upload attempt state, upload receipt, and terminal status. Completed stages are reused only when their saved hashes still match.

If final visual QA identifies one repaired Scene, do not restart the full job. After fixing only the affected asset, resume with a targeted dependency invalidation:

```bash
python scripts/run_long_pipeline.py --execute --resume \
  --state work/jobs/<run_id>/pipeline_state.json \
  --repair-scene scene-003 --repair-kind background
```

Supported repair kinds are `background`, `cards`, and `render`. Background or card repair deliberately preserves Fish / voice outputs unless that dependency actually changed. Repair is refused after a confirmed or ambiguous publisher POST.

## Model usage

The intended normal path uses two major Luna semantic passes.

**Pass 1** creates / coordinates, in one narration read:
- ordered Clean image plan and sequential Clean image production;
- Thumbnail;
- `visual_cards.json`;
- `long_title.txt`;
- `long_description.txt`;
- `fish_manifest.json` with exactly 4 beats per Scene;
- numeric-truth review;
- `qa_report.json` as the end-of-pass gate.

Fish segmentation must not trigger a second full narration read. Clean images remain strictly sequential by Slide.

**Pass 2** happens only after render + deterministic media validation. Codex/Luna inspects `final-visual-evidence.json` and the sampled Scene frames and writes `final-visual-qa.json`. It checks only catastrophic / correctness failures: blank Scene, missing or wrong background, wrong Scene, missing card, obvious clipping, third line, catastrophic overflow, duplicated Scene, obvious image/title mismatch, and catastrophic render artifacts. Successful Scenes are not aesthetically redesigned.

Any extra model pass is exception-only repair.

## Parallelism

The pipeline intentionally keeps one Luna controller.

Allowed concurrency:
- Fish TTS: up to 4 concurrent requests;
- voice cleanup: up to 4 workers.

No parallel Clean image generation. Runtime dependency recovery stays simple and is not overlapped with Fish unless a future change can prove it race-free.

## Stage graph

| # | Stage | Main owner |
|---:|---|---|
| 0 | PREFLIGHT | deterministic |
| 1 | FREEZE_NARRATION | deterministic |
| 2 | GENERATE_CLEAN_IMAGES | Luna Pass 1 + image generation, sequential |
| 3 | GENERATE_THUMBNAIL | Luna Pass 1 + image generation |
| 4 | SEMANTIC_PACKAGE | Luna Pass 1 |
| 5 | PREZIP_QA | Pass 1 gate |
| 6 | PREZIP_VALIDATE | deterministic |
| 7 | PREZIP_PACKAGE | deterministic |
| 8 | VALIDATE_FISH_MANIFEST | deterministic |
| 9 | FISH_AUDIO | external TTS, <=4 concurrent |
| 10 | PROCESS_VOICE | deterministic audio processing, <=4 cleanup workers |
| 11 | BIND_CARDS | deterministic |
| 12 | PREPARE_REMOTION | deterministic |
| 13 | RENDER | deterministic Remotion/runtime |
| 14 | VALIDATE_FINAL_MEDIA | deterministic |
| 15 | FINAL_VISUAL_QA | deterministic evidence + Luna Pass 2 |
| 16 | MATERIALIZE_METADATA | deterministic from frozen Pre-ZIP metadata |
| 17 | UPLOAD_LONG | Finance publisher, `unlisted` only |
| 18 | COMPLETE | deterministic |

## Runtime environment

Secrets are runtime-only. Never commit, log, checkpoint, or echo values.

Fish:
- `FISH_AUDIO_API_KEY`
- `FISH_AUDIO_REFERENCE_ID`
- optional `FISH_TTS_CONCURRENCY` (clamped to 1-4)

Finance publisher:
- `YOUTUBE_CLOUD_PUBLISHER_URL`
- `YOUTUBE_CLOUD_PUBLISHER_KEY`

The publisher supports only Finance / Long / `unlisted`. It retries only proven pre-POST transport failures. Ambiguous POST outcomes require reconciliation and are never blindly resent.

## Final artifacts

Pre-ZIP formal package:

```text
dist/final_package.zip
```

The second half of the same job consumes the already validated `work/prezip/` files directly; the ZIP is not re-extracted.

Important run-local artifacts include:

```text
work/jobs/<run_id>/pipeline_state.json
work/jobs/<run_id>/fish/rendered_segments.json
work/jobs/<run_id>/voice-speed.json
work/jobs/<run_id>/final-voice.m4a
work/jobs/<run_id>/final-timing.json
work/jobs/<run_id>/bound-cards.json
work/jobs/<run_id>/remotion-job.json
work/jobs/<run_id>/final.mp4
work/jobs/<run_id>/final.validation.json
work/jobs/<run_id>/final-visual-evidence.json
work/jobs/<run_id>/visual-qa-frames/scene-*.png
work/jobs/<run_id>/final-visual-qa.json
work/jobs/<run_id>/long-metadata.json
work/jobs/<run_id>/upload-attempt.json
work/jobs/<run_id>/long-upload.json
```

## Tests

Offline / no paid external side effects:

```bash
npm run test:offline
npm run typecheck
```

Do not use these tests to make real Fish requests or publisher POSTs.
