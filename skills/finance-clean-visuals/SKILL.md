# Finance Clean Visuals — V5 implementation skill

Purpose: pick a meaningful visual for each frozen finance narration Slide, rather than generate generic AI imagery. This is operational guidance subordinate to docs/WORK_AUTO_V5.md; it is not a second independent production standard.

## Workflow (fully automatic)
1. Read the frozen Slide and its four Fish segments, then state one analytical question and a defensible hero fact. Never edit narration to fit a chart.
2. Choose exactly one format: earnings_comparison, market_trend, industrial_chain, macro_policy, news_context. A slide about revenue and profit often needs earnings_comparison; a real price/volume time series requires market_trend; a factual industry relationship needs industrial_chain; macro change needs macro_policy; contextual breaking news can use news_context.
3. For numeric plots gather real ordered observations, time coverage, units, a primary-source HTTPS URL, document title and as-of date. Cite independently checked company IR, SEC/exchange, statistical office or reputable market-data sources. Figures NOT in the narration need their own verified source. Never infer observations from a headline, sketch approximate ticks, invent a trend or label simulated values as real.
4. If at least two distinct verified observations support a bar, or three chronological observations support a line, choose verified_chart_overlay. Use scripts/finance_chart_overlay.py and inspect its PNG. Otherwise choose imagegen_only with non-numeric editorial context, industrial chain or policy visual: do not generate fake axes or prices.
5. Write one per-image spec.json with visual_plan, fully tied to the original Slide heading/text and the V5 requirements. Run the producer asset/cache checks. Generate an individual 16:9 ImageGen base for each page, and if chart overlay was selected, overlay the exact chart on the right with the helper and retain the external integrity receipt. Do not combine several slides into a grid, crop adjacent slides or reuse an unapproved old visual.
6. Review independently: source figures/units/dates, meaningful comparison and denominator, honest baseline/geometric proportions, plot ordering, legibility at 1080p, single hero, no invented quotes/logos, no fabricated real-world documentary scene. Reject chart junk and generic glowing AI cities/robots/coins when unrelated to the page.
7. Keep left 40% substantially empty for dynamic Cards and reserve top center for the exact original Slide title. Put the explanatory graphic in the right 60%; preserve 16:9. Charts are rendered inside roughly 43.5%-96.5% x / 20%-90% y, so the top title remains untouched.

## Visual style
- Aim for sober Bloomberg / Reuters / institutional research editorial visual language, not a cartoon or a faux trading screenshot. Inspiration is about craft, not copying logos or their copyrighted layout.
- Color by semantic role: gains/positive, losses/negative, highlighted comparison, neutral context. Never default every entity to rainbow colors; ensure readable contrast and direct labels.
- Default to 1 hero fact + 1 truthful data expression; use line for real ordered trends, zero-baseline bar for magnitudes, industry flow for company/supply relationships, timeline for dated events. Explain why a specific chart is better than another.
- For a single statistic use strong hierarchy and context rather than fabricating a time series. Do not print ten irrelevant metrics. No 3D bar distortion; no chart whose geometry is estimated by ImageGen.
- Two different observations do not establish a long-term trend. Qualify actual/estimated, reporting period, nominal/real, currency and units.

## Rendering and safety
ImageGen remains mandatory for each Clean base. Numeric data overlays are the only approved exception to V5's former prohibition on programmatically drawing or compositing imagery; programmatic drawing must not alter the original narration or add synthetic documentary photos. The final Clean PNG is still one independent 16:9 image per Slide. Overlay receipts and source evidence stay OUTSIDE the Final ZIP.
ImageGen-only mode must not visually depict made-up quantitative tick values; use non-photorealistic editorial diagrams. Preserve thumbnail portrait QA as a separate unchanged track.

## External method references (non-authoritative)
- EpicInfographics: https://github.com/OrRon/EpicInfographics (MIT; composition, image review, data math).
- Atlassian Data Visualization: https://github.com/atlassian-labs/data-visualization-skill (chart-type selection and direct labels).
- TradingView Lightweight Charts: https://github.com/tradingview/lightweight-charts (financial plot conventions; this pipeline does not depend on the library).
- We adopt ideas and our own implementation; no external workflow may override V5 source, Fish, ZIP or official QA contracts.
