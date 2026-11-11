# Math Style 4 v2 - ZIP contract

This mode uses Remotion + bundled KaTeX + typed SVG, without PNG overlays.

For all **new Style 4 v2 / HardMathDecoded ZIPs**, the ZIP root MUST contain:
- `original_narration.txt`, `fish_manifest.json`, `math_script.json`
- `metadata.json` with title, description, hashtags, tags, verified source fields and `long` mapping
- exactly one real `thumbnail.png`, `thumbnail.jpg` or `thumbnail.jpeg` (16:9, at least 1280x720)

The EXE validates those files **before paid Fish requests** and rejects incomplete
Style 4 v2 packages. It does not generate mathematical illustrations, title
card artwork, or publishable thumbnails. The legacy PNG-based math_board input
retains its old optional-metadata/cover behavior for compatibility with existing
archived ZIPs; new productions must use v2.

**Style 4 math videos have NO burned-in subtitle layer (both legacy and v2).**
Fish Audio narration is unchanged, and all equations and teaching notes must be
explicitly authored as board actions. The Remotion math renderer omits captions,
and the math pipeline exports an empty captions array. Other video styles retain
normal subtitles. The board now reserves only the bottom 80px visual margin:
math content must fit at or above **Y=1000** in a 1920x1080 frame; any overflow
must trigger a rendering error, not silent clipping.

Use KaTeX formula fields for every subscript, power, fraction, equation and
trigonometric function. `intro.question`, `add_text` and `replace.text`
are **plain text only**: raw `m_i`, `x^2`, `\\frac` or `\\prod` in
them will be rejected. The `intro.formula`, `add_latex` and
`replace.latex` values must be bare KaTeX strings **without** `# Math Style 4 v2 - ZIP contract

This mode uses Remotion + bundled KaTeX + typed SVG, without PNG overlays.

For all **new Style 4 v2 / HardMathDecoded ZIPs**, the ZIP root MUST contain:
- `original_narration.txt`, `fish_manifest.json`, `math_script.json`
- `metadata.json` with title, description, hashtags, tags, verified source fields and `long` mapping
- exactly one real `thumbnail.png`, `thumbnail.jpg` or `thumbnail.jpeg` (16:9, at least 1280x720)

The EXE validates those files **before paid Fish requests** and rejects incomplete
Style 4 v2 packages. It does not generate mathematical illustrations, title
card artwork, or publishable thumbnails. The legacy PNG-based math_board input
retains its old optional-metadata/cover behavior for compatibility with existing
archived ZIPs; new productions must use v2.

**Style 4 math videos have NO burned-in subtitle layer (both legacy and v2).**
Fish Audio narration is unchanged, and all equations and teaching notes must be
explicitly authored as board actions. The Remotion math renderer omits captions,
and the math pipeline exports an empty captions array. Other video styles retain
normal subtitles. The board now reserves only the bottom 80px visual margin:
math content must fit at or above **Y=1000** in a 1920x1080 frame; any overflow
must trigger a rendering error, not silent clipping.

, `$`,
`\\(...\\)` or Markdown fences. The renderer fails on invalid KaTeX
instead of showing the raw source. Each `new_page` must be the first action
in the first beat of the next page and appear once at that transition. Style 4
v2 has no burned-in captions, but retains the complete Fish narration.

The renderer checks for mathematical overflow in both directions, including
the reading slate, long formulas, header titles and typed SVG viewBoxes.
All text and SVG ink must remain in the visible safe area; use another authored
page or aligned formulas when needed, **not** 78 tiny beats or font reduction
to hide cropping. These checks do not replace final visual review.

For a **15-second question reading page with an English spoken welcome and a
visual 5-4-3-2-1 countdown**, use the first Fish segment for the welcome.
The full question stays visible for the whole 15 seconds; the countdown
occupies seconds 10-15. The FIRST Fish narration segment MUST identify the verified source of the problem BEFORE the reading invitation. For example, for Euclid 2026 Question 10:

    Today's problem is Question 10 from the 2026 Euclid Mathematics Contest.
    Take fifteen seconds to read the question.
    Pause the video if you need more time.

For another contest, replace the competition, year, and problem number with the verified facts. Do not invent an attribution for practice problems. Do not read the entire problem statement aloud. The source introduction is genuinely spoken in the FIRST Fish segment, not merely written on the board.

Put an intro object into math_script.json that points at that first Fish ID:

    "intro": {
      "duration_seconds": 15,
      "narration_segment_id": "b1",
      "title": "Problem 20",
      "question": "A concise rewritten statement, preserving all mathematical facts.",
      "formula": "g=\\frac{a\\sqrt{b}-c}{d}\\quad\\text{Find }a+b+c+d"
    }

Narrated-intro mode uses a real Fish segment and corresponding EMPTY-actions
math beat (segment_id=b1, page=1, actions=[]). At most the first Fish segment
is used as the welcome; the next Fish beat starts the actual explanation.
The voice processor adds exactly enough real quiet samples after the opening
voice to start the first teaching segment at 15 seconds. The opening Fish
speech must fit within 15 seconds; no narration is truncated. The 5..1
countdown renders visually over the question, one integer per second; numbers
are never spoken. The refreshed Style 4 math board uses the existing `title_height` (typically
150 px) to display the authored problem/section title. **Do not display PAGE 01,
PAGE 02, or other numerical page badges.** Keep all mathematical content inside the full board area above Y=1000;
keep the bottom 80px clear as a visual margin.

Legacy optional intro without narration_segment_id still behaves as a silent
intro reading page, but all new math videos should use narrated-intro mode.

math_script.json example:

    {
      "schema_version": 2, "mode": "math_board_v2",
      "intro": {
        "duration_seconds": 15, "narration_segment_id": "b1",
        "title": "Quadratic Question",
        "question": "Find the values of x that make this equation true.",
        "formula": "x^2-5x+6=0"
      },
      "layout": {"title_height": 150, "left_ratio": 0.62,
                 "right_ratio": 0.38, "hide_right_if_empty": true},
      "pages": [{"id": "page-1", "title": "Solve x² - 5x + 6 = 0"}],
      "beats": [
        {"segment_id": "b1", "page": 1, "actions": []},
        {"segment_id": "b2", "page": 1, "actions": [
          {"type": "add_text", "id": "t1", "text": "Factor the quadratic"},
          {"type": "add_latex", "id": "eq1", "latex": "(x-2)(x-3)=0"}
        ]},
        {"segment_id": "b3", "page": 1, "actions": [
          {"type": "highlight", "target_id": "eq1"},
          {"type": "add_svg", "id": "g1", "data_ref": "geom_001"}
        ]}
      ],
      "data": {"geom_001": {
        "kind": "svg_geometry", "view_box": [0, 0, 600, 650],
        "elements": [
          {"type": "line", "x1": 0, "y1": 320, "x2": 600, "y2": 320},
          {"type": "point", "x": 200, "y": 320, "label": "2"}
        ]
      }}
    }

Each Fish segment is one ordered beat. Audio comes from Fish; final-timing.json
sets startFrame/endFrame and 10-frame reveal timing. Page changes reset the derivation; first-beat content must appear immediately,
without a blank/black flash. The authored section title remains in the fixed
title rail. Left/Right use 62%/38%; when no SVG is displayed, the left expands
to the available width. Show at most ONE focused SVG canvas at a time; never
stack several 600x650 figures so the lower graph is cropped. Right-hand graph data is authored,
not guessed. For function plots, precompute numerical SVG points with Python.

Supported v2 actions: add_text, add_latex, add_svg, highlight, replace, new_page.
A new_page action accompanies an incremented page; page change resets state.
Allowed typed SVG elements: line, point, circle, rect, polyline, polygon, path,
text. Raw SVG, URLs, embedded scripts and remote images are not accepted.

Legacy ZIPs with math_visuals.json use the original PNG Style 4 renderer.
Style 1, 2 and 3 use their existing render paths.


## Pedagogically detailed math visuals

Each narrated inference must have an explicit corresponding beat or visibly
progressive on-screen formula. Never jump straight from `f(3)=2` to
`f(4)=8` with no arithmetic visible. For the 2026 Euclid Q10 sample, show
the two base-case permutations `(1,3,2)` and `(2,3,1)`, then walk the
recurrence through the actual substitutions:

```latex
f(n) = f(n-1) + (n-1)2^{n-3}
f(4) = f(3) + (4-1)2^{4-3} = 2 + 2\times3 = 8
f(5) = f(4) + (5-1)2^{5-3} = 8 + 4\times4 = 24
f(6) = f(5) + (6-1)2^{6-3} = 24 + 5\times8 = 64
```

When the voice explains the recurrence's motivation, show the relevant
smaller-case example, not just the general formula. When it proves induction,
show the hypothesis, substitution, simplification, and result. Spread dense
material across more authored pages rather than shrinking it, overlapping
formulas, or cutting graph labels. Display and narration must stay in sync
through the explicitly authored Fish beats. The EXE never invents missing
algebra or edits the frozen narration.
