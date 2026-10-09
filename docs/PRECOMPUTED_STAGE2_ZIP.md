# ZIP Stage 2: portable precomputed model results v1 (proposed)

**Not yet implemented.** The existing production controller currently pauses at Stage 2 and requires a model handoff. This contract removes that dependency for the future Windows app. Upstream ChatGPT creates everything **before ZIP assembly**; local execution uses zero language-model APIs.

## Required final ZIP inputs

- Exactly one authoritative original narration text (including Slide/Scene titles and existing Fish tags).
- One completed Clean background image (16:9) per Scene.
- One completed thumbnail (16:9).
- Existing `visual_cards.json` schema 1 with exactly four ordered cards per Scene.
- Complete Long title and description in `metadata.json`.
- **New** `stage2_plan.json` containing prevalidated, portable Stage 2 semantic data.
- Optional `hook.mp4` only alongside original HOOK speech.

Input files must be recognizable by the current `pipeline.io.discover()`, adapted so `stage2_plan.json` is **not** mistaken for narration.

## stage2_plan.json shape

```json
{
  "schema_version": 1,
  "input_identity": {
    "narration_sha256": "64_lowercase_hex_chars_of_exact_original_file",
    "visual_cards_sha256": "64_lowercase_hex_chars_of_exact_original_file"
  },
  "planning": {
    "excluded_heading_lines": [1],
    "closing_in_source": true,
    "segments": [
      {
        "id": "seg-001",
        "scene_id": "scene-001",
        "display_text": "Exact first beat without Fish tags",
        "tts_text": "[emphasis] Exact first beat with original Fish tags",
        "tts_replacements": []
      }
    ],
    "card_numeric_reviews": [
      {"scene_id": "scene-001", "card": 1, "supported": true, "reason": ""}
    ]
  }
}
```

**Example only**; not production-valid: a real file must contain **four** beats and **four** card reviews for **every Scene**. A missing or false verdict must block. If `metadata.json` is incomplete, ZIP must also provide the complete precomputed `planning.long_metadata` or be rejected; preferred v1 policy is to require complete metadata.

## Adapter obligations

1. Read ZIP contents with existing safety/size/CRC controls; verify `input_identity` SHA256 values against **original bytes**, not an editable filename or machine-local pathname. Validate the exact Scene count and order.
2. Check heading exclusion line indices, four ordered Fish beats per Scene and supported/unsupported numeric truth verdict per card before paid Fish. Match the current `references/narration-tts.md` semantic preservation constraints and `visual-design.md` number meaning constraints.
3. Preserve authoritative narration and all downstream visuals/metadata **byte-for-byte** where appropriate; do not reconstruct or approve missing AI output locally.
4. Let `run_pipeline.py` generate the current run's `stage_2_plan.request.json`. Check its request and input fingerprints, then build an equivalent **local response wrapper** containing the already supplied `planning` data and that current request's `request_sha256`. Resume same `run_id`. Never use a precomputed hash from another machine.
5. Run existing `manifest()` and `validate_manifest.py` consistency gates. Do not suppress rejected cards, missing beats, mismatched source or invalid Fish pronunciations.
6. Disable any model fallback in Windows mode, including the old legacy numeric-truth handoff.
7. A ZIP that only contains `visual_cards.json` and `metadata.json` is **not automatically complete**; those do not prove the four-beat Fish plan/numeric reviews were exported.

This design is based on the latest Long-only production pipeline, **not** the abandoned Codex `fish_manifest.json`/`qa_report.json` conventions. Do not reuse those old artifacts without an explicit, tested translation.
