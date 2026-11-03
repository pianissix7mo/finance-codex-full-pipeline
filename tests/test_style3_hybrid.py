"""Offline regressions for Style 3 FFmpeg zoom and Remotion subtitle sampling."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.style3_hybrid import caption_change_frames, _input_image, _scene_zoom_filter
from pipeline.io import write_json
from pipeline.rendering import render


class Style3HybridTests(unittest.TestCase):
    def props(self):
        return {
            "visualTheme": "style3", "durationInFrames": 180,
            "scenes": [
                {"layoutFamily": "slideshow", "mediaType": "image",
                 "background": "jobs/example/slide1.png",
                 "startFrame": 0, "durationInFrames": 90},
                {"layoutFamily": "slideshow", "mediaType": "image",
                 "background": "jobs/example/slide2.png",
                 "startFrame": 90, "durationInFrames": 90},
            ],
            "captions": [
                {"text": "The Monkey King discovers a surprising new world.",
                 "startFrame": 12, "endFrame": 89},
                {"text": "He continues exploring the great mountain.",
                 "startFrame": 90, "endFrame": 175},
            ],
        }

    def test_samples_caption_changes_not_180_zoom_frames(self):
        selected = caption_change_frames(self.props())
        self.assertEqual(selected[:2], [0, 12])
        self.assertIn(89, selected)
        self.assertIn(90, selected)
        self.assertIn(175, selected)
        self.assertLess(len(selected), 12)
        self.assertTrue(all(a < b for a, b in zip(selected, selected[1:])))

    def test_multi_chunk_caption_keeps_precise_reveal(self):
        props = self.props()
        props["captions"][0]["text"] = (
            "The Monkey King discovers a surprising new world. "
            "Then the waterfall opens into a vast palace deep inside the mountain.")
        selected = caption_change_frames(props)
        self.assertTrue(any(12 < f < 89 for f in selected))

    def test_video_scene_and_bad_timelines_fall_back(self):
        props = self.props()
        props["scenes"][0]["mediaType"] = "video"
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["scenes"][1]["startFrame"] += 1
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["captions"][1]["startFrame"] = 88
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["visualTheme"] = "style4"
        with self.assertRaises(ValueError):
            caption_change_frames(props)

    def test_zoom_uses_fractional_coordinates_and_a_30fps_time_base(self):
        graph = _scene_zoom_filter(0, 60)
        self.assertIn("perspective=", graph)
        self.assertIn("eval=frame", graph)
        self.assertIn("settb=1/30,setpts=N,fps=30", graph)
        self.assertNotIn("zoompan=", graph)
        self.assertIn("loop=loop=59", graph)
        self.assertIn("loop=loop=0", _scene_zoom_filter(0, 1))
        with self.assertRaises(ValueError):
            _scene_zoom_filter(0, 0)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is not installed")
    def test_slow_zoom_moves_smoothly_on_every_frame(self):
        # A thin vertical stripe at x=90 moves about 0.23px per 30fps frame
        # on a 640px canvas. Integer crop snapping used to skip/jump frames.
        width, height, frames = 640, 360, 60
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "stripe.png"
            picture = Image.new("RGB", (width, height), (0, 0, 0))
            ImageDraw.Draw(picture).rectangle((90, 30, 96, 330),
                                               fill=(255, 255, 255))
            picture.save(source)
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-i", str(source),
                "-filter_complex", _scene_zoom_filter(
                    0, frames, width=width, height=height),
                "-map", "[s0]", "-r", "30", "-fps_mode", "cfr",
                "-frames:v", str(frames), "-pix_fmt", "rgb24",
                "-f", "rawvideo", "-",
            ]
            output = subprocess.run(cmd, check=True, capture_output=True,
                                    timeout=90).stdout

        self.assertEqual(len(output), frames * width * height * 3)
        positions = []
        for frame in range(frames):
            start = ((frame * height + height // 2) * width) * 3
            brightness = output[start:start + width * 3:3]
            total = sum(brightness)
            self.assertGreater(total, 0)
            positions.append(sum(x * value for x, value in
                                 enumerate(brightness)) / total)
        steps = [positions[i] - positions[i + 1]
                 for i in range(frames - 1)]
        self.assertGreater(positions[0] - positions[-1], 12)
        self.assertTrue(all(0.05 < step < 0.40 for step in steps),
                        "Zoom has stationary/jumping frames: " + repr(steps))


    def test_missing_and_unsafe_media_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                _input_image(tmp, "jobs/missing.png")
            with self.assertRaises(ValueError):
                _input_image(tmp, "../secret.png")

    def test_style3_hybrid_error_reverts_to_standard_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root / "job"
            job.mkdir()
            write_json(job / "remotion-job.json", self.props())
            ctx = {"root": root, "job": job,
                   "input": {"mode": "slideshow"}, "render_concurrency": 2}
            with (patch("pipeline.rendering._prepare_render_font"),
                  patch("pipeline.rendering._prepare_remotion_browser", return_value=[]),
                  patch("pipeline.style3_hybrid.render_hybrid_style3",
                        side_effect=RuntimeError("simulated failure")),
                  patch("pipeline.rendering._run_remotion") as remotion):
                render(ctx)
            self.assertEqual(remotion.call_count, 1)
            self.assertNotIn("--sequence", remotion.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
