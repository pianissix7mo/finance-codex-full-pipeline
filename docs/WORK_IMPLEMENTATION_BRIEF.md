# Task brief for ChatGPT Work — implement Windows local Finance app

Repository: `pianissix7mo/finance-codex-full-pipeline`
Working branch: `feature/windows-local-oneclick-no-llm`
User preference: **ChatGPT Work, not Codex**.

This branch is already seeded with a copy of the latest Long-only production code and offline tests from `youtube-short-publisher/main`, excluding private credentials. Do not modify the production repo or the older `remotion-long-only` branch.

**User-approved homepage requirement (top priority):** on **every launch** show independent dropdowns for saved **Fish Audio API account**, **Fish Voice/Reference ID**, and **YouTube destination channel** (verified name/ID + authorized/not-authorized state), together with GPU mode, ZIP dropzone and Start. Remember last choices. Settings is only for managing stored profiles, not the place where users must select the account/channel for every video. New YouTube channel should have a one-time inline OAuth/import process; previously authorized channels need no repeated consent. Bind each job to exact selected Fish identity/voice and YouTube channel/OAuth identity; reject any wrong-channel upload. Extend the imported Finance-only uploader to correctly support selected channels in this experimental fork, preserving OAuth safety. Never pretend a channel is selectable until actual per-channel credential mapping works. Full contract: `docs/WINDOWS_LOCAL_ONE_CLICK.md` Main window section.

**User-approved scheduling requirement (top priority):** the default homepage also provides a clear `Publish mode` choice: **Unlisted (default)** or **Schedule Public**. If scheduled, show date picker, HH:mm time, explicit `America/Toronto` timezone and final confirmation summary. **Start immediately renders and uploads in either mode**; scheduled videos must upload as `private` with YouTube `status.publishAt` so *YouTube itself* releases them publicly at the specified time. Reuse existing `--publish-at` (timezone-aware RFC3339), freeze the instant per-run and never recompute on resume; validate future time and DST, and refuse expired targets without accidentally publishing immediately. Ensure the selected YouTube channel gets the schedule. Mark scheduled-for-public and already-public as distinct verified states. Full contract in `docs/WINDOWS_LOCAL_ONE_CLICK.md` publication section.

**Your assignment:** implement `docs/WINDOWS_LOCAL_ONE_CLICK.md` and `docs/PRECOMPUTED_STAGE2_ZIP.md` as a working Windows 10/11 x64 EXE with simple drag-ZIP-and-Start GUI, local Remotion render and Finance YouTube `unlisted` upload. The upstream ChatGPT ZIP has all AI work finished, including Fish four-beat segmentation and numeric-card reviews.

Non-negotiable rules:
- Local app calls **no GPT/Claude/Luna/LLM API**, and never invents missing Stage 2 output. Fish Audio for TTS and YouTube Data API are allowed and needed.
- Do not rewrite original narration, background, thumbnail, cards or supplied metadata. Maintain the exact existing timing/card/visual/Fish/audio specifications.
- Reuse existing controller, direct YouTube uploader, checkpoint, QA and upload reconciler. No parallel replacement pipeline.
- Safely adapt portable ZIP Stage 2 data to controller's current locally computed handoff request hash and keep all existing validations. Missing/failed cards or changed bytes stop before Fish.
- Make native Windows locks, command execution, runtime dependencies, browser/fonts and persistent data directory work, without breaking Linux behavior.
- **Required GPU path:** implement and benchmark NVIDIA RTX 3070 Remotion hardware H.264 encoding (native `--hardware-acceleration=if-possible`), optional Chromium `--gl=angle`, Auto/GPU preferred/CPU controls, actual GPU confirmation, quality-preserving bitrate settings, reliable CPU fallback, and measured elapsed-time comparison. See P1.5 in `docs/WINDOWS_LOCAL_ONE_CLICK.md`; never assume GPU encoding also accelerates every rendered frame.
- The program must preserve a user-accessible local MP4 copy even when the existing controller cleans its job after YouTube Processing verification.
- **Mandatory in-app Settings → API & Accounts**: editable/masked Fish API key plus independent Fish voice Reference ID, Test Connection and Save/Replace; OAuth-based YouTube Connect/Import Existing Token/Check/Replace/Disconnect and verified Finance channel; reuse previously valid credentials without unnecessary reauthorization. Persist secrets in Windows OS protected storage; no actual secrets in Git, ZIP or logs. Users must be able to change Fish provider key/voice *after installation* without rebuilding EXE. Freeze account/voice selection for active resumable jobs; apply changes only to new jobs.
- Keep tokens/keys/OAuth out of Git and logs. No secret material is carried over from production.
- Do not launch real Fish requests or YouTube uploads during auditing/offline tests without explicit user authorization.
- Report evidence for each test, and distinguish not-yet-tested real Windows build, real Fish TTS and real YouTube checks.

Preferred sequence: (1) audit imported repo and fix/refine versioned ZIP contract; (2) implement offline ZIP/handoff adapter and tests; (3) port Windows backend and GPU diagnostics/encoding modes; (4) simple GUI/credential setup; (5) build EXE, GPU-vs-CPU benchmark and Windows tests; (6) optional explicitly authorized paid/online E2E.

User-facing result should be simple: double click -> select Fish account/voice/YouTube channel and Unlisted or scheduled public date/time -> drop ZIP -> Start -> immediate voice/render/QA/upload -> playable/processed link and scheduled publication status. This is a development assignment, not evidence that all parts are currently implemented.
