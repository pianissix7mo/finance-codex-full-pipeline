"""Style 3 FFmpeg Direct & Mixed Hybrid renderer for MP4 and image+MP4 slides.

Skips full-frame Chromium rendering for Style 3 slideshows that contain MP4
video clips (all-MP4 or mixed image+MP4). Chromium renders only the minimal
set of unique transparent caption PNGs (via Remotion captionOnly=True);
FFmpeg reads source MP4 clips directly (with original audio discarded, cover
framing, trimming from frame 0, and exact last-frame freeze without looping or
speed changes), preserves fractional-pixel 1.00x-1.06x zoom on still images,
overlays the exact Remotion subtitle pixels, and encodes once with h264_nvenc
(falling back cleanly to libx264).

Long videos with many media inputs automatically switch to bounded chunked
single-encode + stream-copy concat so FFmpeg never opens an unbounded number
of decoders simultaneously and never double-encodes video frames.

On any unsupported input or runtime failure, all partial/temporary artifacts
are removed and rendering.py falls back safely to full Remotion.
"""
import json
import math
import os
import re
import queue
import threading
import shutil
import subprocess
import time
from pathlib import Path

from PIL import Image

from .io import read_json, write_json
from .math_hybrid import (
    _emit_render_progress,
    _frame_map,
    _render_batched_frames,
    caption_visible,
    split_caption,
)
from .style3_hybrid import _media_file, _scene_zoom_filter

FPS = 30
WIDTH, HEIGHT = 1920, 1080
VIDEO_EXTENSIONS = (".mp4",)
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")

# Resource caps to prevent unbounded simultaneous MP4 decoders in one pass.
MAX_SINGLE_PASS_VIDEOS = 1
MAX_SINGLE_PASS_SCENES = 1
CHUNK_MAX_VIDEOS = 1
CHUNK_MAX_SCENES = 1
VIDEO_DECODER_THREADS = 2
MP4_TIMESCALE = 15360  # 30 * 512: exact integer ticks per 30fps frame.
CAPTION_BBOX_PAD = 4


def _env_positive_int(name, default):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return value if value >= 1 else default
    except ValueError:
        return default


def classify_style3_props(props):
    """Validate hook-free Style 3 props and return 'image_only', 'direct', or 'mixed'."""
    if not isinstance(props, dict):
        raise ValueError("Invalid Style 3 props object")
    if props.get("visualTheme") != "style3" or props.get("mathMode") or props.get("hook"):
        raise ValueError("Not a hook-free Style 3 slideshow")
    if props.get("audioStartFrame", 0) != 0:
        raise ValueError("Unexpected non-zero audioStartFrame for Style 3")
    total = props.get("durationInFrames")
    scenes = props.get("scenes")
    captions = props.get("captions")
    if type(total) is not int or total < 1 or not isinstance(scenes, list) or not scenes:
        raise ValueError("Invalid slideshow duration or scenes")
    if not isinstance(captions, list):
        raise ValueError("Invalid slideshow captions")

    position = 0
    video_count = 0
    image_count = 0
    for scene in scenes:
        if not isinstance(scene, dict) or scene.get("layoutFamily") != "slideshow":
            raise ValueError("Non-slideshow scene requires full Remotion")
        media_type = scene.get("mediaType")
        if media_type not in ("image", "video"):
            raise ValueError(f"Unsupported Style 3 mediaType: {media_type!r}")
        start, length = scene.get("startFrame"), scene.get("durationInFrames")
        if type(start) is not int or type(length) is not int or start != position or length < 1:
            raise ValueError("Non-contiguous slideshow scenes")
        if media_type == "video":
            vf = scene.get("videoFrames")
            if vf is not None and (type(vf) is not int or vf < 1 or vf > length):
                raise ValueError("Invalid videoFrames on video scene")
            video_count += 1
        else:
            image_count += 1
        position += length

    if position != total:
        raise ValueError("Scene timeline does not match video duration")
    if video_count == 0:
        return "image_only"
    if image_count == 0:
        return "direct"
    return "mixed"


def caption_intervals(props):
    """Return contiguous [(start, end, visible_text), ...] covering [0, total)."""
    classify_style3_props(props)
    total = props["durationInFrames"]
    captions = props["captions"]
    prepared = []
    last_end = 0
    for cap in captions:
        if not isinstance(cap, dict):
            raise ValueError("Invalid caption entry")
        start, end, value = cap.get("startFrame"), cap.get("endFrame"), cap.get("text")
        if (type(start) is not int or type(end) is not int or not isinstance(value, str)
                or not 0 <= start < end <= total or start < last_end):
            raise ValueError("Invalid or overlapping caption timing")
        prepared.append((start, end, split_caption(value)))
        last_end = end

    if not prepared:
        return [(0, total, "")]

    intervals = []
    current_text = None
    interval_start = 0
    index = 0
    for frame in range(total):
        while index < len(prepared) and frame >= prepared[index][1]:
            index += 1
        visible = ""
        if index < len(prepared):
            start, end, chunks = prepared[index]
            if start <= frame < end:
                text = caption_visible({"startFrame": start, "endFrame": end}, frame, chunks)
                visible = text or ""
        if frame == 0:
            current_text = visible
            interval_start = 0
        elif visible != current_text:
            intervals.append((interval_start, frame, current_text))
            current_text = visible
            interval_start = frame
    intervals.append((interval_start, total, current_text))
    return intervals


def caption_sample_plan(intervals):
    """Deduplicate identical caption states (especially blank pauses) to minimize Chromium frames.

    Returns (sample_frames, text_to_frame, has_visible_captions).
    Every unique visible caption string is rendered once by Remotion; at most
    one blank frame is rendered when blank intervals exist alongside captions.
    If there are no visible captions at all, returns ([], {}, False).
    """
    has_visible = any(bool(text) for _, _, text in intervals)
    if not has_visible:
        return [], {}, False
    text_to_frame = {}
    sample_frames = []
    for start, _end, text in intervals:
        if text not in text_to_frame:
            text_to_frame[text] = start
            sample_frames.append(start)
    sample_frames.sort()
    return sample_frames, text_to_frame, True


def slice_caption_intervals(intervals, chunk_start, chunk_end):
    """Slice global caption intervals to chunk-local [0, chunk_end - chunk_start)."""
    if chunk_end <= chunk_start:
        raise ValueError("Invalid chunk frame range")
    sliced = []
    for start, end, text in intervals:
        if end <= chunk_start:
            continue
        if start >= chunk_end:
            break
        local_start = max(start, chunk_start) - chunk_start
        local_end = min(end, chunk_end) - chunk_start
        if local_end > local_start:
            if sliced and sliced[-1][2] == text and sliced[-1][1] == local_start:
                prev_start, _, _ = sliced[-1]
                sliced[-1] = (prev_start, local_end, text)
            else:
                sliced.append((local_start, local_end, text))
    return sliced


def _parse_sar(raw):
    if not raw or raw in ("0:1", "1:1", "N/A"):
        return (1, 1)
    match = re.fullmatch(r"(\d+):(\d+)", str(raw).strip())
    if not match:
        return (1, 1)
    num, den = int(match.group(1)), int(match.group(2))
    if num <= 0 or den <= 0:
        return (1, 1)
    return (num, den)


def _extract_rotation(stream):
    tags = stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(round(float(tags["rotate"]))) % 360
        except (TypeError, ValueError):
            pass
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return int(round(float(side["rotation"]))) % 360
            except (TypeError, ValueError):
                pass
    return 0


def _probe_video_stream(path):
    """Inspect a source MP4 video stream for framing, SAR, rotation, pix_fmt, and duration."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ValueError("FFprobe executable not found")
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    done = subprocess.run(
        [
            ffprobe, "-v", "error", "-select_streams", "v",
            "-show_entries",
            "stream=width,height,sample_aspect_ratio,pix_fmt,color_range,r_frame_rate,"
            "avg_frame_rate,duration,nb_frames,side_data_list:"
            "stream_tags=rotate:format=duration",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=90, creationflags=creationflags,
    )
    if done.returncode:
        raise ValueError("FFprobe failed on source video: " + done.stderr[-1000:])
    try:
        payload = json.loads(done.stdout)
    except ValueError as exc:
        raise ValueError("Invalid FFprobe JSON for source video") from exc
    streams = payload.get("streams") or []
    if len(streams) != 1:
        raise ValueError(f"Expected exactly one video stream in {Path(path).name}")
    stream = streams[0]
    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid video dimensions in {Path(path).name}")

    sar_num, sar_den = _parse_sar(stream.get("sample_aspect_ratio"))
    sar_square = (sar_num == sar_den)
    rotation = _extract_rotation(stream)
    pix_fmt = str(stream.get("pix_fmt") or "")
    color_range = str(stream.get("color_range") or "")

    durations = []
    for raw_dur in (stream.get("duration"), (payload.get("format") or {}).get("duration")):
        if raw_dur is None:
            continue
        try:
            val = float(raw_dur)
            if math.isfinite(val) and val > 0:
                durations.append(val)
        except (TypeError, ValueError):
            pass
    duration = min(durations) if durations else None
    if duration is not None and duration > 7200:
        raise ValueError(f"Video duration exceeds 2h limit: {Path(path).name}")

    needs_scale_crop = not (
        width == WIDTH
        and height == HEIGHT
        and sar_square
        and rotation == 0
        and pix_fmt == "yuv420p"
        and color_range != "pc"
    )
    return {
        "width": width,
        "height": height,
        "sar": f"{sar_num}:{sar_den}",
        "sar_normalize_needed": not sar_square,
        "rotation": rotation,
        "pix_fmt": pix_fmt,
        "color_range": color_range,
        "r_frame_rate": stream.get("r_frame_rate"),
        "avg_frame_rate": stream.get("avg_frame_rate"),
        "duration": duration,
        "needs_scale_crop": needs_scale_crop,
    }


def _resolve_scene_media(root, scene):
    """Resolve and validate a scene's image or MP4 file inside root/public."""
    name = scene.get("background")
    media_type = scene.get("mediaType")
    if media_type == "image":
        path = _media_file(root, name, audio=False)
        return {"media_type": "image", "path": path, "probe": None}
    if media_type != "video":
        raise ValueError(f"Unsupported scene mediaType: {media_type!r}")
    if not isinstance(name, str) or not name:
        raise ValueError("Missing video filename")
    base = (Path(root) / "public").resolve()
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise ValueError("Unsafe or missing video media: " + name)
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("Expected an MP4 video: " + name)
    probe = _probe_video_stream(path)
    return {"media_type": "video", "path": path, "probe": probe}


def _scene_video_filter(input_index, frames, probe=None, width=WIDTH, height=HEIGHT, output_label=None):
    """Build exact 30fps cover-framed, trimmed/last-frame-held video filter for one MP4 scene.

    - Resets non-zero start timestamps before CFR 30fps normalization.
    - Preserves original 1.0x speed (never slows down or loops).
    - Applies CSS object-fit:cover centered framing when source is not already
      1920x1080 square-pixel yuv420p with 0 rotation.
    - Holds the actual last decoded frame via tpad=stop_mode=clone when shorter
      than frames; trims cleanly from frame 0 when longer than frames.
    """
    if type(frames) is not int or frames < 1:
        raise ValueError("Invalid video scene duration")
    label = output_label or f"s{input_index}"
    steps = ["setpts=PTS-STARTPTS", f"fps={FPS}"]
    needs_scale = True if probe is None else bool(probe.get("needs_scale_crop", True))
    if needs_scale or (width, height) != (WIDTH, HEIGHT):
        if probe and probe.get("sar_normalize_needed"):
            steps.append("scale=trunc(iw*sar/2)*2:ih:flags=lanczos,setsar=1")
        steps.append(
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos"
        )
        steps.append(f"crop={width}:{height}")
    steps.extend([
        "setsar=1",
        "format=yuv420p",
        f"tpad=stop_mode=clone:stop={frames}",
        f"trim=end_frame={frames}",
        f"settb=1/{FPS}",
        "setpts=N",
    ])
    return f"[{input_index}:v]" + ",".join(steps) + f"[{label}]"


def _scene_filter(input_index, scene, media, *, width=WIDTH, height=HEIGHT, output_label=None):
    frames = scene["durationInFrames"]
    label = output_label or f"s{input_index}"
    if media["media_type"] == "video":
        return _scene_video_filter(
            input_index, frames, probe=media.get("probe"),
            width=width, height=height, output_label=label,
        )
    graph = _scene_zoom_filter(input_index, frames, width=width, height=height)
    default_tag = f"[s{input_index}]"
    if label != f"s{input_index}" and graph.endswith(default_tag):
        graph = graph[:-len(default_tag)] + f"[{label}]"
    return graph


def _validate_and_measure_caption_plates(paths, sample_frames, text_to_frame):
    """Verify Remotion transparent caption PNGs and compute tight even-aligned union bbox."""
    frame_to_text = {frame: text for text, frame in text_to_frame.items()}
    min_x, min_y = WIDTH, HEIGHT
    max_x, max_y = 0, 0
    found_pixels = False

    for frame in sample_frames:
        expected_text = frame_to_text[frame]
        with Image.open(paths[frame]) as img:
            if img.size != (WIDTH, HEIGHT) or img.mode != "RGBA":
                raise ValueError("Caption image must be transparent 1920x1080 RGBA")
            alpha = img.getchannel("A")
            amin, amax = alpha.getextrema()
            if amin != 0:
                raise ValueError("Caption background not transparent")
            if bool(expected_text) != (amax != 0):
                raise ValueError("Caption visibility differs from Remotion")
            if amax != 0:
                bbox = alpha.getbbox()
                if bbox:
                    found_pixels = True
                    min_x = min(min_x, bbox[0])
                    min_y = min(min_y, bbox[1])
                    max_x = max(max_x, bbox[2])
                    max_y = max(max_y, bbox[3])

    if not found_pixels:
        return None

    x0 = max(0, (min_x - CAPTION_BBOX_PAD) & ~1)
    y0 = max(0, (min_y - CAPTION_BBOX_PAD) & ~1)
    x1 = min(WIDTH, ((max_x + CAPTION_BBOX_PAD) + 1) & ~1)
    y1 = min(HEIGHT, ((max_y + CAPTION_BBOX_PAD) + 1) & ~1)
    w = max(2, x1 - x0)
    h = max(2, y1 - y0)
    if x0 + w > WIDTH:
        x0 = max(0, (WIDTH - w) & ~1)
    if y0 + h > HEIGHT:
        y0 = max(0, (HEIGHT - h) & ~1)
    return (x0, y0, w, h)


def _ffconcat_quote(path, relative_to_dir=None):
    """Format a safe ffconcat entry; prefer pure relative filename when in same directory."""
    resolved = Path(path).resolve()
    if relative_to_dir is not None:
        base = Path(relative_to_dir).resolve()
        if resolved.parent == base:
            return resolved.name.replace("'", "'\\''")
    return resolved.as_posix().replace("'", "'\\''")


def _write_caption_concat(concat_path, intervals, text_to_frame, paths):
    """Write ffconcat manifest for caption intervals using deduplicated Remotion PNGs."""
    if not intervals:
        raise ValueError("Caption intervals cannot be empty")
    concat_path = Path(concat_path)
    lines = ["ffconcat version 1.0"]
    last_entry = None
    for start, end, text in intervals:
        if end <= start:
            raise ValueError("Non-positive caption interval")
        frame_num = text_to_frame[text]
        entry = _ffconcat_quote(paths[frame_num], relative_to_dir=concat_path.parent)
        lines.append(f"file '{entry}'")
        lines.append(f"option framerate {FPS}")
        lines.append("duration %.9f" % ((end - start) / FPS))
        last_entry = entry
    lines.append(f"file '{last_entry}'")
    lines.append(f"option framerate {FPS}")
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _plan_chunks(scenes, media_items, *, max_single_videos=None, max_single_scenes=None,
                 chunk_max_videos=None, chunk_max_scenes=None):
    """Return list of [(scene, media), ...] batches; single batch when within resource caps."""
    max_sv = max_single_videos or _env_positive_int(
        "FINANCE_STYLE3_DIRECT_MAX_SINGLE_PASS_VIDEOS", MAX_SINGLE_PASS_VIDEOS
    )
    max_ss = max_single_scenes or _env_positive_int(
        "FINANCE_STYLE3_DIRECT_MAX_SINGLE_PASS_SCENES", MAX_SINGLE_PASS_SCENES
    )
    c_max_v = chunk_max_videos or _env_positive_int(
        "FINANCE_STYLE3_DIRECT_CHUNK_MAX_VIDEOS", CHUNK_MAX_VIDEOS
    )
    c_max_s = chunk_max_scenes or _env_positive_int(
        "FINANCE_STYLE3_DIRECT_CHUNK_MAX_SCENES", CHUNK_MAX_SCENES
    )

    pairs = list(zip(scenes, media_items))
    video_total = sum(1 for _, m in pairs if m["media_type"] == "video")
    if video_total <= max_sv and len(pairs) <= max_ss:
        return [pairs]

    chunks = []
    current = []
    current_videos = 0
    for item in pairs:
        is_video = 1 if item[1]["media_type"] == "video" else 0
        if current and (len(current) >= c_max_s or current_videos + is_video > c_max_v):
            chunks.append(current)
            current = []
            current_videos = 0
        current.append(item)
        current_videos += is_video
    if current:
        chunks.append(current)
    return chunks


def _video_encoder_args(use_gpu, *, chunked=False):
    if use_gpu:
        args = [
            "-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "20",
            "-b:v", "0", "-maxrate", "16M", "-preset", "p4",
        ]
    else:
        args = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
    if chunked:
        # Disable B-frame reordering in multi-chunk mode so PTS == DTS with zero
        # MP4 edit lists, guaranteeing frame-exact stream-copy concatenation.
        args.extend(["-bf", "0"])
    return args


def _build_scene_inputs_and_filters(pairs, *, caption_concat=None, crop_box=None,
                                    audio_path=None):
    """Build FFmpeg -i arguments, filtergraph lines, and mapped audio input index."""
    input_args = []
    filters = []
    count = len(pairs)
    single_scene = (count == 1)

    for idx, (scene, media) in enumerate(pairs):
        if media["media_type"] == "video":
            input_args.extend(["-an", "-sn", "-dn", "-threads", str(VIDEO_DECODER_THREADS)])
            probe = media.get("probe") or {}
            needed_sec = scene["durationInFrames"] / FPS
            src_dur = probe.get("duration")
            if isinstance(src_dur, (int, float)) and src_dur > needed_sec + 3.0:
                input_args.extend(["-t", f"{needed_sec + 2.0:.6f}"])
            input_args.extend(["-i", str(media["path"])])
        else:
            input_args.extend(["-i", str(media["path"])])
        label = "background" if single_scene else f"s{idx}"
        filters.append(_scene_filter(idx, scene, media, output_label=label))

    if not single_scene:
        filters.append(
            "".join(f"[s{i}]" for i in range(count))
            + f"concat=n={count}:v=1:a=0[background]"
        )

    next_idx = count
    if caption_concat is not None and crop_box is not None:
        input_args.extend(["-f", "concat", "-safe", "0", "-i", str(caption_concat)])
        cx, cy, cw, ch = crop_box
        if (cx, cy, cw, ch) == (0, 0, WIDTH, HEIGHT):
            filters.append(f"[{next_idx}:v]format=rgba,fps={FPS}[caption]")
        else:
            filters.append(
                f"[{next_idx}:v]format=rgba,crop={cw}:{ch}:{cx}:{cy},fps={FPS}[caption]"
            )
        filters.append(
            f"[background][caption]overlay={cx}:{cy}:format=auto:"
            "eof_action=repeat:shortest=0,format=yuv420p[out]"
        )
        next_idx += 1
    else:
        filters.append("[background]format=yuv420p[out]")

    audio_idx = None
    if audio_path is not None:
        input_args.extend(["-i", str(audio_path)])
        audio_idx = next_idx

    return input_args, filters, audio_idx


def _probe_video_frame_count(dest):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFprobe not found for output verification")
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    done = subprocess.run(
        [
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-count_frames", "-show_entries", "stream=nb_read_frames",
            "-of", "json", str(dest),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, creationflags=creationflags,
    )
    if done.returncode:
        raise RuntimeError("FFprobe frame count failed: " + done.stderr[-1000:])
    streams = json.loads(done.stdout).get("streams") or []
    return int(streams[0]["nb_read_frames"])


def _verify_direct_output(dest, expected_frames, expected_duration, *, video_only=False):
    """Verify codec, geometry, pixel format, exact frame count, and stream durations."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFprobe not found for Style 3 direct output verification")
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    verified = subprocess.run(
        [
            ffprobe, "-v", "error", "-show_entries",
            "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,nb_frames,duration:"
            "format=duration",
            "-of", "json", str(dest),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=90, creationflags=creationflags,
    )
    if verified.returncode:
        raise RuntimeError("FFprobe could not verify Style 3 output: " + verified.stderr[-1000:])
    try:
        payload = json.loads(verified.stdout)
        streams = payload["streams"]
        videos = [s for s in streams if s.get("codec_type") == "video"]
        audios = [s for s in streams if s.get("codec_type") == "audio"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Invalid FFprobe metadata for Style 3 output") from exc

    if len(videos) != 1:
        raise RuntimeError(f"Expected 1 video stream, found {len(videos)}")
    if video_only:
        if audios:
            raise RuntimeError(f"Video-only chunk unexpectedly contains {len(audios)} audio stream(s)")
    elif len(audios) != 1:
        raise RuntimeError(f"Expected exactly 1 audio stream, found {len(audios)}")

    video = videos[0]
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    pix_fmt = str(video.get("pix_fmt") or "")
    codec_name = str(video.get("codec_name") or "")
    if (width, height) != (WIDTH, HEIGHT):
        raise RuntimeError(f"Unexpected output resolution: {width}x{height}")
    if pix_fmt != "yuv420p":
        raise RuntimeError(f"Unexpected output pixel format: {pix_fmt}")
    if codec_name != "h264":
        raise RuntimeError(f"Unexpected output video codec: {codec_name}")
    if video.get("r_frame_rate") != f"{FPS}/1":
        raise RuntimeError(f"Unexpected output frame rate: {video.get('r_frame_rate')}")

    raw_frames = video.get("nb_frames")
    if raw_frames is not None and str(raw_frames).isdigit():
        frame_count = int(raw_frames)
    else:
        frame_count = _probe_video_frame_count(dest)
    video_seconds = float(video.get("duration") or payload.get("format", {}).get("duration") or 0.0)
    if frame_count != expected_frames or abs(video_seconds - expected_duration) > 0.10:
        raise RuntimeError(
            "Style 3 direct output video mismatch: "
            f"frames={frame_count}/{expected_frames}, "
            f"video={video_seconds:.3f}s, expected={expected_duration:.3f}s"
        )

    result = {
        "codec_name": codec_name,
        "width": width,
        "height": height,
        "pix_fmt": pix_fmt,
        "r_frame_rate": video.get("r_frame_rate"),
        "nb_frames": frame_count,
        "video_duration": round(video_seconds, 4),
    }
    if not video_only:
        audio = audios[0]
        if audio.get("codec_name") != "aac":
            raise RuntimeError(f"Unexpected output audio codec: {audio.get('codec_name')}")
        audio_seconds = float(audio.get("duration") or 0.0)
        if abs(audio_seconds - expected_duration) > 0.15:
            raise RuntimeError(
                "Style 3 direct output audio mismatch: "
                f"audio={audio_seconds:.3f}s, expected={expected_duration:.3f}s"
            )
        result["audio_codec"] = audio.get("codec_name")
        result["audio_duration"] = round(audio_seconds, 4)
        result["audio_streams"] = len(audios)
    return result


def _run_ffmpeg_cmd(cmd, cwd, total_frames, progress_range, timeout=7200, *,
                    frame_offset=0, display_total=None):
    """Monitor real frame advancement even when FFmpeg stops writing stdout."""
    stall_limit = _env_positive_int("FINANCE_STYLE3_DIRECT_STALL_SECONDS", 90)
    command = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", bufsize=1, creationflags=creationflags)
    messages = queue.Queue()
    stderr = []

    def read_progress():
        try:
            for line in proc.stdout:
                messages.put(line)
        finally:
            messages.put(None)

    def read_errors():
        for line in proc.stderr:
            stderr.append(line)
            if len(stderr) > 2000:
                del stderr[:1000]

    readers = [threading.Thread(target=fn, daemon=True) for fn in (read_progress, read_errors)]
    for reader in readers:
        reader.start()
    started = last_advance = time.monotonic()
    last_frame = 0
    last_pct = -1
    stdout_done = False
    display_total = display_total or total_frames
    try:
        while True:
            now = time.monotonic()
            if now - started >= timeout or now - last_advance >= stall_limit:
                reason = "hard timeout" if now - started >= timeout else "no frame advancement"
                raise RuntimeError(f"FFmpeg {reason} at frame {last_frame}/{total_frames} "
                                   f"(stall limit {stall_limit}s)")
            if stdout_done and proc.poll() is not None:
                break
            try:
                line = messages.get(timeout=0.25)
            except queue.Empty:
                continue
            if line is None:
                stdout_done = True
                continue
            if not line.startswith("frame="):
                continue
            raw = line.split("=", 1)[1].strip()
            if not raw.isdigit():
                continue
            frame = min(total_frames, int(raw))
            if frame > last_frame:
                last_frame = frame
                last_advance = time.monotonic()
            if progress_range is not None and total_frames > 0:
                lo, hi = progress_range
                pct = min(hi, lo + int((hi - lo) * last_frame / total_frames))
                if pct > last_pct:
                    last_pct = pct
                    _emit_render_progress(pct, min(display_total, frame_offset + last_frame), display_total)
        return proc.returncode, "".join(stderr)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for reader in readers:
            reader.join(timeout=5)
        for stream in (proc.stdout, proc.stderr):
            stream.close()

def _encode_single_pass(root, work_dir, pairs, audio_path, caption_concat, crop_box,
                        total_frames, partial_dest, use_gpu, *, progress_range=None):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg executable not found")
    input_args, filters, audio_idx = _build_scene_inputs_and_filters(
        pairs, caption_concat=caption_concat, crop_box=crop_box, audio_path=audio_path,
    )
    filter_file = work_dir / "style3-direct-filters.txt"
    filter_file.write_text(";\n".join(filters) + "\n", encoding="utf-8")
    duration = total_frames / FPS
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y",
        *input_args,
        "-filter_complex_threads", "2", "-filter_complex_script", str(filter_file),
        "-map", "[out]", "-map", f"{audio_idx}:a:0",
        "-r", str(FPS), "-fps_mode", "cfr",
        "-frames:v", str(total_frames),
        "-pix_fmt", "yuv420p",
        "-af", "aresample=async=1:first_pts=0,apad,atrim=duration=%.9f" % duration,
        *_video_encoder_args(use_gpu, chunked=False),
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(partial_dest),
    ]
    code, stderr = _run_ffmpeg_cmd(cmd, root, total_frames, progress_range, timeout=7200)
    if code:
        raise RuntimeError("FFmpeg direct composition error: " + stderr[-3000:])
    if not partial_dest.is_file() or partial_dest.stat().st_size < 2048:
        raise RuntimeError("FFmpeg direct composition produced empty output")
    return stderr


def _encode_chunked(root, work_dir, chunks, intervals, text_to_frame, caption_paths,
                    crop_box, audio_path, total_frames, partial_dest, use_gpu, *,
                    progress_range=None):
    """Encode bounded scene chunks once with target codec, then stream-copy concat + audio."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg executable not found")

    chunk_dir = work_dir / "chunks"
    if chunk_dir.exists():
        shutil.rmtree(chunk_dir)
    chunk_dir.mkdir(parents=True)

    logs = []
    chunk_files = []
    start_pct, end_pct = progress_range if progress_range is not None else (0, 0)
    encode_end_pct = max(start_pct, end_pct - 2) if progress_range is not None else 0
    done_frames = 0

    for chunk_idx, pairs in enumerate(chunks):
        chunk_start = pairs[0][0]["startFrame"]
        chunk_frames = sum(scene["durationInFrames"] for scene, _ in pairs)
        chunk_end = chunk_start + chunk_frames
        chunk_cap_concat = None
        if crop_box is not None and caption_paths:
            local_intervals = slice_caption_intervals(intervals, chunk_start, chunk_end)
            if any(bool(text) for _, _, text in local_intervals):
                chunk_cap_concat = chunk_dir / f"caption_{chunk_idx:04d}.ffconcat"
                _write_caption_concat(chunk_cap_concat, local_intervals, text_to_frame, caption_paths)

        input_args, filters, _ = _build_scene_inputs_and_filters(
            pairs, caption_concat=chunk_cap_concat, crop_box=crop_box if chunk_cap_concat else None,
            audio_path=None,
        )
        filter_file = chunk_dir / f"filters_{chunk_idx:04d}.txt"
        filter_file.write_text(";\n".join(filters) + "\n", encoding="utf-8")
        chunk_out = chunk_dir / f"chunk_{chunk_idx:04d}.mp4"
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y",
            *input_args,
            "-filter_complex_threads", "2", "-filter_complex_script", str(filter_file),
            "-map", "[out]", "-an",
            "-r", str(FPS), "-fps_mode", "cfr",
            "-video_track_timescale", str(MP4_TIMESCALE),
            "-frames:v", str(chunk_frames),
            "-pix_fmt", "yuv420p",
            *_video_encoder_args(use_gpu, chunked=True),
            str(chunk_out),
        ]
        chunk_range = None
        if progress_range is not None and total_frames > 0:
            p0 = start_pct + int((encode_end_pct - start_pct) * done_frames / total_frames)
            p1 = start_pct + int((encode_end_pct - start_pct) * (done_frames + chunk_frames) / total_frames)
            chunk_range = (p0, max(p0, p1))
        print(f"STYLE3_DIRECT_CHUNK_START {chunk_idx + 1}/{len(chunks)} "
              f"frames={chunk_frames} encoder={'h264_nvenc' if use_gpu else 'libx264'}", flush=True)
        code, stderr = _run_ffmpeg_cmd(cmd, root, chunk_frames, chunk_range, timeout=7200,
                                       frame_offset=done_frames, display_total=total_frames)
        if code:
            raise RuntimeError(f"FFmpeg direct chunk {chunk_idx} error: " + stderr[-3000:])
        if not chunk_out.is_file() or chunk_out.stat().st_size < 1024:
            raise RuntimeError(f"FFmpeg direct chunk {chunk_idx} produced empty output")
        _verify_direct_output(chunk_out, chunk_frames, chunk_frames / FPS, video_only=True)
        logs.append(f"[chunk {chunk_idx}: {chunk_frames} frames]\n{stderr}")
        chunk_files.append(chunk_out)
        done_frames += chunk_frames
        print(f"STYLE3_DIRECT_CHUNK_OK {chunk_idx + 1}/{len(chunks)} frames={done_frames}/{total_frames}", flush=True)

    chunks_concat = chunk_dir / "chunks.ffconcat"
    concat_lines = ["ffconcat version 1.0"]
    for cf in chunk_files:
        concat_lines.append(f"file '{_ffconcat_quote(cf, relative_to_dir=chunk_dir)}'")
    chunks_concat.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    duration = total_frames / FPS
    mux_cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y",
        "-f", "concat", "-safe", "0", "-i", str(chunks_concat),
        "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy",
        "-video_track_timescale", str(MP4_TIMESCALE),
        "-af", "aresample=async=1:first_pts=0,apad,atrim=duration=%.9f" % duration,
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(partial_dest),
    ]
    mux_range = (encode_end_pct, end_pct) if progress_range is not None else None
    print("STYLE3_DIRECT_MUX_START", flush=True)
    code, mux_stderr = _run_ffmpeg_cmd(mux_cmd, root, total_frames, mux_range, timeout=3600,
                                       frame_offset=total_frames, display_total=total_frames)
    if code:
        raise RuntimeError("FFmpeg direct chunk concat/mux error: " + mux_stderr[-3000:])
    if not partial_dest.is_file() or partial_dest.stat().st_size < 2048:
        raise RuntimeError("FFmpeg direct chunk concat/mux produced empty output")
    logs.append("[chunk concat+mux]\n" + mux_stderr)
    return "\n".join(logs)


def render_direct_style3(ctx, cli, props_file, output, browser_args, concurrency):
    """Render all-MP4 or mixed image+MP4 Style 3 videos via FFmpeg + Remotion caption PNGs."""
    from .rendering import _run_remotion
    from studio.gpu import Monitor, detect, graphics_backend

    started = time.monotonic()
    t_prep_start = started
    root = Path(ctx["root"])
    job = Path(ctx["job"])
    output = Path(output)
    props = read_json(props_file)
    route = classify_style3_props(props)
    if route == "image_only":
        raise ValueError("Pure-image Style 3 belongs to style3_hybrid")

    render_mode = "style3_direct" if route == "direct" else "style3_mixed_hybrid"
    total = props["durationInFrames"]
    duration = total / FPS
    scenes = props["scenes"]

    intervals = caption_intervals(props)
    sample_frames, text_to_frame, has_visible_captions = caption_sample_plan(intervals)
    if total >= 30 and len(sample_frames) >= math.ceil(total * 0.75):
        raise ValueError("Too many changing caption frames for Style 3 direct")

    audio_path = _media_file(root, props.get("audio"), audio=True)
    media_items = [_resolve_scene_media(root, scene) for scene in scenes]
    video_count = sum(1 for m in media_items if m["media_type"] == "video")
    image_count = len(media_items) - video_count
    chunks = _plan_chunks(scenes, media_items)
    strategy = "single_pass" if len(chunks) == 1 else "chunked_single_encode_concat"
    prepare_seconds = round(time.monotonic() - t_prep_start, 3)

    work_dir = job / "style3-direct-work"
    partial_output = output.with_name(output.stem + ".partial.mp4")
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    partial_output.unlink(missing_ok=True)

    caption_folder = work_dir / "caption-frames"
    caption_folder.mkdir(parents=True)
    cap_props = work_dir / "style3-caption-props.json"
    cap_concat = caption_folder / "style3-caption.ffconcat"

    gpu_requested = (
        os.getenv("FINANCE_GPU_MODE", "Auto") != "CPU Only"
        and detect().get("available", False)
    )
    gpu = gpu_requested
    graphics = {"chromium_gl_requested": graphics_backend(gpu) if has_visible_captions else "none"}
    fallback_msg = None
    gpu_fallback_reason = None
    render_log = ""
    encode_log = ""
    caption_render_seconds = 0.0
    ffmpeg_compose_seconds = 0.0
    verify_seconds = 0.0
    crop_box = None

    try:
        print("STYLE3_DIRECT_SAMPLE " + json.dumps({
            "mode": render_mode,
            "strategy": strategy,
            "video_scenes": video_count,
            "image_scenes": image_count,
            "chunks": len(chunks),
            "caption_frames": len(sample_frames),
            "caption_intervals": len(intervals),
            "source_frames": total,
            "browser_frames_skipped": total - len(sample_frames),
        }), flush=True)

        with Monitor() as monitor:
            caption_paths = {}
            if has_visible_captions:
                write_json(cap_props, dict(props, captionOnly=True), compact=True)
                t_cap = time.monotonic()
                render_log = _render_batched_frames(
                    lambda cmd, **kw: _run_remotion(cmd, ctx["root"], **kw),
                    cli, cap_props, caption_folder, sample_frames,
                    browser_args, concurrency, total, end_pct=25, graphics=graphics,
                )
                caption_paths = _frame_map(caption_folder, sample_frames)
                crop_box = _validate_and_measure_caption_plates(
                    caption_paths, sample_frames, text_to_frame
                )
                if crop_box is not None and len(chunks) == 1:
                    _write_caption_concat(cap_concat, intervals, text_to_frame, caption_paths)
                caption_render_seconds = round(time.monotonic() - t_cap, 3)
            else:
                graphics["chromium_gl"] = "none"
                graphics["graphics_fallback"] = False

            ffmpeg_progress = (25, 99) if has_visible_captions else (0, 99)
            verification = None
            for attempt in range(2):
                partial_output.unlink(missing_ok=True)
                t_ff = time.monotonic()
                try:
                    if len(chunks) == 1:
                        encode_log = _encode_single_pass(
                            root, work_dir, chunks[0], audio_path,
                            cap_concat if (crop_box is not None) else None,
                            crop_box, total, partial_output, gpu,
                            progress_range=ffmpeg_progress,
                        )
                    else:
                        encode_log = _encode_chunked(
                            root, work_dir, chunks, intervals, text_to_frame,
                            caption_paths, crop_box, audio_path, total,
                            partial_output, gpu, progress_range=ffmpeg_progress,
                        )
                    ffmpeg_compose_seconds = round(time.monotonic() - t_ff, 3)
                    t_ver = time.monotonic()
                    verification = _verify_direct_output(
                        partial_output, total, duration, video_only=False
                    )
                    verify_seconds = round(time.monotonic() - t_ver, 3)
                    os.replace(partial_output, output)
                    break
                except RuntimeError as exc:
                    if not gpu or attempt > 0:
                        raise
                    gpu_fallback_reason = str(exc)[-1500:]
                    fallback_msg = "NVIDIA 编码失败，安全回退 CPU (libx264)"
                    print("STYLE3_DIRECT_GPU_FALLBACK CPU encoding: " + gpu_fallback_reason, flush=True)
                    partial_output.unlink(missing_ok=True)
                    gpu = False

        report = monitor.report()
        status = (
            "NVIDIA H.264 编码已确认" if gpu
            else ("GPU 编码失败，安全回退 CPU H.264 编码" if fallback_msg else "CPU H.264 编码")
        )
        report.update({
            **graphics,
            "mode": render_mode,
            "render_path": render_mode,
            "execution_strategy": strategy,
            "stream_copy_source_video": False,
            "chunk_count": len(chunks),
            "media_breakdown": {
                "video_scenes": video_count,
                "image_scenes": image_count,
                "total_scenes": len(scenes),
            },
            "render_concurrency": int(concurrency),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "stage_timings": {
                "prepare_seconds": prepare_seconds,
                "caption_render_seconds": caption_render_seconds,
                "ffmpeg_compose_seconds": ffmpeg_compose_seconds,
                "verify_seconds": verify_seconds,
            },
            "caption_frames": len(sample_frames),
            "caption_intervals": len(intervals),
            "caption_crop_box": list(crop_box) if crop_box is not None else None,
            "source_frames": total,
            "output_frames": verification["nb_frames"],
            "browser_frames_skipped": total - len(sample_frames),
            "encoder_requested": "h264_nvenc" if gpu_requested else "libx264",
            "encoder_used": "h264_nvenc" if gpu else "libx264",
            "encoder_confirmed": bool(gpu),
            "fallback": fallback_msg,
            "gpu_fallback_reason": gpu_fallback_reason,
            "output_bytes": output.stat().st_size,
            "verified_media": verification,
            "status": status,
        })
        write_json(job / "render-diagnostics.json", report)
        header = (
            f"render_path={render_mode} strategy={strategy} chunks={len(chunks)} "
            f"encoder_requested={'h264_nvenc' if gpu_requested else 'libx264'} "
            f"encoder_used={'h264_nvenc' if gpu else 'libx264'} "
            f"caption_frames={len(sample_frames)}/{total}\n"
        )
        if gpu_fallback_reason:
            header += f"gpu_fallback_reason={gpu_fallback_reason}\n"
        (job / "render-encoder.log").write_text(
            header
            + "\nRemotion caption screenshots:\n" + render_log[-16000:]
            + "\nFFmpeg direct composition:\n" + encode_log[-16000:],
            encoding="utf-8",
        )
        print("GPU_RENDER_STATUS " + report["status"], flush=True)
        _emit_render_progress(100, total, total)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        partial_output.unlink(missing_ok=True)
