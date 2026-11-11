"""Math hybrid frame-selection regression tests: no Fish or GPU requests."""
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.math_hybrid import (caption_visible, changing_frames, split_caption,
                                  _concat_manifest)


class MathHybridTests(unittest.TestCase):
    def props(self):
        # 15-second spoken question slate, then a 3-second explanation.
        return {
            "mathMode": "math_board_v2", "visualTheme": "style4",
            "durationInFrames": 540,
            "scenes": [
                {"startFrame": 0, "durationInFrames": 450,
                 "layoutFamily": "math_board_v2",
                 "mathBoard": {"page": 0, "activeIds": [],
                               "readingCountdownSeconds": 5}},
                {"startFrame": 450, "durationInFrames": 90,
                 "layoutFamily": "math_board_v2",
                 "mathBoard": {"page": 1, "activeIds": ["formula1"],
                               "revealFrame": 0}},
            ],
            "captions": [],
        }

    def test_keeps_every_countdown_change_and_full_10_frame_reveal(self):
        selected = changing_frames(self.props())
        self.assertEqual(selected[:6], [0, 300, 330, 360, 390, 420])
        self.assertEqual(selected[6:17], list(range(450, 461)))
        self.assertTrue(all(a < b for a, b in zip(selected, selected[1:])))
        self.assertLess(len(selected), 30)
        self.assertEqual(selected[-1] < 540, True)

    def test_caption_helper_remains_available_but_math_frames_ignore_captions(self):
        text = "First, take a look at this triangle. Now we compare the different lengths."
        chunks = split_caption(text)
        self.assertGreaterEqual(len(chunks), 2)
        cap = {"startFrame": 450, "endFrame": 540}
        self.assertEqual(caption_visible(cap, 450, chunks), chunks[0])
        self.assertEqual(caption_visible(cap, 539, chunks), chunks[-1])
        selected = changing_frames(self.props())
        self.assertFalse(any(f > 460 for f in selected))
        # Old cached math jobs may still have captions; these must not change frames.
        cached = self.props()
        cached["captions"] = [{"text": text, "startFrame": 450, "endFrame": 540}]
        self.assertEqual(changing_frames(cached), selected)
        self.assertEqual(split_caption("x < y"), ["x < y"])

    def test_invalid_scene_and_other_style_never_hybridize(self):
        props = self.props()
        props["visualTheme"] = "style3"
        with self.assertRaises(ValueError):
            changing_frames(props)
        props = self.props()
        props["scenes"][1]["startFrame"] = 451
        with self.assertRaises(ValueError):
            changing_frames(props)

    def test_concat_durations_sum_to_exact_source_frame_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            frames = [0, 300, 450, 460, 539]
            paths = {n: root / ("frame_%06d.png" % n) for n in frames}
            for path in paths.values():
                path.write_bytes(b"fake PNG for manifest test")
            out = root / "frames.ffconcat"
            _concat_manifest(out, paths, frames, 540)
            lines = out.read_text(encoding="utf-8").splitlines()
            durations = [float(line.removeprefix("duration "))
                         for line in lines if line.startswith("duration ")]
            self.assertAlmostEqual(sum(durations), 18.0, places=7)
            self.assertEqual(len([line for line in lines if line.startswith("file ")]),
                             len(frames) + 1)


if __name__ == "__main__":
    unittest.main()
