"""Native smoke for Style 3 hybrid, without Fish or YouTube."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.io import write_json
from pipeline.style3_hybrid import render_hybrid_style3


def main():
    with tempfile.TemporaryDirectory(prefix="style3-hybrid-smoke-") as tmp:
        job = Path(tmp)
        public = ROOT / "public" / "jobs" / ("style3-smoke-" + job.name)
        public.mkdir(parents=True, exist_ok=True)
        try:
            for i in (1, 2):
                pic = Image.new("RGB", (1920, 1080), (33*i, 49, 80))
                ImageDraw.Draw(pic).rectangle((300, 200, 900, 750),
                                              fill=(150, 90*i, 45))
                pic.save(public / f"slide{i}.png")
            with wave.open(str(public / "voice.wav"), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(b"\x00\x00" * (16000*4))
            rel = public.relative_to(ROOT / "public").as_posix()
            props = {
                "visualTheme": "style3", "audio": f"{rel}/voice.wav",
                "durationInFrames": 120,
                "scenes": [
                    {"background": f"{rel}/slide{i}.png", "startFrame": (i-1)*60,
                     "durationInFrames": 60, "blocks": [], "mediaType": "image",
                     "layoutFamily": "slideshow", "layoutVariant": "full_screen",
                     "motionFamily": "slow_zoom"} for i in (1, 2)
                ],
                "captions": [
                    {"text": "The Monkey King discovers a secret.",
                     "startFrame": 0, "endFrame": 60},
                    {"text": "Then the journey across the mountain begins.",
                     "startFrame": 60, "endFrame": 120},
                ],
            }
            spec = job / "props.json"
            write_json(spec, props)
            output = job / "hybrid.mp4"
            cli = ROOT / "node_modules/.bin/remotion"
            if os.name == "nt":
                cli = ROOT / "node_modules/.bin/remotion.cmd"
            render_hybrid_style3({"root": ROOT, "job": job}, cli, spec, output,
                                 [], 2)
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-count_frames", "-show_entries",
                "stream=width,height,nb_read_frames,r_frame_rate",
                "-of", "json", str(output)], text=True))
            video = probe["streams"][0]
            assert int(video["width"]) == 1920, video
            assert int(video["height"]) == 1080, video
            assert int(video["nb_read_frames"]) == 120, video
            assert video["r_frame_rate"] == "30/1", video
            print("STYLE3_HYBRID_SMOKE_OK", video, output.stat().st_size)
        finally:
            shutil.rmtree(public, ignore_errors=True)


if __name__ == "__main__":
    main()
