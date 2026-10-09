# ChatGPT Work task — Finance Video Studio

Target: `pianissix7mo/finance-codex-full-pipeline` branch `feature/windows-local-oneclick-no-llm`. This is an experiment and **not** the production `pianissix7mo/youtube-short-publisher` repository.

Build a Windows 10/11 x64 one-click Long-only Finance desktop program from modern `youtube-short-publisher/main` production controller logic, never from the abandoned Codex-specific workflow. First inspect `docs/WINDOWS_LOCAL_ONE_CLICK.md` and `docs/PRECOMPUTED_STAGE2_ZIP.md`; inspect the code before coding. If the source snapshot is not yet in this branch, migrate only nonsecret code, test fixtures and docs from upstream (explicitly exclude OAuth tokens and `private_credentials/**`).

HARD RULES:
- No Codex needed. No LLM API calls at desktop runtime.
- Inputs are preapproved complete ZIP; never rewrite narration/cards/metadata, generate visuals or fake Stage 2 card numeric reviews.
- Preserve production safety, Fish Audio, speed/timing, Remotion, QA, YouTube **direct OAuth** resumable upload, Processing verification, idempotent recovery and exact per-run identity.
- First implement portable Stage 2 import (including local request hash and pre-Fish validation), native Windows lock/process compatibility, then GUI and EXE.
- GUI: drag/select ZIP, validate, Start, Resume, status/progress, safe log, persistent MP4, YouTube link. Keep UI small and simple.
- Preserve an MP4 in user's output folder before upstream's successful terminal cleanup. Failed jobs keep their media/checkpoints.
- Cross-platform regression tests must protect Linux production semantics. No live Fish/YouTube network calls in tests. No unapproved uploads.
- No changes to original production repo, legacy Codex branch, or old cloud Publisher; no secret files in Git.
- Provide a Windows build artifact when feasible plus truthful list of Windows/online verification still pending.

End-user workflow: ChatGPT prepares ZIP → double-click Windows EXE → select ZIP → Start → automatic Fish/Remotion/QA → Finance YouTube Unlisted → independently verified completion.
