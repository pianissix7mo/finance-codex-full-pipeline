# Finance Video Studio — Windows local one-click video production

Status: architecture and implementation task; **not an installed/running Windows application**.

## User experience

Double-click Windows EXE → select or drag in one **completed** Finance Long-only ZIP → Start → validate → precomputed Stage 2 → Fish Audio → voice cleanup & timing → deterministic 4-card Remotion render on local CPU → media QA → preserve MP4 copy → YouTube **unlisted** upload → Processing verification → link and receipt.

All semantic/AI work must be done beforehand in ChatGPT: source narration, four beats per Scene, card numeric review, metadata, Clean backgrounds and thumbnail. The EXE **must make zero LLM API calls**. Fish TTS and YouTube APIs are allowed.

## Reference implementation

Source of truth is `pianissix7mo/youtube-short-publisher` branch `main`, not the abandoned Codex model pipeline. Current production controller uses `scripts/run_pipeline.py`, an existing Stage 2 model handoff, `scripts/extract_input_zip.py`, Fish, Remotion, QA, direct YouTube OAuth and checkpoint-driven recovery.

The production repository must not be changed for this experiment. Work on `finance-codex-full-pipeline` branch `feature/windows-local-oneclick-no-llm`, in source copied from modern production when available.

## Implementation stages

1. Review modern source and preserve version/hash provenance; import it into an isolated development branch. **Do not import `private_credentials` or user files.**
2. Add an offline precomputed Stage 2 ZIP adapter, see `PRECOMPUTED_STAGE2_ZIP.md`; fail closed on missing / invalid results. Existing manifest and card validation remain enabled.
3. Native Windows compatibility: replace Linux `fcntl` / `os.getuid` with tested cross-process locks (job, Fish, render and upload); Windows `npm.cmd`/Remotion CLI resolution, subprocess/path handling, fonts/browser, FFmpeg, Python, Git, no admin requirement where possible.
4. Thin Windows GUI, not a second production engine: choose ZIP, validate, Start, Resume, current stage, logs, actionable blockers, saved MP4 folder, YouTube link.
5. First-run setup: download/install pinned dependencies with user consent; secure Fish secret and YouTube OAuth in OS credential storage, never committed or logged. Don't auto-update running source.
6. Preserve existing per-run state, paid-stage cache and ambiguous-outcome safety. YouTube upload confirmation != processing succeeded; pending means resume same job, not reupload.
7. Copy final MP4 to persistent user output before automatic controller cleanup removes job assets.
8. Test with no paid network calls first. Windows build and test, then real Fish and YouTube E2E only with explicit credentials/authorization; do not claim readiness without actual tests.

## Non-goals

No Short, batch queue, new image design, narration rewrite, local semantic checking, GPU optimization, elaborate UI, or Codex Cloud dependency. Preserve original ZIP bytes and upstream source text.

## Important current gaps

The original upstream Stage 2 handoff requires a Work/model response; current Finance ZIPs may not contain four-beat and numeric-review artifacts. Windows can't safely execute existing Linux locks without changes. Packaging a Python entrypoint as EXE alone does not satisfy the complete workflow.
