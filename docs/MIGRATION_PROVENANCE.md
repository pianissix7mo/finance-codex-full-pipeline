# Migration provenance — 2026-10-09

This feature branch was forked from the retired Codex repository branch `remotion-long-only`, then its **working tree** was replaced with a fresh Long-only controller + offline test snapshot from `pianissix7mo/youtube-short-publisher/main`.

Excluded:
- `private_credentials/**` (OAuth tokens and account secrets);
- production-only CI workflow;
- runtime user inputs and generated media.

`README.md`, `.gitignore` and an empty-credential `.env.example` are fork-specific. Added Windows/ZIP/Work handoff docs. No executable Windows port or replacement Stage 2 adapter has yet been implemented.

The original Codex code remains on `remotion-long-only`; the production `youtube-short-publisher/main` remains unchanged. Do not commit credentials or real source ZIPs.
