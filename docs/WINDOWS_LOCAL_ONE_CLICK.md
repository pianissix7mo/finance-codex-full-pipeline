# Finance Video Studio: Windows native design and implementation

Status: **not implemented** (2026-10-09). Develop only in this repository's feature branch. Keep upstream `pianissix7mo/youtube-short-publisher` unchanged.

## User-facing outcome

A non-programmer opens an EXE, drags in a **fully prepared Finance Long ZIP**, clicks Start and can close/reopen the program to resume the same job. Automatically: ZIP validation -> precomputed Stage 2 import -> manifest validation -> Fish Audio -> processed voice/time -> four-card Remotion video -> media QA -> direct selected-channel YouTube OAuth upload (**default unlisted, or private with scheduled public time chosen on homepage**) -> YouTube Processing/duration verification -> saved local MP4, selected publication status and link.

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


## P1.5: NVIDIA GPU acceleration (required desktop feature)

**Target hardware:** the user's local NVIDIA GeForce RTX 3070 on Windows; do not assume spare RTX 3090 cards are installed. The application must *use real hardware acceleration where available*, but must not claim the full Remotion frame-render pipeline becomes GPU-bound.

1. **Encoder:** Remotion v4.0.534 supports `--hardware-acceleration=disable|if-possible|required` for `remotion render`. Test H.264 GPU encoding on supported Windows/NVIDIA driver; no extra FFmpeg transcode pass if native Remotion HW encoding works. Start with `if-possible` so unsupported systems can safely fall back. Confirm from logs/encoder diagnostics that GPU hardware encoding was *actually* selected, not merely requested.
2. **Browser graphics:** benchmark default Chrome backend against `--gl=angle` on Windows (and other supported backends only if justified). Verify actual GPU renderer with `remotion gpu` or compatible diagnostics; note that selecting ANGLE does not prove faster frame capture or GPU-only rendering.
3. **UI:** simple `Acceleration: Auto (recommended) / GPU preferred / CPU only`, with detected adapter, active encoder/backend, reason for fallback and status clearly displayed. `GPU preferred` may use Remotion `required` **only when explicitly selected**, and a failed real GPU verification must not silently claim GPU usage. Auto can fall back to safe CPU path.
4. **Quality:** preserve 1920×1080 30fps H.264/AAC MP4 (or the validated existing resolution), yuv420p, exact audio/subtitles/cards/timing and existing media QA. **Remotion hardware encoding is incompatible with CRF**; use validated `--video-bitrate` settings when necessary, with objective + visual quality comparison to current CPU software encode. Do not silently degrade text edge quality or significantly inflate file size.
5. **Benchmark:** on the same prepared ZIP and same local Windows hardware, separately time browser frame rendering, video encoding and whole job. Record CPU load, GPU video-encoder usage, VRAM, RAM, final MP4 bitrate/size, media integrity and frame samples. Compare CPU-only, GPU encoder-only, and encoder+ANGLE candidates. Persist the fastest **quality-passing** working configuration as a user setting; report actual measured benefit (or no benefit), never promise a speed-up.
6. **Reliability:** do not increase controller render concurrency or bypass locks automatically. On recoverable GPU availability/driver errors, safe CPU fallback is allowed only when **no valid completed render exists**, never re-run Fish/paid stages. Keep checkpoint/receipt identities and avoid altering existing renderer behavior on Linux. Log hardware selection, never key material.
7. **Scope:** one GPU for v1; multi-GPU is not required. No GPU acceleration requirement for Fish service calls; they run remotely.

Official docs:
- https://www.remotion.dev/docs/options/hardware-acceleration
- https://www.remotion.dev/docs/options/gl
- https://www.remotion.dev/docs/encoding
- https://www.remotion.dev/docs/parallel-encoding

**Important:** these options are supported, but the Windows GPU route and speed/quality impact in *this project* have not yet been implemented or measured.

## P2: minimal native GUI and setup

Use a small, maintained Python desktop toolkit; simplicity > decoration. Controls: select/drop ZIP, validate, Start, Resume, current stage, diagnostic log, Open MP4 folder, Open YouTube. Running stages should not block UI responsiveness.

### Main window — always-visible production selectors (mandatory)

**This is the default screen every time the EXE opens**, not a first-run-only onboarding page and not hidden behind Settings. It must give users three independent, obvious production selections **before** ZIP import and Start:

1. **Fish Audio account/profile** dropdown with friendly saved account labels (e.g. Fish A, Fish B), each mapped securely to its own API key. Provide `+ Add account` and `Manage` actions.
2. **Fish voice / Reference ID** dropdown scoped to the chosen Fish account, with friendly saved voice labels and an editable `Reference ID`. Changing voice must not require changing API key or rebuilding the EXE. Allow saving multiple voices per account; when an account changes, show only its valid/known voices or ask for a valid ID.
3. **YouTube destination channel** dropdown with readable channel names, verified immutable channel IDs and authorization state: `Authorized`, `Action required`, etc. Provide `+ Add YouTube channel` inline, leading to the one-time OAuth/import connection flow only if that specific channel lacks valid credentials.

After selectors, show GPU mode (Auto/default, GPU preferred, CPU only), optional status/diagnostics, ZIP dropzone / Choose ZIP, big `Start` button and `Resume previous job`. The `Start` action takes a snapshot of **Fish credential profile ID, Fish voice Reference ID, verified YouTube channel ID, OAuth profile identity and GPU preference** and stores nonsecret profile references in the per-job checkpoint (never secret material). The selected channel must be validated with a **read-only identity check** before any upload; fail closed on a mismatch, missing permission or untrusted channel mapping. Never route to Finance if the user selected another channel, and never change destination behind their back.

**Default startup behavior:** restore the user's last selections, visually show their validity, and require no login/approval if the respective secrets/tokens are present and refreshable. If a user selects a new unauthorized YouTube channel, show `Connect / Authorize once` for only that channel (Google may still require consent). A Finance production OAuth token is not automatically portable from a Work sandbox to the PC; offer safe local import as an alternative to reauthorization. Never extract secrets from GitHub or bake them into the EXE.

**Channel architecture:** the imported production uploader was built for Finance channel only and currently has fixed Finance-channel verification. Generalize the **experimental fork** for explicit selected-channel binding without weakening expected-channel preflight, OAuth session safety, or user-confirmed unlisted upload. Store separate OAuth credentials per authorized destination channel as required by Google's authorization flow. If v1 cannot safely upload beyond Finance, the UI must not misleadingly offer unsupported selectable channels: implement correct multi-channel routing, or mark the extension as not delivered and keep only Finance until verified.

**Settings remains a secondary management screen**, only for add/edit/remove API keys, voices, OAuth profiles and channel connections; ordinary video production must never require visiting it. Changing stored credentials or the active voice/channel during an in-progress job must not silently mutate the frozen job configuration or force paid stages to replay; resume with original identity or request explicit reconciliation. Never expose API keys or refresh tokens in logs, labels, checkpoints or screenshots.

Expected default first screen in plain words:

```text
Finance Video Studio
Fish Audio Account  [ Fish A               v ]  [Manage]
Voice               [ Chinese Finance Voice v ]  [Manage]
YouTube Channel     [ Finance / Authorized v ]  [+ Add]
GPU                 [ Auto: NVIDIA RTX 3070 v ]
ZIP                 [ Drop or Choose .zip      ]
                     [ Start Production ]
Status / Resume / Local MP4 / YouTube Link
```

### Main window — publish visibility and **scheduled public time** (required)

This selector appears on the **default homepage**, beside the Fish account, Fish voice, destination YouTube channel and GPU mode; it must be visible **before** ZIP selection and Start. The user means **when the uploaded YouTube video becomes public**, NOT a local timer telling the program to wait before uploading. Video production and upload should begin immediately after Start in both modes.

Provide a clearly labeled **Publish / Visibility** control with exactly these v1 options:
- **Unlisted (default):** complete the production/upload normally; no public-release schedule. Do **not** pass `--publish-at`; video remains `unlisted`.
- **Schedule Public:** enable separate **Date** and **Time (HH:mm)** pickers and an explicit display of the selected timezone (default `America/Toronto`, not an assumed fixed UTC offset). The program creates the video on YouTube as **private** with `status.publishAt` equal to the chosen future instant; YouTube then makes it **public automatically** at that time. Do not set `unlisted` on a scheduled upload. Do not implement a local wait/sleep queue for the upload.

The existing controller already supports absolute timezone-aware `--publish-at`. Convert the date/time/timezone selection to **one RFC3339/ISO-8601 offset-aware value**, pass `--publish-at` on **new jobs only**, and let its `publish_schedule.py`, frozen checkpoint and direct YouTube uploader own the scheduling logic. **Never recompute or resupply the schedule on resume.** This should not be implemented as an unrelated second uploader or `videos.update` loop. The selected YouTube channel's verified OAuth profile must be used in the same upload as the schedule, not a hardcoded Finance account.

Validation and UX safety:
- Default mode **Unlisted**, not Public; do not prefill a scheduled time and accidentally enable scheduled publication.
- For Schedule Public, both date and time must be populated; display a clear human-readable summary such as `上传完成后保持私人，2026-10-15 09:00 多伦多时间自动公开` and require confirmation of the destination channel and intended public visibility when Start is pressed.
- Validate the selected instant is strictly in the future **at job creation** and **before initiating a new upload session**. Show a warning when near-term schedule may be reached before rendering, upload or YouTube processing finishes. If the target passes before upload begins, **block and ask for an explicit new decision; never silently publish immediately, bump the date, or turn the video public**.
- Resolve daylight saving time by the named IANA timezone: handle Toronto EDT/EST correctly; reject nonexistent DST times and require explicit disambiguation of repeated local clock times during fall-back. Persist timezone label, offset-aware instant and UTC target for display/audit without storing secrets.
- Freeze the user's public schedule and visibility alongside the selected Fish account, voice, YouTube channel and upload identity for the run. Keep already-created YouTube upload session/ID reconciliation safe on failures and resume.
- Statuses must distinguish `rendered`, `uploaded`, `processing pending`, `processing succeeded + scheduled for future public release`, and `actually public` (the latter only if confirmed by a later read-only YouTube status check). Never report a future scheduled video as *already public*.
- After the schedule is successfully accepted by YouTube and media processing is confirmed, the user can **close the application**; the publication is managed by YouTube, not by a background EXE. Display the saved UTC and local time, channel, video URL and exact scheduling state.
- Scheduled-publication edit/cancel **after YouTube upload** is a separate, explicitly authorized workflow and is not required in v1; never present a nonfunctional `reschedule` button.

Relevant official APIs: `videos.insert` with `status.privacyStatus=private` and `status.publishAt`. See https://developers.google.com/youtube/v3/docs/videos and https://support.google.com/youtube/answer/1270709.

Updated expected homepage:

```text
Finance Video Studio
Fish Audio Account  [ Fish A                     v ]
Voice               [ Chinese Finance Voice      v ]
YouTube Channel     [ Finance (Authorized)       v ] [+]
GPU                 [ Auto / NVIDIA RTX 3070     v ]
Publish mode        [ Unlisted / Schedule Public v ]
If scheduled:
Public date         [ yyyy-mm-dd ]
Public time         [ HH:mm       ]  Timezone [ America/Toronto v ]
                    [ Private until 09:00 EDT; then PUBLIC ]
ZIP                 [ Drop or Choose .zip ]
                         [ Start Production ]
```

### Settings → API & Accounts (required, editable after installation)

Provide a **single dedicated GUI settings page**, accessible at any time (not only first launch), to enter/edit/test/save/revoke external service credentials **without modifying code, environment files or rebuilding the EXE**.

**Fish Audio card**:
- `FISH_AUDIO_API_KEY`: masked editable API-key field with Show/Hide, Save/Replace/Delete controls.
- `FISH_AUDIO_REFERENCE_ID`: editable voice/reference ID independent of the API key.
- Connection status and a **Test Connection** button. Prefer non-billable identity/availability verification where supported; if verification requires charged synthesis, label cost clearly and require explicit user action. Never synthesize as a background side effect of opening settings.
- Optionally support multiple named Fish profiles, with an active selection for **new jobs**; changing API key or voice reference must work without reinstallation or changing repo files.

**YouTube Finance card**:
- Use **OAuth**, not a raw YouTube API key for video uploads.
- Buttons: `Connect Google`, `Import Existing OAuth Credentials`, `Check Authorization`, `Replace/Reconnect`, `Disconnect`. Support the real credential forms accepted by `scripts/pipeline/runtime.py`: existing authorized-user token JSON (or chosen local token path), or OAuth Client ID / Client Secret / Refresh Token where appropriate. Treat all as secrets. Do not require user to paste tokens from chat or GitHub.
- Show detected channel identity and active scopes after safe read-only verification; confirm the expected Finance channel before any upload. The upload privacy policy remains `unlisted`.
- **Reuse valid existing OAuth tokens without a new login.** Only prompt an interactive Google consent flow when genuinely missing, expired beyond refresh, insufficient scope, revoked, or incompatible.

**Secret storage and lifecycle**:
- On Windows, store API key / refresh token / client secret in OS-backed protected storage such as Windows Credential Manager or DPAPI. Put only nonsecret UI preferences and last-used profile IDs in config files under the user's writable AppData directory.
- Never embed actual secrets in EXE, Git repo, ZIP, plain text settings, logs, crash reports or subprocess command-line arguments; pass credentials to the existing controller through its supported runtime-only mechanism, minimizing exposure.
- Masks must not leak full values in error messages. Save/update status and failed credential validation must be intelligible.
- A key/voice change applies **only to a newly started run**. Freeze the active provider/reference identity for an in-progress job so a resumed run does not silently mix two voices/accounts or invalidate paid-stage caching. For resumes, use the job's original credential profile when still available; otherwise block and request explicit reconciliation (no automatic re-TTS or duplicate upload).

First run may install/locate dependencies and provide the same Settings page. Never require an LLM API key. Prefer version-pinned installed runtime and intentional updates rather than every-run Git auto-updates.

## P3: reliability and strict success criteria

- Same-run resumability after UI termination; do not rerun costly Fish/render/upload steps when verified cached evidence exists.
- Preserve a separate, verified local MP4 before controller cleanup. Original user ZIP remains untouched.
- Ambiguous external POST or expired upload session requires reconciliation, not a new upload.
- YouTube `video_id` is not success: confirm processing completed, positive content duration matching validated media, file size if available, correct channel, and (if applicable) recorded scheduled-publication intent. Do not claim scheduled means already public.
- Pending YouTube processing resumes **read-only verification/cleanup**; no second `videos.insert`.
- Exact four-card geometry, card-to-Fish-beat mapping, captions, number and year pronunciation, 1.080–1.110× voice rules, supplied background and thumbnail must remain intact.
- Optional Hook cannot be dropped; use existing controller Hook support.

## Acceptance gates

1. Offline ZIP safety tests (zip-slip, malformed/missing `stage2_plan.json`, mismatched digest, missing/unsupported card verdict, wrong beat count and altered source), no paid side effects.
2. Complete valid ZIP runs through Stage 2 manifest validation without a model call/handoff pause.
3. Existing source offline tests run and Windows-specific process-lock/launcher tests pass without network.
4. Windows x64 EXE/installer builds and launches on a clean test PC; installation and locale/Chinese filename checks pass.
5. With explicit authorization only, one actual Fish/Remotion/YouTube `unlisted` E2E with local MP4 saved and remote Processing confirmed; separately test simulated and (when authorized) real scheduled-publication submission with `private + publishAt`, correct timezone/DST conversion, expired-deadline refusal, and interruption/resume without duplicate upload.

Do not claim a finished Windows release based on Linux tests or a simulated upload.
