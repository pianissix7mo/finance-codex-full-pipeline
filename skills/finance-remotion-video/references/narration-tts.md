# Stage 2 narration and TTS semantics

Read this only while completing the Stage 2 narration-planning handoff.

The supplied final narration is authoritative. Preserve its body text, order, facts, numbers, company/product names and existing Fish emotion tags. Do not rewrite, summarize, add commentary, add a closing, remove a closing, or create new emotion tags.

Exclude only standalone Slide/Scene headings and separators from spoken narration. Existing closing text remains ordinary narration in the final segment.

If the ZIP provides a leading HOOK narration section paired with `hook.mp4`, exclude the HOOK heading, leave its speech unchanged, and do not include HOOK speech among normal Scene beats; the controller makes its separate Fish segment. Without this pair, produce normal Scene beats only.

Produce exactly four natural ordered Fish beats per Scene. Split at natural sentence/clause boundaries without omitting, duplicating or reordering source content. Card order may help choose boundaries, but card copy must never rewrite narration.

`display_text` preserves readable source meaning and excludes Fish tags. `tts_text` may differ only for pronunciation. All TTS-only replacements must preserve meaning.

Important pronunciation classes:
- numeric/ASCII units and finance notation should be converted to an equivalent natural spoken form;
- use natural Mandarin for supported Big-O complexity notation instead of speaking `O`, brackets or operators: `O(n²)`/`O(n^2)` → `N 的平方量级`, `O(n^1.585)` → `N 的一点五八五次方量级`, `O(n log n)` → `N 乘以 N 的对数量级`, `O(n log n log log n)` → `N 乘以 N 的对数，再乘以 N 的双重对数这个量级`, `O(n(log n)^(1-κ))` → `N 乘以 N 的对数的“一减 K”次方量级`; use `2^-182` → `二的负一百八十二次方`. Preserve formulas in display_text and do not alter mathematical meaning. Unsupported or ambiguous formulas require careful human-readable wording, not a guessed rewrite;
- every four-digit calendar/fiscal year must be read digit by digit, never as an ordinary integer: `2009年 → 二零零九年`, `2019年 → 二零一九年`, `FY2026 → 二零二六财年`; keep the original Arabic year in `tts_text` when unsure and let the controller normalize it. Do not write `两千零九年`, `两千零一十九年` or similar cardinal year readings;
- English hyphen-number tokens use English number pronunciation where appropriate, e.g. `GLP-1 → GLP-one`;
- an embedded `2` between English letters is spoken as `to`, e.g. `B2B → BtoB`;
- ambiguous forms must not be guessed when context is insufficient.

The controller applies the final `scripts/tts_normalization.py` boundary normalization to every Fish segment and validates the manifest before paid TTS. Do not duplicate that implementation in the handoff.

Fish request transport, model/header/body settings, retry behavior, credentials, audio processing, speed, timing and subtitle construction are code-owned and are not model decisions.
