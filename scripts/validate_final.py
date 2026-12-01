#!/usr/bin/env python3
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

try:
    import numpy as np
except ImportError:
    np = None

CHUNK_SECONDS = 0.25


def run(cmd: list[str], *, timeout: int = 1800) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, check=True, text=True, capture_output=True, timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def validate_video_stream(video: Path, wav_path: Path | None = None) -> dict:
    probe = json.loads(run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)
    ], timeout=120).stdout)
    streams = probe.get("streams", [])
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if len(videos) != 1 or not audios:
        raise RuntimeError("Final media requires one video stream and an audio stream")
    stream = videos[0]
    if (stream.get("width"), stream.get("height")) != (1920, 1080):
        raise RuntimeError("Final Finance video must be 1920x1080")
    duration = float(probe.get("format", {}).get("duration", 0))
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Final media duration must be finite and positive")
    # Decode every video frame (and optionally extract audio WAV in the same pass).
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-xerror", "-i", str(video),
           "-map", "0:v:0", "-an", "-f", "null", "-"]
    if wav_path is not None:
        cmd.extend(["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path)])
    run(cmd, timeout=1800)
    return {"width": stream["width"], "height": stream["height"],
            "video_decoded": True, "audio_present": True, "duration": duration}


def decode_audio(video: Path, wav_path: Path) -> None:
    run([
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(video),
        "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path)
    ], timeout=1800)


def rms_db(samples: bytes) -> float:
    if not samples:
        return -120.0
    if np is not None:
        data = np.frombuffer(samples, dtype=np.int16)
        if data.size == 0:
            return -120.0
        mean_sq = float(np.mean(data.astype(np.float64) ** 2))
        if mean_sq <= 0:
            return -120.0
        return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)
    import array
    data = array.array("h")
    data.frombytes(samples)
    if not data:
        return -120.0
    mean_sq = sum(float(x) * float(x) for x in data) / len(data)
    if mean_sq <= 0:
        return -120.0
    return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)


def chunk_db_levels(wav_path: Path, seconds: float = CHUNK_SECONDS) -> tuple[list[float], float]:
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        frames_per_chunk = max(1, int(rate * seconds))
        levels = []
        while True:
            raw = wf.readframes(frames_per_chunk)
            if not raw:
                break
            levels.append(rms_db(raw))
        duration = wf.getnframes() / float(rate)
    return levels, duration


def indices_for_window(start: float, end: float, total: int) -> range:
    if total <= 0 or end <= 0:
        return range(0, 0)
    first = max(0, int(math.floor(start / CHUNK_SECONDS)))
    if first >= total:
        return range(0, 0)
    last = min(total, int(math.ceil(end / CHUNK_SECONDS)))
    if last <= first:
        last = min(total, first + 1)
    return range(first, last)


def speech_hits(levels: list[float], start: float, end: float, threshold: float) -> int:
    return sum(levels[i] > threshold for i in indices_for_window(start, end, len(levels)))


def opening_buffer_speech_hits(wav_path: Path, end_seconds: float, threshold: float) -> int:
    """Inspect only samples in the required quiet interval, not overlapping 250ms bins.

    A narrated math intro starts at 0.12s. The old 0-0.25s analysis bin
    included its legitimate voice and incorrectly rejected the entire MP4.
    Keep a 100ms encoder-margin before the next voiced segment.
    """
    if end_seconds <= 0:
        return 0
    hits = 0
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError("Expected mono 16-bit decoded WAV")
        remaining = min(wf.getnframes(), int(end_seconds * rate))
        chunk_frames = max(1, int(0.02 * rate))
        while remaining > 0:
            count = min(chunk_frames, remaining)
            raw = wf.readframes(count)
            if not raw:
                break
            if rms_db(raw) > threshold:
                hits += 1
            remaining -= count
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Decode final.mp4 and verify the complete rendered narration, including every Fish segment"
    )
    parser.add_argument("video")
    parser.add_argument("--timing", required=True)
    parser.add_argument("--audio-offset-seconds", type=float, default=0.0)
    parser.add_argument("--speech-threshold-db", type=float, default=-42.0)
    args = parser.parse_args()

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("ffmpeg and ffprobe are required")

    video = Path(args.video)
    timing_path = Path(args.timing)
    if not video.is_file():
        raise FileNotFoundError(video)
    if not timing_path.is_file():
        raise FileNotFoundError(
            f"Timing manifest is required for full narration validation: {timing_path}"
        )

    timing = json.loads(timing_path.read_text(encoding="utf-8"))
    segments = timing.get("segments", [])
    if not isinstance(segments, list) or not segments:
        raise ValueError("timing manifest contains no semantic segments")

    with tempfile.TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / "decoded.wav"
        media = validate_video_stream(video, wav_path=wav_path)
        if not wav_path.is_file():
            decode_audio(video, wav_path)
        container_duration = media["duration"]
        levels, decoded_duration = chunk_db_levels(wav_path)
        # The decoded WAV is temporary: inspect exact opening samples before
        # TemporaryDirectory removes it.
        opening_seconds = float(timing.get("intro_silence_seconds", 1.0) or 1.0)
        intro_hits = opening_buffer_speech_hits(
            wav_path, max(0.0, opening_seconds + args.audio_offset_seconds - 0.1),
            args.speech_threshold_db)

    if not levels:
        raise RuntimeError("Decoded audio is empty")

    threshold = args.speech_threshold_db
    errors: list[str] = []
    offset = args.audio_offset_seconds
    if not math.isfinite(offset) or offset < 0 or offset > 3600:
        raise ValueError("audio offset must be finite and nonnegative")

    expected_duration = float(timing.get("final_duration", 0.0) or 0.0)
    intro_silence = float(timing.get("intro_silence_seconds", 1.0) or 1.0)
    if abs(container_duration - decoded_duration) > 1.0:
        errors.append("decoded audio duration differs from container duration by more than 1 second")
    if not math.isfinite(expected_duration) or expected_duration <= 0:
        errors.append("expected final voice duration must be finite and positive")
    if expected_duration and abs(decoded_duration - (expected_duration + offset)) > 1.0:
        errors.append("decoded audio duration differs from the final processed voice timing by more than 1 second")

    # The opening buffer should remain effectively silent.
    if intro_hits:
        errors.append("audible speech detected inside the required opening buffer")

    seen_ids: set[str] = set()
    previous_end = None
    per_segment = []

    for index, seg in enumerate(segments):
        seg_id = str(seg.get("id", f"segment-{index + 1}"))
        if seg_id in seen_ids:
            errors.append(f"duplicate semantic segment id in timing manifest: {seg_id}")
        seen_ids.add(seg_id)

        start = float(seg.get("final_start", -1.0))
        end = float(seg.get("final_end", -1.0))
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            errors.append(f"invalid final timing for semantic segment {seg_id}")
            continue
        if previous_end is not None and start < previous_end - 0.05:
            errors.append(f"semantic segment order/timing overlaps unexpectedly at {seg_id}")

        hits = speech_hits(levels, start + offset, end + offset, threshold)
        per_segment.append({"id": seg_id, "start": start + offset, "end": end + offset, "speech_windows": hits})
        if hits < 1:
            errors.append(f"no audible speech detected inside semantic segment {seg_id}")

        previous_end = end

    # Whole-track sanity checks catch the historical failure mode where the second half
    # of a muxed file exists by duration but contains no real voice.
    # Split only the actual narrated portion: a reading slate may occupy
    # more than half of a very short video, without losing any Fish audio.
    audible_start = min(len(levels), max(0, int(offset / CHUNK_SECONDS)))
    midpoint = audible_start + max(1, (len(levels) - audible_start) // 2)
    first_half_hits = sum(x > threshold for x in levels[audible_start:midpoint])
    second_half_hits = sum(x > threshold for x in levels[midpoint:])
    if first_half_hits < 1:
        errors.append("no audible speech detected in first half")
    if second_half_hits < 1:
        errors.append("no audible speech detected in second half")

    last_end = float(segments[-1].get("final_end", 0.0) or 0.0)
    if last_end > 0:
        last_hits = speech_hits(levels, float(segments[-1]["final_start"]) + offset, last_end + offset, threshold)
        if last_hits < 1:
            errors.append("final semantic segment contains no audible speech")
        if decoded_duration + 0.25 < last_end + offset:
            errors.append("rendered audio ends before the final semantic segment finishes")

    result = {
        "ok": not errors,
        "media": media,
        "container_duration": container_duration,
        "decoded_audio_duration": decoded_duration,
        "expected_final_voice_duration": expected_duration,
        "intro_silence_seconds": intro_silence + offset,
        "audio_offset_seconds": offset,
        "first_half_speech_windows": first_half_hits,
        "second_half_speech_windows": second_half_hits,
        "segments_checked": len(per_segment),
        "segment_checks": per_segment,
        "threshold_db": threshold,
        "errors": errors,
    }

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(exc.stderr or str(exc), file=sys.stderr)
        raise SystemExit(2)

