# Finance Video Studio V2 static production audit — 2026-10-09

> Historical snapshot, not the current operating guide. The sequential queue, shutdown and branch descriptions below record the 2026-10-09 implementation. Current render handoff, asynchronous Processing, GUI controls and verification boundaries are documented in [V2 audit and tests](V2_AUDIT_AND_TESTS.md) and [使用说明](使用说明.md). This file is retained for provenance; its unexecuted checks must not be reported as passing tests of the 2026-10-11 patch.

This audit reads production code and data flow. No tests, simulations, Fish requests, media rendering, YouTube operations, dependency installation or EXE builds were performed. Python AST parsing is a syntax check, not a test. GitHub repository reads and explicitly authorized Git writes are the only external project operations.

## Source and branch inheritance

Requested V2 head: 7922f86389771ab2ca5ed2b1d29b590b693f161e.
The local-test head 5a1cf2af1e740ff18ff861f96be2b33250435b18 contains that head plus eight commits: local-test build routing, bundle acceptance, bulk scheduling, exact Fish display text, stopping a failed batch, cache controls and recreation of the deleted tasks directory. All are retained as ancestors of the audit commit, with no cherry-pick or history rewrite.
main, remotion-long-only and no-LLM are ancestors of the requested V2 head. No divergent unique commits were found at the recorded branch heads. Re-read all heads before ref updates; abort if another worker changes them. Keep old branches unchanged. Default-branch settings require a repository administration capability; ref movement alone does not change the default.

## Actual production chain reviewed

| Area | Code and findings |
| --- | --- |
| EXE/config/API profiles | FinanceVideoStudio.py → studio/app.py, store.py, accounts.py, bundle.py, engine.py. Versioned vault references preserve frozen credentials. Runtime identity remains frozen for resumed jobs. Main build acceptance was missing and is fixed. |
| ZIP/import/snapshot | studio/validate_zip.py → extract_input_zip.py → pipeline/contract.py. ZIP path/byte identities, metadata, images, four beats and source hash are checked before Fish. Enforce existing independent main-title and explicit closing_appended=false rules; extract first nonempty title consistently. |
| Queue/locks/stop | task_queue.py → Engine.run → run_pipeline.py; concurrency.py/windows_lock.py. Existing sequential production lock and failure stopping are retained. Close now waits for the current operation and stops subsequent jobs rather than abandoning its worker. |
| Manifest/original | contract.py → validate_manifest.py; numeric equivalence, source reconstruction, source tag anchors, unique IDs and four ordered Scene beats. No rewriting or resegmentation added. |
| Fish/cache/recovery | stages.py stage 4 → fish_tts.py → ordered cached receipts, pending markers and bounded per-job requests. A post-response RuntimeError previously cleared pending; it now retains the ambiguity marker, preventing blind regeneration after unusable paid output. |
| Voice/timing | stages.py stage 5 → process_voice.py. Direct concatenation caused unbounded edge pauses. Conservative edge analysis and context-based bounds now adjust existing silence. Actual atempo PCM duration sets the shared final clock. |
| Cards/Scenes/captions | visual_cards.py bind_cards → stages.py/backgrounds → rendering.py prepare_remotion → src/job.ts/root.tsx/video.tsx. Exact IDs/text/order and timing hashes remain checked. All downstream cues derive from revised final-timing.json; no layout/animation rewrite. |
| GPU/render/resources | rendering.py → io.run → Remotion; studio/gpu.py. Existing GPU selection/fallback and concurrency preserved. Timeout/exception cleanup now kills owned child trees; the GUI assigns its controller to a Windows kill-on-close Job Object before sending credentials. |
| MP4/final QA/output | validate_final.py and stage 9 receipt → studio/output.py retain_mp4. Exact media/timing hashes and E:\\FinanceVideo retention unchanged. |
| YouTube | stage 11 → publish_finance.py → saved encrypted resumable session/video ID → processing_gate.py/youtube_processing.py. Identity checks, thumbnail-only recovery, saved-session recovery, schedule validation and publication confirmation remain intact. No upload calls made. |
| Completion/cache | run_pipeline.py cleanup → Engine → queue; studio/cache.py. Completed state previously bypassed failed cleanup. A separate cleanup_complete checkpoint now supports idempotent completion cleanup without restarting Fish/render/upload. Explicit cache reset behavior and its existing confirmation are preserved. |

## Windows power protection

pipeline/power.py creates an unnamed PowerCreateRequest handle with a correctly sized REASON_CONTEXT union and pointer-sized HANDLE types. It sets SystemRequired and ExecutionRequired, and does not set DisplayRequired or AwayMode. The queue holds a lease continuously through task transitions, including setup, verification, Fish, voice, rendering, QA, upload and processing confirmation. The controller has its own lease. Each context clears acquired request counts and closes the handle in finally, including partial acquisition failures. Windows reclaims process handles on abnormal termination. No permanent power-plan changes.

The controller is assigned to a noninheritable Windows Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE before runtime credentials are written. Production subprocesses inherit the job; a GUI crash closes its owning handle and terminates descendants, releasing their power/lock handles. No CPU/GPU limits are set. Native API or assignment failures block before production begins, rather than silently claiming protection.

Explicit shutdown/sleep/power loss is outside this guarantee. Microsoft also limits system/execution requests on battery-powered Modern Standby systems; this is an OS policy limitation, not overridden by modifying power settings.
References: https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-powersetrequest and https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects

## Fish join implementation

No original MP3, cache receipt, segment ID, Scene ID, text, API identity or request count is changed. Each processed clip is analyzed in contiguous 10ms edge windows. A window is removable only below both -65 dBFS RMS and -55 dBFS peak; detectable breaths/tails stop trimming. Preserve a 40ms guard next to detected activity, and leave all-silent/uncertain clips intact for existing final-media QA. No internal pauses are trimmed.

Final-speed bounds: comma 0.12–0.20s; sentence/semicolon/natural semantic boundary 0.20–0.30s; Scene change 0.30–0.40s. Existing in-range pauses are preserved. Above-range silence is reduced only within safe capacity; below-range pauses receive only the missing samples. A 3ms fade applies only to detected silent edges after trimming; speech is never crossfaded. Bounds are converted to the persisted source speed before editing. The existing 1.10–1.12 per-video fixed random speed remains unchanged; old frozen speed ranges are honored on recovery.

Offsets are rebuilt from edited sample counts. Measured sped PCM length supplies final duration and a common scale for all final segment boundaries; atempo window rounding is no longer assumed to be exact division. Boundary diagnostics and pause_processing_version=1 are saved in final-timing.json. Existing stage hashes force downstream cards/props/QA to agree with these bytes. Already-completed Stage 5 outputs are reused, not silently replaced.

## Unchanged / unresolved items

- Resumed tasks intentionally retain their old verified runtime. They do not automatically acquire these fixes. Do not erase pending Fish/upload checkpoints to migrate a live task.
- Captions remain proportionally timed within each Fish beat; no word alignment was added. A shared clock fixes duration drift but does not prove word-level subtitle accuracy.
- Very quiet breaths can be indistinguishable from noise. Thresholds/guard are conservative; listening on actual Fish clips is still required. Meaningful breath-containing gaps may remain outside requested pause bounds.
- Explicit cache reset still discards unfinished identities and can cause repeat Fish calls or uploads, as its existing confirmation states. No unsolicited redesign of that authorized feature.
- The supplied-manifest validator uses normalized punctuation for textual integrity and cannot infer whether every user-provided natural semantic cut is linguistically optimal.
- Unexpected external service failure, expired resumable sessions and past scheduled times remain fail-closed; they are not repaired by speculative retries.
- No Windows 10 incompatibility was established by source reading, but native APIs/Job Objects, Chromium/GPU behavior, vault/DPAPI and filesystem locks have not been executed here.

## Local verification still needed

On the user's Windows 10/11 machine: confirm power requests during long Fish/render/upload waits and across a batch; allow screen-off; verify requests disappear after completion/failure/stop/exit. Listen to comma, sentence, breath and Scene joins at the fixed random speed; check final duration, last caption/card, HOOK handoff if used and Scene boundaries. Verify controller exception/timeout and forced GUI exit leave no Chromium/FFmpeg process; then recover the same task without repeated Fish/upload. Check completed-cleanup recovery, E-drive retained MP4, unlisted and scheduled publication, cache reset and a future main-branch build.

This audit commit uses [skip ci] so authorized ref updates do not initiate CI tests/builds. Future ordinary pushes retain the configured build workflow.

