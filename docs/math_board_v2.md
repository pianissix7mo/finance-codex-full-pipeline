# Math Style 4 v2 - ZIP contract

This mode uses Remotion + bundled KaTeX + typed SVG, without PNG overlays.

ZIP files: original_narration.txt, fish_manifest.json, math_script.json.
Optional: metadata.json and thumbnail.jpg/png.
The EXE does not generate math illustrations. Author the math_script in the ZIP.

To add a **truly silent 15-second question-reading screen** before the first
Fish segment, put this top-level optional object in math_script.json:

    "intro": {
      "duration_seconds": 15,
      "title": "Problem 20",
      "question": "A concise rewritten statement, preserving all mathematical facts.",
      "formula": "g=\\frac{a\\sqrt{b}-c}{d}\\quad\\text{Find }a+b+c+d"
    }

The intro is NOT a Fish beat, is NOT narrated, and does not alter the frozen
original narration. Remotion adds 450 frames and delays the voice and captions
by exactly 15 seconds. The first normal Fish beat still uses page=1.

math_script.json example:

    {
      "schema_version": 2, "mode": "math_board_v2",
      "layout": {"title_height": 150, "left_ratio": 0.62,
                 "right_ratio": 0.38, "hide_right_if_empty": true},
      "pages": [{"id": "page-1", "title": "Solve x² - 5x + 6 = 0"}],
      "beats": [
        {"segment_id": "b1", "page": 1, "actions": [
          {"type": "add_text", "id": "t1", "text": "Factor the quadratic"},
          {"type": "add_latex", "id": "eq1", "latex": "(x-2)(x-3)=0"}
        ]},
        {"segment_id": "b2", "page": 1, "actions": [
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
derivation, while the title is always visible. Left/Right use 62%/38%; when no
SVG is displayed, the left expands to 92%. Right-hand graph data is authored,
not guessed. For function plots, precompute numerical SVG points with Python.

Supported v2 actions: add_text, add_latex, add_svg, highlight, replace, new_page.
A new_page action accompanies an incremented page; page change resets state.
Allowed typed SVG elements: line, point, circle, rect, polyline, polygon, path,
text. Raw SVG, URLs, embedded scripts and remote images are not accepted.

Legacy ZIPs with math_visuals.json use the original PNG Style 4 renderer.
Style 1, 2 and 3 use their existing render paths.
