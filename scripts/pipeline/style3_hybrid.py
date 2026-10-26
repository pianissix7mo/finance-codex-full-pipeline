"""Style 3 image-only hybrid rendering with original Remotion subtitle pixels.

Chromium samples only frames where subtitle text changes; FFmpeg continuously
performs the original 1.00x-1.06x center zoom and assembles exact 30fps video.
On any unsupported asset or failure, rendering.py runs full Remotion instead.
"""
import json
import math
import os
import shutil
import subprocess
import time
from pathlib import Path

from PIL import Image

from .io import read_json, write_json
from .math_hybrid import _concat_manifest, _frame_map, caption_visible, split_caption

FPS = 30
WIDTH, HEIGHT = 1920, 1080


def caption_change_frames(props):
    """Find each caption transition (including blank) at source 30fps times."""
    if props.get("visualTheme") != "style3" or props.get("mathMode") or props.get("hook"):
        raise ValueError("Not a hook-free Style 3 slideshow")
    total, scenes, captions = (props.get(x) for x in ("durationInFrames", "scenes", "captions"))
    if type(total) is not int or total < 1 or not isinstance(scenes, list) or not scenes:
        raise ValueError("Invalid slideshow scenes")
    if not isinstance(captions, list):
        raise ValueError("Invalid captions")
    position = 0
    for scene in scenes:
        if scene.get("layoutFamily") != "slideshow" or scene.get("mediaType") != "image":
            raise ValueError("Non-image scene requires full Remotion")
        start, length = scene.get("startFrame"), scene.get("durationInFrames")
        if type(start) is not int or type(length) is not int or start != position or length < 1:
            raise ValueError("Non-contiguous slideshow scenes")
        position += length
    if position != total:
        raise ValueError("Scene timeline does not match video duration")
    prepared = []
    last_end = 0
    for cap in captions:
        start, end, value = cap.get("startFrame"), cap.get("endFrame"), cap.get("text")
        if (type(start) is not int or type(end) is not int or not isinstance(value, str)
                or not 0 <= start < end <= total or start < last_end):
            raise ValueError("Invalid or overlapping caption timing")
        prepared.append((start, end, split_caption(value)))
        last_end = end
    points = [0]
    previous = None
    index = 0
    for frame in range(total):
        while index < len(prepared) and frame >= prepared[index][1]:
            index += 1
        current = None
        if index < len(prepared):
            start, end, chunks = prepared[index]
            if start <= frame < end:
                current = (index, caption_visible(
                    {"startFrame": start, "endFrame": end}, frame, chunks))
        if frame == 0:
            previous = current
        elif current != previous:
            points.append(frame)
            previous = current
    return points


def _media_file(root, name, *, audio=False):
    if not isinstance(name, str) or not name:
        raise ValueError("Missing media filename")
    base = (Path(root) / "public").resolve()
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise ValueError("Unsafe or missing media: " + name)
    if not audio:
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            raise ValueError("Expected a still image")
        with Image.open(path) as obj:
            obj.verify()
    return path


def _input_image(root, name):
    return _media_file(root, name)


def _validate_caption_plates(folder, frames, captions):
    for frame in frames:
        active = next((c for c in captions if c["startFrame"] <= frame < c["endFrame"]), None)
        value = (caption_visible(active, frame, split_caption(active["text"])) if active else "")
        with Image.open(folder / ("frame_%d.png" % frame)) as img:
            if img.size != (WIDTH, HEIGHT) or img.mode != "RGBA":
                raise ValueError("Caption image must be transparent 1920x1080 RGBA")
            amin, amax = img.getchannel("A").getextrema()
            if amin != 0:
                raise ValueError("Caption background not transparent")
            if bool(value) != (amax != 0):
                raise ValueError("Caption visibility differs from Remotion")
            

def _encode(ctx, props, images, concat, dest, use_gpu):
    """FFmpeg zoompan reconstructs every frame, preserving smooth motion."""
    root = Path(ctx["root"])
    audio = _media_file(root, props.get("audio"), audio=True)
    if props.get("audioStartFrame", 0) != 0:
        raise ValueError("Unexpected audio offset")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg executable not found")
    count = len(images)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y"]
    for path in images:
        cmd.extend(["-i", str(path)])
    cmd.extend(["-f", "concat", "-safe", "0", "-i", str(concat)])
    cmd.extend(["-i", str(audio)])
    filters = []
    for idx, scene in enumerate(props["scenes"]):
        n = scene["durationInFrames"]
        filters.append(
            f"[{idx}:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={WIDTH}:{HEIGHT},setsar=1,"
            f"zoompan=z='1+0.06*on/{max(1,n-1)}':"
            f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            f"d={n}:s={WIDTH}x{HEIGHT}:fps={FPS},"
            f"trim=end_frame={n},setpts=PTS-STARTPTS,format=yuv420p[s{idx}]"
        )
    filters.append("".join(f"[s{i}]" for i in range(count)) +
                   f"concat=n={count}:v=1:a=0[background]")
    filters.append(f"[{count}:v]fps={FPS},format=rgba[caption]")
    filters.append("[background][caption]overlay=0:0:format=auto:"
                   "eof_action=repeat:shortest=0,format=yuv420p[out]")
    filter_file = Path(ctx["job"]) / "style3-ffmpeg-filters.txt"
    filter_file.write_text(";\n".join(filters) + "\n", encoding="utf-8")
    duration = props["durationInFrames"] / FPS
    cmd.extend(["-filter_complex_script", str(filter_file),
                "-map", "[out]", "-map", f"{count+1}:a:0",
                "-r", str(FPS), "-fps_mode", "cfr",
                "-frames:v", str(props["durationInFrames"]),
                "-pix_fmt", "yuv420p",
                "-af", "aresample=async=1:first_pts=0,apad"])
    if use_gpu:
        cmd.extend(["-c:v", "h264_nvenc", "-b:v", "16M"])
    else:
        cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"])
    cmd.extend(["-c:a", "aac", "-b:a", "192k", "-t", "%.9f" % duration,
                "-movflags", "+faststart", str(dest)])
    try:
        done = subprocess.run(cmd, cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=7200)
        if done.returncode:
            raise RuntimeError("FFmpeg hybrid error: " + done.stderr[-3000:])
        if not dest.is_file() or dest.stat().st_size < 2048:
            raise RuntimeError("FFmpeg did not produce valid-looking output")
        return done.stderr
    finally:
        filter_file.unlink(missing_ok=True)


def render_hybrid_style3(ctx, cli, props_file, output, browser_args, concurrency):
    from .rendering import _run_remotion
    from studio.gpu import Monitor, detect
    started = time.monotonic()
    props = read_json(props_file)
    frames = caption_change_frames(props)
    total = props["durationInFrames"]
    if len(frames) >= math.ceil(total * 0.75) or len(frames) > 1200:
        raise ValueError("Too many changing caption frames")
    images = [_input_image(ctx["root"], s["background"]) for s in props["scenes"]]
    job = Path(ctx["job"])
    folder = job / "style3-caption-frames"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    concat = job / "style3-caption.ffconcat"
    cap_props = job / "style3-caption-props.json"
    write_json(cap_props, dict(props, captionOnly=True), compact=True)
    gpu = os.getenv("FINANCE_GPU_MODE", "Auto") != "CPU Only" and detect().get("available", False)
    try:
        print("STYLE3_HYBRID_SAMPLE " + json.dumps({
            "caption_frames": len(frames), "source_frames": total}), flush=True)
        cmd = [cli, "render", "src/index.ts", "FinanceVideo", folder,
               "--props", str(cap_props), "--frames=" + ",".join(map(str, frames)),
               "--sequence", "--image-format=png",
               "--image-sequence-pattern=frame_[frame].[ext]",
               "--concurrency=" + str(int(concurrency)), *browser_args]
        if os.getenv("FINANCE_GPU_GL") == "angle":
            cmd.append("--gl=angle")
        with Monitor() as monitor:
            render_log = _run_remotion(cmd, ctx["root"], timeout=7200)
            paths = _frame_map(folder, frames)
            _validate_caption_plates(folder, frames, props["captions"])
            _concat_manifest(concat, paths, frames, total)
            try:
                encode_log = _encode(ctx, props, images, concat, output, gpu)
            except RuntimeError:
                if not gpu:
                    raise
                print("STYLE3_HYBRID_GPU_FALLBACK CPU encoding", flush=True)
                output.unlink(missing_ok=True)
                encode_log = _encode(ctx, props, images, concat, output, False)
                gpu = False
        report = monitor.report()
        report.update({
            "mode": "style3_hybrid", "render_concurrency": int(concurrency),
            "elapsed_seconds": round(time.monotonic()-started, 3),
            "caption_frames": len(frames), "source_frames": total,
            "browser_frames_skipped": total-len(frames),
            "encoder_confirmed": gpu, "output_bytes": output.stat().st_size,
            "status": "NVIDIA H.264 编码已确认" if gpu else "CPU H.264 编码",
        })
        write_json(job / "render-diagnostics.json", report)
        (job / "render-encoder.log").write_text(
            "Remotion caption screenshots:\n" + render_log[-16000:] +
            "\nFFmpeg composition:\n" + encode_log[-16000:], encoding="utf-8")
        print("GPU_RENDER_STATUS " + report["status"], flush=True)
        print("REMOTION_RENDER_PROGRESS " + json.dumps({
            "percent": 100, "frames": total, "total": total}), flush=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        concat.unlink(missing_ok=True)
        cap_props.unlink(missing_ok=True)
