# Finance Video Studio (experimental Windows fork)

Branch: `feature/windows-local-oneclick-no-llm`.

**Goal:** preapproved ChatGPT Finance Long-only ZIP → Windows local one-click Fish Audio → Remotion → QA → direct YouTube Unlisted upload. **No LLM APIs at runtime.**

Project documents:
- [Windows architecture and implementation](docs/WINDOWS_LOCAL_ONE_CLICK.md)
- [Portable Stage 2 ZIP contract](docs/PRECOMPUTED_STAGE2_ZIP.md)
- [Development handoff for ChatGPT Work](docs/WORK_IMPLEMENTATION_BRIEF.md)

This branch is in the **design/migration stage**, not yet a runnable Windows EXE. It is distinct from the old Codex `remotion-long-only` implementation. Source-of-truth behavior is the modern `pianissix7mo/youtube-short-publisher` `main` branch. Do not use the older README instructions here as the Windows application spec.

No private YouTube tokens, Fish keys, user ZIPs or videos may be committed.
