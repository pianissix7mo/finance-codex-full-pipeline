"""Offline regression tests for Style 4 math board and Fish-timed incremental layers."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from pipeline.contract import load_input, verify_snapshot
from pipeline.io import Blocked, digest, read_json, write_json
from pipeline.stages import bind_math_board
from pipeline.rendering import prepare_remotion


def fixture(folder):
    folder.mkdir(parents=True)
    (folder / "assets").mkdir()
    narration = folder / "original_narration.txt"
    narration.write_text(
        "Solve the Quadratic Equation\n\n"
        "We start with x squared minus five x plus six equals zero.\n"
        "We factor the quadratic into x minus two times x minus three.\n"
        "We set each factor to zero and find two and three.\n", encoding="utf-8")
    body = "\n".join(narration.read_text().splitlines()[1:])
    speeches = [
        "We start with x squared minus five x plus six equals zero.",
        "We factor the quadratic into x minus two times x minus three.",
        "We set each factor to zero and find two and three.",
    ]
    segments = [
        {"id": f"b{i}", "scene_id": f"scene-{i:03d}",
         "display_text": speech, "tts_text": speech, "tts_replacements": []}
        for i, speech in enumerate(speeches, 1)
    ]
    write_json(folder / "fish_manifest.json", {
        "schema_version": 2, "mode": "math_board", "language": "en",
        "source_sha256": digest(narration), "source_body_text": body,
        "closing_appended": False, "segments": segments,
    })
    for name in ("question", "one", "two", "three"):
        Image.new("RGBA", (1920, 1080), (0, 0, 0, 0)).save(folder / "assets" / (name + ".png"))
    write_json(folder / "math_visuals.json", {
        "schema_version": 1, "question": "assets/question.png",
        "beats": [
            {"segment_id": "b1", "page": 1, "overlay": "assets/one.png"},
            {"segment_id": "b2", "page": 1, "overlay": "assets/two.png"},
            {"segment_id": "b3", "page": 2, "overlay": "assets/three.png"},
        ],
    })
    return folder


class MathBoardTests(unittest.TestCase):
    def test_exact_fish_beats_and_page_reset(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            source = fixture(base / "input")
            job = base / "job"
            payload = load_input(source, ROOT, job, visual_theme="style4")
            self.assertEqual(payload["mode"], "math_board")
            verify_snapshot(payload)
            self.assertEqual(read_json(job / "manifest-validation.json")["ok"], True)
            self.assertEqual(len(read_json(job / "manifest.json")["segments"]), 3)
            public = base / "public" / "jobs" / "math-test"
            public.mkdir(parents=True)
            context = {"input": payload, "root": base, "job": job, "public": public}
            outputs = bind_math_board(context)
            self.assertTrue(all(Path(p).is_file() for p in outputs))
            write_json(job / "final-timing.json", {
                "final_duration": 10.0,
                "segments": [
                    {"id": f"b{i}", "scene_id": f"scene-{i:03d}",
                     "display_text": seg["display_text"],
                     "final_start": start, "final_end": end}
                    for i, (seg, start, end) in enumerate(zip(
                        read_json(job / "manifest.json")["segments"],
                        (1.0, 3.0, 7.0), (2.9, 6.9, 10.0)), 1)
                ],
            })
            props = read_json(prepare_remotion(context)[0])
            self.assertEqual(props["visualTheme"], "style4")
            self.assertEqual([s["durationInFrames"] for s in props["scenes"]], [90, 120, 90])
            self.assertEqual([len(s["mathLayers"]) for s in props["scenes"]], [1, 2, 1])
            self.assertEqual([s["mathRevealFrame"] for s in props["scenes"]], [30, 0, 0])
            # Math Style 4 (including legacy PNG boards) never burns subtitles.
            self.assertEqual(props["captions"], [])
            self.assertEqual(props["scenes"][0]["background"], props["scenes"][2]["background"])
            (source / "assets" / "two.png").write_bytes(b"tampered")
            with self.assertRaises(Blocked):
                verify_snapshot(payload)

    def test_invalid_segment_page_or_overlay_rejected_before_fish(self):
        for fault in ("wrong_segment", "skipped_page", "missing_overlay", "wrong_image_mode"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as td:
                base = Path(td)
                source = fixture(base / "input")
                visuals_path = source / "math_visuals.json"
                visuals = read_json(visuals_path)
                if fault == "wrong_segment":
                    visuals["beats"][1]["segment_id"] = "wrong"
                elif fault == "skipped_page":
                    visuals["beats"][2]["page"] = 4
                elif fault == "missing_overlay":
                    visuals["beats"][2]["overlay"] = "../outside.png"
                elif fault == "wrong_image_mode":
                    Image.new("RGB", (1920, 1080)).save(source / "assets" / "three.png")
                write_json(visuals_path, visuals)
                with self.assertRaises(Blocked):
                    load_input(source, ROOT, base / "job", visual_theme="style4")

    def test_long_narration_title_allowed_while_empty_and_long_metadata_rejected(self):
        long_title = "Long Legacy Math Title " * 6
        self.assertGreater(len(long_title), 100)
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            source = fixture(base / "input")
            narration = source / "original_narration.txt"
            manifest_path = source / "fish_manifest.json"
            body = "\n".join(narration.read_text(encoding="utf-8").splitlines()[1:])
            narration.write_text(long_title + "\n" + body + "\n", encoding="utf-8")
            raw_bytes = narration.read_bytes()
            manifest = read_json(manifest_path)
            manifest["source_sha256"] = digest(narration)
            manifest["source_body_text"] = body
            write_json(manifest_path, manifest)
            write_json(source / "metadata.json", {
                "long": {"title": "Quadratic Equation", "description": "Math lesson."},
            })
            payload = load_input(source, ROOT, base / "job", visual_theme="style4")
            self.assertEqual(narration.read_bytes(), raw_bytes)
            self.assertEqual(payload["narration_sha256"], digest(narration))
            self.assertTrue(read_json(base / "job" / "manifest-validation.json")["ok"])

            write_json(source / "metadata.json", {
                "long": {"title": "T" * 101, "description": "Math lesson."},
            })
            with self.assertRaises(Blocked) as blocked:
                load_input(source, ROOT, base / "job-meta", visual_theme="style4")
            self.assertEqual(blocked.exception.data["code"], "MATH_METADATA")

            narration.write_text("###\n" + body + "\n", encoding="utf-8")
            manifest["source_sha256"] = digest(narration)
            write_json(manifest_path, manifest)
            write_json(source / "metadata.json", {
                "long": {"title": "Quadratic Equation", "description": "Math lesson."},
            })
            with self.assertRaises(Blocked) as blocked:
                load_input(source, ROOT, base / "job-empty", visual_theme="style4")
            self.assertEqual(blocked.exception.data["code"], "MATH_TITLE")


if __name__ == "__main__":
    unittest.main()
