# Finance Codex Full Pipeline

Long-only Finance video pipeline for Codex Cloud. The existing production repository is read-only reference material; this branch does not create Shorts.

## Narration input contract

**This pipeline expects user-approved final narration as input. It does not rewrite or polish narration.**

The user is responsible for providing:
- the complete final narration;
- the final Slide / Scene order;
- final Fish emotion tags;
- final numbers, facts, and views;
- the final closing.

The authoritative source is saved as `work/prezip/original_narration.txt` byte-for-byte. Production does not normalize, reformat, polish, expand, shorten, reorder, or otherwise edit that file. `docs/NARRATION_EDITOR.md` is historical/manual reference only and is not a production controller stage.

The production entry is:

`INPUT_FINAL_NARRATION -> FREEZE_NARRATION -> AUTO_CONTINUE`

`FREEZE_NARRATION` writes `source_lock.json` with the narration SHA256, byte length, Scene count, Scene IDs, and extracted Scene titles. After Freeze, the controller verifies the locked narration before every later stage. Any byte change to `original_narration.txt` blocks the job.

### Slide / Scene headings are structural, not spoken

The authoritative file may contain structural heading lines such as:

```text
【Slide 1｜英伟达突然跌了 8%】
Scene 2｜市场真正担心什么
```

These lines are retained in `original_narration.txt` and in the source lock because they define Scene boundaries and Clean / Remotion titles. They are **not narration speech**.

Production derivation is deliberately split:
- heading -> Scene structure, Scene ID, Clean / Remotion background title;
- Scene body -> Fish `display_text`, Fish `tts_text`, final speech, timing, captions, subtitles, Remotion caption layer.

The heading prefix (`Slide N｜` / `Scene N｜`) is removed when deriving the background title. Fish manifest validation reconstructs only Scene bodies from the frozen source before any Fish request. Remotion captions are created only from the same body-derived `display_text`; structural headings are never used as caption input.

## End-to-end flow

`User-approved final narration -> Freeze narration -> Clean images -> Thumbnail -> Cards / Long metadata / Fish 4-beat plan -> Pre-ZIP QA -> Pre-ZIP validation -> dist/final_package.zip -> Fish manifest validation -> Fish Audio -> voice cleanup -> persisted random speed 1.080x-1.110x -> final timing -> deterministic card binding -> Remotion props -> Long render -> deterministic media validation -> final visual QA -> frozen metadata -> Finance unlisted upload receipt -> COMPLETE`

The working branch is `remotion-long-only`.

## Import an already-prepared Finance ZIP (Codex Cloud)

When the task includes a user-uploaded Long-only Finance ZIP, reuse its final narration, Clean images, cards, thumbnail and metadata. Do not regenerate or rewrite supplied assets.

```bash
python scripts/import_finance_zip.py /path/to/uploaded_finance.zip
python scripts/run_long_pipeline.py --dry-run --prezip work/prezip_imports/<printed-id>
# Only when Fish Audio and YouTube publishing are intended:
python scripts/run_long_pipeline.py --execute --prezip work/prezip_imports/<printed-id>
```

The importer rejects ZIP-slip paths, duplicate members and unsafe special files; imports into an isolated SHA-identified workspace; and preserves original narration bytes. Missing `fish_manifest.json` / `qa_report.json` are normal model artifact handoffs, not permission to fabricate them. Existing authorized stages continue after those artifacts are supplied.

A leading HOOK/`hook.mp4` pair is currently **blocked with an explicit error** in this Codex-specific implementation because its Fish timing/Remotion integration has not been ported. Do not discard the HOOK or pretend the ZIP is complete. This importer and the `--dry-run` controller path do not invoke Fish Audio or YouTube. **`--execute` is a production path** and can call Fish Audio and publish Finance/Long/unlisted once the required artifacts and validations are complete.

## Latest upstream speech normalization

Fish-bound speech applies deterministic numeric, calendar-year, and mathematical-complexity pronunciation normalization from the production main branch. The original source, metadata, visual cards, captions, and display text stay unchanged; only the Fish request text and matching segment identity change.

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

The checkpoint records input identity, per-stage outputs and SHA256 values, Fish state, persisted voice speed, final video SHA, metadata SHA, upload attempt state, upload receipt, and terminal status. Completed stages are reused only when their saved hashes still match. The frozen narration SHA is rechecked before every stage after Freeze.

If final visual QA identifies one repaired Scene, do not restart the full job. After fixing only the affected asset, resume with a targeted dependency invalidation:

```bash
python scripts/run_long_pipeline.py --execute --resume \
  --state work/jobs/<run_id>/pipeline_state.json \
  --repair-scene scene-003 --repair-kind background
```

Supported repair kinds are `background`, `cards`, and `render`. Background or card repair deliberately preserves Fish / voice outputs unless that dependency actually changed. Repair is refused after a confirmed or ambiguous publisher POST.

## Model usage

The intended normal path uses two major Luna semantic passes.

**Pass 1** derives production artifacts from the already-final narration. It does not edit narration. In one narration read it creates / coordinates:
- ordered Clean image plan and sequential Clean image production;
- Thumbnail;
- `visual_cards.json`;
- `long_title.txt`;
- `long_description.txt`;
- `fish_manifest.json` with exactly 4 body-only beats per Scene;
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
| 0 | INPUT_FINAL_NARRATION | deterministic source presence / identity |
| 1 | FREEZE_NARRATION | deterministic SHA / source lock |
| 2 | GENERATE_CLEAN_IMAGES | Luna Pass 1 + image generation, sequential |
| 3 | GENERATE_THUMBNAIL | Luna Pass 1 + image generation |
| 4 | SEMANTIC_PACKAGE | Luna Pass 1 |
| 5 | PREZIP_QA | Pass 1 gate |
| 6 | PREZIP_VALIDATE | deterministic |
| 7 | PREZIP_PACKAGE | deterministic |
| 8 | VALIDATE_FISH_MANIFEST | deterministic body-only narration validation |
| 9 | FISH_AUDIO | external TTS, <=4 concurrent |
| 10 | PROCESS_VOICE | deterministic audio processing, <=4 cleanup workers |
| 11 | BIND_CARDS | deterministic |
| 12 | PREPARE_REMOTION | deterministic body-derived captions / props |
| 13 | RENDER | deterministic Remotion/runtime |
| 14 | VALIDATE_FINAL_MEDIA | deterministic |
| 15 | FINAL_VISUAL_QA | deterministic evidence + Luna Pass 2 |
| 16 | MATERIALIZE_METADATA | deterministic from frozen Pre-ZIP metadata |
| 17 | UPLOAD_LONG | Finance publisher, `unlisted` only |
| 18 | COMPLETE | YouTube remote Processing + duration/file-size validation (read-only) |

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

## YouTube Processing status versus successful upload

The `youtube-cloud-publisher` server provides an authenticated **read-only** `GET /processing/{video_id}?channel=finance` endpoint. `POST /publish` supplies an upload receipt only; Codex Stage 18 subsequently polls the same Video ID and channel. **COMPLETE requires** YouTube processing succeeded/processed, a positive duration matching the locally validated MP4, and matching original file size whenever the YouTube API provides it. A video ID or 0-second placeholder is never success.

Stage 18 polls for up to 120 seconds per invocation, saving `work/jobs/<run_id>/processing-verification.json`. A pending video leaves `terminal_status=processing_pending`, keeps the original MP4 and all checkpoint/upload receipts and returns a recoverable handoff. Resume the same state with `python scripts/run_long_pipeline.py --execute --resume --state work/jobs/<run_id>/pipeline_state.json`; stages 0–17 stay cached, **no Fish generation, new rendering or new upload** occurs. Zero-second videos still pending after one hour, or pending videos with no positive duration after two hours, are reported as `PROCESSING_STALLED`.

The Publisher must be redeployed with this endpoint for online checks to work. Its Finance OAuth token must have both `youtube.upload` and `youtube.readonly` scopes; existing upload-only legacy tokens may require new consent using `scripts/create_youtube_token.py` in the Publisher repository. Missing endpoint, wrong channel, read-scope denial, or processing failure blocks completion and never triggers a duplicate upload.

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
work/jobs/<run_id>/processing-verification.json
```

## Tests

Offline / no paid external side effects:

```bash
npm run test:offline
npm run typecheck
```

Do not use these tests to make real Fish requests or publisher POSTs.
