#!/usr/bin/env python3
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import random
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 48000
INTRO_SILENCE_SECONDS = 1.0
SPEED_MIN = 1.10
SPEED_MAX = 1.12
SPEED_STATE_FILENAME = "voice-speed.json"
SPEED_MODE = "per-video-fixed"


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def decode_segment(src: Path, dst: Path) -> None:
    filters = (
        "highpass=f=70,"
        "afftdn=nf=-35,"
        "adeclick,"
        "deesser=i=0.2:m=0.5:f=0.5,"
        "lowpass=f=14500,"
        "alimiter=limit=0.89"
    )
    run([
        "ffmpeg", "-y", "-v", "error", "-i", str(src),
        "-ac", "1", "-ar", str(RATE), "-af", filters,
        "-c:a", "pcm_s16le", str(dst),
    ])


def clean_segments(segments: list[dict], tmpdir: Path, workers: int = 4) -> list[Path]:
    """Independent identical ffmpeg filters, with results returned in Fish order."""
    if not 1 <= workers <= 4:
        raise ValueError("Voice cleanup workers must be between 1 and 4")

    def clean(item):
        index, segment = item
        target = tmpdir / f"{index:03d}.wav"
        decode_segment(Path(segment["file"]), target)
        return target

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(segments))),
                            thread_name_prefix="voice-clean") as pool:
        return list(pool.map(clean, enumerate(segments)))


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != RATE:
            raise ValueError(f"Unexpected WAV format: {path}")
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(pcm.tobytes())


def _validated_speed(value, source: Path, speed_range=None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"Invalid voice speed in {source}: {value!r}")
    try:
        speed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid voice speed in {source}: {value!r}") from exc
    low, high = speed_range or [SPEED_MIN, SPEED_MAX]
    if [low, high] not in ([1.08, 1.11], [1.10, 1.12]):
        raise ValueError("Unrecognized frozen speed range")
    rounded = round(speed, 3)
    if abs(speed - rounded) > 1e-9 or not low <= rounded <= high:
        raise ValueError(
            f"Voice speed in {source} must be a 3-decimal value between "
            f"{SPEED_MIN:.2f} and {SPEED_MAX:.2f}: {value!r}"
        )
    return rounded


def _write_speed_state(path: Path, speed: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "speed": speed,
        "speed_range": [SPEED_MIN, SPEED_MAX],
        "mode": SPEED_MODE,
    }
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            handle.flush()
            tmp_path = Path(handle.name)
        tmp_path.replace(path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()


def resolve_voice_speed(out_timing: Path) -> tuple[float, Path, str]:
    state_path = out_timing.with_name(SPEED_STATE_FILENAME)
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or "speed" not in state:
            raise ValueError(f"Invalid voice speed state: {state_path}")
        speed = _validated_speed(state["speed"], state_path, state.get("speed_range"))
        if state.get("mode") != SPEED_MODE:
            raise ValueError("Invalid frozen speed mode")
        return speed, state_path, "persisted"

    if out_timing.is_file():
        raise ValueError("Completed timing exists without voice-speed.json; reconcile saved speed before reprocessing")

    speed = round(random.SystemRandom().uniform(SPEED_MIN, SPEED_MAX), 3)
    _write_speed_state(state_path, speed)
    return speed, state_path, "random"


def smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def asymmetric_expand(audio: np.ndarray) -> tuple[np.ndarray, float]:
    frame = int(RATE * 0.05)
    if len(audio) < frame:
        return audio, -30.0
    usable = len(audio) // frame * frame
    framed = audio[:usable].reshape(-1, frame)
    rms = np.sqrt(np.mean(np.square(framed), axis=1) + 1e-12)
    db = 20.0 * np.log10(rms + 1e-12)
    active = db > -48.0
    if not np.any(active):
        return audio, -30.0
    reference_db = float(np.median(db[active]))
    delta = db - reference_db
    knee = smoothstep((delta - 1.0) / 2.0)
    k_eff = 1.0 + 1.2 * knee
    extra_db = np.where(delta > 1.0, (k_eff - 1.0) * np.maximum(delta, 0.0), 0.0)
    extra_db = np.minimum(extra_db, 5.0)
    extra_db = np.where(active, extra_db, 0.0)
    gain_frames = np.power(10.0, extra_db / 20.0)
    gain = np.repeat(gain_frames, frame)
    if usable < len(audio):
        gain = np.concatenate([gain, np.ones(len(audio) - usable, dtype=np.float32)])
    kernel_len = max(3, int(RATE * 0.12))
    # Same zero-padded boxcar as np.convolve(..., mode='same'), but O(N)
    # instead of O(N * kernel_len); bound temporary memory on long videos.
    left, right = kernel_len // 2, (kernel_len - 1) // 2
    smoothed = np.empty_like(gain)
    for start in range(0, len(gain), 1_000_000):
        stop = min(len(gain), start + 1_000_000)
        low, high = max(0, start - left), min(len(gain), stop + right)
        sums = np.empty(high - low + 1, dtype=np.float64)
        sums[0] = 0.0
        np.cumsum(gain[low:high], dtype=np.float64, out=sums[1:])
        indices = np.arange(start, stop, dtype=np.int64)
        from_idx = np.maximum(indices - left, 0) - low
        to_idx = np.minimum(indices + right + 1, len(gain)) - low
        smoothed[start:stop] = (sums[to_idx] - sums[from_idx]) / kernel_len
    gain = smoothed
    output = audio * gain
    peak = float(np.max(np.abs(output))) if len(output) else 0.0
    ceiling = 10 ** (-1.0 / 20.0)
    if peak > ceiling and peak > 0:
        output *= ceiling / peak
    return output.astype(np.float32), reference_db


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean, concatenate, expand, and speed Fish Audio voice")
    parser.add_argument("rendered_manifest")
    parser.add_argument("--out-audio", required=True)
    parser.add_argument("--out-timing", required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    args = parser.parse_args()

    data = json.loads(Path(args.rendered_manifest).read_text(encoding="utf-8"))
    segments = data.get("segments", [])
    if not segments:
        raise ValueError("No rendered segments")

    out_timing = Path(args.out_timing)
    speed, speed_state, speed_source = resolve_voice_speed(out_timing)
    pieces: list[np.ndarray] = []
    raw_offsets: list[dict] = []
    cursor = 0.0

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        cleaned_segments = clean_segments(segments, tmpdir, args.workers)
        for seg, cleaned in zip(segments, cleaned_segments):
            audio = read_wav(cleaned)
            start = cursor
            pieces.append(audio)
            duration = len(audio) / RATE
            cursor += duration
            raw_offsets.append({
                "id": seg["id"],
                "scene_id": seg["scene_id"],
                "display_text": seg["display_text"],
                "clean_start": start,
                "clean_end": cursor,
                "clean_duration": duration,
            })

        joined = np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)
        expanded, reference_db = asymmetric_expand(joined)
        expanded_wav = tmpdir / "expanded.wav"
        write_wav(expanded_wav, expanded)
        sped_wav = tmpdir / "sped.wav"
        run(["ffmpeg","-y","-v","error","-i",str(expanded_wav),"-af",f"atempo={speed:.3f}",
             "-ac","1","-ar",str(RATE),"-c:a","pcm_s16le",str(sped_wav)])
        sped = read_wav(sped_wav)
        intro = np.zeros(int(RATE * INTRO_SILENCE_SECONDS), dtype=np.float32)
        final_pcm = np.concatenate([intro, sped])
        final_wav = tmpdir / "final.wav"
        write_wav(final_wav, final_pcm)
        out_audio = Path(args.out_audio)
        out_audio.parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg","-y","-v","error","-i",str(final_wav),"-c:a","aac","-b:a","192k",str(out_audio)])

    final_segments = []
    for seg in raw_offsets:
        final_segments.append({
            "id": seg["id"],
            "scene_id": seg["scene_id"],
            "display_text": seg["display_text"],
            "final_start": INTRO_SILENCE_SECONDS + seg["clean_start"] / speed,
            "final_end": INTRO_SILENCE_SECONDS + seg["clean_end"] / speed,
        })

    timing = {
        "segments": final_segments,
        "intro_silence_seconds": INTRO_SILENCE_SECONDS,
        "speed": speed,
        "speed_range": json.loads(speed_state.read_text(encoding="utf-8"))["speed_range"],
        "speed_mode": SPEED_MODE,
        "reference_db": reference_db,
        "final_duration": INTRO_SILENCE_SECONDS + cursor / speed,
    }
    out_timing.parent.mkdir(parents=True, exist_ok=True)
    out_timing.write_text(json.dumps(timing, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({
        "audio": str(args.out_audio),
        "timing": str(out_timing),
        "duration": timing["final_duration"],
        "speed": speed,
        "speed_state": str(speed_state),
        "speed_source": speed_source,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
