#!/usr/bin/env python3
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import random
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from validate_manifest import TAG_RE

RATE = 48000
INTRO_SILENCE_SECONDS = 1.0
SPEED_MIN = 1.10
SPEED_MAX = 1.12
SPEED_STATE_FILENAME = "voice-speed.json"
SPEED_MODE = "per-video-fixed"
OPENING_EXTRA_SPEED_MARGIN = 1.005
OPENING_EXTRA_SPEED_MAX = 1.10


import os

def run(cmd: list[str]) -> None:
    subprocess.run(
        cmd, check=True, timeout=1800,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def decode_segment(src: Path, dst: Path) -> None:
    # Fish audio is already digitally synthesized: microphone-style cleanup
    # can cause metallic/grainy artifacts. Decode only, preserving its timbre.
    run([
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src),
        "-ac", "1", "-ar", str(RATE),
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


def reference_level_db(audio: np.ndarray) -> float:
    """Keep the timing metadata's reference level without altering the voice."""
    frame = int(RATE * 0.05)
    usable = (len(audio) // frame) * frame
    if not usable:
        return -90.0
    framed = audio[:usable].reshape(-1, frame)
    rms = np.sqrt(np.mean(np.square(framed), axis=1) + 1e-12)
    db = 20.0 * np.log10(rms + 1e-12)
    active = db > -48.0
    return float(np.median(db[active])) if np.any(active) else -90.0


def edge_silence(audio: np.ndarray) -> tuple[int, int]:
    """Count only contiguous very quiet 10ms edge windows, not internal pauses.

    Both RMS and peak must be low. Breaths/tails above either threshold stop
    removal. Uncertain/all-silent clips are left untouched and fail final QA.
    """
    frame = int(RATE * 0.01)
    count = len(audio) // frame
    if count < 2:
        return 0, 0
    def quiet(window):
        return (float(np.sqrt(np.mean(window * window))) < 10 ** (-65 / 20)
                and float(np.max(np.abs(window))) < 10 ** (-55 / 20))
    lead = 0
    while lead < count and quiet(audio[lead * frame:(lead + 1) * frame]):
        lead += 1
    if lead == count:
        return 0, 0
    trail = 0
    while trail < count - lead and quiet(audio[len(audio)-(trail+1)*frame:len(audio)-trail*frame]):
        trail += 1
    return lead * frame, trail * frame


def pause_range(left: dict, right: dict) -> tuple[str, float, float]:
    if left['scene_id'] != right['scene_id']:
        return 'scene', 0.30, 0.40
    text = TAG_RE.sub('', left['display_text']).rstrip()
    text = text.rstrip('”’」』）)]"\'').rstrip()
    if text.endswith(('。', '.', '？', '?', '！', '!')):
        return 'sentence', 0.20, 0.30
    if text.endswith(('，', ',', '、')):
        return 'comma', 0.12, 0.20
    # Semicolon / supplied natural semantic boundary: moderate sentence pause.
    return 'semantic', 0.20, 0.30


def join_with_natural_pauses(segments, audio_parts, speed):
    edges = [edge_silence(audio) for audio in audio_parts]
    starts = [0] * len(audio_parts)
    ends = [len(audio) for audio in audio_parts]
    padding = [0] * len(audio_parts)
    boundaries = []
    guard = int(RATE * 0.04)
    for i in range(len(audio_parts) - 1):
        kind, low, high = pause_range(segments[i], segments[i + 1])
        trail, lead = edges[i][1], edges[i + 1][0]
        existing = trail + lead
        lower, upper = round(low * speed * RATE), round(high * speed * RATE)
        left_cut = right_cut = 0
        if existing > upper:
            # Keep 40ms on both sides of detected activity. Never crossfade speech.
            left_room, right_room = max(0, trail - guard), max(0, lead - guard)
            remove = min(existing - upper, left_room + right_room)
            left_cut = min(left_room, remove // 2)
            right_cut = min(right_room, remove - left_cut)
            left_cut += min(left_room - left_cut, remove - left_cut - right_cut)
            ends[i] -= left_cut
            starts[i + 1] += right_cut
        elif existing < lower:
            padding[i] = lower - existing
        boundaries.append({'after_id': segments[i]['id'], 'kind': kind,
                           'original_pause_seconds': existing / RATE / speed,
                           'adjusted_pause_seconds': (existing-left_cut-right_cut+padding[i]) / RATE / speed,
                           'trimmed_samples': left_cut+right_cut, 'added_samples': padding[i]})
    pieces, offsets = [], []
    cursor_samples = 0
    for i, seg in enumerate(segments):
        audio = audio_parts[i][starts[i]:ends[i]].copy()
        # Only taper proven silence at a changed join; no fade over speech/breaths.
        fade = min(int(RATE * 0.003), max(0, edges[i][0] - starts[i]))
        if starts[i] and fade:
            audio[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        if padding[i]:
            audio = np.concatenate([audio, np.zeros(padding[i], dtype=np.float32)])
        start = cursor_samples
        cursor_samples += len(audio)
        pieces.append(audio)
        offsets.append({'id':seg['id'], 'scene_id':seg['scene_id'],
                        'display_text':seg['display_text'],
                        'clean_start':start / RATE, 'clean_end':cursor_samples / RATE})
    return pieces, offsets, cursor_samples / RATE, boundaries


def _apply_atempo(audio: np.ndarray, speed: float) -> np.ndarray:
    """Apply ffmpeg atempo without altering sample rate or channel count."""
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        src_wav = tmpdir / "opening.wav"
        dst_wav = tmpdir / "opening_sped.wav"
        write_wav(src_wav, audio)
        run([
            "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src_wav),
            "-af", f"atempo={speed:.6f},alimiter=limit=0.89:level=0",
            "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(dst_wav),
        ])
        return read_wav(dst_wav)


def pad_opening_to_fixed_time(audio: np.ndarray, transition_seconds: float,
                              target_seconds: int, leading_silence: float) -> tuple[np.ndarray, float]:
    """Place lesson segment 2 at the precise intro endpoint, without cutting Fish."""
    transition = round(transition_seconds * RATE)
    target_samples = round((target_seconds - leading_silence) * RATE)
    if transition < 0 or transition > len(audio):
        raise ValueError("Invalid opening Fish segment boundary")
    opening = audio[:transition]
    rest = audio[transition:]
    gap_samples = target_samples - transition
    if gap_samples < 0:
        overflow_seconds = abs(gap_samples) / RATE
        if target_samples <= 0:
            raise ValueError(
                f"The opening Fish narration is {overflow_seconds:.2f}s too long for "
                f"a {target_seconds}s reading page. Shorten only the opening speech."
            )
        required_speed = transition / target_samples
        if required_speed > OPENING_EXTRA_SPEED_MAX:
            raise ValueError(
                f"The opening Fish narration is {overflow_seconds:.2f}s too long for "
                f"a {target_seconds}s reading page (requires {required_speed:.3f}x extra speed, "
                f"max {OPENING_EXTRA_SPEED_MAX:.2f}x). Shorten only the opening speech."
            )
        extra_speed = min(OPENING_EXTRA_SPEED_MAX, required_speed * OPENING_EXTRA_SPEED_MARGIN)
        opening = _apply_atempo(opening, extra_speed)
        gap_samples = target_samples - len(opening)
        if gap_samples < 0:
            raise ValueError(
                f"The opening Fish narration is {abs(gap_samples) / RATE:.2f}s too long for "
                f"a {target_seconds}s reading page even after {extra_speed:.3f}x extra speed. "
                f"Shorten only the opening speech."
            )
    return np.concatenate((opening, np.zeros(gap_samples, dtype=np.float32), rest)), gap_samples / RATE


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean, concatenate, expand, and speed Fish Audio voice")
    parser.add_argument("rendered_manifest")
    parser.add_argument("--out-audio", required=True)
    parser.add_argument("--out-timing", required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--reading-seconds", type=int, default=0)
    parser.add_argument("--reading-segment-id", default="")
    args = parser.parse_args()

    data = json.loads(Path(args.rendered_manifest).read_text(encoding="utf-8"))
    segments = data.get("segments", [])
    if not segments:
        raise ValueError("No rendered segments")
    narrated_intro = bool(args.reading_segment_id)
    if narrated_intro:
        if not 5 <= args.reading_seconds <= 30 or len(segments) < 2:
            raise ValueError("Narrated math intro must have 5-30 seconds and a following lesson.")
        if segments[0]["id"] != args.reading_segment_id:
            raise ValueError("Narrated math intro must be the first Fish segment.")
    elif args.reading_seconds:
        raise ValueError("--reading-seconds requires --reading-segment-id")

    out_timing = Path(args.out_timing)
    speed, speed_state, speed_source = resolve_voice_speed(out_timing)
    pieces: list[np.ndarray] = []
    raw_offsets: list[dict] = []
    cursor = 0.0

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        cleaned_segments = clean_segments(segments, tmpdir, args.workers)
        pieces, raw_offsets, cursor, boundaries = join_with_natural_pauses(
            segments, [read_wav(path) for path in cleaned_segments], speed)

        joined = np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)
        # Preserve original Fish timbre: skip dynamic expansion/gain boosts.
        reference_db = reference_level_db(joined)
        joined_wav = tmpdir / "joined.wav"
        write_wav(joined_wav, joined)
        sped_wav = tmpdir / "sped.wav"
        run(["ffmpeg","-y","-v","error","-i",str(joined_wav),
             "-af",f"atempo={speed:.3f},alimiter=limit=0.89:level=0",
             "-ac","1","-ar",str(RATE),"-c:a","pcm_s16le",str(sped_wav)])
        sped = read_wav(sped_wav)
        # atempo output has sample rounding/windowing. Use its measured duration
        # for the common final clock, instead of assuming exact division by speed.
        playback_duration = len(sped) / RATE
        timing_scale = playback_duration / cursor
        for boundary in boundaries:
            boundary['adjusted_pause_seconds'] *= speed * timing_scale
        intro_silence = 0.12 if narrated_intro else INTRO_SILENCE_SECONDS
        extra_reading_pause = 0.0
        opening_scale = 1.0
        rest_shift = 0.0
        if narrated_intro:
            # The first segment is the two-line spoken reading invitation.
            # The next Fish segment must start at exactly 15s, even if
            # this introduction happens to last only 8-12 seconds.
            old_len = len(sped)
            transition = raw_offsets[1]["clean_start"] * timing_scale
            old_transition = round(transition * RATE)
            target_samples = round((args.reading_seconds - intro_silence) * RATE)
            sped, extra_reading_pause = pad_opening_to_fixed_time(
                sped, transition, args.reading_seconds, intro_silence)
            playback_duration = len(sped) / RATE
            rest_shift = (len(sped) - old_len) / RATE
            new_transition = target_samples - round(extra_reading_pause * RATE)
            if old_transition > 0:
                opening_scale = new_transition / old_transition
            boundaries[0]["kind"] = "fixed_reading"
            boundaries[0]["adjusted_pause_seconds"] = (
                boundaries[0]["adjusted_pause_seconds"] * opening_scale + extra_reading_pause
            )
        intro = np.zeros(round(RATE * intro_silence), dtype=np.float32)
        final_pcm = np.concatenate([intro, sped])
        final_wav = tmpdir / "final.wav"
        write_wav(final_wav, final_pcm)
        out_audio = Path(args.out_audio)
        out_audio.parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg","-y","-v","error","-i",str(final_wav),"-c:a","aac","-b:a","192k",str(out_audio)])

    final_segments = []
    for index, seg in enumerate(raw_offsets):
        if narrated_intro and index == 0:
            final_start = intro_silence + seg["clean_start"] * timing_scale * opening_scale
            final_end = intro_silence + seg["clean_end"] * timing_scale * opening_scale
        else:
            shift = rest_shift if narrated_intro and index > 0 else 0.0
            final_start = intro_silence + seg["clean_start"] * timing_scale + shift
            final_end = intro_silence + seg["clean_end"] * timing_scale + shift
        final_segments.append({
            "id": seg["id"],
            "scene_id": seg["scene_id"],
            "display_text": seg["display_text"],
            "final_start": final_start,
            "final_end": final_end,
        })
    if narrated_intro:
        # Round to the exact frame-aligned reading boundary. The PCM insertion
        # above is sample-accurate (and any sub-sample difference is <0.021ms).
        final_segments[1]["final_start"] = float(args.reading_seconds)

    timing = {
        "segments": final_segments,
        "intro_silence_seconds": intro_silence,
        "narrated_reading_seconds": args.reading_seconds if narrated_intro else 0,
        "narrated_reading_segment_id": args.reading_segment_id if narrated_intro else "",
        "speed": speed,
        "speed_range": json.loads(speed_state.read_text(encoding="utf-8"))["speed_range"],
        "speed_mode": SPEED_MODE,
        "reference_db": reference_db,
        "final_duration": intro_silence + playback_duration,
        "pause_processing_version": 1,
        "pause_boundaries": boundaries,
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

