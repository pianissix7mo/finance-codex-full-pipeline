"""Offline unit and FFmpeg integration tests for Style 3 FFmpeg Direct & Mixed Hybrid."""
import io
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from pipeline.io import read_json, write_json
from pipeline.rendering import render
from pipeline.style3_direct import (
    _build_scene_inputs_and_filters,
    _ffconcat_quote,
    _plan_chunks,
    _scene_video_filter,
    _validate_and_measure_caption_plates,
    _video_encoder_args,
    _write_caption_concat,
    caption_intervals,
    caption_sample_plan,
    classify_style3_props,
    render_direct_style3,
    slice_caption_intervals,
)


def _dummy_monitor():
    class FakeMonitor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def report(self):
            return {
                "elapsed_seconds": 0.1,
                "gpu": {"available": False},
                "samples": [],
                "encoder_activity_observed": False,
                "note": "test",
            }

    return FakeMonitor


class Style3DirectUnitTests(unittest.TestCase):
    def _all_mp4_props(self):
        return {
            "visualTheme": "style3",
            "audio": "jobs/demo/final-voice.m4a",
            "durationInFrames": 180,
            "scenes": [
                {
                    "layoutFamily": "slideshow",
                    "mediaType": "video",
                    "background": "jobs/demo/slide1.mp4",
                    "startFrame": 0,
                    "durationInFrames": 90,
                    "videoFrames": 59,
                    "freezeImage": "jobs/demo/scene-001-last.jpg",
                },
                {
                    "layoutFamily": "slideshow",
                    "mediaType": "video",
                    "background": "jobs/demo/slide2.mp4",
                    "startFrame": 90,
                    "durationInFrames": 90,
                    "videoFrames": 90,
                },
            ],
            "captions": [
                {"text": "第一页中文口播字幕测试。", "startFrame": 30, "endFrame": 88},
                {"text": "Second slide English caption test.", "startFrame": 92, "endFrame": 175},
            ],
        }

    def _mixed_props(self):
        props = self._all_mp4_props()
        props["scenes"][1] = {
            "layoutFamily": "slideshow",
            "mediaType": "image",
            "background": "jobs/demo/slide2.png",
            "startFrame": 90,
            "durationInFrames": 90,
        }
        return props

    def _image_only_props(self):
        props = self._mixed_props()
        props["scenes"][0] = {
            "layoutFamily": "slideshow",
            "mediaType": "image",
            "background": "jobs/demo/slide1.png",
            "startFrame": 0,
            "durationInFrames": 90,
        }
        return props

    def test_classify_style3_routes_and_rejects_invalid(self):
        self.assertEqual(classify_style3_props(self._image_only_props()), "image_only")
        self.assertEqual(classify_style3_props(self._all_mp4_props()), "direct")
        self.assertEqual(classify_style3_props(self._mixed_props()), "mixed")

        # Non-Style 3, hook, mathMode, audioStartFrame != 0, bad timeline rejected
        for mutate in (
            lambda p: p.__setitem__("visualTheme", "style4"),
            lambda p: p.__setitem__("mathMode", "math_board_v2"),
            lambda p: p.__setitem__("hook", {"file": "hook.mp4", "durationInFrames": 30}),
            lambda p: p.__setitem__("audioStartFrame", 30),
            lambda p: p["scenes"][0].__setitem__("layoutFamily", "card_stack"),
            lambda p: p["scenes"][0].__setitem__("mediaType", "audio"),
            lambda p: p["scenes"][1].__setitem__("startFrame", 91),
            lambda p: p.__setitem__("durationInFrames", 181),
            lambda p: p["scenes"][0].__setitem__("videoFrames", 91),
            lambda p: p["scenes"][0].__setitem__("videoFrames", 0),
        ):
            bad = json.loads(json.dumps(self._all_mp4_props()))
            mutate(bad)
            with self.assertRaises(ValueError):
                classify_style3_props(bad)

    def test_caption_intervals_and_deduplication_minimize_chromium_frames(self):
        props = self._all_mp4_props()
        intervals = caption_intervals(props)
        # Expected: [0,30) blank, [30,88) cap1, [88,92) blank, [92,175) cap2, [175,180) blank
        self.assertEqual(
            intervals,
            [
                (0, 30, ""),
                (30, 88, "第一页中文口播字幕测试。"),
                (88, 92, ""),
                (92, 175, "Second slide English caption test."),
                (175, 180, ""),
            ],
        )
        sample_frames, text_to_frame, has_visible = caption_sample_plan(intervals)
        self.assertTrue(has_visible)
        # Three blank intervals collapse to ONE representative blank frame (0)!
        self.assertEqual(sample_frames, [0, 30, 92])
        self.assertEqual(text_to_frame[""], 0)
        self.assertEqual(text_to_frame["第一页中文口播字幕测试。"], 30)
        self.assertEqual(text_to_frame["Second slide English caption test."], 92)

    def test_multi_chunk_chinese_and_english_captions_and_empty_captions(self):
        props = self._all_mp4_props()
        props["captions"][0]["text"] = (
            "这是一段超过四十个字符的中文测试口播字幕，用来验证断句分块逻辑与原有 Remotion 规则保持完全一致。"
        )
        intervals = caption_intervals(props)
        cap1_chunks = [t for s, e, t in intervals if 30 <= s < 88 and t]
        self.assertGreaterEqual(len(cap1_chunks), 2)

        # Empty captions -> 0 browser frames needed
        no_cap = self._all_mp4_props()
        no_cap["captions"] = []
        iv_empty = caption_intervals(no_cap)
        self.assertEqual(iv_empty, [(0, 180, "")])
        frames, mapping, has_vis = caption_sample_plan(iv_empty)
        self.assertEqual(frames, [])
        self.assertEqual(mapping, {})
        self.assertFalse(has_vis)

        # Overlapping captions rejected
        bad = self._all_mp4_props()
        bad["captions"][1]["startFrame"] = 80
        with self.assertRaises(ValueError):
            caption_intervals(bad)

    def test_slice_caption_intervals_across_chunk_boundary(self):
        intervals = [(0, 30, ""), (30, 120, "Part A"), (120, 180, "Part B")]
        self.assertEqual(slice_caption_intervals(intervals, 0, 90), [(0, 30, ""), (30, 90, "Part A")])
        self.assertEqual(slice_caption_intervals(intervals, 90, 180), [(0, 30, "Part A"), (30, 90, "Part B")])

    def test_video_filter_fast_path_cover_crop_sar_and_freeze(self):
        # 1920x1080 square-pixel yuv420p, 0 rotation -> skips scale+crop
        fast_probe = {
            "width": 1920, "height": 1080, "sar": "1:1",
            "sar_normalize_needed": False, "rotation": 0,
            "pix_fmt": "yuv420p", "color_range": "tv",
            "needs_scale_crop": False, "duration": 3.0,
        }
        g_fast = _scene_video_filter(0, 150, probe=fast_probe)
        self.assertIn("setpts=PTS-STARTPTS,fps=30", g_fast)
        self.assertNotIn("scale=", g_fast)
        self.assertNotIn("crop=", g_fast)
        self.assertIn("tpad=stop_mode=clone:stop=150", g_fast)
        self.assertIn("trim=end_frame=150,settb=1/30,setpts=N[s0]", g_fast)

        # 720p or vertical video -> cover scale + centered crop
        small_probe = {
            "width": 1080, "height": 1920, "sar": "1:1",
            "sar_normalize_needed": False, "rotation": 0,
            "pix_fmt": "yuv420p", "needs_scale_crop": True,
        }
        g_cover = _scene_video_filter(1, 60, probe=small_probe)
        self.assertIn("scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080", g_cover)
        self.assertIn("tpad=stop_mode=clone:stop=60", g_cover)

        # Non-square SAR (anamorphic) -> SAR normalization before cover crop
        sar_probe = {
            "width": 1440, "height": 1080, "sar": "4:3",
            "sar_normalize_needed": True, "rotation": 0,
            "pix_fmt": "yuv420p", "needs_scale_crop": True,
        }
        g_sar = _scene_video_filter(0, 90, probe=sar_probe)
        self.assertIn("scale=trunc(iw*sar/2)*2:ih:flags=lanczos,setsar=1", g_sar)

        with self.assertRaises(ValueError):
            _scene_video_filter(0, 0)

    def test_mixed_inputs_and_filters_strip_audio_cap_long_video_and_preserve_zoom(self):
        pairs = [
            (
                {"startFrame": 0, "durationInFrames": 90, "mediaType": "video"},
                {
                    "media_type": "video",
                    "path": Path("/tmp/clip 1 中文.mp4"),
                    "probe": {"needs_scale_crop": False, "duration": 20.0},
                },
            ),
            (
                {"startFrame": 90, "durationInFrames": 90, "mediaType": "image"},
                {"media_type": "image", "path": Path("/tmp/slide 2 中文.png"), "probe": None},
            ),
        ]
        in_args, filters, audio_idx = _build_scene_inputs_and_filters(
            pairs,
            caption_concat=Path("/tmp/cap.ffconcat"),
            crop_box=(128, 912, 1664, 140),
            audio_path=Path("/tmp/voice.m4a"),
        )
        # Video input has -an -sn -dn, bounded decoder threads, and -t cap (since 20s > 3s+3s)
        self.assertIn("-an", in_args)
        self.assertIn("-sn", in_args)
        self.assertIn("-dn", in_args)
        self.assertIn("-threads", in_args)
        self.assertIn("-t", in_args)
        self.assertEqual(audio_idx, 3)  # 0:video, 1:image, 2:caption concat, 3:audio
        joined = "\n".join(filters)
        self.assertIn("tpad=stop_mode=clone:stop=90", joined)
        self.assertIn("perspective=", joined)  # Image scene keeps 6% fractional zoom
        self.assertIn("concat=n=2:v=1:a=0[background]", joined)
        self.assertIn("crop=1664:140:128:912", joined)
        self.assertIn("overlay=128:912", joined)

    def test_chunking_and_encoder_args(self):
        scenes = self._all_mp4_props()["scenes"]
        media = [{"media_type": "video"} for _ in scenes]
        self.assertEqual(len(_plan_chunks(scenes, media)), 2)
        self.assertEqual(len(_plan_chunks(scenes, media, max_single_videos=2, max_single_scenes=2)), 1)
        ten_scenes = scenes * 5
        ten_media = media * 5
        self.assertEqual([len(c) for c in _plan_chunks(ten_scenes, ten_media)], [1] * 10)
        ten_media[3] = {"media_type": "image"}
        self.assertEqual([len(c) for c in _plan_chunks(ten_scenes, ten_media)], [1] * 10)
        self.assertEqual(len(_plan_chunks(scenes, media, max_single_videos=1, chunk_max_videos=1)), 2)
        self.assertIn("h264_nvenc", _video_encoder_args(True))
        self.assertIn("libx264", _video_encoder_args(False))
        self.assertIn("-bf", _video_encoder_args(False, chunked=True))

    def test_direct_watchdog_kills_silent_process(self):
        from pipeline.style3_direct import _run_ffmpeg_cmd
        original_popen = subprocess.Popen
        children = []

        def silent_process(_command, **kwargs):
            child = original_popen([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)
            children.append(child)
            return child

        with patch.dict(os.environ, {"FINANCE_STYLE3_DIRECT_STALL_SECONDS": "1"}), \
                patch("pipeline.style3_direct.subprocess.Popen", side_effect=silent_process):
            with self.assertRaisesRegex(RuntimeError, "no frame advancement"):
                _run_ffmpeg_cmd(["ffmpeg"], ROOT, 30, (25, 99), timeout=10)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())

    def test_caption_crop_and_concat(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            blank = p / "blank.png"
            visible = p / "visible.png"
            Image.new("RGBA", (1920, 1080)).save(blank)
            img = Image.new("RGBA", (1920, 1080))
            ImageDraw.Draw(img).rectangle((101, 901, 200, 950), fill=(255,255,255,255))
            img.save(visible)
            paths = {0: blank, 1: visible}
            mapping = {"": 0, "text": 1}
            self.assertEqual(_validate_and_measure_caption_plates(paths, [0, 1], mapping), (96, 896, 110, 60))
            manifest = p / "captions.ffconcat"
            _write_caption_concat(manifest, [(0, 1, ""), (1, 3, "text")], mapping, paths)
            self.assertIn("duration 0.033333333", manifest.read_text())
            self.assertIn("option framerate 30", manifest.read_text())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class Style3DirectFFmpegIntegrationTests(unittest.TestCase):
    def test_single_and_chunked_with_exact_caption_timing(self):
        from pipeline.style3_direct import (_encode_single_pass, _encode_chunked,
            _verify_direct_output, _probe_video_stream)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            src = p / "clip.mp4"
            voice = p / "voice.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "color=c=black:s=1920x1080:r=30:d=0.2", "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", str(src)], check=True)
            with wave.open(str(voice), "wb") as f:
                f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                f.writeframes(bytes(16000*2))
            img = p / "slide.png"
            Image.new("RGB", (1920,1080), "black").save(img)
            scenes = [{"startFrame": 0, "durationInFrames": 15}, {"startFrame": 15, "durationInFrames": 15}]
            pairs = [(scenes[0], {"media_type": "video", "path": src, "probe": _probe_video_stream(src)}),
                     (scenes[1], {"media_type": "image", "path": img, "probe": None})]
            a = p / "blank.png"; b = p / "cap.png"
            Image.new("RGBA", (1920,1080)).save(a)
            plate = Image.new("RGBA", (1920,1080))
            ImageDraw.Draw(plate).rectangle((100,900,199,999), fill=(255,255,255,255))
            plate.save(b)
            intervals = [(0, 1, ""), (1, 2, "x"), (2, 16, ""), (16, 17, "x"), (17, 30, "")]
            mapping = {"": 0, "x": 1}; paths = {0: a, 1: b}
            manifest = p / "cap.ffconcat"
            _write_caption_concat(manifest, intervals, mapping, paths)
            crop = (96,896,108,108)
            for chunked in (False, True):
                out = p / ("chunked.mp4" if chunked else "single.mp4")
                if chunked:
                    _encode_chunked(p,p,[[pairs[0]],[pairs[1]]],intervals,mapping,paths,crop,voice,30,out,False)
                else:
                    _encode_single_pass(p,p,pairs,voice,manifest,crop,30,out,False)
                _verify_direct_output(out,30,1)
                pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out),
                    "-vf", "crop=2:2:150:950,format=gray", "-f", "rawvideo", "-"])
                self.assertEqual(len(pixels), 120)
                actual = [i for i in range(30) if pixels[i*4] > 180]
                self.assertEqual(actual, [1,16])


if __name__ == "__main__":
    unittest.main()
