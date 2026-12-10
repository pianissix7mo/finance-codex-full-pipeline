"""Prepare local Remotion v2 browser smoke inputs (not an authoring generator)."""
import json
from pathlib import Path
import wave

root = Path(__file__).resolve().parents[1]
public = root / "public"
public.mkdir(exist_ok=True)
audio = public / "math-v2-smoke.wav"
with wave.open(str(audio), "wb") as stream:
    stream.setnchannels(1)
    stream.setsampwidth(2)
    stream.setframerate(22050)
    stream.writeframes(b"\x00\x00" * 22050)
props = {
    "visualTheme": "style4",
    "mathMode": "math_board_v2",
    "audio": audio.name,
    "durationInFrames": 30,
    "mathLayout": {"title_height": 150, "left_ratio": 0.62,
                   "right_ratio": 0.38, "hide_right_if_empty": True},
    "mathData": {"graph": {"kind": "svg_geometry", "view_box": [0, 0, 600, 650],
                           "elements": [
                               {"type": "line", "x1": 70, "y1": 430, "x2": 530, "y2": 430},
                               {"type": "circle", "cx": 260, "cy": 300, "r": 120},
                               {"type": "point", "x": 380, "y": 300, "label": "A"}]}},
    "mathBeats": [],
    "scenes": [{
        "background": "", "startFrame": 0, "durationInFrames": 30, "blocks": [],
        "layoutFamily": "math_board_v2", "layoutVariant": "full_screen",
        "motionFamily": "fish_reveal",
        "mathBoard": {
            "page": 1, "title": "Solve x² - 5x + 6 = 0",
            "left": [{"id": "a", "kind": "text", "text": "Factor the quadratic"},
                     {"id": "b", "kind": "latex", "latex": "x^2-5x+6=(x-2)(x-3)"}],
            "right": [{"id": "c", "kind": "svg", "data_ref": "graph"}],
            "activeIds": ["a", "b", "c"], "revealFrame": 0, "hasGraph": True
        },
    }],
    "captions": []
}
# A real 15-second read-only slate, followed by the old math-frame smoke.
props["audioStartFrame"] = 0
props["durationInFrames"] = 480
props["scenes"][0]["startFrame"] = 450
props["scenes"].insert(0, {
    "background": "", "startFrame": 0, "durationInFrames": 450, "blocks": [],
    "layoutFamily": "math_board_v2", "layoutVariant": "full_screen",
    "motionFamily": "fish_reveal",
    "mathBoard": {
        "page": 0, "title": "Problem 20 — Read First",
        "left": [
            {"id": "reading-question", "kind": "text",
             "text": "Solve x squared minus five x plus six equals zero."},
            {"id": "reading-formula", "kind": "latex", "latex": "x^2-5x+6=0"},
        ],
        "right": [], "activeIds": [], "revealFrame": 0,
        "hasGraph": False, "readingPrompt": "Pause if you'd like to try it.", "readingCountdownSeconds": 5,
    },
})
# Exercise both rendering paths in the existing Windows and Linux frame smoke:
# frame 450 remains typed SVG; frame 468 uses an independently authored inline SVG.
import copy
import sys
sys.path.insert(0, str(root / "scripts"))
from pipeline.math_script import compile_inline_svg
typed_scene = props["scenes"][1]
typed_scene["durationInFrames"] = 15
inline_scene = copy.deepcopy(typed_scene)
inline_scene["startFrame"] = 465
inline_scene["mathBoard"]["right"] = [{"id": "c", "kind": "svg", "svgTree": compile_inline_svg(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 650">'
    '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto">'
    '<path d="M0 0L10 5L0 10Z" fill="#79cdf2"/></marker></defs>'
    '<line x1="70" y1="430" x2="530" y2="430" stroke="#79cdf2" stroke-width="3" '
    'stroke-dasharray="8 5" marker-end="url(#arrow)"/>'
    '<rect x="150" y="150" width="220" height="160" rx="12" fill="#79cdf2" fill-opacity="0.2"/>'
    '<text x="260" y="230" font-size="28" text-anchor="middle" fill="#eef7ff">A<tspan dy="8">1</tspan></text>'
    '</svg>')}]
props["scenes"].append(inline_scene)
(root / "math-v2-smoke-props.json").write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
