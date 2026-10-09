---
name: finance-remotion-video
description: ChatGPT Work production of one Finance Long video from a completed package.
---

# Finance Long production

Use only `python scripts/run_pipeline.py` on branch `main`. The controller owns dependency recovery, Fish execution, audio processing, timing, card binding, Remotion, validation, upload recovery, scheduling, cleanup, resource locks and render concurrency. Do not reproduce those subsystems manually.

## Start and resume

For a new job, run `python scripts/preflight.py`. If the checkout is stale, AUTO_CONTINUE by syncing normally to live `origin/main` and rerun preflight. Missing stage-specific runtime dependencies are recovered at the stage that needs them and are not a reason to stop at startup.

Extract the supplied ZIP with `python scripts/extract_input_zip.py <zip>`, then execute with its returned input directory. Resume only with the exact job-local state path emitted for that run:
`work/jobs/<run_id>/pipeline_state.json`.

Never start a second controller for the same run_id. Different run_ids may proceed concurrently.

## Continuous execution

A complete package authorizes continuous Long production, Fish generation and Finance publishing. Default publishing is `unlisted`. If the user requests an absolute publishing time, pass `--publish-at` with timezone. If the user requests "N hours/days later", anchor the delay to the **timestamp of that user message**, not to when Work begins processing: pass `--publish-after` together with `--publish-requested-at` (RFC3339 with timezone) on the initial execute. Obtain the actual user-message timestamp from available conversation metadata; do not invent it or use ZIP file timestamps. If unavailable, fall back to `--publish-after` alone, explicitly acknowledge that this uses job-creation time and may drift. The controller freezes the resulting absolute UTC time; never supply schedule flags on resume or recompute a delayed target. A target already in the past is not silently pushed forward. New upload-session initiation is refused when the frozen target has elapsed, including after retry backoff; preserve the run and report the expired schedule. Existing sessions and confirmed IDs still resume without changing that target.

Continue automatically through every recoverable stage and every model handoff. Do not ask for confirmation for Fish, render, validation, upload, repository sync, dependency repair, retry, resume or cleanup.

Stop only when:
- required source input is genuinely missing or invalid and cannot be inferred or repaired without changing user content;
- the platform presents a real OAuth/challenge/approval interaction;
- an external operation has a genuinely ambiguous outcome where retrying could duplicate a charge or YouTube upload;
- an unrecoverable production error remains after the controller's recovery path;
- the user changes scope.

Everything else is AUTO_CONTINUE.

## Inputs

The ZIP is authoritative and should contain:
- final narration;
- one finished 16:9 Clean background per Scene, supplied as a complete image in the ZIP; use it unchanged and leave its production entirely upstream;
- optional `hook.mp4` only when paired with an original leading HOOK narration section; without that pair, start directly from Scene 1;
- one finished 16:9 thumbnail;
- `visual_cards.json` using schema version 1, with exactly four ordered left-side cards per Scene;
- supplied Long title/description when available.

Preserve supplied narration, Fish tags, backgrounds, thumbnail, cards and metadata. Generate only allowed missing metadata. Do not redesign cards, rewrite narration, generate replacement backgrounds, or switch to a Short workflow.

Read `references/narration-tts.md` for the Stage 2 planning handoff, and `references/visual-design.md` for Card number review. New jobs return the Card numeric verdicts in that same planning response; older handoffs may still require the legacy separate review. All later stages are code-owned.

## Pipeline

Normal flow:

ZIP → input discovery → Stage 2 narration plan + embedded card numeric-truth review → manifest validation → Fish → voice/timing → deterministic card binding → Remotion render → final validation → Finance upload → cleanup.

Stage 2 is the only model stage. Complete each requested handoff with its exact request hash and resume the same checkpoint immediately; new jobs ordinarily need one planning/review handoff.

The narration plan must preserve the supplied narration and produce exactly four ordered Fish beats per Scene. The numeric-truth handoff only judges supplied cards against the corresponding Scene narration and never edits card copy.

## Concurrency

Fish admits one Finance job at a time while that job may use its internal segment concurrency.

Rendering uses four shared CPU credits. Every render atomically takes two credits and runs with controller-owned `--concurrency=2`. Therefore at most two renders run at once; later renders wait. Never manually set render concurrency, especially not `--concurrency=1`.

All other independent stages may run concurrently across different run_ids.

## Finance upload reliability

The controller limits uploads to one concurrent Finance Stage 11/15 transfer per shared Work lock directory; other pipeline stages remain concurrent. Each upload uses 8 MiB resumable media chunks, a five-attempt initiation budget, five bounded OAuth/channel preflight attempts, and five bounded retries for the existing video's thumbnail. Temporary server rejections may retry within budget; ambiguous session creation and HTTP 410 expired sessions remain reconciliation blockers to prevent duplicate videos. Network errors do not count twice merely because a subsequent read-only session query reports no progress.

An upload ID is not final proof: wait for playable processing and valid media duration. Pending without any available duration for two hours is `PROCESSING_STALLED`; zero-second placeholders still pending after one hour are likewise stalled. Keep the original MP4, upload record and checkpoint on all nonterminal outcomes.

## Completion

Reuse completed paid/expensive stages after downstream failures. Never restart Fish, audio processing or render merely to recover publishing.

After YouTube confirms an uploaded `video_id`, Stage 11 persists its upload receipt and the original final.mp4 remains intact. The controller may report `UPLOAD_CONFIRMED` but must **not** mark the overall job completed or delete media until YouTube processing has been positively confirmed. Before cleanup, the runner checks `processingDetails.processingStatus=succeeded` (or confirmed `status.uploadStatus=processed`) against the original video ID, requires a positive `contentDetails.duration` matching the locally validated MP4 duration, and verifies YouTube's original `fileDetails.fileSize` where available. A YouTube video ID or zero-second placeholder alone is never completion. Only then write the terminal `work/receipts/<run_id>.json`, clean the job and return final success. Do not promise a retained MP4 unless a separate copy was delivered before cleanup.

## User-facing final status

Use the final `[PIPELINE] PIPELINE_FINAL_STATUS` marker (and terminal receipt) as the authoritative summary. On successful completion, answer concisely with the video title, YouTube link, **confirmed** processing completion, and scheduled publication time (or `unlisted` when unscheduled). Make no claim that publishing actually became public without a separate status check. On a blocked job, provide the last successful stage when known, the actual blocker, whether same-run resume is safe, and any unresolved duplicate-upload risk. A video ID, a zero-second placeholder or a pending Processing result must never be described as completed. Keep routine technical logs out of the user-facing reply unless asked. The model's Stage 2 handoff is not a terminal result; continue as prescribed.

Processing evidence is saved at `work/upload_events/<run_id>/processing.json`. When YouTube reports pending or a transient unavailable status, a bounded read-only poll (up to 120 seconds per invocation) ends in recoverable `AUTO_CONTINUE`: preserve final.mp4, original checkpoint, upload receipts, thumbnail results and video_id; retry the same run's cleanup-only resume after the supplied delay. Never restart Fish, audio, render, thumbnail or `videos.insert`. Missing read permissions, `PROCESSING_FAILED` and `PROCESSING_STALLED` are true blockers; retain final.mp4 and its original video ID for diagnosis, rather than blindly creating a duplicate. If a YouTube Processing record remains zero seconds after one hour, mark it stalled. Explicitly rejected transient upload-session creation requests auto-retry within the existing five-attempt budget, but ambiguous POST outcomes and expired HTTP 410 upload sessions require reconciliation before initiating a new video. Existing already cleaned jobs remain final under their original code identity. A manual read-only recheck is available with `python scripts/check_finance_processing.py --run-id <run_id>`.

