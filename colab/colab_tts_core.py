#!/usr/bin/env python3
"""Colab L4 + Qwen3-TTS-1.7B-Base + vLLM-Omni 0.34.0 batch ZIP production engine.

100% compatible with FishAudioZIPStudio (scripts/fish_audio_only.py) input/output ZIP
structure, per-Slide naming rules, manifest validation, and downstream
FinanceVideoStudio / import_precomputed_tts workflows.
"""

from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable
import zipfile
import zlib

# Allow importing authoritative repo contract helpers when run inside the repository.
REPO_ROOT = Path(__file__).resolve().parents[1]
for _candidate in (REPO_ROOT / "scripts", REPO_ROOT):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

# ---------------------------------------------------------------------------
# Constants (locked from L4 benchmarks & FishAudioZIPStudio contract)
# ---------------------------------------------------------------------------

COMPAT_EXPORT_MODEL = "s3-pro-free"  # Required by FinanceVideoStudio import_precomputed_tts
QWEN_BASE_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
QWEN_VOICEDESIGN_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"

DEFAULT_OMNI_ENV = "/content/omni_env"
BUILTIN_FUSED_YAML_REL = "lib/python3.12/site-packages/vllm_omni/deploy/qwen3_tts_fused_single_gpu.yaml"
DEFAULT_SERVER_PORT = 8091
DEFAULT_GPU_MEMORY_UTILIZATION = 0.72
DEFAULT_CONCURRENCY = 92
RECOMMENDED_CONCURRENCY_RANGE = (64, 96)
DEFAULT_MAX_RETRIES = 3
DEFAULT_L4_CU_PER_HOUR = 2.73

# Audio QA thresholds (locked from spec)
QA_MIN_RMS = 0.005
QA_ACTIVE_AMPLITUDE = 0.01
QA_MIN_ACTIVE_RATIO = 0.10
QA_MIN_DURATION_SEC = 0.35

# Reference voice bank constraints (5~15s baseline, 3~120s accepted for long-reference experiments)
REF_MIN_DURATION_SEC = 3.0
REF_MAX_DURATION_SEC = 120.0
REF_IDEAL_MIN_SEC = 5.0
REF_IDEAL_MAX_SEC = 15.0
REF_TARGET_SAMPLE_RATE = 24000

# MP3 output format (matches FinanceVideoStudio process_voice.py 48kHz mono expectation
# and gives exact CBR ffprobe duration without MPEG-2 24kHz bitrate cap issues)
MP3_SAMPLE_RATE = 48000
MP3_BITRATE = "192k"

# Text cleaning regexes
_FISH_TAG_RE = re.compile(r"\[(?=[^\[\]\r\n]*[^\W\d_])[^\[\]\r\n]+\]")
_PHONEME_TAG_RE = re.compile(r"<\|phoneme_start\|>.*?<\|phoneme_end\|>", re.DOTALL)
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)")
_MD_CODE_RE = re.compile(r"`([^`]+)`")
_SLIDE_BRACKETED_PREFIX_RE = re.compile(
    r"(?im)^[ \t]*[【\[]\s*(?:(?:slide|scene)\s*\d+|第\s*[^】\]\r\n]{1,6}\s*页)"
    r"\s*(?:[｜|:：\-–—]\s*)?[^】\]\r\n]*[】\]][ \t]*"
)
_SLIDE_HEADING_LINE_RE = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:(?:slide|scene)\s*\d+|"
    r"第\s*[^\s｜|:：\r\n]{1,6}\s*页)(?:\s*[｜|:：\-–—]\s*.*)?"
    r"[ \t]*(?:\r?\n|$)"
)
_HOOK_HEADING_LINE_RE = re.compile(
    r"(?im)^[ \t]*[【\[]\s*HOOK(?:\s*[｜|:：\-–—]\s*[^】\]\r\n]*)?[】\]][ \t]*(?:\r?\n|$)"
)


# ---------------------------------------------------------------------------
# Low-level utility helpers
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json_atomic(path: Path, data: Any, *, compact: bool = False) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    text = json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":") if compact else None,
        indent=None if compact else 2,
    )
    if not compact:
        text += "\n"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def copy_file_atomic(src: Path, dst: Path) -> None:
    """Copy a file to Google Drive / local filesystem atomically via sibling temp file."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def is_ignored_junk(path_like: str | Path) -> bool:
    parts = PurePosixPath(str(path_like).replace("\\", "/")).parts
    if not parts:
        return False
    name = parts[-1]
    return (
        any(part == "__MACOSX" for part in parts)
        or name.startswith("._")
        or name.casefold() == ".ds_store"
    )


def ffprobe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        text=True,
        capture_output=True,
        timeout=60,
    )
    duration = float(result.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError(f"Invalid ffprobe duration ({duration}) for {path}")
    return duration


def encode_wav_to_mp3(wav_path: Path, mp3_path: Path) -> float:
    """Encode a verified WAV into CBR 192k 48kHz mono MP3 and return exact ffprobe duration."""
    mp3_path = Path(mp3_path)
    mp3_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = mp3_path.with_name(mp3_path.name + f".{os.getpid()}.{threading.get_ident()}.tmp.mp3")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-v",
                "error",
                "-i",
                str(wav_path),
                "-ac",
                "1",
                "-ar",
                str(MP3_SAMPLE_RATE),
                "-c:a",
                "libmp3lame",
                "-b:a",
                MP3_BITRATE,
                str(tmp),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        duration = ffprobe_duration(tmp)
        os.replace(tmp, mp3_path)
        return duration
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Constraint #1: Fused Deploy YAML Generator (strictly forbid prefix caching)
# ---------------------------------------------------------------------------


def build_fused_deploy_yaml(
    src_yaml: Path | str,
    dst_yaml: Path | str,
    *,
    gpu_memory_utilization: float = DEFAULT_GPU_MEMORY_UTILIZATION,
) -> dict[str, Any]:
    """Generate L4 deploy YAML from built-in qwen3_tts_fused_single_gpu.yaml.

    ONLY modifies `gpu_memory_utilization` (0.5 -> 0.72) and enforces that
    `enable_prefix_caching` is strictly `false`.
    """
    util = float(gpu_memory_utilization)
    if not math.isfinite(util) or not (0.30 <= util <= 0.85):
        raise ValueError(
            f"gpu_memory_utilization={util} is out of safe range [0.30, 0.85]; recommended 0.72 for L4"
        )

    src_path = Path(src_yaml)
    if not src_path.is_file():
        raise FileNotFoundError(f"Built-in fused deploy YAML not found: {src_path}")

    original = src_path.read_text(encoding="utf-8")

    # Constraint #1: Never allow enable_prefix_caching: true
    if re.search(r"(?im)^\s*enable_prefix_caching\s*:\s*true\b", original):
        raise ValueError(
            "Source YAML has enable_prefix_caching: true, which breaks qwen3_tts_fused_single_gpu.yaml"
        )
    if not re.search(r"(?im)^\s*enable_prefix_caching\s*:\s*false\b", original):
        raise ValueError(
            "Source YAML is missing explicit `enable_prefix_caching: false`; refusing unsafe config"
        )

    pattern = re.compile(r"(?m)^(\s*gpu_memory_utilization\s*:\s*)([0-9.]+)(.*)$")
    matches = list(pattern.finditer(original))
    if not matches:
        raise ValueError(f"No `gpu_memory_utilization` key found in {src_path}")

    updated = pattern.sub(rf"\g<1>{util:.2f}\g<3>", original)

    # Double-check after substitution
    if re.search(r"(?im)^\s*enable_prefix_caching\s*:\s*true\b", updated):
        raise ValueError("enable_prefix_caching must remain false")

    dst_path = Path(dst_yaml)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_path.with_name(dst_path.name + ".tmp")
    try:
        tmp.write_text(updated, encoding="utf-8")
        os.replace(tmp, dst_path)
    finally:
        tmp.unlink(missing_ok=True)

    return {
        "src_yaml": str(src_path),
        "dst_yaml": str(dst_path),
        "replacements": len(matches),
        "old_values": [m.group(2) for m in matches],
        "new_value": f"{util:.2f}",
        "enable_prefix_caching": False,
    }


# ---------------------------------------------------------------------------
# Constraint #2: Complete GPU Subprocess Cleanup (never leave EngineCore zombies)
# ---------------------------------------------------------------------------


def kill_vllm_gpu_processes(
    env_prefix: str = DEFAULT_OMNI_ENV,
    *,
    wait_seconds: float = 1.5,
) -> dict[str, Any]:
    """Kill all `/content/omni_env` processes and non-kernel GPU compute PIDs.

    Never relies solely on `pkill -f "vllm serve"` which leaves `VLLM::EngineCore`
    zombies holding GPU VRAM.
    """
    current_pid = os.getpid()
    parent_pid = os.getppid()
    protected_pids = {current_pid, parent_pid}

    pkill_rc = None
    try:
        proc = subprocess.run(
            ["pkill", "-9", "-f", env_prefix],
            capture_output=True,
            text=True,
            timeout=15,
        )
        pkill_rc = proc.returncode
    except (OSError, subprocess.SubprocessError):
        pkill_rc = -1

    killed_gpu_pids: list[int] = []
    skipped_pids: list[int] = []
    nvidia_error = None
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-compute-apps=pid",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                token = line.strip()
                if not token or not token.isdigit():
                    continue
                pid = int(token)
                if pid in protected_pids:
                    skipped_pids.append(pid)
                    continue
                try:
                    os.kill(pid, signal.SIGKILL)
                    killed_gpu_pids.append(pid)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    skipped_pids.append(pid)
        else:
            nvidia_error = res.stderr.strip() or f"exit={res.returncode}"
    except (OSError, subprocess.SubprocessError) as exc:
        nvidia_error = str(exc)

    if wait_seconds > 0 and (pkill_rc == 0 or killed_gpu_pids):
        time.sleep(wait_seconds)

    gpu_memory = ""
    try:
        mem = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if mem.returncode == 0:
            gpu_memory = mem.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass

    return {
        "pkill_prefix": env_prefix,
        "pkill_rc": pkill_rc,
        "killed_gpu_pids": killed_gpu_pids,
        "skipped_pids": skipped_pids,
        "nvidia_error": nvidia_error,
        "gpu_memory": gpu_memory,
    }


# ---------------------------------------------------------------------------
# vLLM-Omni Server Lifecycle & HTTP Session Pooling (Constraint #3)
# ---------------------------------------------------------------------------


def create_pooled_session(concurrency: int = DEFAULT_CONCURRENCY):
    """Create a requests.Session with pool_connections & pool_maxsize >= C + 16."""
    import requests
    from requests.adapters import HTTPAdapter

    pool_size = max(16, int(concurrency) + 16)
    session = requests.Session()
    adapter = HTTPAdapter(
        pool_connections=pool_size,
        pool_maxsize=pool_size,
        max_retries=0,  # Retries are explicitly controlled with QA + exponential backoff.
    )
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def start_vllm_omni_server(
    model_id: str,
    deploy_yaml: Path | str,
    *,
    port: int = DEFAULT_SERVER_PORT,
    omni_env: str = DEFAULT_OMNI_ENV,
    log_path: Path | str = "/content/vllm_omni_server.log",
    startup_timeout: int = 420,
    clean_before_start: bool = True,
) -> tuple[subprocess.Popen, dict[str, Any]]:
    """Start vLLM-Omni server in background and wait until GET /v1/audio/voices == 200."""
    import requests

    if clean_before_start:
        kill_vllm_gpu_processes(omni_env)

    vllm_bin = Path(omni_env) / "bin" / "vllm"
    if not vllm_bin.is_file():
        raise FileNotFoundError(f"vllm binary not found at {vllm_bin}; run environment setup first")

    deploy_path = Path(deploy_yaml)
    if not deploy_path.is_file():
        raise FileNotFoundError(f"Deploy config YAML not found: {deploy_path}")

    log_file = Path(log_path)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_handle = log_file.open("w", encoding="utf-8", errors="replace")

    cmd = [
        str(vllm_bin),
        "serve",
        model_id,
        "--omni",
        "--deploy-config",
        str(deploy_path),
        "--port",
        str(port),
        "--trust-remote-code",
    ]
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        cmd,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        env=env,
        start_new_session=True,
    )

    probe_url = f"http://127.0.0.1:{port}/v1/audio/voices"
    started = time.monotonic()
    last_error = ""
    while time.monotonic() - started < startup_timeout:
        rc = proc.poll()
        if rc is not None:
            log_handle.close()
            tail = _tail_file(log_file, 60)
            raise RuntimeError(
                f"vLLM-Omni server exited early (code={rc}). Log tail ({log_file}):\n{tail}"
            )
        try:
            resp = requests.get(probe_url, timeout=3)
            if resp.status_code == 200:
                elapsed = time.monotonic() - started
                return proc, {
                    "pid": proc.pid,
                    "model_id": model_id,
                    "port": port,
                    "probe_url": probe_url,
                    "startup_seconds": round(elapsed, 2),
                    "log_path": str(log_file),
                    "voices_response": _safe_json(resp),
                }
            last_error = f"HTTP {resp.status_code}"
        except Exception as exc:
            last_error = type(exc).__name__
        time.sleep(2.0)

    log_handle.close()
    tail = _tail_file(log_file, 60)
    kill_vllm_gpu_processes(omni_env)
    raise TimeoutError(
        f"vLLM-Omni server did not become ready within {startup_timeout}s "
        f"(last={last_error}). Log tail:\n{tail}"
    )


def _tail_file(path: Path, lines: int = 50) -> str:
    try:
        content = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(content[-lines:])
    except OSError:
        return "<log unreadable>"


def _safe_json(response) -> Any:
    try:
        return response.json()
    except Exception:
        return response.text[:500]


# ---------------------------------------------------------------------------
# Voice Bank Discovery, Validation, Normalization & ICL Registration
# ---------------------------------------------------------------------------


@dataclass
class VoiceEntry:
    voice_id: str
    wav_path: Path
    txt_path: Path
    ref_text: str
    voice_sha256: str
    duration: float | None = None
    sample_rate: int | None = None
    rms: float | None = None
    active_ratio: float | None = None


def validate_wav_audio(
    wav_bytes_or_path: bytes | Path | str,
    *,
    text: str | None = None,
    min_duration: float = QA_MIN_DURATION_SEC,
    max_duration: float | None = None,
    min_rms: float = QA_MIN_RMS,
    min_active_ratio: float = QA_MIN_ACTIVE_RATIO,
    active_threshold: float = QA_ACTIVE_AMPLITUDE,
) -> dict[str, Any]:
    """Validate WAV audio quality (Constraint #4).

    Checks:
      1. Decodable by soundfile without error
      2. Non-empty, positive sample rate, 100% finite (no NaN / Inf)
      3. Reasonable duration (lower bound + optional/text-derived upper bound)
      4. RMS > 0.005 and active ratio (|x| > 0.01) > 10%
    """
    import numpy as np
    import soundfile as sf

    try:
        if isinstance(wav_bytes_or_path, (bytes, bytearray, memoryview)):
            audio, sr = sf.read(io.BytesIO(wav_bytes_or_path), dtype="float32", always_2d=False)
        else:
            audio, sr = sf.read(str(wav_bytes_or_path), dtype="float32", always_2d=False)
    except Exception as exc:
        return {"ok": False, "reason": f"soundfile decode failed: {exc}"}

    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0 or not sr or sr <= 0:
        return {"ok": False, "reason": "empty audio or invalid sample rate"}

    if arr.ndim > 1:
        arr = np.mean(arr, axis=1, dtype=np.float32)

    if not bool(np.all(np.isfinite(arr))):
        return {"ok": False, "reason": "audio contains NaN or Inf values"}

    duration = float(len(arr)) / float(sr)
    rms = float(np.sqrt(np.mean(np.square(arr, dtype=np.float64))))
    peak = float(np.max(np.abs(arr)))
    active_ratio = float(np.mean(np.abs(arr) > active_threshold))

    effective_min = float(min_duration)
    effective_max = max_duration
    if text is not None:
        words = re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?", text)
        word_count = len(words)
        if word_count >= 4:
            # English narration averages ~2.2-3.2 words/s; allow generous 0.08s/w floor
            # and 1.35s/w + 10s ceiling to catch truncated or runaway hallucinated audio.
            effective_min = max(effective_min, min(2.0, word_count * 0.08))
            if effective_max is None:
                effective_max = max(15.0, word_count * 1.35 + 10.0)
        elif effective_max is None:
            effective_max = 20.0

    reasons = []
    if duration < effective_min:
        reasons.append(f"duration {duration:.2f}s < min {effective_min:.2f}s")
    if effective_max is not None and duration > effective_max:
        reasons.append(f"duration {duration:.2f}s > max {effective_max:.2f}s")
    if rms <= min_rms:
        reasons.append(f"rms {rms:.5f} <= {min_rms}")
    if active_ratio <= min_active_ratio:
        reasons.append(f"active_ratio {active_ratio:.3f} <= {min_active_ratio}")

    return {
        "ok": len(reasons) == 0,
        "reason": "; ".join(reasons),
        "sample_rate": int(sr),
        "duration": round(duration, 4),
        "rms": round(rms, 6),
        "peak": round(peak, 6),
        "active_ratio": round(active_ratio, 4),
    }


def normalize_reference_audio(
    src_audio: Path | str,
    dst_wav: Path | str,
    *,
    trim_silence: bool = True,
    target_lufs: float = -16.0,
    target_sr: int = REF_TARGET_SAMPLE_RATE,
) -> dict[str, Any]:
    """Normalize any audio file into a clean 24kHz mono PCM_16 reference WAV for ICL cloning."""
    src_path = Path(src_audio)
    if not src_path.is_file():
        raise FileNotFoundError(f"Source audio not found: {src_path}")

    dst_path = Path(dst_wav)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_path.with_name(dst_path.name + f".{os.getpid()}.tmp.wav")

    filters = []
    if trim_silence:
        # Gently trim only deep digital silence (<-45dB) at edges, leaving 120ms natural room tone.
        filters.append(
            "silenceremove=start_periods=1:start_duration=0.1:start_threshold=-45dB,"
            "areverse,silenceremove=start_periods=1:start_duration=0.1:start_threshold=-45dB,areverse"
        )
    # Single-pass EBU R128 loudness normalization with safe true-peak ceiling (-1.5 dBTP).
    filters.append(f"loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=9")

    cmd = [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(src_path),
        "-af",
        ",".join(filters),
        "-ac",
        "1",
        "-ar",
        str(int(target_sr)),
        "-c:a",
        "pcm_s16le",
        str(tmp),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
        qa = validate_wav_audio(
            tmp,
            min_duration=REF_MIN_DURATION_SEC,
            max_duration=REF_MAX_DURATION_SEC,
        )
        os.replace(tmp, dst_path)
    finally:
        tmp.unlink(missing_ok=True)

    duration = qa.get("duration", 0.0)
    qa["ideal_duration_ok"] = REF_IDEAL_MIN_SEC <= duration <= REF_IDEAL_MAX_SEC
    qa["output_path"] = str(dst_path)
    return qa


def save_voice_to_bank(
    voices_dir: Path | str,
    voice_id: str,
    wav_source: Path | str | bytes,
    ref_text: str,
    *,
    channel_name: str = "",
    source_type: str = "manual",
    instructions: str = "",
    normalize: bool = True,
    trim_silence: bool = True,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Validate and save `<voice_id>.wav`, `<voice_id>.txt`, and `voice_bank.json` entry."""
    clean_id = voice_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", clean_id):
        raise ValueError(
            f"Invalid voice_id {voice_id!r}: use 1-64 ASCII letters, digits, '_' or '-' starting with alphanumeric"
        )
    clean_text = " ".join(ref_text.strip().split())
    if not clean_text:
        raise ValueError("ref_text must be non-empty exact transcript of the reference audio")

    vdir = Path(voices_dir)
    vdir.mkdir(parents=True, exist_ok=True)
    wav_dst = vdir / f"{clean_id}.wav"
    txt_dst = vdir / f"{clean_id}.txt"

    if not overwrite and (wav_dst.exists() or txt_dst.exists()):
        raise FileExistsError(f"Voice {clean_id!r} already exists in {vdir}")

    with tempfile.TemporaryDirectory(prefix="voice-bank-") as td:
        if isinstance(wav_source, (bytes, bytearray, memoryview)):
            raw_in = Path(td) / "input.wav"
            raw_in.write_bytes(bytes(wav_source))
        else:
            raw_in = Path(wav_source)
            if not raw_in.is_file():
                raise FileNotFoundError(raw_in)

        staged_wav = Path(td) / f"{clean_id}.wav"
        if normalize:
            qa = normalize_reference_audio(raw_in, staged_wav, trim_silence=trim_silence)
        else:
            shutil.copyfile(raw_in, staged_wav)
            qa = validate_wav_audio(
                staged_wav,
                min_duration=REF_MIN_DURATION_SEC,
                max_duration=REF_MAX_DURATION_SEC,
            )
            qa["ideal_duration_ok"] = REF_IDEAL_MIN_SEC <= qa.get("duration", 0.0) <= REF_IDEAL_MAX_SEC

        if not qa.get("ok"):
            raise ValueError(f"Reference audio failed QA for {clean_id!r}: {qa.get('reason')}")

        copy_file_atomic(staged_wav, wav_dst)

    tmp_txt = txt_dst.with_name(txt_dst.name + ".tmp")
    try:
        tmp_txt.write_text(clean_text + "\n", encoding="utf-8")
        os.replace(tmp_txt, txt_dst)
    finally:
        tmp_txt.unlink(missing_ok=True)

    wav_sha = sha256_file(wav_dst)
    txt_sha = sha256_file(txt_dst)

    # Update persistent voice_bank.json registry
    registry_path = vdir / "voice_bank.json"
    registry: dict[str, Any] = {"version": 1, "voices": {}}
    if registry_path.is_file():
        try:
            loaded = json.loads(registry_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("voices"), dict):
                registry = loaded
        except (OSError, ValueError):
            pass

    entry_meta = {
        "voice_id": clean_id,
        "channel_name": channel_name.strip() or clean_id,
        "source_type": source_type,
        "instructions": instructions.strip(),
        "ref_text": clean_text,
        "wav_file": wav_dst.name,
        "txt_file": txt_dst.name,
        "wav_sha256": wav_sha,
        "txt_sha256": txt_sha,
        "duration": qa["duration"],
        "sample_rate": qa["sample_rate"],
        "rms": qa["rms"],
        "active_ratio": qa["active_ratio"],
        "updated_at": utc_now_iso(),
    }
    registry["voices"][clean_id] = entry_meta
    registry["updated_at"] = utc_now_iso()
    write_json_atomic(registry_path, registry)
    return entry_meta


def discover_voice_bank(
    voices_dir: Path | str,
    *,
    validate_audio: bool = True,
) -> tuple[dict[str, VoiceEntry], list[dict[str, str]]]:
    """Scan Google Drive `voices/` for `<voice_id>.wav` + `<voice_id>.txt` pairs."""
    vdir = Path(voices_dir)
    if not vdir.is_dir():
        raise FileNotFoundError(f"Voices directory not found: {vdir}")

    voices: dict[str, VoiceEntry] = {}
    issues: list[dict[str, str]] = []

    for wav_path in sorted(vdir.iterdir()):
        if not wav_path.is_file() or is_ignored_junk(wav_path.name):
            continue
        if wav_path.suffix.lower() != ".wav":
            continue
        voice_id = wav_path.stem
        txt_path = wav_path.with_suffix(".txt")
        if not txt_path.is_file():
            issues.append({"voice_id": voice_id, "error": f"Missing transcript file {txt_path.name}"})
            continue
        try:
            ref_text = " ".join(txt_path.read_text(encoding="utf-8-sig").strip().split())
        except (OSError, UnicodeError) as exc:
            issues.append({"voice_id": voice_id, "error": f"Unreadable transcript: {exc}"})
            continue
        if not ref_text:
            issues.append({"voice_id": voice_id, "error": f"Empty ref_text in {txt_path.name}"})
            continue

        qa: dict[str, Any] = {}
        if validate_audio:
            qa = validate_wav_audio(
                wav_path,
                min_duration=REF_MIN_DURATION_SEC,
                max_duration=REF_MAX_DURATION_SEC,
            )
            if not qa.get("ok"):
                issues.append({"voice_id": voice_id, "error": f"Audio QA failed: {qa.get('reason')}"})
                continue

        combined_sha = hashlib.sha256(
            f"{sha256_file(wav_path)}:{sha256_bytes(ref_text.encode('utf-8'))}".encode("utf-8")
        ).hexdigest()
        voices[voice_id] = VoiceEntry(
            voice_id=voice_id,
            wav_path=wav_path,
            txt_path=txt_path,
            ref_text=ref_text,
            voice_sha256=combined_sha,
            duration=qa.get("duration"),
            sample_rate=qa.get("sample_rate"),
            rms=qa.get("rms"),
            active_ratio=qa.get("active_ratio"),
        )

    return voices, issues


def register_voices_with_server(
    voices: dict[str, VoiceEntry],
    *,
    base_url: str = f"http://127.0.0.1:{DEFAULT_SERVER_PORT}",
    session=None,
    server_log_path: Path | str | None = None,
    timeout: float = 60.0,
) -> list[dict[str, Any]]:
    """Register all channel voices once after startup via POST /v1/audio/voices (ICL mode)."""
    sess = session or create_pooled_session(max(8, len(voices)))
    url = base_url.rstrip("/") + "/v1/audio/voices"
    results: list[dict[str, Any]] = []

    for voice_id, entry in voices.items():
        with entry.wav_path.open("rb") as audio_fh:
            files = {"audio_sample": (f"{voice_id}.wav", audio_fh, "audio/wav")}
            data = {
                "name": voice_id,
                "consent": "owner_self_authorized",
                "ref_text": entry.ref_text,
            }
            resp = sess.post(url, files=files, data=data, timeout=timeout)
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"Failed to register voice {voice_id!r} (HTTP {resp.status_code}): {resp.text[:500]}"
            )
        icl_verified = None
        if server_log_path and Path(server_log_path).is_file():
            try:
                log_text = Path(server_log_path).read_text(encoding="utf-8", errors="replace")
                icl_verified = f"uploaded voice: {voice_id} (icl=True)" in log_text
            except OSError:
                icl_verified = None
        results.append(
            {
                "voice_id": voice_id,
                "status_code": resp.status_code,
                "duration": entry.duration,
                "ref_words": len(entry.ref_text.split()),
                "icl_verified_in_log": icl_verified,
                "response": _safe_json(resp),
            }
        )
    return results


# ---------------------------------------------------------------------------
# FishAudioZIPStudio 100%-Compatible ZIP Input / Manifest / Output Contract
# ---------------------------------------------------------------------------


def _import_repo_contract():
    """Import authoritative contract functions from this repo's `scripts/` package."""
    from extract_input_zip import validated_members
    from fish_audio_only import collect_inputs, locate_narration, prepare_manifest, prepare_zip
    from fish_tts import final_fish_text, strip_slide_headings

    return {
        "validated_members": validated_members,
        "collect_inputs": collect_inputs,
        "locate_narration": locate_narration,
        "prepare_manifest": prepare_manifest,
        "prepare_zip": prepare_zip,
        "final_fish_text": final_fish_text,
        "strip_slide_headings": strip_slide_headings,
    }


def validate_manifest_checked(manifest_path: Path) -> dict[str, Any]:
    """Run the authoritative scripts/validate_manifest.py validator and attach manifest_sha256."""
    validator = REPO_ROOT / "scripts" / "validate_manifest.py"
    if not validator.is_file():
        raise FileNotFoundError(f"Authoritative validator not found: {validator}")

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    existing_py = env.get("PYTHONPATH", "")
    py_paths = [str(REPO_ROOT), str(REPO_ROOT / "scripts")]
    if existing_py:
        py_paths.append(existing_py)
    env["PYTHONPATH"] = os.pathsep.join(py_paths)

    proc = subprocess.run(
        [sys.executable, "-B", str(validator), str(manifest_path)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    if proc.returncode != 0:
        raise ValueError(
            f"validate_manifest.py failed (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
        )
    checked = json.loads(proc.stdout)
    if checked.get("ok") is not True:
        raise ValueError("Manifest validation did not return ok=true")
    checked["manifest_sha256"] = sha256_file(manifest_path)
    return checked


def strip_slide_headings_safe(text: str) -> str:
    text = _HOOK_HEADING_LINE_RE.sub("", text)
    text = _SLIDE_BRACKETED_PREFIX_RE.sub("", text)
    text = _SLIDE_HEADING_LINE_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def clean_text_for_qwen_tts(
    segment: dict[str, Any],
    *,
    language: str = "en",
) -> str:
    """Produce clean spoken text for Qwen3-TTS Base WITHOUT altering manifest/display_text.

    Key rules:
    - Always strips Fish inline emotion tags `[analytical, confident]` (Qwen3-TTS Base would
      otherwise read bracketed instructions aloud!).
    - Always strips structural Slide/Scene headings and `<|phoneme_start|>...<|phoneme_end|>`.
    - For English (`language == "en"`): starts from `display_text` and applies ONLY explicit
      `kind == "pronunciation"` overrides from `fish_pronunciation.json` (skipping Fish's
      Chinese-workaround `B2B -> BtoB` concatenation so English Qwen3-TTS reads naturally).
    - Normalizes smart quotes, typographic dashes, markdown bold/italic markers, and whitespace.
    """
    if language == "en":
        base = str(segment.get("display_text") or segment.get("tts_text") or "")
        for rep in segment.get("tts_replacements") or ():
            if isinstance(rep, dict) and rep.get("kind", "pronunciation") == "pronunciation":
                orig = str(rep.get("original", ""))
                spoken = str(rep.get("spoken", ""))
                if orig and spoken and orig in base:
                    base = base.replace(orig, spoken, 1)
    else:
        base = str(segment.get("tts_text") or segment.get("display_text") or "")

    text = strip_slide_headings_safe(base)
    text = _FISH_TAG_RE.sub(" ", text)
    text = _PHONEME_TAG_RE.sub("", text)
    text = _MD_CODE_RE.sub(r"\1", text)
    text = _MD_BOLD_RE.sub(lambda m: m.group(1) or m.group(2) or "", text)
    text = _MD_ITALIC_RE.sub(r"\1", text)

    # Normalize Unicode punctuation & whitespace for clean English prosody
    replacements = {
        "\u00a0": " ",
        "\u200b": "",
        "\ufeff": "",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u2014": ", ",  # em-dash -> natural brief pause
        "\u2013": "-",
    }
    for src_ch, dst_ch in replacements.items():
        text = text.replace(src_ch, dst_ch)

    # Preserve paragraph pauses as clean single spaces between sentences
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    text = " ".join(ln for ln in lines if ln)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r",\s*,+", ", ", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def qwen_language_name(manifest_lang: str) -> str:
    return "Chinese" if str(manifest_lang).lower().startswith("zh") else "English"


def resolve_voice_for_zip(
    zip_path: Path,
    relative_path: Path,
    registered_voices: dict[str, VoiceEntry],
    *,
    voice_routing: str = "auto",
    default_voice_id: str = "",
    channel_voice_map: dict[str, str] | None = None,
    voice_bank_registry: dict[str, Any] | None = None,
) -> str:
    """Resolve which registered `<voice_id>` should voice a given input ZIP.

    Resolution priority in `voice_routing == "auto"`:
      1. Explicit `channel_voice_map` match on top-level subfolder or ZIP stem
      2. Top-level subfolder name directly matching a registered `<voice_id>` (case-insensitive)
      3. `voice_bank.json` `channel_name` match on subfolder
      4. `metadata.json` inside the ZIP containing `"voice_id"` or `"channel"`
      5. Filename prefix `<voice_id>__...zip`
      6. `default_voice_id`
      7. If exactly 1 voice is registered, use it automatically
    """
    if not registered_voices:
        raise ValueError("No voices are registered; populate voices/ before running batch")

    lower_map = {vid.casefold(): vid for vid in registered_voices}

    if voice_routing == "fixed":
        chosen = lower_map.get(default_voice_id.strip().casefold())
        if not chosen:
            raise ValueError(
                f"voice_routing='fixed' requires valid default_voice_id; got {default_voice_id!r}, "
                f"available={sorted(registered_voices)}"
            )
        return chosen

    parts = PurePosixPath(relative_path.as_posix()).parts
    folder_candidates = list(parts[:-1])  # e.g. ["finance_daily"]
    stem = zip_path.stem

    # 1. Explicit channel_voice_map
    if channel_voice_map:
        cmap_lower = {k.strip().casefold(): v.strip() for k, v in channel_voice_map.items()}
        for key in (*folder_candidates, stem):
            mapped = cmap_lower.get(key.casefold())
            if mapped and mapped.casefold() in lower_map:
                return lower_map[mapped.casefold()]

    # 2. Subfolder name matches registered voice_id directly
    for folder in folder_candidates:
        if folder.casefold() in lower_map:
            return lower_map[folder.casefold()]

    # 3. voice_bank.json channel_name match
    if isinstance(voice_bank_registry, dict):
        voices_meta = voice_bank_registry.get("voices")
        if isinstance(voices_meta, dict):
            ch_lookup = {
                str(info.get("channel_name", "")).strip().casefold(): vid
                for vid, info in voices_meta.items()
                if isinstance(info, dict) and vid in registered_voices and info.get("channel_name")
            }
            for folder in folder_candidates:
                if folder.casefold() in ch_lookup:
                    return ch_lookup[folder.casefold()]

    # 4. Optional metadata.json inside ZIP
    try:
        with zipfile.ZipFile(zip_path) as zf:
            meta_items = [
                info
                for info in zf.infolist()
                if not info.is_dir()
                and not is_ignored_junk(info.filename)
                and PurePosixPath(info.filename).name.casefold() == "metadata.json"
                and info.file_size <= 2 * 1024 * 1024
            ]
            if len(meta_items) == 1:
                meta = json.loads(zf.read(meta_items[0]).decode("utf-8-sig"))
                if isinstance(meta, dict):
                    for key in ("voice_id", "voice", "channel"):
                        val = str(meta.get(key, "")).strip()
                        if val and val.casefold() in lower_map:
                            return lower_map[val.casefold()]
    except (OSError, ValueError, UnicodeError, zipfile.BadZipFile):
        pass

    # 5. Filename prefix `<voice_id>__rest.zip`
    if "__" in stem:
        prefix = stem.split("__", 1)[0].strip()
        if prefix.casefold() in lower_map:
            return lower_map[prefix.casefold()]

    # 6. Explicit default_voice_id
    if default_voice_id.strip():
        chosen = lower_map.get(default_voice_id.strip().casefold())
        if chosen:
            return chosen
        raise ValueError(
            f"default_voice_id={default_voice_id!r} not found in registered voices {sorted(registered_voices)}"
        )

    # 7. Single-voice fallback
    if len(registered_voices) == 1:
        return next(iter(registered_voices))

    raise ValueError(
        f"Cannot resolve voice for {relative_path}: put ZIP in a <voice_id>/ subfolder, "
        f"set channel_voice_map, or set default_voice_id. Registered voices: {sorted(registered_voices)}"
    )


# ---------------------------------------------------------------------------
# Constraint #5: Length-Balanced Interleaved Scheduling (Anti-KV-Spike)
# ---------------------------------------------------------------------------


def interleave_by_length(
    items: list[Any],
    *,
    key: Callable[[Any], int],
    num_buckets: int = 4,
) -> list[Any]:
    """Bucket tasks by text length and interleave Long/Short/Med-Long/Med-Short.

    Prevents feeding C=92 ultra-long slides into vLLM simultaneously, avoiding KV
    cache peak spikes and `Request was preempted` bursts.
    """
    n = len(items)
    if n <= 2:
        return list(items)

    sorted_items = sorted(items, key=key)
    b = max(2, min(int(num_buckets), n))
    # Partition sorted items into b balanced contiguous length quantiles
    buckets: list[list[Any]] = []
    for i in range(b):
        start = (i * n) // b
        end = ((i + 1) * n) // b
        if start < end:
            buckets.append(sorted_items[start:end])

    # Build alternating outer-in bucket draw order: longest, shortest, 2nd-longest, 2nd-shortest...
    order: list[int] = []
    left, right = 0, len(buckets) - 1
    while left <= right:
        order.append(right)
        if left != right:
            order.append(left)
        left += 1
        right -= 1

    # Reverse upper-half buckets so absolute longest pairs with absolute shortest,
    # keeping sliding-window length variance flat across the entire queue.
    mid = len(buckets) // 2
    for idx in range(mid, len(buckets)):
        buckets[idx].reverse()

    cursors = [0] * len(buckets)
    result: list[Any] = []
    while len(result) < n:
        progressed = False
        for idx in order:
            c = cursors[idx]
            if c < len(buckets[idx]):
                result.append(buckets[idx][c])
                cursors[idx] = c + 1
                progressed = True
        if not progressed:
            break
    return result


# ---------------------------------------------------------------------------
# Segment Synthesis with Audio QA + Exponential Backoff Preemption Retry
# ---------------------------------------------------------------------------


def synthesize_segment_with_retry(
    *,
    session,
    base_url: str,
    qwen_input: str,
    voice_id: str,
    tts_language: str,
    max_retries: int = DEFAULT_MAX_RETRIES,
    request_timeout: tuple[float, float] = (15.0, 300.0),
    base_backoff: float = 1.5,
) -> tuple[bytes, dict[str, Any]]:
    """Call POST /v1/audio/speech (Base ICL, stream=false), validate WAV, retry on preemption/QA fail."""
    import requests

    url = base_url.rstrip("/") + "/v1/audio/speech"
    payload = {
        "input": qwen_input,
        "voice": voice_id,
        "language": tts_language,
        "task_type": "Base",
        "response_format": "wav",
        "stream": False,
    }

    preemptions = 0
    qa_failures = 0
    last_error = ""
    total_attempts = 1 + max(0, int(max_retries))

    for attempt in range(1, total_attempts + 1):
        try:
            resp = session.post(url, json=payload, timeout=request_timeout)
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
        ) as exc:
            last_error = f"network {type(exc).__name__}: {exc}"
            if attempt < total_attempts:
                delay = base_backoff * (2 ** (attempt - 1)) + random.uniform(0.1, 0.5)
                time.sleep(delay)
                continue
            raise RuntimeError(f"Synthesis failed after {attempt} attempts: {last_error}") from exc

        if resp.status_code != 200:
            body_preview = resp.text[:400].strip()
            is_preempted = resp.status_code == 500 and "preempted" in body_preview.lower()
            if is_preempted:
                preemptions += 1
            retryable = resp.status_code in (429, 500, 502, 503, 504)
            last_error = f"HTTP {resp.status_code}: {body_preview}"
            if retryable and attempt < total_attempts:
                delay = base_backoff * (2 ** (attempt - 1)) + random.uniform(0.15, 0.65)
                time.sleep(delay)
                continue
            raise RuntimeError(
                f"Synthesis HTTP failure (attempts={attempt}, preemptions={preemptions}): {last_error}"
            )

        wav_bytes = resp.content
        qa = validate_wav_audio(wav_bytes, text=qwen_input)
        if qa.get("ok"):
            return wav_bytes, {
                "attempts": attempt,
                "preemptions": preemptions,
                "qa_failures": qa_failures,
                **qa,
            }

        qa_failures += 1
        last_error = f"Audio QA failed: {qa.get('reason')}"
        if attempt < total_attempts:
            delay = base_backoff * (2 ** (attempt - 1)) + random.uniform(0.1, 0.5)
            time.sleep(delay)
            continue

    raise RuntimeError(
        f"Synthesis exhausted retries (attempts={total_attempts}, preemptions={preemptions}, "
        f"qa_failures={qa_failures}): {last_error}"
    )


# ---------------------------------------------------------------------------
# FishAudioZIPStudio-Compatible Output ZIP Packer
# ---------------------------------------------------------------------------


def pack_compatible_zip(
    *,
    source_zip: Path,
    target_zip: Path,
    job_dir: Path,
    prefix: str,
    narration_name: str,
    source_hash: str,
    identity: str,
    extra_export_meta: dict[str, Any] | None = None,
    cleanup_work_mp3: bool = True,
) -> dict[str, Any]:
    """Copy original ZIP untouched, append 100% FishAudioZIPStudio-compatible `tts/`, verify CRC."""
    if sha256_file(source_zip) != source_hash:
        raise RuntimeError(f"Input ZIP changed during generation: {source_zip}")

    tts_dir = job_dir / "tts"
    rendered = json.loads((tts_dir / "rendered_segments.json").read_text(encoding="utf-8"))
    for seg in rendered["segments"]:
        name = Path(seg["file"]).name
        if not (tts_dir / name).is_file():
            raise RuntimeError(f"Missing generated MP3 segment: {tts_dir / name}")
        seg["file"] = "tts/" + name

    portable_json = json.dumps(rendered, ensure_ascii=False, separators=(",", ":"))

    target_zip = Path(target_zip)
    target_zip.parent.mkdir(parents=True, exist_ok=True)
    if target_zip.exists():
        raise RuntimeError(f"Output ZIP already exists; refusing overwrite: {target_zip}")

    # Stage ZIP locally if possible for fast CRC check, then atomically publish to target (Google Drive)
    temp_target = target_zip.with_name(target_zip.name + ".partial")
    with tempfile.TemporaryDirectory(prefix="colab-tts-pack-") as td:
        local_zip = Path(td) / "staged.zip"
        shutil.copyfile(source_zip, local_zip)
        if sha256_file(local_zip) != source_hash:
            raise RuntimeError("Copied source ZIP differs from original")

        with zipfile.ZipFile(
            local_zip, "a", compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as archive:
            archive.writestr(prefix + "/rendered_segments.json", portable_json)
            archive.write(job_dir / "manifest.json", prefix + "/manifest.json")
            archive.write(job_dir / "manifest-validation.json", prefix + "/manifest-validation.json")
            for seg in rendered["segments"]:
                audio = tts_dir / PurePosixPath(seg["file"]).name
                receipt = audio.with_suffix(".receipt.json")
                cached = json.loads(receipt.read_text(encoding="utf-8"))
                if sha256_file(audio) != cached["sha256"]:
                    raise RuntimeError(f"Generated audio SHA256 mismatch before export: {audio.name}")
                archive.write(audio, prefix + "/" + audio.name, compress_type=zipfile.ZIP_STORED)
                archive.write(receipt, prefix + "/" + receipt.name)

        with zipfile.ZipFile(local_zip) as archive:
            bad = archive.testzip()
            if bad is not None:
                raise RuntimeError(f"ZIP CRC validation failed at member {bad}")

        output_sha256 = sha256_file(local_zip)
        try:
            shutil.copyfile(local_zip, temp_target)
            if target_zip.exists():
                raise RuntimeError(f"Output ZIP appeared during packing: {target_zip}")
            export_record = {
                "identity": identity,
                "input_sha256": source_hash,
                "output_sha256": output_sha256,
                "narration": narration_name,
                "packed_at": utc_now_iso(),
                **(extra_export_meta or {}),
            }
            write_json_atomic(job_dir / "export.json", export_record)
            os.replace(temp_target, target_zip)
        finally:
            temp_target.unlink(missing_ok=True)

    if cleanup_work_mp3:
        for mp3_file in tts_dir.glob("*.mp3"):
            try:
                mp3_file.unlink()
            except OSError:
                pass

    return {
        "target_zip": str(target_zip),
        "output_sha256": output_sha256,
        "segments": len(rendered["segments"]),
    }


def verify_output_zip_contract(zip_path: Path | str) -> dict[str, Any]:
    """Verify an output ZIP matches FishAudioZIPStudio & FinanceVideoStudio import contracts.

    Checks CRC, safe members, exact `tts/` member set, manifest validation receipt,
    `rendered_segments.json` schema/model/tts_text, receipt SHA-256 & identity format,
    and `ffprobe` duration within 0.02s. If the ZIP also contains Style 3 media + metadata,
    invokes the authoritative `studio.validate_zip.validate` (which calls `import_precomputed_tts`).
    """
    zpath = Path(zip_path).resolve()
    contract = _import_repo_contract()

    with zipfile.ZipFile(zpath) as archive:
        bad = archive.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed at member {bad}")
        files = [item for item in contract["validated_members"](archive) if not is_ignored_junk(item.filename)]
        narration = contract["locate_narration"](archive, files)
        parent = PurePosixPath(narration.filename).parent
        prefix = (parent / "tts").as_posix()

        tts_members = {}
        for item in files:
            p = PurePosixPath(item.filename)
            if p.parent.as_posix() == prefix:
                tts_members[p.name] = item

        required_meta = {"manifest.json", "manifest-validation.json", "rendered_segments.json"}
        if not required_meta.issubset(tts_members):
            raise ValueError(f"Missing required TTS metadata files in {prefix}/: {required_meta - set(tts_members)}")

        manifest_raw = archive.read(tts_members["manifest.json"])
        manifest = json.loads(manifest_raw.decode("utf-8"))
        validation = json.loads(archive.read(tts_members["manifest-validation.json"]).decode("utf-8"))
        rendered = json.loads(archive.read(tts_members["rendered_segments.json"]).decode("utf-8"))

        if validation.get("ok") is not True or validation.get("manifest_sha256") != sha256_bytes(manifest_raw):
            raise ValueError("manifest-validation.json does not match manifest.json")
        if rendered.get("model") != COMPAT_EXPORT_MODEL:
            raise ValueError(f"Unexpected model {rendered.get('model')!r}; expected {COMPAT_EXPORT_MODEL!r}")
        if {k: v for k, v in rendered.items() if k not in ("model", "segments")} != {
            k: v for k, v in manifest.items() if k != "segments"
        }:
            raise ValueError("rendered_segments.json top-level metadata differs from manifest.json")

        allowed = set(required_meta)
        segments = rendered.get("segments", [])
        authored_segments = manifest.get("segments", [])
        if len(segments) != len(authored_segments) or not segments:
            raise ValueError("Segment count mismatch between rendered_segments.json and manifest.json")

        total_duration = 0.0
        with tempfile.TemporaryDirectory(prefix="colab-tts-verify-") as td:
            for idx, (seg, authored) in enumerate(zip(segments, authored_segments), 1):
                sid = authored["id"]
                mp3_name = f"{idx:03d}-{sid}.mp3"
                receipt_name = f"{idx:03d}-{sid}.receipt.json"
                allowed.update((mp3_name, receipt_name))
                if seg.get("file") != f"tts/{mp3_name}":
                    raise ValueError(f"Mismatched portable file path for {sid}: {seg.get('file')!r}")
                expected_tts = contract["final_fish_text"](
                    contract["strip_slide_headings"](authored["tts_text"]),
                    authored["display_text"],
                    language=manifest["language"],
                )
                if seg.get("tts_text") != expected_tts:
                    raise ValueError(f"rendered tts_text mismatch for {sid}")
                if mp3_name not in tts_members or receipt_name not in tts_members:
                    raise ValueError(f"Missing MP3 or receipt for {sid}")
                mp3_bytes = archive.read(tts_members[mp3_name])
                receipt = json.loads(archive.read(tts_members[receipt_name]).decode("utf-8"))
                if not re.fullmatch(r"[0-9a-f]{64}", str(receipt.get("identity", ""))):
                    raise ValueError(f"Invalid 64-hex receipt identity for {sid}")
                if receipt.get("sha256") != sha256_bytes(mp3_bytes):
                    raise ValueError(f"MP3 SHA256 mismatch for {sid}")
                tmp_mp3 = Path(td) / mp3_name
                tmp_mp3.write_bytes(mp3_bytes)
                measured = ffprobe_duration(tmp_mp3)
                for declared in (receipt.get("duration"), seg.get("raw_duration")):
                    if (
                        not isinstance(declared, (int, float))
                        or isinstance(declared, bool)
                        or not math.isfinite(declared)
                        or abs(measured - declared) > 0.02
                    ):
                        raise ValueError(f"MP3 duration drift > 0.02s for {sid}: measured={measured}, declared={declared}")
                total_duration += measured

        if set(tts_members.keys()) != allowed:
            raise ValueError(
                f"Unexpected or incomplete files in {prefix}/: "
                f"extra={set(tts_members.keys()) - allowed}, missing={allowed - set(tts_members.keys())}"
            )

        has_metadata = any(
            PurePosixPath(i.filename).name.casefold() == "metadata.json" for i in files
        )
        has_media = any(
            PurePosixPath(i.filename).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".mp4"}
            for i in files
        )

    style3_validated = False
    if has_metadata and has_media:
        from extract_input_zip import extract as extract_zip
        from pipeline.contract import load_input
        from pipeline.stages import import_precomputed_tts

        with tempfile.TemporaryDirectory(prefix="colab-tts-style3-check-") as td:
            folder = extract_zip(zpath, Path(td))
            job = Path(td) / "job"
            inputs = load_input(folder, REPO_ROOT, job, visual_theme="style3")
            imported = import_precomputed_tts({"job": job, "input": inputs})
            if not imported:
                raise ValueError("import_precomputed_tts did not import any segments")
        style3_validated = True

    return {
        "ok": True,
        "zip": str(zpath),
        "prefix": prefix,
        "segments": len(segments),
        "total_duration": round(total_duration, 3),
        "style3_import_validated": style3_validated,
    }


# ---------------------------------------------------------------------------
# Cross-ZIP Continuous Batching Production Engine with Drive Checkpointing
# ---------------------------------------------------------------------------


@dataclass
class SegmentTask:
    job_key: str
    relative_posix: str
    seg_index: int  # 0-based
    segment: dict[str, Any]
    segment_id: str
    qwen_input: str
    voice_id: str
    tts_language: str
    identity: str
    mp3_path: Path
    receipt_path: Path
    duration: float | None = None
    status: str = "pending"  # pending | cached | generated | failed
    qa: dict[str, Any] = field(default_factory=dict)
    error: str = ""


@dataclass
class ZipJobPlan:
    index: int
    source_zip: Path
    relative_path: Path
    target_zip: Path
    voice_id: str
    voice_sha256: str
    source_hash: str
    identity: str
    job_dir: Path
    status: str = "pending"  # skipped_complete | skipped_invalid | pending | packed | partial_failed
    error: str = ""
    prefix: str = ""
    narration_name: str = ""
    manifest: dict[str, Any] | None = None
    tasks: list[SegmentTask] = field(default_factory=list)


def segment_cache_identity(
    *,
    model_id: str,
    voice_id: str,
    voice_sha256: str,
    qwen_input: str,
    tts_language: str,
) -> str:
    payload = {
        "engine": "qwen3-tts-vllm-omni",
        "model": model_id,
        "voice_id": voice_id,
        "voice_sha256": voice_sha256,
        "qwen_input": qwen_input,
        "language": tts_language,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def plan_batch_jobs(
    *,
    sources: list[Path | str],
    output_dir: Path | str,
    work_dir: Path | str,
    registered_voices: dict[str, VoiceEntry],
    language: str = "en",
    voice_routing: str = "auto",
    default_voice_id: str = "",
    channel_voice_map: dict[str, str] | None = None,
    voice_bank_registry: dict[str, Any] | None = None,
    model_id: str = QWEN_BASE_MODEL,
) -> list[ZipJobPlan]:
    """Inspect all input ZIPs, validate manifests, detect Drive checkpoints & cached slides."""
    contract = _import_repo_contract()
    output_path = Path(output_dir).resolve()
    work_path = Path(work_dir).resolve()
    output_path.mkdir(parents=True, exist_ok=True)
    work_path.mkdir(parents=True, exist_ok=True)

    collected = contract["collect_inputs"](sources, output_path)
    plans: list[ZipJobPlan] = []

    for idx, (src_file, relative) in enumerate(collected, 1):
        rel_posix = relative.as_posix()
        target_zip = output_path / relative
        source_hash = sha256_file(src_file)

        try:
            voice_id = resolve_voice_for_zip(
                src_file,
                relative,
                registered_voices,
                voice_routing=voice_routing,
                default_voice_id=default_voice_id,
                channel_voice_map=channel_voice_map,
                voice_bank_registry=voice_bank_registry,
            )
        except Exception as exc:
            plans.append(
                ZipJobPlan(
                    index=idx,
                    source_zip=src_file,
                    relative_path=relative,
                    target_zip=target_zip,
                    voice_id="",
                    voice_sha256="",
                    source_hash=source_hash,
                    identity="",
                    job_dir=work_path / f"unrouted-{idx:04d}",
                    status="skipped_invalid",
                    error=str(exc),
                )
            )
            continue

        voice_entry = registered_voices[voice_id]
        job_identity = hashlib.sha256(
            json.dumps(
                [rel_posix, source_hash, voice_id, voice_entry.voice_sha256, model_id, language],
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        job_dir = work_path / job_identity
        job_dir.mkdir(parents=True, exist_ok=True)

        # Resume check #1: already-packed output ZIP verified by export.json
        if target_zip.exists():
            receipt_path = job_dir / "export.json"
            saved = None
            if receipt_path.is_file():
                try:
                    saved = json.loads(receipt_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    saved = None
            if (
                isinstance(saved, dict)
                and saved.get("identity") == job_identity
                and saved.get("output_sha256") == sha256_file(target_zip)
            ):
                plans.append(
                    ZipJobPlan(
                        index=idx,
                        source_zip=src_file,
                        relative_path=relative,
                        target_zip=target_zip,
                        voice_id=voice_id,
                        voice_sha256=voice_entry.voice_sha256,
                        source_hash=source_hash,
                        identity=job_identity,
                        job_dir=job_dir,
                        status="skipped_complete",
                    )
                )
                continue
            plans.append(
                ZipJobPlan(
                    index=idx,
                    source_zip=src_file,
                    relative_path=relative,
                    target_zip=target_zip,
                    voice_id=voice_id,
                    voice_sha256=voice_entry.voice_sha256,
                    source_hash=source_hash,
                    identity=job_identity,
                    job_dir=job_dir,
                    status="skipped_invalid",
                    error="Output ZIP already exists and could not be verified against export.json",
                )
            )
            continue

        # Prepare and validate Fish-compatible manifest
        try:
            manifest, prefix, narration_name = contract["prepare_zip"](src_file, job_dir, language)
            manifest_path = job_dir / "manifest.json"
            if manifest_path.is_file():
                if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
                    raise ValueError("Existing manifest.json differs from current input ZIP")
            else:
                write_json_atomic(manifest_path, manifest, compact=True)
            checked = validate_manifest_checked(manifest_path)
            write_json_atomic(job_dir / "manifest-validation.json", checked)
        except (
            ValueError,
            UnicodeError,
            zipfile.BadZipFile,
            zlib.error,
            EOFError,
            subprocess.CalledProcessError,
        ) as exc:
            plans.append(
                ZipJobPlan(
                    index=idx,
                    source_zip=src_file,
                    relative_path=relative,
                    target_zip=target_zip,
                    voice_id=voice_id,
                    voice_sha256=voice_entry.voice_sha256,
                    source_hash=source_hash,
                    identity=job_identity,
                    job_dir=job_dir,
                    status="skipped_invalid",
                    error=str(exc),
                )
            )
            continue

        tts_dir = job_dir / "tts"
        tts_dir.mkdir(parents=True, exist_ok=True)
        manifest_lang = manifest.get("language", "en")
        tts_lang = qwen_language_name(manifest_lang)

        tasks: list[SegmentTask] = []
        for seg_idx, seg in enumerate(manifest["segments"]):
            seg_id = str(seg.get("id") or f"seg-{seg_idx + 1:03d}")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", seg_id):
                raise ValueError(f"Unsafe segment id: {seg_id}")
            qwen_input = clean_text_for_qwen_tts(seg, language=manifest_lang)
            if not qwen_input:
                raise ValueError(f"{rel_posix} {seg_id}: empty narration text after cleaning")

            seg_identity = segment_cache_identity(
                model_id=model_id,
                voice_id=voice_id,
                voice_sha256=voice_entry.voice_sha256,
                qwen_input=qwen_input,
                tts_language=tts_lang,
            )
            mp3_path = tts_dir / f"{seg_idx + 1:03d}-{seg_id}.mp3"
            receipt_path = mp3_path.with_suffix(".receipt.json")

            # Resume check #2: reuse verified cached slide on Google Drive
            status = "pending"
            duration = None
            if mp3_path.is_file() and receipt_path.is_file():
                try:
                    cached = json.loads(receipt_path.read_text(encoding="utf-8"))
                    if (
                        isinstance(cached, dict)
                        and cached.get("identity") == seg_identity
                        and cached.get("sha256") == sha256_file(mp3_path)
                    ):
                        measured = ffprobe_duration(mp3_path)
                        declared = cached.get("duration")
                        if (
                            isinstance(declared, (int, float))
                            and not isinstance(declared, bool)
                            and math.isfinite(declared)
                            and abs(measured - declared) <= 0.02
                        ):
                            status = "cached"
                            duration = measured
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    # Corrupted or stale partial segment from prior crash: clean and regenerate
                    mp3_path.unlink(missing_ok=True)
                    receipt_path.unlink(missing_ok=True)
            elif mp3_path.exists() or receipt_path.exists():
                mp3_path.unlink(missing_ok=True)
                receipt_path.unlink(missing_ok=True)

            tasks.append(
                SegmentTask(
                    job_key=job_identity,
                    relative_posix=rel_posix,
                    seg_index=seg_idx,
                    segment=seg,
                    segment_id=seg_id,
                    qwen_input=qwen_input,
                    voice_id=voice_id,
                    tts_language=tts_lang,
                    identity=seg_identity,
                    mp3_path=mp3_path,
                    receipt_path=receipt_path,
                    duration=duration,
                    status=status,
                )
            )

        plans.append(
            ZipJobPlan(
                index=idx,
                source_zip=src_file,
                relative_path=relative,
                target_zip=target_zip,
                voice_id=voice_id,
                voice_sha256=voice_entry.voice_sha256,
                source_hash=source_hash,
                identity=job_identity,
                job_dir=job_dir,
                status="pending",
                prefix=prefix,
                narration_name=narration_name,
                manifest=manifest,
                tasks=tasks,
            )
        )

    return plans


def _finalize_zip_rendered_manifest(plan: ZipJobPlan) -> None:
    """Write FishAudioZIPStudio-compatible `tts/rendered_segments.json`."""
    assert plan.manifest is not None
    contract = _import_repo_contract()
    strip_headings = contract["strip_slide_headings"]
    final_fish_text = contract["final_fish_text"]
    manifest_lang = "en" if plan.manifest.get("language") == "en" else "zh"

    rendered_segments = []
    for task in plan.tasks:
        assert task.duration is not None
        stripped = strip_headings(str(task.segment.get("tts_text", "")))
        rendered_segments.append(
            {
                **task.segment,
                "id": task.segment_id,
                "tts_text": final_fish_text(
                    stripped, task.segment["display_text"], language=manifest_lang
                ),
                "display_text": task.segment["display_text"],
                "file": str(task.mp3_path),
                "raw_duration": task.duration,
            }
        )

    result = {
        **plan.manifest,
        "segments": rendered_segments,
        "model": COMPAT_EXPORT_MODEL,
    }
    write_json_atomic(plan.job_dir / "tts" / "rendered_segments.json", result, compact=True)


def run_batch_production(
    plans: list[ZipJobPlan],
    *,
    work_dir: Path | str,
    base_url: str = f"http://127.0.0.1:{DEFAULT_SERVER_PORT}",
    concurrency: int = DEFAULT_CONCURRENCY,
    max_retries: int = DEFAULT_MAX_RETRIES,
    wave_target_segments: int | None = None,
    cleanup_work_mp3: bool = True,
    model_id: str = QWEN_BASE_MODEL,
    cu_per_hour: float = DEFAULT_L4_CU_PER_HOUR,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    log_interval_seconds: float = 10.0,
) -> dict[str, Any]:
    """Execute Cross-ZIP Continuous Batching synthesis, real-time Drive flush & ZIP packing."""
    conc = max(1, int(concurrency))
    work_path = Path(work_dir).resolve()
    work_path.mkdir(parents=True, exist_ok=True)
    checkpoint_path = work_path / "checkpoint.json"
    failed_path = work_path / "failed_segments.json"

    session = create_pooled_session(conc)
    started = time.monotonic()

    pending_plans = [p for p in plans if p.status == "pending"]
    stats = {
        "started_at": utc_now_iso(),
        "model_id": model_id,
        "concurrency": conc,
        "total_zips": len(plans),
        "skipped_complete": sum(1 for p in plans if p.status == "skipped_complete"),
        "skipped_invalid": sum(1 for p in plans if p.status == "skipped_invalid"),
        "packed_zips": 0,
        "failed_zips": 0,
        "total_segments_in_pending": sum(len(p.tasks) for p in pending_plans),
        "cached_segments": sum(
            1 for p in pending_plans for t in p.tasks if t.status == "cached"
        ),
        "generated_segments": 0,
        "failed_segments": 0,
        "preemptions": 0,
        "qa_failures": 0,
        "audio_seconds_generated": 0.0,
        "audio_seconds_total": sum(
            t.duration or 0.0 for p in pending_plans for t in p.tasks if t.status == "cached"
        ),
    }

    failed_records: list[dict[str, Any]] = []
    state_lock = threading.Lock()
    last_log_ts = started

    def save_checkpoint(force: bool = False) -> None:
        nonlocal last_log_ts
        now = time.monotonic()
        elapsed = max(0.001, now - started)
        audio_hrs = stats["audio_seconds_generated"] / 3600.0
        wall_hrs = elapsed / 3600.0
        rtf = stats["audio_seconds_generated"] / elapsed
        est_cu = wall_hrs * cu_per_hour
        h_per_cu = audio_hrs / est_cu if est_cu > 0 else 0.0

        snapshot = {
            "updated_at": utc_now_iso(),
            "elapsed_seconds": round(elapsed, 2),
            "effective_rtf": round(rtf, 2),
            "estimated_cu_used": round(est_cu, 4),
            "estimated_hours_per_cu": round(h_per_cu, 2),
            "stats": dict(stats),
            "jobs": [
                {
                    "relative": p.relative_path.as_posix(),
                    "voice_id": p.voice_id,
                    "identity": p.identity,
                    "status": p.status,
                    "segments_total": len(p.tasks),
                    "segments_done": sum(1 for t in p.tasks if t.status in ("cached", "generated")),
                    "segments_failed": sum(1 for t in p.tasks if t.status == "failed"),
                    "error": p.error,
                }
                for p in plans
            ],
        }
        write_json_atomic(checkpoint_path, snapshot)
        if failed_records:
            write_json_atomic(failed_path, {"updated_at": utc_now_iso(), "failures": failed_records})
        elif failed_path.exists():
            failed_path.unlink(missing_ok=True)

        if force or (now - last_log_ts >= log_interval_seconds):
            last_log_ts = now
            if progress_callback is not None:
                progress_callback(snapshot)
            else:
                done_seg = stats["cached_segments"] + stats["generated_segments"]
                tot_seg = stats["total_segments_in_pending"]
                print(
                    f"[Progress] ZIPs packed={stats['packed_zips']}/{len(pending_plans)} | "
                    f"Slides={done_seg}/{tot_seg} (gen={stats['generated_segments']}, "
                    f"fail={stats['failed_segments']}, preempt={stats['preemptions']}) | "
                    f"Audio={stats['audio_seconds_generated']/60:.1f}min | "
                    f"RTF={rtf:.1f}x ({h_per_cu:.1f} h/CU)",
                    flush=True,
                )

    def maybe_pack_plan(plan: ZipJobPlan) -> None:
        if plan.status != "pending":
            return
        if any(t.status == "pending" for t in plan.tasks):
            return
        failed_in_plan = [t for t in plan.tasks if t.status == "failed"]
        if failed_in_plan:
            plan.status = "partial_failed"
            plan.error = f"{len(failed_in_plan)} segment(s) failed synthesis; re-run to resume"
            write_json_atomic(
                plan.job_dir / "failed_segments.json",
                {
                    "relative": plan.relative_path.as_posix(),
                    "voice_id": plan.voice_id,
                    "failures": [
                        {
                            "segment_id": t.segment_id,
                            "index": t.seg_index + 1,
                            "error": t.error,
                            "qwen_input": t.qwen_input,
                        }
                        for t in failed_in_plan
                    ],
                },
            )
            with state_lock:
                stats["failed_zips"] += 1
            return

        # All segments succeeded! Write rendered_segments.json and pack ZIP immediately.
        try:
            _finalize_zip_rendered_manifest(plan)
            audio_total = sum(t.duration or 0.0 for t in plan.tasks)
            pack_compatible_zip(
                source_zip=plan.source_zip,
                target_zip=plan.target_zip,
                job_dir=plan.job_dir,
                prefix=plan.prefix,
                narration_name=plan.narration_name,
                source_hash=plan.source_hash,
                identity=plan.identity,
                extra_export_meta={
                    "engine": "qwen3-tts-vllm-omni",
                    "qwen_model": model_id,
                    "voice_id": plan.voice_id,
                    "audio_seconds": round(audio_total, 3),
                },
                cleanup_work_mp3=cleanup_work_mp3,
            )
            (plan.job_dir / "failed_segments.json").unlink(missing_ok=True)
            plan.status = "packed"
            with state_lock:
                stats["packed_zips"] += 1
            print(
                f"[Packed] {plan.relative_path.as_posix()} "
                f"(voice={plan.voice_id}, slides={len(plan.tasks)}, audio={audio_total:.1f}s)",
                flush=True,
            )
        except Exception as exc:
            plan.status = "partial_failed"
            plan.error = f"Pack failed: {exc}"
            with state_lock:
                stats["failed_zips"] += 1
            print(f"[Pack Error] {plan.relative_path.as_posix()}: {exc}", flush=True)

    # First, pack any pending plans that already have 100% cached segments from a prior run!
    for plan in pending_plans:
        if all(t.status == "cached" for t in plan.tasks):
            maybe_pack_plan(plan)

    remaining_plans = [p for p in pending_plans if p.status == "pending"]
    save_checkpoint(force=True)

    # Group remaining plans into waves so L4 stays saturated at C=92 while finished ZIPs
    # flush progressively to Google Drive instead of waiting until the very end of the batch.
    target_wave_segs = wave_target_segments or max(conc * 4, 360)
    waves: list[list[ZipJobPlan]] = []
    cur_wave: list[ZipJobPlan] = []
    cur_count = 0
    for plan in remaining_plans:
        fresh_cnt = sum(1 for t in plan.tasks if t.status == "pending")
        if cur_wave and cur_count + fresh_cnt > target_wave_segs and cur_count >= conc:
            waves.append(cur_wave)
            cur_wave = []
            cur_count = 0
        cur_wave.append(plan)
        cur_count += fresh_cnt
    if cur_wave:
        waves.append(cur_wave)

    local_stage_dir = Path(tempfile.mkdtemp(prefix="colab-tts-stage-"))
    plan_by_key = {p.identity: p for p in pending_plans}

    def process_one_task(task: SegmentTask) -> SegmentTask:
        wav_bytes, qa = synthesize_segment_with_retry(
            session=session,
            base_url=base_url,
            qwen_input=task.qwen_input,
            voice_id=task.voice_id,
            tts_language=task.tts_language,
            max_retries=max_retries,
        )
        # Stage WAV & encode MP3 on fast local SSD, then atomically flush MP3 + receipt to Drive.
        token = f"{task.job_key[:12]}_{task.seg_index:04d}_{threading.get_ident()}"
        local_wav = local_stage_dir / f"{token}.wav"
        local_mp3 = local_stage_dir / f"{token}.mp3"
        try:
            local_wav.write_bytes(wav_bytes)
            mp3_duration = encode_wav_to_mp3(local_wav, local_mp3)
            mp3_sha = sha256_file(local_mp3)
            copy_file_atomic(local_mp3, task.mp3_path)
            # Exact FishAudioZIPStudio receipt schema (identity, sha256, duration)
            write_json_atomic(
                task.receipt_path,
                {
                    "identity": task.identity,
                    "sha256": mp3_sha,
                    "duration": mp3_duration,
                },
                compact=True,
            )
            task.duration = mp3_duration
            task.qa = qa
            task.status = "generated"
        finally:
            local_wav.unlink(missing_ok=True)
            local_mp3.unlink(missing_ok=True)
        return task

    try:
        for wave_idx, wave_plans in enumerate(waves, 1):
            wave_tasks = [
                t for p in wave_plans for t in p.tasks if t.status == "pending"
            ]
            # Constraint #5: length-bucketed interleaved feed to prevent KV peak preemption bursts
            scheduled = interleave_by_length(wave_tasks, key=lambda t: len(t.qwen_input), num_buckets=4)
            active_workers = min(conc, max(1, len(scheduled)))
            print(
                f"[Wave {wave_idx}/{len(waves)}] {len(wave_plans)} ZIP(s), "
                f"{len(scheduled)} slides, concurrency={active_workers}",
                flush=True,
            )

            with ThreadPoolExecutor(max_workers=active_workers, thread_name_prefix="qwen-tts") as pool:
                it = iter(scheduled)
                in_flight: dict[Any, SegmentTask] = {}
                for _ in range(active_workers):
                    nxt = next(it, None)
                    if nxt is not None:
                        in_flight[pool.submit(process_one_task, nxt)] = nxt

                while in_flight:
                    done, _ = wait(in_flight.keys(), return_when=FIRST_COMPLETED)
                    plans_to_check: set[str] = set()
                    for fut in done:
                        task = in_flight.pop(fut)
                        try:
                            fut.result()
                            with state_lock:
                                stats["generated_segments"] += 1
                                stats["audio_seconds_generated"] += task.duration or 0.0
                                stats["audio_seconds_total"] += task.duration or 0.0
                                stats["preemptions"] += int(task.qa.get("preemptions", 0))
                                stats["qa_failures"] += int(task.qa.get("qa_failures", 0))
                        except Exception as exc:
                            task.status = "failed"
                            task.error = str(exc)
                            with state_lock:
                                stats["failed_segments"] += 1
                                failed_records.append(
                                    {
                                        "relative": task.relative_posix,
                                        "voice_id": task.voice_id,
                                        "segment_id": task.segment_id,
                                        "index": task.seg_index + 1,
                                        "error": task.error,
                                        "qwen_input": task.qwen_input,
                                    }
                                )
                            print(
                                f"[Segment Failed] {task.relative_posix} {task.segment_id}: {exc}",
                                flush=True,
                            )

                        plans_to_check.add(task.job_key)

                        # Keep pipeline saturated by immediately refilling the freed slot
                        nxt = next(it, None)
                        if nxt is not None:
                            in_flight[pool.submit(process_one_task, nxt)] = nxt

                    for jkey in plans_to_check:
                        maybe_pack_plan(plan_by_key[jkey])
                    save_checkpoint(force=False)
    finally:
        shutil.rmtree(local_stage_dir, ignore_errors=True)
        session.close()

    save_checkpoint(force=True)
    return json.loads(checkpoint_path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# VoiceDesign Gacha Helper (for VoiceBankStudio.ipynb)
# ---------------------------------------------------------------------------


def generate_voicedesign_candidates(
    *,
    instructions: str,
    ref_text: str,
    num_candidates: int = 6,
    base_url: str = f"http://127.0.0.1:{DEFAULT_SERVER_PORT}",
    language: str = "English",
    out_dir: Path | str = "/content/voicedesign_takes",
    concurrency: int = 4,
    temperature: float | None = None,
    timeout: tuple[float, float] = (15.0, 180.0),
) -> list[dict[str, Any]]:
    """Generate N VoiceDesign master takes (~10s), QA-check, normalize & rank them."""
    clean_instr = instructions.strip()
    clean_text = " ".join(ref_text.strip().split())
    if not clean_instr or not clean_text:
        raise ValueError("Both instructions and ref_text must be non-empty")

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    session = create_pooled_session(max(4, int(concurrency)))
    url = base_url.rstrip("/") + "/v1/audio/speech"

    def run_take(take_idx: int) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "input": clean_text,
            "language": language,
            "task_type": "VoiceDesign",
            "instructions": clean_instr,
            "response_format": "wav",
            "stream": False,
        }
        if temperature is not None:
            payload["temperature"] = float(temperature)
        try:
            resp = session.post(url, json=payload, timeout=timeout)
            if resp.status_code != 200:
                return {
                    "take": take_idx,
                    "ok": False,
                    "reason": f"HTTP {resp.status_code}: {resp.text[:300]}",
                }
            raw_path = out_path / f"take_{take_idx:02d}_raw.wav"
            norm_path = out_path / f"take_{take_idx:02d}.wav"
            raw_path.write_bytes(resp.content)
            raw_qa = validate_wav_audio(
                resp.content,
                min_duration=REF_MIN_DURATION_SEC,
                max_duration=REF_MAX_DURATION_SEC,
            )
            if not raw_qa.get("ok"):
                return {"take": take_idx, "ok": False, "reason": raw_qa.get("reason"), "qa": raw_qa}
            norm_qa = normalize_reference_audio(raw_path, norm_path, trim_silence=True)
            # Score closeness to ideal 10s master length + strong active ratio
            dur = float(norm_qa.get("duration", 0.0))
            ideal_bonus = 1.0 if REF_IDEAL_MIN_SEC <= dur <= REF_IDEAL_MAX_SEC else 0.0
            score = round(ideal_bonus * 100.0 - abs(dur - 10.0) * 4.0 + norm_qa.get("active_ratio", 0.0) * 20.0, 2)
            return {
                "take": take_idx,
                "ok": bool(norm_qa.get("ok")),
                "wav_path": str(norm_path),
                "raw_wav_path": str(raw_path),
                "score": score,
                **norm_qa,
            }
        except Exception as exc:
            return {"take": take_idx, "ok": False, "reason": str(exc)}

    try:
        with ThreadPoolExecutor(max_workers=min(int(concurrency), max(1, int(num_candidates)))) as pool:
            takes = list(pool.map(run_take, range(1, int(num_candidates) + 1)))
    finally:
        session.close()

    takes.sort(key=lambda x: (1 if x.get("ok") else 0, x.get("score", -999.0)), reverse=True)
    return takes


# Preset English YouTube channel personas for VoiceBankStudio.ipynb (19 slots)
VOICE_DESIGN_PRESETS: dict[str, dict[str, str]] = {
    "us_stocks_analyst": {
        "channel_name": "US Stocks & Markets",
        "instructions": (
            "A sharp, authoritative American male financial analyst in his late 30s. "
            "Crisp articulation, calm confidence, medium-low resonant voice, conversational yet "
            "data-driven YouTube documentary pacing, clean studio microphone sound, no background noise."
        ),
        "ref_text": (
            "When everyone stares at the headline revenue number, they usually miss the real story buried in capital expenditure. "
            "Today, let us trace the cash flow step by step and see what the market is actually pricing in."
        ),
    },
    "future_signals_tech": {
        "channel_name": "Future Signals (Tech & Hardware)",
        "instructions": (
            "An energetic, clear-spoken North American male technology explainer in his early 30s. "
            "Bright vocal clarity, genuine curiosity, crisp consonants, steady modern tech-essay rhythm, "
            "clean broadcast podcast quality."
        ),
        "ref_text": (
            "Inside a single liquid-cooled server rack, billions of transistors switch faster than a beam of light crosses your desk. "
            "Understanding that tiny physical bottleneck explains the entire next decade of computing."
        ),
    },
    "tech_policy_roast": {
        "channel_name": "Tech & Policy Commentary",
        "instructions": (
            "A witty, dryly sarcastic American male commentator in his mid 30s. "
            "Expressive timing, subtle raised-eyebrow irony, punchy cadence, conversational late-night "
            "video-essay tone, crisp close-mic studio clarity."
        ),
        "ref_text": (
            "They called it a historic regulatory breakthrough, right before publishing a four-hundred-page footnote that exempted every major player. "
            "Honestly, you almost have to admire how smoothly they turned a crisis into a press release."
        ),
    },
    "majors_and_careers": {
        "channel_name": "Majors & Future Careers",
        "instructions": (
            "A warm, grounded American female career mentor in her early 30s. "
            "Encouraging, articulate, pragmatic and trustworthy tone, clear medium pitch, "
            "natural conversational flow like an experienced university advisor."
        ),
        "ref_text": (
            "Choosing a college major is not about chasing last year's salary chart; it is about the daily craft you can tolerate getting great at. "
            "Let us look at what entry-level engineers actually build on a Tuesday morning."
        ),
    },
    "one_book_a_day": {
        "channel_name": "Daily Book Essays",
        "instructions": (
            "A calm, thoughtful British-accented male essayist in his early 40s. "
            "Warm baritone, unhurried literary pacing, gentle emotional nuance, intimate fireside "
            "audiobook feel, spotless studio audio."
        ),
        "ref_text": (
            "Every great book leaves behind one quiet question that refuses to fade after you close the final chapter. "
            "In this essay, we unpack how a single forgotten manuscript reshaped the way modern thinkers understand habit and memory."
        ),
    },
    "global_city_files": {
        "channel_name": "Global City Files",
        "instructions": (
            "An engaging, cosmopolitan female documentary narrator in her mid 30s with a neutral American accent. "
            "Vivid descriptive delivery, smooth transitions, balanced curiosity and poise, "
            "high-end travel and urbanism documentary voice."
        ),
        "ref_text": (
            "Walk three blocks north of the financial district at dawn, and the glass towers abruptly give way to century-old wholesale markets. "
            "To understand how this city survives, you have to follow its trains, water pipes, and street corners."
        ),
    },
    "human_biographies": {
        "channel_name": "Profiles of Great Minds",
        "instructions": (
            "A dignified, warm American male biographical narrator in his mid 40s. "
            "Rich storytelling resonance, measured emotional weight, thoughtful pauses, "
            "classic prestige documentary cadence."
        ),
        "ref_text": (
            "At thirty-two, she had neither a university laboratory nor a stable income, only three notebooks filled with stubborn measurements. "
            "That single autumn decision changed both her life and the textbook definition of modern chemistry."
        ),
    },
    "health_planet": {
        "channel_name": "Health & Evidence",
        "instructions": (
            "A reassuring, clear-spoken female science and health communicator in her early 30s. "
            "Friendly precision, calm authority, zero alarmism, crisp diction suitable for explaining "
            "clinical studies and everyday physiology."
        ),
        "ref_text": (
            "A dramatic headline about sleep or metabolism almost always hides the sample size in paragraph six. "
            "Before changing your daily routine, let us separate what randomized trials prove from what is still early speculation."
        ),
    },
    "world_oddities": {
        "channel_name": "World Oddities & Curiosities",
        "instructions": (
            "An intriguing, lively American male storyteller in his early 30s. "
            "Playful wonder, nimble pacing, crisp emphasis on surprising facts, "
            "engaging curiosity-driven YouTube explainer style."
        ),
        "ref_text": (
            "Halfway across an uninhabited salt flat, heavy boulders leave winding trails in the mud with nobody around to push them. "
            "For sixty years visitors argued over wild theories, until a patient team attached time-lapse cameras and waited for winter."
        ),
    },
    "disasters_and_mysteries": {
        "channel_name": "Disasters & Unsolved Cases",
        "instructions": (
            "A serious, gripping American male investigative narrator in his late 30s. "
            "Low steady baritone, restrained suspense, journalistic precision without melodrama, "
            "clear documentary microphone presence."
        ),
        "ref_text": (
            "At eleven forty-two, the final radar ping vanished from the screen without a distress call or weather warning. "
            "To reconstruct what happened in those missing seven minutes, investigators had to examine every maintenance log line by line."
        ),
    },
    "civilizations_and_wars": {
        "channel_name": "Civilizations & War History",
        "instructions": (
            "A commanding, resonant British male history documentary narrator in his late 40s. "
            "Deep textured timbre, stately narrative momentum, authoritative pronunciation of historical names, "
            "broadcast documentary quality."
        ),
        "ref_text": (
            "Empires rarely collapse from a single lost battle; they erode quietly when supply lines stretch past what taxes and harvests can sustain. "
            "By the spring of that decisive year, both armies knew the river crossing would settle an entire century."
        ),
    },
    "empires_and_engineering": {
        "channel_name": "Business Empires & Megastructures",
        "instructions": (
            "A confident, articulate American male industrial documentary narrator in his late 30s. "
            "Crisp rhythmic delivery, focused authority, strong sense of scale and trade-offs, "
            "modern engineering and business-history YouTube voice."
        ),
        "ref_text": (
            "Spanning a mile-wide tidal strait meant fighting salt corrosion, hurricane winds, and a budget that nearly bankrupted two contractors. "
            "Every steel cable you see today represents an engineering gamble that almost failed on paper."
        ),
    },
    "macro_geopolitics": {
        "channel_name": "Macro & Geopolitics",
        "instructions": (
            "A poised, analytical female international affairs commentator in her late 30s with a crisp mid-Atlantic accent. "
            "Measured authority, clear phrasing, nuanced emphasis, podcast-ready studio clarity."
        ),
        "ref_text": (
            "Maritime chokepoints rarely make the evening news until insurance premiums double overnight. "
            "When energy routes shift by even a few hundred miles, central banks half a world away feel the ripple within weeks."
        ),
    },
    "ai_deep_dives": {
        "channel_name": "AI & Research Deep Dives",
        "instructions": (
            "A sharp, approachable female AI researcher in her late 20s with a clear American accent. "
            "Fast-minded yet unhurried delivery, enthusiastic clarity, effortless technical diction."
        ),
        "ref_text": (
            "Everyone talks about parameter counts, yet memory bandwidth is the silent wall deciding how fast a model can actually think. "
            "Once you visualize the attention cache, the entire serving architecture suddenly clicks into place."
        ),
    },
    "psychology_and_decisions": {
        "channel_name": "Psychology & Decision Science",
        "instructions": (
            "A warm, reflective American male behavioral-science host in his mid 30s. "
            "Conversational, empathetic, subtly curious tone, clean intimate podcast voice."
        ),
        "ref_text": (
            "Most bad decisions do not come from ignoring the facts; they come from answering an easier emotional question by mistake. "
            "Once you notice how framing tilts your intuition, it becomes surprisingly hard to unsee."
        ),
    },
    "space_and_cosmos": {
        "channel_name": "Space & Astrophysics",
        "instructions": (
            "A calm, awe-inspired American male science documentary narrator in his early 40s. "
            "Smooth velvety baritone, unhurried wonder, clear articulation of cosmic scales."
        ),
        "ref_text": (
            "The faint infrared glow reaching that mirror tonight left its home galaxy long before our own planet finished cooling. "
            "Every pixel is not just a picture of distance, it is a fossil of deep time."
        ),
    },
    "personal_finance_clarity": {
        "channel_name": "Personal Finance & Wealth",
        "instructions": (
            "A friendly, trustworthy American female financial educator in her mid 30s. "
            "Clear, grounded, practical pacing, relatable warmth without hype."
        ),
        "ref_text": (
            "Compounding looks painfully boring for the first seven years, which is exactly why most people quit right before the curve bends. "
            "Let us run the real after-tax numbers so you can see where every dollar quietly goes."
        ),
    },
    "design_and_architecture": {
        "channel_name": "Design & Everyday Objects",
        "instructions": (
            "An observant, stylish Canadian female design essayist in her early 30s. "
            "Clean crisp voice, thoughtful cadence, subtle delight in clever details."
        ),
        "ref_text": (
            "You touch a well-designed doorknob a thousand times without noticing it, yet a single clumsy hinge irritates you every morning. "
            "Great industrial design hides decades of ergonomics behind one effortless curve."
        ),
    },
    "true_corporate_dramas": {
        "channel_name": "Corporate Dramas & Turnarounds",
        "instructions": (
            "A dynamic, razor-sharp American male storytelling host in his mid 30s. "
            "Gripping boardroom narrative pacing, crisp punchy transitions, high-energy documentary clarity."
        ),
        "ref_text": (
            "On Friday afternoon the founders celebrated a ten-billion-dollar valuation; by Monday morning the banks had frozen payroll. "
            "Behind closed boardroom doors, a single missed audit clause unraveled five years of momentum."
        ),
    },
}
