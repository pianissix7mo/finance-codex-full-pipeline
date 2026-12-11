"""Native smoke (and optional A/B benchmark) for Style 3 FFmpeg Direct & Mixed Hybrid.

Exercises real FFmpeg composition, real Remotion captionOnly transparent
subtitles, and Stage 9 validate_final.py QA without calling Fish or YouTube.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from pipeline.io import read_json, write_json
from pipeline.rendering import render
from pipeline.style3_direct import render_direct_style3


def _run(cmd):
    subprocess.run(
        cmd, check=True, capture_output=True, text=True, timeout=300,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def _write_narration_wav(path, total_seconds, spoken_windows, rate=16000):
    """Synthesize mono 16-bit WAV: silent opening buffer + 440Hz tone in spoken windows."""
    n_samples = int(round(total_seconds * rate))
    buf = bytearray(n_samples * 2)
    for start_s, end_s in spoken_windows:
        i0 = max(0, int(round(start_s * rate)))
        i1 = min(n_samples, int(round(end_s * rate)))
        for i in range(i0, i1):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * i / rate))
            struct.pack_into("<h", buf, i * 2, val)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(buf))


def _make_two_phase_mp4(dest, *, width, height, fps, phase1_sec, color1,
                        phase2_sec, color2, with_audio_hz=None):
    """Create a synthetic MP4 with two distinct solid color phases and optional loud audio."""
    fc = (
        f"color=c={color1}:s={width}x{height}:r={fps}:d={phase1_sec}[a];"
        f"color=c={color2}:s={width}x{height}:r={fps}:d={phase2_sec}[b];"
        "[a][b]concat=n=2:v=1:a=0,format=yuv420p[v]"
    )
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error"]
    if with_audio_hz:
        total = phase1_sec + phase2_sec
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency={with_audio_hz}:duration={total}"])
    cmd.extend(["-filter_complex", fc, "-map", "[v]"])
    if with_audio_hz:
        cmd.extend(["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.append("-an")
    cmd.extend(["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(dest)])
    _run(cmd)


def _sample_rgb_at(video, frame_idx, x, y):
    """Extract average RGB around (x, y) from an exact 30fps frame index."""
    raw = subprocess.check_output(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-i", str(video),
            "-vf", f"select=eq(n\\,{frame_idx}),crop=16:16:{x}:{y}",
            "-vframes", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        timeout=90,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    assert len(raw) == 16 * 16 * 3, f"Expected 16x16 rgb24 at frame {frame_idx}, got {len(raw)}"
    r = sum(raw[0::3]) / 256
    g = sum(raw[1::3]) / 256
    b = sum(raw[2::3]) / 256
    return (r, g, b)


def _probe_video(output):
    probe = json.loads(subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-count_frames", "-show_entries",
            "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,nb_read_frames,duration",
            "-of", "json", str(output),
        ],
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    ))
    videos = [s for s in probe["streams"] if s["codec_type"] == "video"]
    audios = [s for s in probe["streams"] if s["codec_type"] == "audio"]
    assert len(videos) == 1 and len(audios) == 1, probe
    return videos[0], audios[0]


def _run_validate_final(video, timing_path):
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_final.py"),
         str(video), "--timing", str(timing_path)],
        check=True, capture_output=True, text=True, timeout=180,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    qa = json.loads(done.stdout)
    assert qa.get("ok") is True, qa
    return qa


def _remotion_cli():
    cli = ROOT / "node_modules/.bin/remotion"
    if os.name == "nt":
        cli = ROOT / "node_modules/.bin/remotion.cmd"
    return cli


def _build_all_mp4_fixture(public, job):
    # Slide 1: SHORT 1.5s @ 24fps 640x360, green (1.0s) -> red (0.5s), loud 900Hz source audio.
    # Assigned 3.0s (90 frames): must hold RED last frame from ~1.5s to 3.0s, never loop green, mute 900Hz.
    _make_two_phase_mp4(
        public / "slide1.mp4", width=640, height=360, fps=24,
        phase1_sec=1.0, color1="0x10B030", phase2_sec=0.5, color2="0xD02020",
        with_audio_hz=900,
    )
    # Slide 2: EXACT 1.5s @ 30fps 1920x1080, teal, no audio. Assigned 1.5s (45 frames).
    _make_two_phase_mp4(
        public / "slide2.mp4", width=1920, height=1080, fps=30,
        phase1_sec=0.75, color1="0x208090", phase2_sec=0.75, color2="0x208090",
    )
    # Slide 3: LONG 4.0s @ 60fps 1280x720, blue (2.5s) -> yellow (1.5s), loud 1300Hz source audio.
    # Assigned 2.0s (60 frames): must trim at 2.0s (stay BLUE, never show yellow), mute 1300Hz.
    _make_two_phase_mp4(
        public / "slide3.mp4", width=1280, height=720, fps=60,
        phase1_sec=2.5, color1="0x2040D0", phase2_sec=1.5, color2="0xE0D010",
        with_audio_hz=1300,
    )
    _write_narration_wav(
        public / "final-voice.wav", 6.5,
        [(1.0, 2.85), (3.05, 4.4), (4.55, 6.4)],
    )
    rel = public.relative_to(ROOT / "public").as_posix()
    timing = {
        "final_duration": 6.5,
        "intro_silence_seconds": 1.0,
        "segments": [
            {"id": "seg-001", "scene_id": "scene-001",
             "display_text": "第一页短视频末帧冻结与字幕测试。", "final_start": 1.0, "final_end": 2.9},
            {"id": "seg-002", "scene_id": "scene-002",
             "display_text": "Second slide exact 1080p clip.", "final_start": 3.0, "final_end": 4.45},
            {"id": "seg-003", "scene_id": "scene-003",
             "display_text": "第三页长视频按起点裁剪并静音原音轨。", "final_start": 4.5, "final_end": 6.45},
        ],
    }
    write_json(job / "final-timing.json", timing)
    props = {
        "visualTheme": "style3",
        "audio": f"{rel}/final-voice.wav",
        "durationInFrames": 195,
        "scenes": [
            {"background": f"{rel}/slide1.mp4", "startFrame": 0, "durationInFrames": 90,
             "blocks": [], "mediaType": "video", "videoFrames": 44,
             "layoutFamily": "slideshow", "layoutVariant": "full_screen", "motionFamily": "slow_zoom"},
            {"background": f"{rel}/slide2.mp4", "startFrame": 90, "durationInFrames": 45,
             "blocks": [], "mediaType": "video", "videoFrames": 44,
             "layoutFamily": "slideshow", "layoutVariant": "full_screen", "motionFamily": "slow_zoom"},
            {"background": f"{rel}/slide3.mp4", "startFrame": 135, "durationInFrames": 60,
             "blocks": [], "mediaType": "video", "videoFrames": 60,
             "layoutFamily": "slideshow", "layoutVariant": "full_screen", "motionFamily": "slow_zoom"},
        ],
        "captions": [
            {"text": seg["display_text"],
             "startFrame": round(seg["final_start"] * 30),
             "endFrame": round(seg["final_end"] * 30)}
            for seg in timing["segments"]
        ],
    }
    spec = job / "remotion-job.json"
    write_json(spec, props)
    return spec, job / "final-timing.json"


def _build_mixed_fixture(public, job):
    _make_two_phase_mp4(
        public / "mix1.mp4", width=1280, height=720, fps=30,
        phase1_sec=0.8, color1="0x189030", phase2_sec=0.4, color2="0xC82828",
        with_audio_hz=1100,
    )
    img = Image.new("RGB", (1920, 1080), (40, 55, 95))
    ImageDraw.Draw(img).rectangle((420, 240, 1500, 760), fill=(190, 120, 50))
    img.save(public / "mix2.png")
    _write_narration_wav(public / "mix-voice.wav", 4.0, [(1.0, 1.9), (2.05, 3.9)])
    rel = public.relative_to(ROOT / "public").as_posix()
    timing = {
        "final_duration": 4.0,
        "intro_silence_seconds": 1.0,
        "segments": [
            {"id": "seg-001", "scene_id": "scene-001",
             "display_text": "混合模式第一页视频素材。", "final_start": 1.0, "final_end": 1.95},
            {"id": "seg-002", "scene_id": "scene-002",
             "display_text": "Mixed mode second slide image slow zoom.", "final_start": 2.0, "final_end": 3.95},
        ],
    }
    write_json(job / "final-timing.json", timing)
    props = {
        "visualTheme": "style3",
        "audio": f"{rel}/mix-voice.wav",
        "durationInFrames": 120,
        "scenes": [
            {"background": f"{rel}/mix1.mp4", "startFrame": 0, "durationInFrames": 60,
             "blocks": [], "mediaType": "video", "videoFrames": 35,
             "layoutFamily": "slideshow", "layoutVariant": "full_screen", "motionFamily": "slow_zoom"},
            {"background": f"{rel}/mix2.png", "startFrame": 60, "durationInFrames": 60,
             "blocks": [], "mediaType": "image",
             "layoutFamily": "slideshow", "layoutVariant": "full_screen", "motionFamily": "slow_zoom"},
        ],
        "captions": [
            {"text": seg["display_text"],
             "startFrame": round(seg["final_start"] * 30),
             "endFrame": round(seg["final_end"] * 30)}
            for seg in timing["segments"]
        ],
    }
    spec = job / "remotion-job.json"
    write_json(spec, props)
    return spec, job / "final-timing.json"


def run_smoke():
    cli = _remotion_cli()
    with tempfile.TemporaryDirectory(prefix="style3-direct-smoke-") as tmp:
        base = Path(tmp)
        public = ROOT / "public" / "jobs" / ("style3-direct-smoke-" + base.name)
        public.mkdir(parents=True, exist_ok=True)
        try:
            # 1. All-MP4 Direct smoke
            job1 = base / "all_mp4"
            job1.mkdir()
            spec1, timing1 = _build_all_mp4_fixture(public, job1)
            out1 = job1 / "final.mp4"
            render_direct_style3({"root": ROOT, "job": job1}, cli, spec1, out1, [], 2)
            v1, a1 = _probe_video(out1)
            assert int(v1["width"]) == 1920 and int(v1["height"]) == 1080, v1
            assert v1["pix_fmt"] == "yuv420p" and v1["codec_name"] == "h264", v1
            assert int(v1["nb_read_frames"]) == 195 and v1["r_frame_rate"] == "30/1", v1
            diag1 = read_json(job1 / "render-diagnostics.json")
            assert diag1["mode"] == "style3_direct", diag1
            assert diag1["caption_frames"] < 15, diag1
            assert diag1["output_frames"] == 195, diag1
            # Verify visual timeline: green -> red hold (not looped) -> blue trimmed (no yellow)
            r, g, b = _sample_rgb_at(out1, 10, 960, 400)
            assert g > r + 60 and g > b + 40, f"Frame 10 expected green, got {(r, g, b)}"
            r, g, b = _sample_rgb_at(out1, 75, 960, 400)
            assert r > g + 80 and r > b + 80, f"Frame 75 expected red last-frame hold, got {(r, g, b)}"
            r, g, b = _sample_rgb_at(out1, 185, 960, 400)
            assert b > r + 80 and b > g + 40, f"Frame 185 expected trimmed blue, got {(r, g, b)}"
            _run_validate_final(out1, timing1)
            print("STYLE3_DIRECT_ALL_MP4_SMOKE_OK", v1, diag1["caption_frames"], out1.stat().st_size)

            # 2. Mixed Image + MP4 smoke
            job2 = base / "mixed"
            job2.mkdir()
            spec2, timing2 = _build_mixed_fixture(public, job2)
            out2 = job2 / "final.mp4"
            render_direct_style3({"root": ROOT, "job": job2}, cli, spec2, out2, [], 2)
            v2, _ = _probe_video(out2)
            assert int(v2["width"]) == 1920 and int(v2["height"]) == 1080, v2
            assert int(v2["nb_read_frames"]) == 120 and v2["r_frame_rate"] == "30/1", v2
            diag2 = read_json(job2 / "render-diagnostics.json")
            assert diag2["mode"] == "style3_mixed_hybrid", diag2
            assert diag2["media_breakdown"] == {"video_scenes": 1, "image_scenes": 1, "total_scenes": 2}, diag2
            _run_validate_final(out2, timing2)
            print("STYLE3_DIRECT_MIXED_SMOKE_OK", v2, diag2["caption_frames"], out2.stat().st_size)
        finally:
            shutil.rmtree(public, ignore_errors=True)


def run_benchmark():
    """A/B benchmark on identical frozen all-MP4 input: full Remotion vs style3_direct."""
    with tempfile.TemporaryDirectory(prefix="style3-direct-bench-") as tmp:
        base = Path(tmp)
        public = ROOT / "public" / "jobs" / ("style3-direct-bench-" + base.name)
        public.mkdir(parents=True, exist_ok=True)
        try:
            job_a = base / "full_remotion"
            job_b = base / "style3_direct"
            job_a.mkdir()
            job_b.mkdir()
            spec_a, _ = _build_all_mp4_fixture(public, job_a)
            # Extract freeze frames so full Remotion can also render short/exact clips
            for name in ("slide1", "slide2"):
                _run([
                    "ffmpeg", "-nostdin", "-y", "-v", "error", "-sseof", "-1",
                    "-i", str(public / f"{name}.mp4"), "-map", "0:v:0", "-an",
                    "-vf", "reverse", "-frames:v", "1", str(public / f"{name}-last.jpg"),
                ])
            rel = public.relative_to(ROOT / "public").as_posix()
            props = read_json(spec_a)
            props["scenes"][0]["freezeImage"] = f"{rel}/slide1-last.jpg"
            props["scenes"][1]["freezeImage"] = f"{rel}/slide2-last.jpg"
            write_json(spec_a, props)
            write_json(job_b / "remotion-job.json", props)

            ctx_a = {"root": ROOT, "job": job_a, "input": {"mode": "slideshow"}, "render_concurrency": 2}
            ctx_b = {"root": ROOT, "job": job_b, "input": {"mode": "slideshow"}, "render_concurrency": 2}

            old_direct = os.environ.get("FINANCE_STYLE3_DIRECT")
            try:
                os.environ["FINANCE_STYLE3_DIRECT"] = "0"
                t0 = time.perf_counter()
                render(ctx_a)
                elapsed_full = round(time.perf_counter() - t0, 3)

                os.environ["FINANCE_STYLE3_DIRECT"] = "1"
                t1 = time.perf_counter()
                render(ctx_b)
                elapsed_direct = round(time.perf_counter() - t1, 3)
            finally:
                if old_direct is None:
                    os.environ.pop("FINANCE_STYLE3_DIRECT", None)
                else:
                    os.environ["FINANCE_STYLE3_DIRECT"] = old_direct

            diag_b = read_json(job_b / "render-diagnostics.json")
            summary = {
                "source_frames": props["durationInFrames"],
                "full_remotion_seconds": elapsed_full,
                "full_remotion_browser_frames": props["durationInFrames"],
                "style3_direct_seconds": elapsed_direct,
                "style3_direct_browser_frames": diag_b["caption_frames"],
                "browser_frames_skipped": diag_b["browser_frames_skipped"],
                "speedup_ratio": round(elapsed_full / max(0.001, elapsed_direct), 2),
                "direct_encoder_used": diag_b["encoder_used"],
                "direct_output_bytes": diag_b["output_bytes"],
                "full_output_bytes": (job_a / "final.mp4").stat().st_size,
            }
            print("STYLE3_DIRECT_BENCHMARK " + json.dumps(summary, ensure_ascii=False, indent=2))
        finally:
            shutil.rmtree(public, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Smoke/benchmark Style 3 FFmpeg Direct & Mixed Hybrid")
    parser.add_argument("--benchmark", action="store_true", help="Run A/B benchmark vs full Remotion")
    args = parser.parse_args()
    run_smoke()
    if args.benchmark:
        run_benchmark()


if __name__ == "__main__":
    main()
