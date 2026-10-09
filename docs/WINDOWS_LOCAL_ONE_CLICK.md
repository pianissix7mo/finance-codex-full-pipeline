# Finance Video Studio: Windows native design and implementation

Status: **not implemented** (2026-10-09). Develop only in this repository's feature branch. Keep upstream `pianissix7mo/youtube-short-publisher` unchanged.

## User-facing outcome

A non-programmer opens an EXE, drags in a **fully prepared Finance Long ZIP**, clicks Start and can close/reopen the program to resume the same job. Automatically: ZIP validation -> precomputed Stage 2 import -> manifest validation -> Fish Audio -> processed voice/time -> four-card Remotion video -> media QA -> direct Finance YouTube OAuth upload (**unlisted**) -> YouTube Processing/duration verification -> saved local MP4 and link.

No on-device or server-side LLM API. ChatGPT upstream has already completed narration, card meanings, number review, scene segmentation, thumbnail, Clean images and metadata. Don't change those assets locally. Fish and YouTube API calls remain.

## Production source reused in this branch

`scripts/run_pipeline.py` is the authoritative controller; `scripts/extract_input_zip.py` the bounded ZIP importer; `scripts/pipeline/stages.py` describes the 12-stage Long flow and stage 2 handoff. Keep `scripts/fish_tts.py`, `scripts/process_voice.py`, `scripts/pipeline/visual_cards.py`, `scripts/pipeline/rendering.py`, `src/`, `scripts/validate_manifest.py`, `scripts/validate_final.py`, `scripts/publish_finance.py`, `scripts/pipeline/youtube_processing.py`, and `scripts/pipeline/concurrent_runner.py` as the core.

The current direct YouTube uploader is already in the controller. Do **not** reintroduce the older Codex branch's hosted `youtube-cloud-publisher` runtime.

## P0: complete offline Stage 2 contract (before GUI)

The existing model handoff produces exact heading exclusions, 4 ordered narration-preserving beats per Scene (display/tts/replacements), supported/unsupported numeric-card verdicts, original closing observation and missing-only metadata. Implement `stage2_plan.json` v1 in the ZIP (see companion doc). Validate the exact source SHA, card SHA, scene identity, cardinality, order, source text and numerical review results. Never fabricate a supported verdict.

The controller currently emits `stage_2_plan.request.json` and expects `stage_2_plan.response.json` with a locally computed `request_sha256`. A trusted ZIP's *planning data* can be adapted only **after** the controller has computed the local request and checked source identity. Copying an old machine's request hash into ZIP is not valid. Reuse manifest validator and per-run checkpoint protections. An incomplete ZIP must stop clearly before Fish and **never fall back to any model API**.

## P1: Windows compatibility

Current code contains Linux-only assumptions:
- `scripts/pipeline/concurrency.py` imports `fcntl` and calls `os.getuid()`. Replace those with cross-platform inter-process locking while retaining Fish one-job slot, upload one-job slot, one-job-per-run, dependency repair lock and render credits; lock must release safely after crashes.
- `scripts/preflight.py` pins upstream `main` and requires a verified remote HEAD. This isolated fork needs explicit safe ref/repo selection for new jobs, without silently resetting a running job.
- `scripts/run_pipeline.py` tests Unix `node_modules/.bin/remotion`. Native Windows typically uses a `.cmd` entry, requiring correct subprocess invocation and explicit pinned version checking.
- Audit all Python subprocess and shell semantics, `git`, FFmpeg/FFprobe, Chrome/Chromium installer and `--browser-executable`, Noto Sans SC fonts, whitespace/Unicode paths, writable folders outside Program Files, and packaging and subprocess execution under PyInstaller.
- Avoid a silent performance promise; measure Remotion on the user's PC. Do not increase parallelism without CPU/RAM evidence.

Preserve Linux/Work behavior and current QA/security contracts.

## P2: minimal native GUI and setup

Use a small, maintained Python desktop toolkit; simplicity > decoration. Controls: select/drop ZIP, validate, Start, Resume, current stage, diagnostic log, Open MP4 folder, Open YouTube. Running stages should not block UI responsiveness.

First run may install/locate required dependencies and request Fish key/reference and YouTube OAuth authorization. Store secrets in OS-protected storage or existing safely permissioned credential mechanism. Never save API keys/OAuth tokens in repository, ZIP or logs. Never require an LLM API key. Prefer version-pinned installed runtime and intentional updates to every-run Git auto-updates.

## P3: reliability and strict success criteria

- Same-run resumability after UI termination; do not rerun costly Fish/render/upload steps when verified cached evidence exists.
- Preserve a separate, verified local MP4 before controller cleanup. Original user ZIP remains untouched.
- Ambiguous external POST or expired upload session requires reconciliation, not a new upload.
- YouTube `video_id` is not success: confirm processing completed, positive content duration matching validated media, file size if available, and correct channel.
- Pending YouTube processing resumes **read-only verification/cleanup**; no second `videos.insert`.
- Exact four-card geometry, card-to-Fish-beat mapping, captions, number and year pronunciation, 1.080–1.110× voice rules, supplied background and thumbnail must remain intact.
- Optional Hook cannot be dropped; use existing controller Hook support.

## Acceptance gates

1. Offline ZIP safety tests (zip-slip, malformed/missing `stage2_plan.json`, mismatched digest, missing/unsupported card verdict, wrong beat count and altered source), no paid side effects.
2. Complete valid ZIP runs through Stage 2 manifest validation without a model call/handoff pause.
3. Existing source offline tests run and Windows-specific process-lock/launcher tests pass without network.
4. Windows x64 EXE/installer builds and launches on a clean test PC; installation and locale/Chinese filename checks pass.
5. With explicit authorization only, one actual Fish/Remotion/YouTube `unlisted` E2E with local MP4 saved and remote Processing confirmed; test interruption/resume without duplicate upload.

Do not claim a finished Windows release based on Linux tests or a simulated upload.
