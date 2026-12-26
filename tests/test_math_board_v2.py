"""Regression coverage: Style4 v2 typed SVG and Fish timing."""
import tempfile
import unittest
from pathlib import Path
from PIL import Image
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.contract import load_input, verify_snapshot
from pipeline.io import Blocked, digest, read_json, write_json
from pipeline.math_script import validate_math_script
from pipeline.rendering import prepare_remotion
from pipeline.stages import bind_math_script


def fixture(base):
    base.mkdir()
    narr = base / "original_narration.txt"
    narr.write_text("Quadratic Formula\n\nFirst write the equation.\nThen factor it.\nFinally draw the curve.\n", encoding="utf-8")
    phrases = ["First write the equation.", "Then factor it.", "Finally draw the curve."]
    write_json(base / "fish_manifest.json", {
        "schema_version": 2, "mode": "math_board", "language": "en",
        "source_sha256": digest(narr),
        "source_body_text": "\n".join(narr.read_text().splitlines()[1:]),
        "closing_appended": False,
        "segments": [{"id": "b%d" % i, "scene_id": "scene-%03d" % i,
                      "display_text": s, "tts_text": s, "tts_replacements": []}
                     for i, s in enumerate(phrases, 1)],
    })
    math = {
        "schema_version": 2, "mode": "math_board_v2",
        "layout": {"title_height": 150, "left_ratio": 0.62, "right_ratio": 0.38,
                   "hide_right_if_empty": True},
        "pages": [{"id": "page-1", "title": "Solve the quadratic."},
                  {"id": "page-2", "title": "Solve the quadratic."}],
        "data": {"geom_001": {"kind": "svg_geometry", "view_box": [0, 0, 600, 600],
                             "elements": [{"type": "line", "x1": 0, "y1": 300, "x2": 600, "y2": 300},
                                          {"type": "circle", "cx": 300, "cy": 300, "r": 100},
                                          {"type": "point", "x": 400, "y": 300, "label": "A"}]}},
        "beats": [
            {"segment_id": "b1", "page": 1,
             "actions": [{"type": "add_text", "id": "t1", "text": "Start:"},
                         {"type": "add_latex", "id": "eq1", "latex": "x^2-5x+6=0"}]},
            {"segment_id": "b2", "page": 1,
             "actions": [{"type": "replace", "target_id": "eq1", "latex": "(x-2)(x-3)=0"},
                         {"type": "highlight", "target_id": "eq1"}]},
            {"segment_id": "b3", "page": 2,
             "actions": [{"type": "new_page"}, {"type": "add_latex", "id": "eq2", "latex": "x=2,3"},
                         {"type": "add_svg", "id": "g1", "data_ref": "geom_001"}]},
        ],
    }
    write_json(base / "math_script.json", math)
    write_json(base / "metadata.json", {
        "title": "Quadratic Formula Explained",
        "description": "Step-by-step quadratic equation reasoning. #CompetitionMath #Algebra",
        "hashtags": ["#CompetitionMath", "#Algebra"],
        "tags": ["quadratic equation", "competition math"],
        "source_type": "practice",
        "contest": None, "year": None, "question_number": None,
        "long": {"title": "Quadratic Formula Explained",
                 "description": "Step-by-step quadratic equation reasoning. #CompetitionMath #Algebra"},
    })
    Image.new("RGB", (1280, 720), (16, 24, 39)).save(base / "thumbnail.png")
    return math


class MathBoardV2Tests(unittest.TestCase):
    def test_timed_action_snapshots_and_page_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            fixture(source)
            job = base / "job"
            payload = load_input(source, ROOT, job, visual_theme="style4")
            self.assertEqual(payload["mode"], "math_board_v2")
            verify_snapshot(payload)
            public = base / "public" / "jobs" / "math-test"
            public.mkdir(parents=True)
            ctx = {"input": payload, "root": base, "job": job, "public": public}
            bind_math_script(ctx)
            manifest = read_json(job / "manifest.json")
            write_json(job / "final-timing.json", {
                "final_duration": 10.0,
                "segments": [
                    {"id": s["id"], "scene_id": s["scene_id"],
                     "display_text": s["display_text"],
                     "final_start": a, "final_end": b}
                    for s, a, b in zip(manifest["segments"], [1., 3., 7.], [2.9, 6.9, 10.])
                ],
            })
            job_props = read_json(prepare_remotion(ctx)[0])
            self.assertEqual(job_props["mathMode"], "math_board_v2")
            self.assertEqual([s["durationInFrames"] for s in job_props["scenes"]], [90, 120, 90])
            first, second, third = [s["mathBoard"] for s in job_props["scenes"]]
            self.assertEqual(first["right"], [])
            self.assertEqual(first["revealFrame"], 30)
            self.assertTrue(first["pageEntry"])
            self.assertFalse(second["pageEntry"])
            self.assertTrue(third["pageEntry"])
            self.assertEqual(len(second["left"]), 2)
            self.assertEqual(second["left"][1]["latex"], "(x-2)(x-3)=0")
            self.assertEqual([x["id"] for x in third["left"]], ["eq2"])
            self.assertEqual([x["id"] for x in third["right"]], ["g1"])
            self.assertEqual([b["segment_id"] for b in job_props["mathBeats"]], ["b1", "b2", "b3"])
            (source / "math_script.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(Blocked):
                verify_snapshot(payload)

    def test_silent_reading_page_offsets_everything_exactly_15_seconds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            authored = fixture(source)
            authored["intro"] = {
                "duration_seconds": 15,
                "title": "Problem 20 — Read First",
                "question": "Find x if x squared equals four.",
                "formula": "x^2=4",
            }
            write_json(source / "math_script.json", authored)
            job = base / "job"
            payload = load_input(source, ROOT, job, visual_theme="style4")
            public = base / "public" / "jobs" / "reading-test"
            public.mkdir(parents=True)
            ctx = {"input": payload, "root": base, "job": job, "public": public}
            bind_math_script(ctx)
            segments = read_json(job / "manifest.json")["segments"]
            write_json(job / "final-timing.json", {
                "final_duration": 10.0,
                "segments": [
                    {"id": s["id"], "scene_id": s["scene_id"],
                     "display_text": s["display_text"],
                     "final_start": start, "final_end": end}
                    for s, start, end in zip(segments, [1.0, 3.0, 7.0], [2.9, 6.9, 10.0])
                ],
            })
            props = read_json(prepare_remotion(ctx)[0])
            self.assertEqual(props["audioStartFrame"], 450)
            self.assertEqual(props["durationInFrames"], 750)
            self.assertEqual([s["startFrame"] for s in props["scenes"]], [0, 450, 540, 660])
            self.assertEqual([s["durationInFrames"] for s in props["scenes"]], [450, 90, 120, 90])
            self.assertEqual(props["scenes"][0]["mathBoard"]["left"][0]["text"], authored["intro"]["question"])
            self.assertEqual(props["scenes"][0]["mathBoard"]["left"][1]["latex"], "x^2=4")
            self.assertEqual(props["captions"], [])
            self.assertEqual(props["mathBeats"][0]["startFrame"], 480)
            self.assertEqual(props["mathBeats"][-1]["endFrame"], 750)
            self.assertEqual(props["scenes"][1]["mathBoard"]["revealFrame"], 30)
            # No reading-page narration is synthesized or added to Fish manifest.
            self.assertEqual(len(read_json(job / "manifest.json")["segments"]), 3)

    def test_invalid_intro_is_rejected(self):
        math = fixture(Path(__import__("tempfile").mkdtemp()) / "input")
        for intro in (
            {"duration_seconds": 0, "title": "Problem", "question": "X"},
            {"duration_seconds": 15, "title": "Problem", "question": ""},
            {"duration_seconds": 15, "title": "", "question": "Solve x."},
        ):
            with self.assertRaises(Blocked):
                validate_math_script({**math, "intro": intro}, ["b1", "b2", "b3"])

    def test_narrated_intro_15s_countdown_and_no_extra_audio_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            authored = fixture(source)
            authored["intro"] = {
                "duration_seconds": 15,
                "narration_segment_id": "b1",
                "title": "Read the problem",
                "question": "Solve the equation below. Take fifteen seconds to read.",
                "formula": "x^2-5x+6=0",
            }
            authored["beats"][0]["actions"] = []
            authored["beats"][1]["actions"] = [
                {"type": "add_text", "id": "t2", "text": "Start with a picture."},
                {"type": "add_latex", "id": "eq1", "latex": "(x-2)(x-3)=0"},
            ]
            write_json(source / "math_script.json", authored)
            job = base / "job"
            payload = load_input(source, ROOT, job, visual_theme="style4")
            public = base / "public" / "jobs" / "narrated-test"
            public.mkdir(parents=True)
            ctx = {"input": payload, "root": base, "job": job, "public": public}
            bind_math_script(ctx)
            manifest = read_json(job / "manifest.json")["segments"]
            write_json(job / "final-timing.json", {
                "final_duration": 19.0,
                "narrated_reading_seconds": 15,
                "narrated_reading_segment_id": "b1",
                "segments": [
                    {"id": seg["id"], "scene_id": seg["scene_id"],
                     "display_text": seg["display_text"],
                     "final_start": st, "final_end": en}
                    for seg, st, en in zip(
                        manifest, [.12, 15., 17.5], [10.5, 17.4, 19.0])
                ],
            })
            props = read_json(prepare_remotion(ctx)[0])
            self.assertEqual(props["audioStartFrame"], 0)
            self.assertEqual(props["durationInFrames"], 570)
            self.assertEqual([sc["startFrame"] for sc in props["scenes"]], [0, 450, 525])
            self.assertEqual(props["scenes"][0]["durationInFrames"], 450)
            self.assertEqual(props["scenes"][0]["mathBoard"]["readingCountdownSeconds"], 5)
            self.assertEqual(len(props["mathBeats"]), 3)
            self.assertEqual(props["mathBeats"][0]["actions"], [])
            self.assertEqual(props["captions"], [])
            self.assertEqual(len(manifest), 3)

    def test_audio_reading_pause_has_exact_sample_alignment(self):
        import numpy as np
        from process_voice import RATE, pad_opening_to_fixed_time
        sample = np.ones(3 * RATE, dtype=np.float32)
        padded, silence = pad_opening_to_fixed_time(sample, 1.0, 15, 0.12)
        self.assertEqual(len(padded), 3 * RATE + round((15 - 0.12 - 1) * RATE))
        self.assertAlmostEqual(silence, 13.88)
        self.assertEqual(padded[0], 1)
        self.assertEqual(padded[RATE + RATE], 0)
        self.assertEqual(padded[round((15 - 0.12) * RATE)], 1)
        with self.assertRaises(ValueError):
            pad_opening_to_fixed_time(sample, 20.0, 15, 0.12)

    def test_requires_publishable_metadata_and_thumbnail_before_fish(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            fixture(source)
            (source / "metadata.json").unlink()
            with self.assertRaises(Blocked) as missing_meta:
                load_input(source, ROOT, base / "no-meta", visual_theme="style4")
            self.assertEqual(missing_meta.exception.data["code"], "MATH_METADATA")
            fixture_metadata = {
                "title": "Quadratic Formula Explained",
                "description": "Step-by-step quadratic equation reasoning. #CompetitionMath #Algebra",
                "hashtags": ["#CompetitionMath", "#Algebra"],
                "tags": ["quadratic equation", "competition math"],
                "source_type": "practice",
                "contest": None, "year": None, "question_number": None,
                "long": {"title": "Quadratic Formula Explained",
                         "description": "Step-by-step quadratic equation reasoning. #CompetitionMath #Algebra"},
            }
            write_json(source / "metadata.json", fixture_metadata)
            (source / "thumbnail.png").unlink()
            with self.assertRaises(Blocked) as missing_cover:
                load_input(source, ROOT, base / "no-cover", visual_theme="style4")
            self.assertEqual(missing_cover.exception.data["code"], "MATH_THUMBNAIL")
            Image.new("RGB", (1280, 720), (16, 24, 39)).save(source / "thumbnail.png")
            fixture_metadata["long"]["description"] = "Missing public hashtags"
            write_json(source / "metadata.json", fixture_metadata)
            with self.assertRaises(Blocked) as wrong_meta:
                load_input(source, ROOT, base / "bad-meta", visual_theme="style4")
            self.assertEqual(wrong_meta.exception.data["code"], "MATH_METADATA")

    def test_math_latex_requires_actual_formula_lane_and_page_transition(self):
        with tempfile.TemporaryDirectory() as tmp:
            math = fixture(Path(tmp) / "input")
            math["intro"] = {
                "duration_seconds": 15, "title": "Try the problem",
                "question": "Find m_i for each case.",
                "formula": "m_i",
            }
            with self.assertRaises(Blocked) as raw_intro:
                validate_math_script(math, ["b1", "b2", "b3"])
            self.assertEqual(raw_intro.exception.data["code"], "MATH_LATEX_LANE")
            math["intro"]["question"] = "Find the indexed variable in each case."
            math["intro"]["formula"] = "$m_i$"
            with self.assertRaises(Blocked) as wrapped:
                validate_math_script(math, ["b1", "b2", "b3"])
            self.assertEqual(wrapped.exception.data["code"], "MATH_LATEX_SOURCE")
            math["intro"]["formula"] = "m_i"
            math["beats"][0]["actions"][0]["text"] = "Use \\frac{1}{m_i}."
            with self.assertRaises(Blocked) as raw_action:
                validate_math_script(math, ["b1", "b2", "b3"])
            self.assertEqual(raw_action.exception.data["code"], "MATH_LATEX_LANE")
            math["beats"][0]["actions"][0]["text"] = "Start:"
            math["beats"][2]["actions"].pop(0)
            with self.assertRaises(Blocked) as no_page:
                validate_math_script(math, ["b1", "b2", "b3"])
            self.assertEqual(no_page.exception.data["code"], "MATH_PAGE")

    def test_invalid_action_data_and_layout(self):
        for fault in ("segment", "ref", "page", "duplicate", "target", "path", "html", "layout"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                math = fixture(Path(tmp) / "input")
                if fault == "segment":
                    math["beats"][1]["segment_id"] = "bad"
                elif fault == "ref":
                    math["beats"][2]["actions"][2]["data_ref"] = "missing"
                elif fault == "page":
                    math["beats"][1]["page"] = 3
                elif fault == "duplicate":
                    math["beats"][0]["actions"][1]["id"] = "t1"
                elif fault == "target":
                    math["beats"][1]["actions"][0]["target_id"] = "unknown"
                elif fault == "path":
                    math["data"]["geom_001"]["elements"] = [{"type": "path", "d": "<script>bad</script>"}]
                elif fault == "html":
                    math["data"]["geom_001"]["elements"] = [
                        {"type": "text", "x": 1, "y": 2, "text": "fine", "fill": "url(javascript:...)"}]
                elif fault == "layout":
                    math["layout"]["right_ratio"] = 0.5
                with self.assertRaises(Blocked):
                    validate_math_script(math, ["b1", "b2", "b3"])


    def test_inline_svg_contract_and_render_props(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            math = fixture(source)
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 650">'
                   '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto">'
                   '<path d="M0 0L10 5L0 10Z" fill="#ffffff"/></marker></defs>'
                   '<g transform="translate(10 20)"><line x1="50" y1="100" x2="300" y2="100" '
                   'stroke="#ffffff" stroke-dasharray="5 4" marker-end="url(#arrow)"/>'
                   '<text x="150" y="80" font-size="28" text-anchor="middle">A<tspan dy="5">1</tspan></text></g></svg>')
            math["beats"][2]["actions"][2] = {"type": "add_svg", "id": "g1", "svg": svg}
            validate_math_script(math, ["b1", "b2", "b3"])
            write_json(source / "math_script.json", math)
            job = base / "job"
            payload = load_input(source, ROOT, job, visual_theme="style4")
            public = base / "public" / "jobs" / "inline-test"
            public.mkdir(parents=True)
            ctx = {"input": payload, "root": base, "job": job, "public": public}
            bind_math_script(ctx)
            segments = read_json(job / "manifest.json")["segments"]
            write_json(job / "final-timing.json", {"final_duration": 9.0, "segments": [
                {"id": s["id"], "scene_id": s["scene_id"], "display_text": s["display_text"],
                 "final_start": i * 3.0, "final_end": (i + 1) * 3.0}
                for i, s in enumerate(segments)]})
            props = read_json(prepare_remotion(ctx)[0])
            tree = props["scenes"][-1]["mathBoard"]["right"][0]["svgTree"]
            self.assertEqual(tree["tag"], "svg")
            line = tree["children"][1]["children"][0]
            self.assertEqual(line["attrs"]["strokeDasharray"], "5 4")
            self.assertEqual(line["attrs"]["markerEnd"], "url(#arrow)")

    def test_inline_svg_rejects_unsafe_or_ambiguous_input(self):
        from pipeline.math_script import compile_inline_svg
        for inner in ('<script>alert(1)</script>', '<foreignObject/>', '<image href="https://example.com/a"/>',
                      '<line onclick="alert(1)"/>', '<rect fill="url(https://example.com/a)"/>',
                      '<path marker-end="url(#missing)"/>', '<g style="fill:red"/>',
                      '<animate attributeName="x"/>', '<g id="a"/><g id="a"/>'):
            with self.subTest(inner=inner), self.assertRaises(Blocked):
                compile_inline_svg('<svg viewBox="0 0 600 650">' + inner + '</svg>')
        for svg in ('<!DOCTYPE svg [<!ENTITY x "x">]><svg viewBox="0 0 1 1">&x;</svg>',
                    '<svg viewBox="0 0 0 1"/>', '<svg/>'):
            with self.assertRaises(Blocked):
                compile_inline_svg(svg)
        with tempfile.TemporaryDirectory() as tmp:
            math = fixture(Path(tmp) / "input")
            math["beats"][2]["actions"][2]["svg"] = '<svg viewBox="0 0 1 1"/>'
            with self.assertRaises(Blocked):
                validate_math_script(math, ["b1", "b2", "b3"])

    def test_long_narration_title_allowed_while_empty_and_long_metadata_rejected(self):
        long_title = "Long Math Board V2 Title " * 6
        self.assertGreater(len(long_title), 100)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            fixture(source)
            narration = source / "original_narration.txt"
            manifest_path = source / "fish_manifest.json"
            body = "\n".join(narration.read_text(encoding="utf-8").splitlines()[1:])
            narration.write_text(long_title + "\n" + body + "\n", encoding="utf-8")
            raw_bytes = narration.read_bytes()
            manifest = read_json(manifest_path)
            manifest["source_sha256"] = digest(narration)
            manifest["source_body_text"] = body
            write_json(manifest_path, manifest)
            payload = load_input(source, ROOT, base / "job", visual_theme="style4")
            self.assertEqual(narration.read_bytes(), raw_bytes)
            self.assertEqual(payload["narration_sha256"], digest(narration))
            self.assertTrue(read_json(base / "job" / "manifest-validation.json")["ok"])

            meta = read_json(source / "metadata.json")
            bad_meta = {**meta, "title": "T" * 101, "long": {**meta["long"], "title": "T" * 101}}
            write_json(source / "metadata.json", bad_meta)
            with self.assertRaises(Blocked) as blocked:
                load_input(source, ROOT, base / "job-meta", visual_theme="style4")
            self.assertEqual(blocked.exception.data["code"], "MATH_METADATA")

            write_json(source / "metadata.json", meta)
            narration.write_text("###\n" + body + "\n", encoding="utf-8")
            manifest["source_sha256"] = digest(narration)
            write_json(manifest_path, manifest)
            with self.assertRaises(Blocked) as blocked:
                load_input(source, ROOT, base / "job-empty", visual_theme="style4")
            self.assertEqual(blocked.exception.data["code"], "MATH_TITLE")


if __name__ == "__main__":
    unittest.main()
