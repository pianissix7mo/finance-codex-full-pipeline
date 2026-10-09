# Stage 2 Visual Cards contract

Read this only while completing the Stage 2 card numeric-truth handoff.

The complete 16:9 Clean background for each Scene is a user-supplied ZIP asset; its content is final and production must not regenerate, redesign, or add background text. `visual_cards.json` uses schema version 1 and each Scene contains only `id` and `cards`. Remotion renders the supplied background as-is with the four left-side cards and captions.

`visual_cards.json` is authoritative final card copy and order. Each Scene has exactly four ordered cards. The model never redesigns, rewrites, reorders or repairs a card.

For each card, judge only whether every numeric or quantitative claim is semantically supported by the complete corresponding Scene narration.

Accept notation changes when the quantity and financial meaning are unchanged, for example:
- spoken Chinese number ↔ equivalent Arabic numeral;
- `百分之六十` ↔ `60%`;
- `每一股` ↔ `1 股`;
- narration-supported upward/downward percentage ↔ matching `+/-` notation.

Reject invented or changed value, sign/direction, percentage meaning, currency, unit, scale, bp/bps meaning, multiple, date, year/fiscal year, or unsupported arithmetic/inference.

Return verdicts only in exact Scene/Card order. Never return revised card copy.

Geometry, colors, font fitting, line compaction, timing, emphasis rendering, count-up, motion and card-to-beat binding are controller/renderer-owned. They are not model decisions and should not be revalidated by Work.
