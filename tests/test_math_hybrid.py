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

    def test_ffmpeg_keeps_final_static_hold_and_narration(self):
        """An end-of-timeline -t used to drop the concat sentinel and final voice."""
        import array
        import json
        import math
        import shutil
        import subprocess
        from PIL import Image
        from pipeline.math_hybrid import _encode_ffmpeg

        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("FFmpeg and FFprobe required for encoding regression")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            public = root / "public" / "jobs" / "regression"
            public.mkdir(parents=True)
            # The final picture changes at 6s but must remain until 12s.
            frames = [0, 30, 180]
            paths = {}
            for frame in frames:
                picture = root / f"frame_{frame}.png"
                Image.new("RGB", (160, 90), (40 + frame // 3, 70, 110)).save(picture)
                paths[frame] = picture
            manifest = root / "frames.ffconcat"
            _concat_manifest(manifest, paths, frames, 360)

            wav = public / "final-voice.wav"
            signal = array.array("h", (
                round(8000 * math.sin(2 * math.pi * 220 * i / 16000))
                for i in range(12 * 16000)
            ))
            with wave.open(str(wav), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(signal.tobytes())

            for offset in (0, 90):
                with self.subTest(audio_start_frame=offset):
                    props = {
                        "audio": "jobs/regression/final-voice.wav",
                        "audioStartFrame": offset,
                        "durationInFrames": 360,
                    }
                    video = root / f"result_{offset}.mp4"
                    _encode_ffmpeg({"root": root}, manifest, props, video, False)
                    result = subprocess.run(
                        ["ffprobe", "-v", "error", "-show_entries",
                         "stream=codec_type,nb_frames,duration", "-of", "json", str(video)],
                        capture_output=True, text=True, check=True,
                    )
                    streams = json.loads(result.stdout)["streams"]
                    picture = next(s for s in streams if s["codec_type"] == "video")
                    narration = next(s for s in streams if s["codec_type"] == "audio")
                    self.assertEqual(int(picture["nb_frames"]), 360)
                    self.assertAlmostEqual(float(picture["duration"]), 12.0, delta=0.10)
                    self.assertAlmostEqual(float(narration["duration"]), 12.0, delta=0.15)
                    tail = subprocess.run(
                        ["ffmpeg", "-v", "error", "-ss", "11", "-i", str(video),
                         "-t", "0.5", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                         "-f", "s16le", "-"],
                        capture_output=True, check=True,
                    )
                    samples = array.array("h")
                    samples.frombytes(tail.stdout)
                    self.assertGreater(max(abs(x) for x in samples), 500)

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
