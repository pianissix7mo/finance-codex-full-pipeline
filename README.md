# Finance Video Studio — Windows one-click local producer (development)

This branch is the **isolated experimental Windows desktop project** for Finance Long-only videos. It contains a source snapshot of `pianissix7mo/youtube-short-publisher` (`main`, 2026-10-09), **not yet a finished Windows EXE**. The upstream production repository and the old `remotion-long-only` Codex branch have not been changed.

## Agreed end-to-end workflow

```text
ChatGPT completes everything needing model judgment:
  original final narration with Fish tags, exactly four Fish beats per Scene,
  numeric-truth verdicts for four cards per Scene, backgrounds, cards,
  thumbnail and Long metadata
                 |
                 v
           Complete Finance ZIP
                 |
                 v
Windows desktop app: choose Fish account + voice + YouTube channel
       -> choose GPU mode -> select ZIP -> Validate -> Start
                 |
                 v
existing Finance controller: manifest validation -> Fish Audio (TTS)
 -> voice cleanup and timing -> deterministic 4-card binding
 -> Remotion local MP4 render -> media QA
 -> direct YouTube OAuth upload (unlisted) -> YouTube Processing verification
                 |
                 v
         local MP4 copy + YouTube link
```

**No local language-model API calls.** Fish Audio TTS and YouTube Data API calls remain necessary and allowed. If `stage2_plan.json` is missing or invalid, show an error **before paid TTS**, rather than generating it locally or treating it as approved.

## Repository status

- [x] Copied current Long-only production controller, rendering code and tests into this branch, **excluding private credentials**.
- [x] Added Windows architecture, offline precomputed Stage 2 ZIP proposal and handoff documentation.
- [ ] Implement precomputed Stage 2 ZIP importer with existing request-hash and manifest protections.
- [ ] Port Linux-specific locks/process tools and browser/Remotion invocation to native Windows.
- [ ] Detect NVIDIA RTX GPU; implement Remotion hardware H.264 encoding, optional ANGLE graphics, CPU fallback and real benchmarks with unchanged quality.
- [ ] Add a **default launch home screen** with Fish account, voice, destination YouTube channel dropdowns, GPU mode and ZIP/Start; remember selections, verify exact target channel, manage saved profiles in separate Settings. Implement per-channel OAuth authorization/credential mapping without wrong-channel uploads. Windows-protected secrets, first-run setup and separate retained MP4.
- [ ] Build and verify Windows EXE, complete offline regression tests and one explicitly authorized real end-to-end test.

**Not ready for production use on Windows.** Migrated `scripts/run_pipeline.py` still expects a Work Stage 2 handoff and POSIX runtime; no claim of an operational desktop app is made.

## Read next

- [Windows implementation plan](docs/WINDOWS_LOCAL_ONE_CLICK.md)
- [Portable complete ZIP / Stage 2 plan contract](docs/PRECOMPUTED_STAGE2_ZIP.md)
- [Implementation brief for ChatGPT Work](docs/WORK_IMPLEMENTATION_BRIEF.md)
- [Migration provenance](docs/MIGRATION_PROVENANCE.md)

Source runtime contracts remain under `skills/finance-remotion-video/`; the Work skill was migrated as reference, not as instructions to run this incomplete fork.

All desktop development stays inside this **experimental repository**. Never copy source OAuth tokens or credentials, real user video ZIPs or paid-run checkpoints into Git.

## Local GPU acceleration requirement

The Windows application must support hardware H.264 encoding using Remotion's `--hardware-acceleration` option (v4.0.534) and benchmark Chromium `--gl=angle` on NVIDIA RTX hardware. Default mode should auto-detect supported GPUs, verify actual usage, and fall back safely to CPU when necessary. GPU acceleration is **not yet implemented or performance-tested**. See the GPU P1.5 section in `docs/WINDOWS_LOCAL_ONE_CLICK.md`.
