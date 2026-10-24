# Math Style 4 v2 - ZIP contract

This mode uses Remotion + bundled KaTeX + typed SVG, without PNG overlays.

ZIP files: original_narration.txt, fish_manifest.json, math_script.json.
Optional: metadata.json and thumbnail.jpg/png.
The EXE does not generate math illustrations. Author the math_script in the ZIP.

For a **15-second question reading page with an English spoken welcome and a
visual 5-4-3-2-1 countdown**, use the first Fish segment for the welcome.
The full question stays visible for the whole 15 seconds; the countdown
occupies seconds 10-15. The FIRST Fish narration segment says:

    Here's today's problem. I'll leave the full question on the screen,
    so take about fifteen seconds to read it.
    If you'd like to give it a try first, pause the video here.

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
are never spoken. The board has NO fixed top title strip, including on the
teaching pages; math owns all available vertical space.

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
sets startFrame/endFrame and 10-frame reveal timing. Page changes reset the
derivation; there is no fixed top title strip. Left/Right use 62%/38%; when no
SVG is displayed, the left expands to 92%. Right-hand graph data is authored,
not guessed. For function plots, precompute numerical SVG points with Python.

Supported v2 actions: add_text, add_latex, add_svg, highlight, replace, new_page.
A new_page action accompanies an incremented page; page change resets state.
Allowed typed SVG elements: line, point, circle, rect, polyline, polygon, path,
text. Raw SVG, URLs, embedded scripts and remote images are not accepted.

Legacy ZIPs with math_visuals.json use the original PNG Style 4 renderer.
Style 1, 2 and 3 use their existing render paths.
