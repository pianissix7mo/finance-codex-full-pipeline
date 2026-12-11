"""Style 4 v2: render only changing Remotion frames; FFmpeg holds static frames.

Preserves source 30fps timing and the actual React-rendered captions, SVG and
KaTeX pixels. No intermediate screenshots are supplied in the input ZIP.
"""
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .io import Blocked, read_json, write_json


FPS = 30
CAPTION_LIMIT = 40
CAPTION_BREAK = set("。！？!?；;，,、：:")
_FRAME_FILE = re.compile(r"^frame_(\d+)\.png$")


def split_caption(text, max_chars=CAPTION_LIMIT):
    """Match src/video.tsx splitCaption() on code points."""
    remaining = list(text.strip())
    if len(remaining) <= max_chars:
        return ["".join(remaining)]
    chunks = []
    while len(remaining) > max_chars:
        cut = max_chars
        floor = max(1, int(max_chars * 0.55))
        for i in range(max_chars - 1, floor - 2, -1):
            if remaining[i] in CAPTION_BREAK:
                cut = i + 1
                break
        if cut == max_chars:
            for i in range(max_chars - 1, floor - 2, -1):
                if remaining[i].isspace():
                    cut = i + 1
                    break
        chunk = "".join(remaining[:cut]).strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:]
        while remaining and remaining[0].isspace():
            remaining = remaining[1:]
    tail = "".join(remaining).strip()
    if tail:
        chunks.append(tail)
    return chunks


def caption_visible(caption, frame, chunks):
    if not caption or not caption["startFrame"] <= frame < caption["endFrame"]:
        return None
    if len(chunks) <= 1:
        return chunks[0] if chunks else ""
    weights = [max(1, len(chunk)) for chunk in chunks]
    total = sum(weights)
    duration = max(1, caption["endFrame"] - caption["startFrame"])
    target = min(0.999999, max(0.0, (frame - caption["startFrame"]) / duration)) * total
    running = 0
    for chunk, weight in zip(chunks, weights):
        running += weight
        if target < running:
            return chunk
    return chunks[-1]


def _has_animated_active_item(board):
    active_ids = board.get("activeIds") or []
    if not active_ids or board.get("pageEntry") is True:
        return False
    left = board.get("left")
    right = board.get("right")
    if left is None and right is None:
        return True
    active_set = set(active_ids)
    items = [*(left or ()), *(right or ())]
    if not items:
        return True
    return any(item.get("id") in active_set and item.get("kind") != "svg" for item in items)


def changing_frames(props):
    """Return every frame where the browser-painted image can change.

    Style 4 v2 has no burned-in captions. Only scene changes,
    ten-frame formula reveals and the intro countdown can change
    pixels. Ignore any obsolete caption data in cached props.
    """
    if props.get("mathMode") != "math_board_v2" or props.get("visualTheme") != "style4":
        raise ValueError("Hybrid renderer accepts Style 4 v2 only")
    if props.get("hook"):
        raise ValueError("Hybrid renderer does not support an embedded video hook")
    total = props.get("durationInFrames")
    scenes = props.get("scenes", [])
    if type(total) is not int or total < 1 or not scenes:
        raise ValueError("Invalid Remotion duration or scenes")
    if any(scene.get("layoutFamily") != "math_board_v2" for scene in scenes):
        raise ValueError("Unexpected non-math scene; use standard Remotion")
    if scenes[0]["startFrame"] != 0 or any(
        s["startFrame"] + s["durationInFrames"] != next_s["startFrame"]
        for s, next_s in zip(scenes, scenes[1:])
    ) or scenes[-1]["startFrame"] + scenes[-1]["durationInFrames"] != total:
        raise ValueError("Math scenes must exactly tile the frame timeline")
    frames = []
    prev = None
    scene_index = 0
    for frame in range(total):
        while scene_index + 1 < len(scenes) and frame >= scenes[scene_index + 1]["startFrame"]:
            scene_index += 1
        scene = scenes[scene_index]
        board = scene["mathBoard"]
        local = frame - scene["startFrame"]
        if _has_animated_active_item(board):
            reveal = int(board.get("revealFrame", 0))
            # ActionPlayer.interpolate clamps before reveal and after frame 10.
            motion = max(0, min(10, local - reveal))
        else:
            motion = -1
        countdown = None
        if board.get("page") == 0 and board.get("readingCountdownSeconds"):
            reading_seconds = max(1, int(board.get("readingDurationSeconds") or 15))
            countdown_start = max(0, (reading_seconds - board["readingCountdownSeconds"]) * FPS)
            if countdown_start <= local < reading_seconds * FPS:
                countdown = board["readingCountdownSeconds"] - (local - countdown_start) // FPS
        signature = (scene_index, motion, countdown)
        if signature != prev:
            frames.append(frame)
            prev = signature
    return frames


def _frame_map(folder, frames):
    paths = {}
    for file in folder.iterdir():
        matched = _FRAME_FILE.fullmatch(file.name)
        if matched:
            frame = int(matched.group(1))
            if frame in paths:
                raise ValueError("Duplicate Remotion frame number")
            paths[frame] = file
    if set(paths) != set(frames):
        missing = sorted(set(frames) - set(paths))
        raise ValueError("Remotion did not produce all selected frames: " + str(missing[:8]))
    for p in paths.values():
        if p.stat().st_size < 1000:
            raise ValueError("Empty Remotion screenshot: " + p.name)
    return paths


def _concat_manifest(path, paths, frames, total):
    """Use precise video frame timestamps with a final sentinel image."""
    lines = ["ffconcat version 1.0"]
    for i, frame in enumerate(frames):
        image = paths[frame].resolve().as_posix().replace("'", "'\\''")
        end = frames[i + 1] if i + 1 < len(frames) else total
        if end <= frame:
            raise ValueError("Non-positive frame hold")
        lines += ["file '" + image + "'", "duration %.9f" % ((end - frame) / FPS)]
    sentinel = paths[frames[-1]].resolve().as_posix().replace("'", "'\\''")
    lines.append("file '" + sentinel + "'")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _emit_render_progress(percent, frames, total):
    print("REMOTION_RENDER_PROGRESS " + json.dumps({
        "percent": int(percent), "frames": int(frames), "total": int(total),
    }), flush=True)


def _run_ffmpeg_with_progress(command, cwd, total_frames, start_pct, end_pct, timeout=3600):
    """Run FFmpeg with -progress pipe:1 to drive live Studio progress bars without hanging."""
    progress_cmd = [command[0], "-progress", "pipe:1", "-nostats", *command[1:]]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        progress_cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=creationflags,
    )
    stderr_chunks = []

    def drain_stderr():
        try:
            for chunk in iter(lambda: proc.stderr.read(4096), ""):
                stderr_chunks.append(chunk)
        except OSError:
            pass

    import threading
    reader = threading.Thread(target=drain_stderr, daemon=True)
    reader.start()
    last_pct = start_pct
    deadline = time.monotonic() + timeout
    try:
        for line in proc.stdout:
            if time.monotonic() > deadline:
                proc.kill()
                raise subprocess.TimeoutExpired(progress_cmd, timeout)
            if line.startswith("frame="):
                raw = line.split("=", 1)[1].strip()
                if raw.isdigit() and total_frames > 0:
                    encoded = min(total_frames, int(raw))
                    pct = min(end_pct, start_pct + int((end_pct - start_pct) * encoded / total_frames))
                    if pct > last_pct:
                        last_pct = pct
                        _emit_render_progress(pct, encoded, total_frames)
        remaining = max(1.0, deadline - time.monotonic())
        code = proc.wait(timeout=remaining)
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise
    finally:
        reader.join(timeout=5)
        for stream in (proc.stdout, proc.stderr):
            if stream and not stream.closed:
                stream.close()
    stderr = "".join(stderr_chunks)
    return code, stderr


def _verify_muxed_streams(dest, expected_frames, expected_duration):
    """Verify exact frame count and audio/video stream durations after FFmpeg composition."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFprobe not found for hybrid output verification")
    verified = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries",
         "stream=codec_type,nb_frames,duration", "-of", "json", str(dest)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if verified.returncode:
        raise RuntimeError("FFprobe could not verify hybrid output: " + verified.stderr[-1000:])
    try:
        streams = json.loads(verified.stdout)["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video")
        narration = next(s for s in streams if s.get("codec_type") == "audio")
        frame_count = int(video["nb_frames"])
        video_seconds = float(video["duration"])
        audio_seconds = float(narration["duration"])
    except (ValueError, KeyError, StopIteration, TypeError) as exc:
        raise RuntimeError("Invalid hybrid output stream metadata") from exc
    if (frame_count != expected_frames or
            abs(video_seconds - expected_duration) > 0.10 or
            abs(audio_seconds - expected_duration) > 0.15):
        raise RuntimeError(
            "Hybrid output truncated: "
            f"frames={frame_count}/{expected_frames}, "
            f"video={video_seconds:.3f}s, audio={audio_seconds:.3f}s, "
            f"expected={expected_duration:.3f}s"
        )


def _encode_ffmpeg(ctx, concat_file, props, dest, use_gpu, *, progress_range=None):
    audio_name = props.get("audio")
    if not isinstance(audio_name, str) or not audio_name:
        raise ValueError("No processed narration audio")
    root = Path(ctx["root"])
    audio = (root / "public" / audio_name).resolve()
    public = (root / "public").resolve()
    if not audio.is_file() or not audio.is_relative_to(public):
        raise ValueError("Unsafe or missing math narration path")
    offset = int(props.get("audioStartFrame", 0))
    if offset < 0:
        raise ValueError("Invalid narration offset")
    duration = props["durationInFrames"] / FPS
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg not found")
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
    ]
    if offset:
        command += ["-itsoffset", "%.9f" % (offset / FPS)]
    command += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                "-r", str(FPS), "-fps_mode", "cfr",
                "-frames:v", str(props["durationInFrames"]),
                "-pix_fmt", "yuv420p", "-vf", "format=yuv420p",
                "-af", "aresample=async=1:first_pts=0,apad,atrim=duration=%.9f" % duration]
    if use_gpu:
        command += ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "20", "-b:v", "0", "-maxrate", "16M", "-preset", "p4"]
    else:
        command += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
    command += ["-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(dest)]
    if progress_range is not None:
        code, stderr = _run_ffmpeg_with_progress(
            command, root, props["durationInFrames"], progress_range[0], progress_range[1], timeout=3600
        )
    else:
        done = subprocess.run(
            command, cwd=root, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=3600,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        code, stderr = done.returncode, done.stderr
    if code:
        raise RuntimeError("FFmpeg hybrid encoding failed: " + stderr[-2500:])
    if not dest.is_file() or dest.stat().st_size < 2048:
        raise RuntimeError("FFmpeg hybrid video is empty")
    _verify_muxed_streams(dest, props["durationInFrames"], duration)
    return stderr


def _render_batched_frames(run_remotion, cli, props_file, folder, frames, browser_args, concurrency, total, *, end_pct=60, graphics=None):
    """Render selected Remotion frames in CLI-safe chunks with live progress updates."""
    frame_pattern = re.compile(r"\bRendered\s+(\d+)\s*/\s*(\d+)\b")
    from studio.gpu import graphics_backend
    from .rendering import _render_graphics_batch, _clear_frame_batch
    graphics = graphics if graphics is not None else {}
    backend = graphics.get('chromium_gl_requested') or graphics_backend()
    graphics['chromium_gl_requested'] = backend
    chunk_size = 400
    logs = []
    completed_before = 0
    last_pct = -1
    for start in range(0, len(frames), chunk_size):
        batch = frames[start:start + chunk_size]
        cmd = [cli, "render", "src/index.ts", "FinanceVideo", folder,
               "--props", str(props_file), "--frames=" + ",".join(map(str, batch)),
               "--sequence", "--image-format=png",
               "--image-sequence-pattern=frame_[frame].[ext]",
               "--concurrency=" + str(int(concurrency)), "--log=verbose", *browser_args]
        def on_line(line, base=completed_before):
            nonlocal last_pct
            match = frame_pattern.search(line)
            if not match:
                return
            rendered = base + int(match.group(1))
            pct = min(end_pct, int(end_pct * rendered / max(1, len(frames))))
            if pct > last_pct:
                last_pct = pct
                _emit_render_progress(pct, min(total, int(total * pct / 100)), total)

        log, backend = _render_graphics_batch(
            run_remotion, cmd, backend, cleanup=lambda: _clear_frame_batch(folder, batch),
            timeout=7200, on_line=on_line,
        )
        logs.append(log)
        completed_before += len(batch)
    graphics['chromium_gl'] = backend
    graphics['graphics_fallback'] = backend != graphics['chromium_gl_requested']
    return "\n".join(logs)


def render_hybrid_math(ctx, cli, props_file, output, browser_args, concurrency):
    """Render only event frames, then encode an exact-length 30fps MP4.

    Any rendering/encoder failure propagates for the standard Remotion fallback.
    Intermediate source PNGs are always removed (final MP4 is not removed).
    """
    from .rendering import _run_remotion
    from studio.gpu import detect, Monitor, graphics_backend
    started = time.monotonic()
    props = read_json(props_file)
    frames = changing_frames(props)
    total = props["durationInFrames"]
    if len(frames) >= math.ceil(total * 0.75):
        raise ValueError("Too many changing frames for hybrid rendering")
    folder = Path(ctx["job"]) / "math-hybrid-frames"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    concat_file = Path(ctx["job"]) / "math-hybrid.ffconcat"
    log = ""
    use_gpu = os.getenv("FINANCE_GPU_MODE", "Auto") != "CPU Only" and detect().get("available", False)
    graphics = {'chromium_gl_requested': graphics_backend(use_gpu)}
    try:
        print("MATH_HYBRID_SAMPLE " + json.dumps({
            "selected": len(frames), "total": total,
            "skipped_browser_frames": total - len(frames),
        }), flush=True)
        # Remotion renders no encoded audio/video at this stage: only screenshots.
        with Monitor() as monitor:
            log = _render_batched_frames(
                lambda cmd, **kw: _run_remotion(cmd, ctx["root"], **kw),
                cli, props_file, folder, frames, browser_args, concurrency, total, end_pct=65, graphics=graphics,
            )
            paths = _frame_map(folder, frames)
            _concat_manifest(concat_file, paths, frames, total)
            try:
                encode_log = _encode_ffmpeg(ctx, concat_file, props, output, use_gpu, progress_range=(65, 99))
            except RuntimeError:
                if not use_gpu:
                    raise
                print("MATH_HYBRID_GPU_FALLBACK CPU encoding", flush=True)
                output.unlink(missing_ok=True)
                encode_log = _encode_ffmpeg(ctx, concat_file, props, output, False, progress_range=(65, 99))
                use_gpu = False
        report = monitor.report()
        report.update({
            **graphics, "mode": "math_hybrid", "render_concurrency": int(concurrency),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "selected_frames": len(frames), "source_frames": total,
            "skipped_browser_frames": total - len(frames),
            "encoder_confirmed": use_gpu, "output_bytes": output.stat().st_size,
            "status": "NVIDIA H.264 编码已确认" if use_gpu else "CPU H.264 编码",
        })
        write_json(Path(ctx["job"]) / "render-diagnostics.json", report)
        (Path(ctx["job"]) / "render-encoder.log").write_text(
            "Hybrid screenshot render:\n" + log[-16000:] +
            "\nFFmpeg:\n" + encode_log[-16000:], encoding="utf-8")
        print("GPU_RENDER_STATUS " + report["status"], flush=True)
        _emit_render_progress(100, total, total)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        concat_file.unlink(missing_ok=True)
