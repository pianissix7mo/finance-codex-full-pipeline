#!/usr/bin/env python3
"""Fish-only batch producer. No rendering, publishing, or paid-model fallback."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib

ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)
if not getattr(sys, "frozen", False):
    for _entry in (str(ROOT / "scripts"), str(ROOT)):
        if _entry not in sys.path:
            sys.path.insert(0, _entry)

from extract_input_zip import validated_members
from pipeline.concurrency import exclusive_file_lock, fish_slot
from pipeline.io import Blocked, child_process_job, digest, is_narration_heading, terminate_process_tree, write_json
from pipeline.power import keep_awake
from pipeline.slideshow import SLIDE_HEADING, detect_slideshow_language
from pipeline.slideshow_fish import build_slide_segment, load_slide_pronunciations
from studio.input_order import filename_sort_key
from studio.store import Profiles, Vault
from validate_manifest import TAG_RE

MODEL = "s3-pro-free"
DEFAULT_CONCURRENCY = 4
DEFAULT_DELAY = 1
TRANSIENT_COOLDOWN_SECONDS = 300
MAX_ZIP_RETRIES = 12
_PREFS_FILENAME = "audio-only-prefs.json"


class _BatchCancelled(RuntimeError):
    """Raised when the user stops the AudioOnly batch during voicing or cooldown."""


def _is_ignored_junk(path_like) -> bool:
    parts = PurePosixPath(str(path_like).replace("\\", "/")).parts
    if not parts:
        return False
    name = parts[-1]
    return (
        any(part == "__MACOSX" for part in parts)
        or name.startswith("._")
        or name.casefold() == ".ds_store"
    )


def shared_profile_directory():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "FinanceVideoStudio"


def read_fish_profiles(directory):
    """Read only the original Studio registry; do not migrate or modify it on startup."""
    path = Path(directory) / "profiles.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    records = [
        x for x in data.get("fish", [])
        if isinstance(x, dict) and all(x.get(k) for k in ("id", "name", "secret", "reference"))
    ]
    return records, data.get("last", {}).get("fish")


def fish_profile_label(record):
    name = record["name"]
    voice = record.get("voice_name", "")
    return name + (" — " + voice if voice and voice != name else "")


def resolve_fish_profile(directory, profile_id, vault):
    records, _ = read_fish_profiles(directory)
    selected = next((x for x in records if x["id"] == profile_id), None)
    if selected is None:
        raise ValueError("所选 Fish 配置已不存在，请刷新后选择。")
    return vault.get(selected["secret"]), selected["reference"]


def _load_prefs(directory):
    path = Path(directory) / _PREFS_FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_prefs(directory, data):
    path = Path(directory) / _PREFS_FILENAME
    try:
        write_json(path, data)
    except OSError:
        pass


def prepare_manifest(raw, source_hash, language="auto", pronunciation_dir=None):
    lines = raw.splitlines()
    headings = [
        (i, int(m.group(1)))
        for i, line in enumerate(lines)
        if (m := SLIDE_HEADING.match(line.replace("**", "")))
    ]
    if headings:
        if [n for _, n in headings] != list(range(1, len(headings) + 1)):
            raise ValueError("Slide numbers must be consecutive, starting at 1")
        prelude = [
            line for line in lines[:headings[0][0]]
            if line.strip() and not re.fullmatch(r"\s*[-*_]{3,}\s*", line)
        ]
        if len(prelude) > 1 or any(is_narration_heading(x) or TAG_RE.search(x) for x in prelude):
            raise ValueError("Unexpected pre-Slide content; preserve it in a numbered Slide")
        bodies = []
        for i, (start, _) in enumerate(headings):
            end = headings[i + 1][0] if i + 1 < len(headings) else len(lines)
            body = "\n".join(
                line for line in lines[start + 1:end]
                if not re.fullmatch(r"\s*[-*_]{3,}\s*", line)
            ).strip()
            if any(is_narration_heading(x) for x in body.splitlines()):
                raise ValueError("Unexpected structural heading within Slide")
            bodies.append(body)
    else:
        if any(is_narration_heading(x) for x in lines):
            raise ValueError("Unsupported structural heading; use consecutive numbered Slides")
        bodies = [raw.strip()]
    if any(not TAG_RE.sub("", body).strip() for body in bodies):
        raise ValueError("Empty narration segment")
    overrides, _ = load_slide_pronunciations(pronunciation_dir, len(bodies)) if pronunciation_dir else ({}, [])
    segments = [build_slide_segment(i, body, overrides.get(i, ())) for i, body in enumerate(bodies, 1)]
    return {
        "schema_version": 3,
        "source_sha256": source_hash,
        "closing_appended": False,
        "mode": "slideshow",
        "language": detect_slideshow_language(segments) if language == "auto" else language,
        "source_body_text": "\n\n".join(bodies),
        "segments": segments,
    }


def _configure_stdio_streaming():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(line_buffering=True, write_through=True)
            except (OSError, ValueError):
                pass


def _append_diag(log_file, message):
    """Append redacted diagnostic output to the batch log file without crashing active flows."""
    if log_file is None:
        return
    api_key = os.environ.get("FISH_AUDIO_API_KEY", "").strip()
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", errors="replace") as stream:
            for line in message.splitlines():
                stream.write(f"[{stamp}] {line}\n")
    except OSError:
        pass


def run_checked(script, *args, capture=False, log_file=None, stop_event=None):
    frozen = getattr(sys, "frozen", False)
    command = (
        [sys.executable, "--internal", script]
        if frozen
        else [sys.executable, "-u", str(ROOT / "scripts" / script)]
    )
    env = os.environ.copy()
    if script == "validate_manifest.py":
        env = {k: v for k, v in env.items() if not k.startswith("FISH_")}
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    if not frozen:
        existing_py = env.get("PYTHONPATH", "")
        paths = [str(ROOT), str(ROOT / "scripts")]
        if existing_py:
            paths.append(existing_py)
        env["PYTHONPATH"] = os.pathsep.join(paths)
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    full_cmd = [*command, *map(str, args)]
    if capture:
        return subprocess.run(
            full_cmd,
            cwd=ROOT,
            env=env,
            check=True,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=7200,
            creationflags=creationflags,
        )
    # Explicitly pipe stdout/stderr even in windowed PyInstaller builds on Windows:
    # subprocess.run(..., capture_output=False) uses close_fds=True (bInheritHandles=False),
    # which drops inherited handles in windowed grandchildren.
    if stop_event is not None and stop_event.is_set():
        raise _BatchCancelled("用户已停止任务")

    timed_out = threading.Event()
    done_event = threading.Event()
    proc = subprocess.Popen(
        full_cmd,
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=creationflags,
    )
    timer = threading.Timer(7200, lambda: (timed_out.set(), terminate_process_tree(proc)))
    timer.daemon = True
    timer.start()

    if stop_event is not None:
        def _watch_stop():
            while not done_event.is_set():
                if stop_event.wait(0.1):
                    terminate_process_tree(proc)
                    return

        threading.Thread(target=_watch_stop, daemon=True).start()

    api_key = os.environ.get("FISH_AUDIO_API_KEY", "").strip()
    diag_stream = None
    if log_file is not None:
        try:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            diag_stream = Path(log_file).open("a", encoding="utf-8", errors="replace")
        except OSError:
            diag_stream = None
    try:
        with child_process_job(proc):
            for line in iter(proc.stdout.readline, ""):
                if api_key:
                    line = line.replace(api_key, "[REDACTED]")
                if diag_stream is not None:
                    try:
                        diag_stream.write(line)
                        diag_stream.flush()
                    except OSError:
                        pass
                else:
                    sys.stdout.write(line)
                    sys.stdout.flush()
            code = proc.wait()
    finally:
        done_event.set()
        timer.cancel()
        terminate_process_tree(proc)
        if proc.stdout and not proc.stdout.closed:
            proc.stdout.close()
        if diag_stream is not None:
            try:
                diag_stream.close()
            except OSError:
                pass
    if stop_event is not None and stop_event.is_set():
        raise _BatchCancelled("用户已停止任务")
    if timed_out.is_set():
        raise subprocess.TimeoutExpired(full_cmd, 7200)
    if code:
        raise subprocess.CalledProcessError(code, full_cmd)
    return subprocess.CompletedProcess(full_cmd, code)


def locate_narration(archive, files):
    usable = [item for item in files if not _is_ignored_junk(item.filename)]
    candidates = [
        item for item in usable
        if PurePosixPath(item.filename).name.casefold()
        in ("original_narration.txt", "narration.txt", "original_narration.md", "narration.md")
    ]
    if not candidates:
        candidates = [
            item for item in usable
            if PurePosixPath(item.filename).suffix.lower() in (".txt", ".md")
            and any(word in PurePosixPath(item.filename).stem.casefold() for word in ("口播", "narration"))
        ]
    if not candidates:
        candidates = [
            item for item in usable
            if PurePosixPath(item.filename).suffix.lower() in (".txt", ".md")
            and PurePosixPath(item.filename).stem.casefold()
            not in ("readme", "license", "description", "metadata", "sources")
        ]
    if len(candidates) != 1:
        raise ValueError("ZIP must contain one unambiguous narration TXT/MD file")
    item = candidates[0]
    if item.file_size > 2 * 1024 * 1024:
        raise ValueError("Narration exceeds 2 MiB")
    return item


def _frozen_math_manifest(archive, files, narration, raw, language):
    """Use the authored math beats verbatim; never rebuild them as slides."""
    parent = PurePosixPath(narration.filename).parent
    candidates = [
        item for item in files
        if PurePosixPath(item.filename).name.casefold() == "fish_manifest.json"
        and PurePosixPath(item.filename).parent == parent
    ]
    math_assets = any(
        PurePosixPath(item.filename).parent == parent
        and PurePosixPath(item.filename).name.casefold() in ("math_script.json", "math_visuals.json")
        for item in files
    )
    if len(candidates) != 1:
        if math_assets or len(candidates) > 1:
            raise ValueError("Math ZIP requires one unambiguous fish_manifest.json beside the narration")
        return None
    item = candidates[0]
    if item.file_size > 4 * 1024 * 1024:
        raise ValueError("Fish manifest exceeds 4 MiB")
    try:
        manifest = json.loads(archive.read(item).decode("utf-8-sig"))
    except (ValueError, UnicodeError):
        if math_assets:
            raise ValueError("Invalid math Fish manifest")
        return None
    if not isinstance(manifest, dict) or manifest.get("mode") not in ("math_board", "math_board_v2"):
        if math_assets:
            raise ValueError("Math ZIP requires a math_board or math_board_v2 Fish manifest")
        return None
    if PurePosixPath(narration.filename).name != "original_narration.txt":
        raise ValueError("Math ZIP requires original_narration.txt")
    lines = raw.decode("utf-8-sig").splitlines()
    title_index = next((i for i, line in enumerate(lines) if line.strip()), None)
    title = lines[title_index].strip().lstrip("#").strip() if title_index is not None else ""
    body = "\n".join(lines[title_index + 1:]) if title_index is not None else ""
    if (not title or len(title) > 100 or not body.strip()
            or manifest.get("schema_version") != 2
            or manifest.get("source_sha256") != hashlib.sha256(raw).hexdigest()
            or manifest.get("source_body_text") != body
            or manifest.get("closing_appended") is not False
            or manifest.get("language") not in ("en", "zh")):
        raise ValueError("Frozen math narration and Fish manifest mismatch")
    if language != "auto" and language != manifest["language"]:
        raise ValueError("Selected language differs from the frozen math manifest; use Auto")
    segments = manifest.get("segments")
    if not isinstance(segments, list) or not 1 <= len(segments) <= 150:
        raise ValueError("Math narration requires 1-150 authored Fish beats")
    ids = []
    for index, segment in enumerate(segments, 1):
        if (not isinstance(segment, dict)
                or not isinstance(segment.get("id"), str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", segment["id"])
                or segment.get("scene_id") != f"scene-{index:03d}"
                or any(not isinstance(segment.get(key), str) or not segment[key].strip()
                       for key in ("display_text", "tts_text"))
                or not isinstance(segment.get("tts_replacements"), list)):
            raise ValueError("Invalid authored math beat or scene order")
        ids.append(segment["id"])
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate math beat IDs")
    return manifest


def prepare_zip(source, job, language):
    with zipfile.ZipFile(source) as archive:
        files = [item for item in validated_members(archive) if not _is_ignored_junk(item.filename)]
        narration = locate_narration(archive, files)
        parent = PurePosixPath(narration.filename).parent
        prefix = (parent / "tts").as_posix()
        if any(
            i.filename.rstrip("/").casefold() == prefix.casefold()
            or i.filename.casefold().startswith(prefix.casefold() + "/")
            for i in archive.infolist()
            if not _is_ignored_junk(i.filename)
        ):
            raise ValueError("Input already contains TTS; refusing to overwrite or regenerate")
        raw = archive.read(narration)
        math_manifest = _frozen_math_manifest(archive, files, narration, raw, language)
        if math_manifest is not None:
            return math_manifest, prefix, narration.filename
        pronunciation_files = [
            i for i in files
            if PurePosixPath(i.filename).name.casefold() == "fish_pronunciation.json"
        ]
        if len(pronunciation_files) > 1:
            raise ValueError("Multiple pronunciation files")
        override_dir = job / "pronunciation"
        override_dir.mkdir(parents=True, exist_ok=True)
        if pronunciation_files:
            item = pronunciation_files[0]
            if item.file_size > 2 * 1024 * 1024:
                raise ValueError("Pronunciation file exceeds 2 MiB")
            (override_dir / "fish_pronunciation.json").write_bytes(archive.read(item))
        if language == "auto":
            metadata = [
                i for i in files
                if PurePosixPath(i.filename).name.casefold() == "metadata.json"
            ]
            if len(metadata) == 1 and metadata[0].file_size <= 2 * 1024 * 1024:
                try:
                    value = json.loads(archive.read(metadata[0]).decode("utf-8-sig"))
                except (ValueError, UnicodeError):
                    value = None  # Metadata is optional for audio-only jobs.
                if isinstance(value, dict) and value.get("language") in ("zh", "en"):
                    language = value["language"]
        manifest = prepare_manifest(
            raw.decode("utf-8-sig"),
            hashlib.sha256(raw).hexdigest(),
            language,
            override_dir,
        )
        return manifest, prefix, narration.filename


def pack_zip(source, target, job, prefix, narration_name, source_hash, identity):
    """Copy the original archive, append portable TTS assets, publish atomically."""
    if digest(source) != source_hash:
        raise RuntimeError("Input ZIP changed during generation")
    tts = job / "tts"
    rendered = json.loads((tts / "rendered_segments.json").read_text(encoding="utf-8"))
    for segment in rendered["segments"]:
        name = Path(segment["file"]).name
        if not (tts / name).is_file():
            raise RuntimeError("Missing generated audio")
        # Paths resolve relative to the extracted narration folder, not this machine.
        segment["file"] = "tts/" + name
    portable = json.dumps(rendered, ensure_ascii=False, separators=(",", ":"))
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".partial")
    if target.exists():
        raise RuntimeError("Output ZIP already exists; refusing overwrite")
    try:
        shutil.copyfile(source, temp)
        if digest(temp) != source_hash:
            raise RuntimeError("Copied source ZIP differs from original")
        with zipfile.ZipFile(temp, "a", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            archive.writestr(prefix + "/rendered_segments.json", portable)
            archive.write(job / "manifest.json", prefix + "/manifest.json")
            archive.write(job / "manifest-validation.json", prefix + "/manifest-validation.json")
            for segment in rendered["segments"]:
                audio = tts / PurePosixPath(segment["file"]).name
                receipt = audio.with_suffix(".receipt.json")
                cached = json.loads(receipt.read_text(encoding="utf-8"))
                if digest(audio) != cached["sha256"]:
                    raise RuntimeError("Generated audio changed before ZIP export")
                archive.write(audio, prefix + "/" + audio.name, compress_type=zipfile.ZIP_STORED)
                archive.write(receipt, prefix + "/" + receipt.name)
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip() is not None:
                raise RuntimeError("ZIP CRC validation failed")
        write_json(
            job / "export.json",
            {
                "identity": identity,
                "input_sha256": source_hash,
                "output_sha256": digest(temp),
                "narration": narration_name,
            },
        )
        if target.exists():
            raise RuntimeError("Output ZIP appeared during generation")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _cleanup_exported_audio(job):
    """Reclaim bulky temporary .mp3 copies once the output ZIP is verified and published."""
    tts = Path(job) / "tts"
    if not tts.is_dir():
        return
    for audio in tts.glob("*.mp3"):
        try:
            audio.unlink()
        except OSError:
            pass


def collect_inputs(sources, output=None):
    files = {}
    for item in sources:
        source = Path(item).resolve()
        if source.is_dir():
            if output is not None and output.is_relative_to(source):
                raise ValueError("Output must be outside input folders")
            candidates = (
                (p, p.relative_to(source))
                for p in sorted(source.rglob("*"))
                if p.is_file()
                and p.suffix.lower() == ".zip"
                and not _is_ignored_junk(p.relative_to(source))
            )
        elif source.is_file() and source.suffix.lower() == ".zip":
            if _is_ignored_junk(source.name):
                continue
            candidates = [(source, Path(source.name))]
        else:
            raise ValueError("Not an existing ZIP or folder: " + str(source))
        for file, relative in candidates:
            files.setdefault(file.resolve(), relative)
    if not files:
        raise ValueError("No input ZIP files found")
    names = {}
    for file, relative in files.items():
        key = relative.as_posix().casefold()
        if key in names and names[key] != file:
            raise ValueError("Duplicate output filename; rename one ZIP: " + str(relative))
        names[key] = file
        if output is not None and (output / relative).resolve() == file:
            raise ValueError("Input and output ZIP are the same")
    # Sort the final deduplicated ZIPs globally, not by folder or picker order.
    return sorted(files.items(), key=lambda item: filename_sort_key(item[0]))


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _reset_current_job_tts(job: Path, output: Path, target: Path) -> None:
    """Remove ONLY the current ZIP's temporary TTS outputs/receipts/pending markers.

    Never deletes already-exported ZIPs, original inputs, or any other job's cache.
    """
    if target.exists():
        raise RuntimeError(f"Refusing cache reset because output ZIP already exists: {target}")
    work_root = (output / ".fish-work").resolve()
    resolved_job = job.resolve()
    if _is_link_or_junction(job) or not resolved_job.is_relative_to(work_root) or resolved_job == work_root:
        raise RuntimeError(f"Unsafe temporary work directory: {job}")
    tts_dir = job / "tts"
    if tts_dir.exists():
        if _is_link_or_junction(tts_dir) or not tts_dir.is_dir():
            raise RuntimeError(f"Unsafe temporary TTS directory: {tts_dir}")
        shutil.rmtree(tts_dir)
    (job / "tts-error.json").unlink(missing_ok=True)
    target.with_name(target.name + ".partial").unlink(missing_ok=True)


def _wait_cooldown(seconds: float, stop_event=None) -> bool:
    """Wait for cooldown duration; returns False immediately if cancelled via stop_event."""
    seconds = max(0.0, float(seconds))
    if seconds <= 0:
        return not (stop_event is not None and stop_event.is_set())
    if stop_event is not None:
        return not stop_event.wait(seconds)
    time.sleep(seconds)
    return True


def _read_tts_error_report(error_file: Path) -> dict | None:
    if not error_file.is_file():
        return None
    try:
        data = json.loads(error_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
    finally:
        error_file.unlink(missing_ok=True)


def _describe_tts_failure(error_info: dict | None, exc: BaseException):
    """Map fish_tts failure report to ('retry'|'stop', label, detail, retry_after, uncertain_usage)."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return ("retry", "配音进程超时", "fish_tts subprocess timed out", None, True)
    if not isinstance(error_info, dict):
        msg = str(exc).strip() or type(exc).__name__
        return ("stop", "配音失败", f"配音异常中止（详见诊断日志）：{msg}", None, False)
    category = error_info.get("category")
    error_type = str(error_info.get("error_type") or "")
    code = error_info.get("http_status")
    retry_after = error_info.get("retry_after_seconds")
    uncertain = bool(error_info.get("uncertain_usage"))
    message = str(error_info.get("message") or error_type or "unknown error")

    if category == "transient":
        if code == 429:
            label = "触发限流（HTTP 429）"
        elif code in (500, 502, 503, 504):
            label = f"服务器临时错误（HTTP {code}）"
        elif error_type == "ChunkedEncodingError":
            label = "网络断流"
        elif error_type == "ReadTimeout":
            label = "响应超时"
        elif error_type == "ConnectTimeout":
            label = "连接超时"
        elif error_type == "ConnectionError":
            label = "网络连接中断"
        else:
            label = f"临时网络错误（{error_type or 'Network'}）"
        return ("retry", label, message, retry_after, uncertain)

    if category == "auth_fatal":
        if code == 401:
            detail = "认证失败（HTTP 401），请检查 Fish API Key"
        elif code == 402:
            detail = "账户余额不足或套餐受限（HTTP 402），请检查 Fish Audio 余额"
        elif code == 403:
            detail = "权限不足（HTTP 403），请检查 API 权限或 Voice Reference ID"
        else:
            detail = f"认证或权限失败（HTTP {code}），请检查 Fish 配置"
        return ("stop", detail, detail, None, False)

    if category == "disk_or_io":
        detail = f"本地磁盘空间不足或文件写入失败：{message}"
        return ("stop", "磁盘/写入失败", detail, None, False)

    if category == "config_or_input":
        detail = f"配置或输入错误：{message}"
        return ("stop", "配置错误", detail, None, False)

    detail = f"配音失败（非暂时性错误，详见诊断日志）：{message}"
    return ("stop", "配音失败", detail, None, False)


def _prepare_checked(file, job, language):
    """Shared by offline preflight and production, including the frozen EXE."""
    manifest, prefix, narration_name = prepare_zip(file, job, language)
    manifest_path = job / "manifest.json"
    if manifest_path.exists():
        if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
            raise ValueError("Manifest changed; reconcile before resuming")
    else:
        write_json(manifest_path, manifest, compact=True)
    try:
        checked = json.loads(run_checked("validate_manifest.py", manifest_path, capture=True).stdout)
    except subprocess.CalledProcessError as exc:
        # The standalone validator emits one diagnostic; a frozen internal command
        # may report a traceback. Do not bury the segment and reason in a command line.
        detail = (exc.stderr or "").strip().splitlines()
        if detail:
            raise ValueError(detail[-1]) from exc
        raise
    if checked.get("ok") is not True:
        raise ValueError("Manifest failed validation")
    checked["manifest_sha256"] = digest(manifest_path)
    write_json(job / "manifest-validation.json", checked)
    return manifest, manifest_path, prefix, narration_name


def validate_only(sources, language="auto", *, stop_event=None, report=print):
    """Check all inputs, with no output directory, Fish slot, account or synthesis."""
    files = collect_inputs(sources)
    failed = 0
    for index, (file, relative) in enumerate(files, 1):
        if stop_event is not None and stop_event.is_set():
            raise _BatchCancelled("用户已停止验证")
        try:
            with tempfile.TemporaryDirectory(prefix="fish-validate-") as tmp:
                _prepare_checked(file, Path(tmp), language)
        except _BatchCancelled:
            raise
        except Exception as exc:
            # A damaged archive or malformed manifest must not hide later issues.
            failed += 1
            report(f"[{index}/{len(files)}] 验证失败：{relative}（{exc or type(exc).__name__}）")
        else:
            report(f"[{index}/{len(files)}] 验证通过：{relative}")
    if stop_event is not None and stop_event.is_set():
        raise _BatchCancelled("用户已停止验证")
    report(f"离线验证完成：{len(files) - failed} 通过，{failed} 失败。未配音。")
    return failed


def batch(
    source,
    output,
    language="auto",
    delay=DEFAULT_DELAY,
    concurrency=DEFAULT_CONCURRENCY,
    *,
    stop_event=None,
):
    # Keep the child batch process awake until completion or failure; the idle GUI is unaffected.
    delay, concurrency = int(delay), int(concurrency)
    if not 0 <= delay <= 60 or not 1 <= concurrency <= 4:
        raise ValueError("Delay must be 0–60 seconds; concurrency must be 1–4.")
    with keep_awake():
        if stop_event is None:
            return _batch(source, output, language, delay, concurrency)
        return _batch(source, output, language, delay, concurrency, stop_event=stop_event)


def _batch(source, output, language, delay, concurrency, *, stop_event=None):
    output = Path(output).resolve()
    sources = [source] if isinstance(source, (str, Path)) else source
    files = collect_inputs(sources, output)
    from fish_tts import MODEL as engine_model
    if engine_model != MODEL:
        raise RuntimeError("Refusing non-free Fish model")
    voice = os.environ.get("FISH_AUDIO_REFERENCE_ID", "").strip()
    if not voice or not os.environ.get("FISH_AUDIO_API_KEY", "").strip():
        raise RuntimeError("Fish API key and voice reference ID are required")
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe must be on PATH")
    try:
        output.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"无法创建或写入输出目录（{output}）：{exc}") from exc

    diag_log = output / ".fish-work" / "diagnostics.log"
    os.environ.setdefault("FINANCE_RESOURCE_LOCK_DIR", str(shared_profile_directory() / "locks"))

    prev_env = {
        k: os.environ.get(k)
        for k in (
            "FISH_TTS_CONCURRENCY",
            "FISH_TTS_REQUEST_DELAY",
            "FISH_TTS_FAIL_FAST",
            "FISH_TTS_NO_402_RETRY",
            "FISH_TTS_RETRY_INTERRUPTED",
            "FISH_TTS_ERROR_FILE",
        )
    }
    os.environ["FISH_TTS_CONCURRENCY"] = str(concurrency)
    os.environ["FISH_TTS_REQUEST_DELAY"] = str(delay)
    # Delegate transient retries cleanly to AudioOnly's outer whole-ZIP recovery so
    # inner segment retries and outer cooldowns never stack.
    os.environ["FISH_TTS_FAIL_FAST"] = "1"
    os.environ["FISH_TTS_NO_402_RETRY"] = "1"
    os.environ.pop("FISH_TTS_RETRY_INTERRUPTED", None)

    _append_diag(
        diag_log,
        f"Batch start: total={len(files)} concurrency={concurrency} delay={delay}s language={language}",
    )

    total = len(files)
    failed = []
    try:
        with exclusive_file_lock(output / ".fish-batch.lock", wait=False):
            with fish_slot(ROOT):
                for index, (file, relative) in enumerate(files, 1):
                    if stop_event is not None and stop_event.is_set():
                        raise _BatchCancelled("用户已停止任务")
                    target = output / relative
                    if target.resolve() == file.resolve():
                        raise RuntimeError("Input and output ZIP are the same")
                    source_hash = digest(file)
                    identity = hashlib.sha256(
                        json.dumps(
                            [relative.as_posix(), source_hash, voice, MODEL, language],
                            ensure_ascii=False,
                        ).encode("utf-8")
                    ).hexdigest()
                    job = output / ".fish-work" / identity
                    try:
                        job.mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        msg = f"[{index}/{total}] 本地磁盘空间不足或无法创建缓存目录，已停止队列：{exc}"
                        print(msg, flush=True)
                        _append_diag(diag_log, msg)
                        raise RuntimeError(msg) from exc

                    if target.exists():
                        receipt = job / "export.json"
                        saved = None
                        if receipt.is_file():
                            try:
                                saved = json.loads(receipt.read_text(encoding="utf-8"))
                            except (OSError, ValueError):
                                saved = None
                        if (
                            isinstance(saved, dict)
                            and saved.get("identity") == identity
                            and saved.get("output_sha256") == digest(target)
                        ):
                            print(f"[{index}/{total}] 已完成，跳过：{relative}", flush=True)
                            _append_diag(diag_log, f"[{index}/{total}] Already complete: {relative}")
                            continue
                        failed.append(str(relative))
                        print(f"[{index}/{total}] 跳过：{relative}（输出 ZIP 已存在且无法验证）", flush=True)
                        _append_diag(diag_log, f"[{index}/{total}] Skipped unverified existing output: {relative}")
                        continue

                    try:
                        manifest, manifest_path, prefix, narration_name = _prepare_checked(file, job, language)
                    except (
                        Blocked,
                        ValueError,
                        UnicodeError,
                        zipfile.BadZipFile,
                        zlib.error,
                        EOFError,
                        subprocess.CalledProcessError,
                    ) as exc:
                        failed.append(str(relative))
                        print(f"[{index}/{total}] 跳过无效 ZIP：{relative}（{exc}）", flush=True)
                        _append_diag(diag_log, f"[{index}/{total}] Skipped invalid input {relative}: {exc}")
                        continue
                    except OSError as exc:
                        msg = f"[{index}/{total}] 本地磁盘空间不足或文件写入失败，已停止队列：{exc}"
                        print(msg, flush=True)
                        _append_diag(diag_log, msg)
                        raise RuntimeError(msg) from exc

                    error_file = job / "tts-error.json"
                    retries = 0
                    while True:
                        if stop_event is not None and stop_event.is_set():
                            raise _BatchCancelled("用户已停止任务")
                        if retries == 0:
                            print(f"[{index}/{total}] 正在配音：{relative}", flush=True)
                        else:
                            print(f"[{index}/{total}] 冷却结束，重新开始配音", flush=True)
                        _append_diag(
                            diag_log,
                            f"[{index}/{total}] Start TTS {relative} ({narration_name}, "
                            f"{len(manifest['segments'])} segments, retry={retries}/{MAX_ZIP_RETRIES})",
                        )
                        error_file.unlink(missing_ok=True)
                        os.environ["FISH_TTS_ERROR_FILE"] = str(error_file)
                        try:
                            run_checked(
                                "fish_tts.py",
                                manifest_path,
                                "--out",
                                job / "tts",
                                "--resume",
                                log_file=diag_log,
                                stop_event=stop_event,
                            )
                        except _BatchCancelled:
                            raise
                        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                            error_info = _read_tts_error_report(error_file)
                            action, label, detail, retry_after, uncertain = _describe_tts_failure(error_info, exc)
                            _append_diag(
                                diag_log,
                                f"[{index}/{total}] TTS failed {relative}: action={action} "
                                f"info={json.dumps(error_info, ensure_ascii=False)} detail={detail}",
                            )
                            if action == "retry":
                                _reset_current_job_tts(job, output, target)
                                if retries >= MAX_ZIP_RETRIES:
                                    msg = (
                                        f"[{index}/{total}] {label}，已达到最大重试次数"
                                        f"（{MAX_ZIP_RETRIES}/{MAX_ZIP_RETRIES}），已停止队列"
                                    )
                                    print(msg, flush=True)
                                    _append_diag(diag_log, msg)
                                    raise RuntimeError(msg) from exc
                                retries += 1
                                wait_seconds = float(TRANSIENT_COOLDOWN_SECONDS)
                                if (
                                    isinstance(retry_after, (int, float))
                                    and math.isfinite(retry_after)
                                    and retry_after > wait_seconds
                                ):
                                    wait_seconds = float(retry_after)
                                wait_int = int(math.ceil(wait_seconds))
                                usage_note = "；可能产生重复用量" if uncertain else ""
                                print(
                                    f"[{index}/{total}] {label}，等待{wait_int}秒后重新配音"
                                    f"（重试 {retries}/{MAX_ZIP_RETRIES}{usage_note}）",
                                    flush=True,
                                )
                                _append_diag(
                                    diag_log,
                                    f"[{index}/{total}] Cooldown {wait_seconds:.1f}s before retry {retries}/{MAX_ZIP_RETRIES}",
                                )
                                if not _wait_cooldown(wait_seconds, stop_event):
                                    raise _BatchCancelled("用户已停止任务")
                                continue
                            msg = f"[{index}/{total}] {detail}，已停止队列"
                            print(msg, flush=True)
                            _append_diag(diag_log, msg)
                            raise RuntimeError(msg) from exc

                        try:
                            pack_zip(file, target, job, prefix, narration_name, source_hash, identity)
                            _cleanup_exported_audio(job)
                        except OSError as exc:
                            msg = f"[{index}/{total}] 本地磁盘空间不足或 ZIP 写入失败，已停止队列：{exc}"
                            print(msg, flush=True)
                            _append_diag(diag_log, msg)
                            raise RuntimeError(msg) from exc
                        print(f"[{index}/{total}] 配音完成，ZIP 已保存", flush=True)
                        _append_diag(diag_log, f"[{index}/{total}] Saved: {target}")
                        break
    finally:
        for key, old_value in prev_env.items():
            if old_value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old_value
    if failed:
        raise RuntimeError(f"{len(failed)} ZIP(s) skipped; see log. Valid ZIPs were processed.")


def gui():
    import queue
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk
    from tkinterdnd2 import DND_FILES, TkinterDnD

    try:
        from studio.theme import enable_windows_dpi
        enable_windows_dpi()
    except Exception:
        pass

    window = TkinterDnD.Tk()
    window.title("Fish Audio ZIP Studio")
    window.geometry("880x680")
    window.minsize(680, 520)
    window.columnconfigure(0, weight=1)
    window.rowconfigure(1, weight=2)
    window.rowconfigure(4, weight=1)
    paths = {}
    messages = queue.Queue()
    busy = False
    closing = False
    process_lock = threading.Lock()
    active_process = {"proc": None}
    cancel_requested = threading.Event()

    toolbar = ttk.Frame(window, padding=8)
    toolbar.grid(row=0, column=0, sticky="ew")
    count = tk.StringVar(value="0 ZIPs / folders queued")

    def add(items):
        if busy:
            return
        for value in items:
            path = Path(value).resolve()
            if path.is_dir() or (path.is_file() and path.suffix.lower() == ".zip"):
                if path not in paths:
                    paths[path] = None
        # Repaint all queued sources in filename order after every import.
        listing.delete(0, "end")
        for path in sorted(paths, key=filename_sort_key):
            listing.insert("end", str(path))
        count.set(f"{len(paths)} ZIPs / folders queued")

    def drop(event):
        add(window.tk.splitlist(event.data))
        return event.action

    def clear():
        if not busy:
            paths.clear()
            listing.delete(0, "end")
            count.set("0 ZIPs / folders queued")

    def remove():
        if not busy:
            for index in reversed(list(listing.curselection())):
                paths.pop(Path(listing.get(index)), None)
                listing.delete(index)
            count.set(f"{len(paths)} ZIPs / folders queued")

    ttk.Button(
        toolbar,
        text="Add ZIPs...",
        command=lambda: add(filedialog.askopenfilenames(filetypes=[("ZIP archives", "*.zip")])),
    ).pack(side="left")
    ttk.Button(
        toolbar,
        text="Add folder...",
        command=lambda: add([p] if (p := filedialog.askdirectory()) else []),
    ).pack(side="left", padx=4)
    ttk.Button(toolbar, text="Remove selected", command=remove).pack(side="left")
    ttk.Button(toolbar, text="Clear", command=clear).pack(side="left", padx=4)
    ttk.Label(toolbar, textvariable=count).pack(side="right")

    queue_frame = ttk.LabelFrame(window, text="Drag and drop ZIP files here (no queue cap)", padding=6)
    queue_frame.grid(row=1, column=0, sticky="nsew", padx=8)
    queue_frame.rowconfigure(0, weight=1)
    queue_frame.columnconfigure(0, weight=1)
    listing = tk.Listbox(queue_frame, selectmode="extended")
    listing.grid(row=0, column=0, sticky="nsew")
    list_bar = ttk.Scrollbar(queue_frame, command=listing.yview)
    list_bar.grid(row=0, column=1, sticky="ns")
    listing.config(yscrollcommand=list_bar.set)
    listing.drop_target_register(DND_FILES)
    listing.dnd_bind("<<Drop>>", drop)

    config = ttk.Frame(window, padding=8)
    config.grid(row=2, column=0, sticky="ew")
    config.columnconfigure(1, weight=1)
    directory = shared_profile_directory()
    prefs = _load_prefs(directory)
    fields = {"Output folder": tk.StringVar(value=str(prefs.get("output_dir", "")))}
    ttk.Label(config, text="输出文件夹").grid(row=0, column=0, padx=4, pady=4, sticky="w")
    ttk.Entry(config, textvariable=fields["Output folder"]).grid(row=0, column=1, sticky="ew", padx=4)

    def choose_output():
        p = filedialog.askdirectory()
        if p:
            fields["Output folder"].set(p)

    ttk.Button(config, text="Browse...", command=choose_output).grid(row=0, column=2)

    ttk.Label(config, text="Fish Audio 配音配置（API + 声音）").grid(
        row=1, column=0, columnspan=3, sticky="w", padx=4, pady=(8, 2)
    )
    profile_box = ttk.Combobox(config, state="readonly")
    profile_box.grid(row=2, column=0, columnspan=2, sticky="ew", padx=4, pady=4)
    records = []
    profile_id = None

    def refresh_profiles(preferred=None):
        nonlocal records, profile_id
        records, last = read_fish_profiles(directory)
        profile_box["values"] = [fish_profile_label(x) for x in records]
        if records:
            wanted = preferred or profile_id or last
            index = next((i for i, x in enumerate(records) if x["id"] == wanted), 0)
            profile_box.current(index)
            profile_id = records[index]["id"]
        else:
            profile_box.set("")
            profile_id = None

    def remember_profile(event=None):
        nonlocal profile_id
        index = profile_box.current()
        profile_id = records[index]["id"] if 0 <= index < len(records) else None

    profile_box.bind("<<ComboboxSelected>>", remember_profile)
    profile_box.configure(postcommand=refresh_profiles)

    def manage_profiles():
        if busy:
            return
        win = tk.Toplevel(window)
        win.title("Fish Audio 配音配置（一个 API 对应一个声音）")
        win.geometry("760x470")
        win.transient(window)
        win.grab_set()
        box = tk.Listbox(win)
        box.pack(fill="both", expand=True, padx=12, pady=12)
        bar = ttk.Frame(win)
        bar.pack(pady=8)
        modal_status = tk.StringVar(value="与原视频 EXE 共用配置；修改时留空 Key 保留原凭据。")

        def refill(preferred=None):
            refresh_profiles(preferred)
            box.delete(0, "end")
            for record in records:
                box.insert("end", fish_profile_label(record))
            if profile_id:
                for i, record in enumerate(records):
                    if record["id"] == profile_id:
                        box.selection_set(i)

        def chosen():
            indices = box.curselection()
            return records[indices[0]] if indices else None

        def edit(existing=None):
            name = simpledialog.askstring(
                "配置名称", "配置名称",
                initialvalue=existing["name"] if existing else "", parent=win,
            )
            if not name or not name.strip():
                return
            reference = simpledialog.askstring(
                "声音 Reference ID", "Fish Audio Voice Reference ID",
                initialvalue=existing["reference"] if existing else "", parent=win,
            )
            if not reference or not reference.strip():
                return
            key = simpledialog.askstring(
                "Fish API Key",
                "Fish API Key（修改配置时留空即沿用原 Key）" if existing else "Fish API Key",
                show="*", parent=win,
            )
            if key is None:
                return
            try:
                # Share the original GUI's lock so a stale original Studio registry
                # cannot overwrite edits. Reading/using existing profiles needs no lock.
                with exclusive_file_lock(directory / "locks" / "v2-gui.lock", wait=False):
                    profiles = Profiles(directory, Vault())
                    record = profiles.fish_pair(
                        name, reference, key or None,
                        existing["id"] if existing else None,
                    )
                refill(record["id"])
                modal_status.set("已保存共享配置：" + record["name"])
            except BlockingIOError:
                messagebox.showerror("Fish 配置", "请先关闭原视频 EXE，再修改共享配置。", parent=win)
            except Exception as exc:
                messagebox.showerror("Fish 配置", str(exc), parent=win)

        def delete():
            record = chosen()
            if not record or not messagebox.askokcancel(
                "删除配置", "删除共享配置？原视频 EXE 中也会移除该配置。", parent=win
            ):
                return
            try:
                with exclusive_file_lock(directory / "locks" / "v2-gui.lock", wait=False):
                    Profiles(directory, Vault()).delete("fish", record["id"])
                refill()
                modal_status.set("已删除配置：" + record["name"])
            except BlockingIOError:
                messagebox.showerror("Fish 配置", "请先关闭原视频 EXE，再修改共享配置。", parent=win)
            except Exception as exc:
                messagebox.showerror("Fish 配置", str(exc), parent=win)

        def test():
            record = chosen()
            if not record:
                return
            modal_status.set("正在测试 Fish 连接…")

            def update_modal(text):
                if win.winfo_exists():
                    modal_status.set(text)

            def run():
                try:
                    from studio.accounts import test_fish
                    key, _ = resolve_fish_profile(directory, record["id"], Vault())
                    result_msg = test_fish(key)
                except Exception as exc:
                    result_msg = "Fish 连接测试失败：" + type(exc).__name__
                messages.put(("log", result_msg + "\n"))
                try:
                    window.after(0, lambda: update_modal(result_msg))
                except tk.TclError:
                    pass

            threading.Thread(target=run, daemon=True).start()

        ttk.Button(bar, text="添加 API + 声音", command=edit).pack(side="left", padx=4)
        ttk.Button(bar, text="修改配置", command=lambda: edit(chosen()) if chosen() else None).pack(side="left", padx=4)
        ttk.Button(bar, text="测试连接（不合成）", command=test).pack(side="left", padx=4)
        ttk.Button(bar, text="删除", command=delete).pack(side="left", padx=4)
        ttk.Label(win, textvariable=modal_status, wraplength=720).pack(pady=6)
        refill()

    ttk.Button(config, text="管理", command=manage_profiles).grid(row=2, column=2, sticky="ew")
    refresh_profiles()

    saved_lang = prefs.get("language") if prefs.get("language") in ("auto", "zh", "en") else "auto"
    saved_delay = prefs.get("delay", DEFAULT_DELAY)
    saved_conc = prefs.get("concurrency", DEFAULT_CONCURRENCY)
    lang = tk.StringVar(value=saved_lang)
    delay = tk.StringVar(value=str(saved_delay if isinstance(saved_delay, int) and 0 <= saved_delay <= 60 else DEFAULT_DELAY))
    parallel = tk.StringVar(value=str(saved_conc if isinstance(saved_conc, int) and 1 <= saved_conc <= 4 else DEFAULT_CONCURRENCY))

    ttk.Label(config, text="Language").grid(row=3, column=0, sticky="w")
    ttk.Combobox(config, textvariable=lang, values=("auto", "zh", "en"), state="readonly", width=10).grid(
        row=3, column=1, sticky="w"
    )
    ttk.Label(config, text="Delay per request (seconds)").grid(row=4, column=0, sticky="w")
    ttk.Spinbox(config, from_=0, to=60, textvariable=delay, width=10).grid(row=4, column=1, sticky="w")
    ttk.Label(config, text="Concurrent requests").grid(row=5, column=0, sticky="w")
    ttk.Combobox(config, textvariable=parallel, values=("1", "2", "3", "4"), state="readonly", width=10).grid(
        row=5, column=1, sticky="w"
    )
    ttk.Label(
        config,
        text="批量期间防休眠；遇限流/断流自动冷却300秒后重配（最多12次）；详细诊断日志保存在输出目录 .fish-work/diagnostics.log。",
    ).grid(row=6, column=0, columnspan=3, sticky="w")

    log_frame = ttk.Frame(window)
    log_frame.grid(row=4, column=0, sticky="nsew", padx=8, pady=8)
    log_frame.columnconfigure(0, weight=1)
    log_frame.rowconfigure(0, weight=1)
    log = tk.Text(log_frame, height=12, state="disabled", wrap="word")
    log.grid(row=0, column=0, sticky="nsew")
    log_bar = ttk.Scrollbar(log_frame, orient="vertical", command=log.yview)
    log_bar.grid(row=0, column=1, sticky="ns")
    log.config(yscrollcommand=log_bar.set)

    status = tk.StringVar(value="就绪")
    actions = ttk.Frame(window, padding=8)
    actions.grid(row=3, column=0, sticky="ew")
    ttk.Label(actions, textvariable=status).pack(side="right")

    def terminate_active():
        with process_lock:
            proc = active_process["proc"]
        if proc is not None and proc.poll() is None:
            terminate_process_tree(proc)

    def stop_batch():
        if not busy:
            return
        cancel_requested.set()
        stop_button.config(state="disabled")
        status.set("正在停止…")
        threading.Thread(target=terminate_active, daemon=True).start()

    def preflight():
        nonlocal busy
        if busy:
            return
        if not paths:
            messagebox.showerror("Missing input", "请先拖入 ZIP 或文件夹。")
            return
        selected, language = list(paths), lang.get()
        cancel_requested.clear()
        busy = True
        check_button.config(state="disabled")
        button.config(state="disabled")
        stop_button.config(state="normal")
        status.set("离线验证中")

        def work():
            def report(line):
                messages.put(("log", line + "\n"))

            try:
                failed = validate_only(selected, language, stop_event=cancel_requested, report=report)
                result = f"验证结束：{failed} 失败" if failed else "验证全部通过"
            except _BatchCancelled:
                result = "已停止验证"
            except Exception as exc:
                report(f"无法验证：{exc}")
                result = "验证未完成"
            messages.put(("done", result))

        threading.Thread(target=work, daemon=True).start()

    def start():
        nonlocal busy
        values = {k: v.get().strip() for k, v in fields.items()}
        if not paths or not all(values.values()) or not profile_id:
            messagebox.showerror("Missing input", "请拖入 ZIP、选择输出目录和已有 Fish 配置。")
            return
        try:
            seconds = int(delay.get())
            workers = int(parallel.get())
            if not 0 <= seconds <= 60 or not 1 <= workers <= 4:
                raise ValueError()
            collect_inputs(list(paths), Path(values["Output folder"]).resolve())
        except ValueError as exc:
            messagebox.showerror("Invalid input", str(exc) or "Delay must be 0–60 seconds; concurrency must be 1–4.")
            return
        try:
            key, reference = resolve_fish_profile(directory, profile_id, Vault())
        except Exception as exc:
            messagebox.showerror("Fish 配置", str(exc))
            return
        _save_prefs(
            directory,
            {
                "output_dir": values["Output folder"],
                "language": lang.get(),
                "delay": seconds,
                "concurrency": workers,
            },
        )
        env = os.environ.copy()
        for name in list(env):
            if name.startswith("FISH_"):
                env.pop(name)
        env.update(
            FINANCE_RESOURCE_LOCK_DIR=str(directory / "locks"),
            PYTHONUTF8="1",
            PYTHONUNBUFFERED="1",
        )
        if not getattr(sys, "frozen", False):
            env["PYTHONPATH"] = os.pathsep.join(
                p for p in (str(ROOT), str(ROOT / "scripts"), env.get("PYTHONPATH", "")) if p
            )
        selected = [str(p) for p in paths]
        language = lang.get()
        cancel_requested.clear()
        busy = True
        check_button.config(state="disabled")
        button.config(state="disabled")
        stop_button.config(state="normal")
        status.set("运行中")

        def work():
            try:
                with tempfile.TemporaryDirectory(prefix="fish-queue-") as temp:
                    queue_file = Path(temp) / "queue.json"
                    queue_file.write_text(json.dumps(selected, ensure_ascii=False), encoding="utf-8")
                    command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-u", __file__]
                    args = [
                        *command,
                        "--queue-file", str(queue_file),
                        "--output", values["Output folder"],
                        "--language", language,
                        "--delay", str(seconds),
                        "--concurrency", str(workers),
                        "--runtime-credentials-stdin",
                    ]
                    proc = subprocess.Popen(
                        args,
                        env=env,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    )
                    with process_lock:
                        active_process["proc"] = proc
                    try:
                        with child_process_job(proc):
                            proc.stdin.write(
                                json.dumps(
                                    {"FISH_AUDIO_API_KEY": key, "FISH_AUDIO_REFERENCE_ID": reference}
                                ) + "\n"
                            )
                            proc.stdin.close()
                            for line in iter(proc.stdout.readline, ""):
                                if key:
                                    line = line.replace(key, "[REDACTED]")
                                messages.put(("log", line))
                            code = proc.wait()
                    finally:
                        terminate_process_tree(proc)
                        for stream in (proc.stdin, proc.stdout):
                            if stream and not stream.closed:
                                stream.close()
                        with process_lock:
                            if active_process["proc"] is proc:
                                active_process["proc"] = None
                    if cancel_requested.is_set():
                        messages.put(("done", "已停止（用户取消）"))
                    else:
                        messages.put(("done", "全部完成" if code == 0 else "已停止，请查看日志"))
            except Exception as exc:
                messages.put(("done", type(exc).__name__))

        threading.Thread(target=work, daemon=True).start()

    batch_tag_re = re.compile(r"^\[(\d+/\d+)\]")

    def poll():
        nonlocal busy
        lines = []
        done_value = None
        latest_status = None
        try:
            for _ in range(200):
                kind, value = messages.get_nowait()
                if kind == "done":
                    lines.append(value + "\n")
                    done_value = value
                    break
                lines.append(value)
                match = batch_tag_re.match(value.strip())
                if match:
                    tag = match.group(1)
                    if "正在配音：" in value:
                        latest_status = f"正在配音 [{tag}]"
                    elif "后重新配音" in value:
                        latest_status = f"冷却等待中 [{tag}]"
                    elif "冷却结束" in value:
                        latest_status = f"重新配音中 [{tag}]"
                    elif "配音完成" in value:
                        latest_status = f"已完成 [{tag}]"
        except queue.Empty:
            pass
        if lines:
            log.config(state="normal")
            log.insert("end", "".join(lines))
            line_count = int(log.index("end-1c").split(".")[0])
            if line_count > 2000:
                log.delete("1.0", f"{line_count - 2000}.0")
            log.see("end")
            log.config(state="disabled")
        if latest_status and done_value is None and not cancel_requested.is_set():
            status.set(latest_status)
        if done_value is not None:
            busy = False
            check_button.config(state="normal")
            button.config(state="normal")
            stop_button.config(state="disabled")
            status.set(done_value)
            if closing:
                window.destroy()
                return
        window.after(100, poll)

    def close():
        nonlocal closing
        if busy:
            if not messagebox.askyesno(
                "Batch running",
                "批处理正在运行。是否立即停止当前进程并退出？（已导出的 ZIP 不会被删除）",
            ):
                return
            closing = True
            stop_batch()
            return
        window.destroy()

    check_button = ttk.Button(actions, text="验证全部 ZIP（不配音）", command=preflight)
    check_button.pack(side="left", padx=(0, 8))
    button = ttk.Button(actions, text="Generate Fish Audio", command=start)
    button.pack(side="left")
    stop_button = ttk.Button(actions, text="Stop", command=stop_batch, state="disabled")
    stop_button.pack(side="left", padx=8)
    window.protocol("WM_DELETE_WINDOW", close)
    window.after(100, poll)
    window.mainloop()


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        sys.stdout = sys.stdout or open(os.devnull, "w", encoding="utf-8")
        sys.stderr = sys.stderr or sys.stdout
        os.environ["PATH"] = str(ROOT) + os.pathsep + os.environ.get("PATH", "")
    _configure_stdio_streaming()
    if len(sys.argv) > 2 and sys.argv[1] == "--internal":
        script = sys.argv[2]
        sys.argv = [script, *sys.argv[3:]]
        if script == "fish_tts.py":
            from fish_tts import main
        elif script == "validate_manifest.py":
            from validate_manifest import main
            try:
                raise SystemExit(main())
            except Exception as exc:
                # Emit a useful error on the captured pipe even in a windowed build.
                print(f"manifest validation failed: {exc}", file=sys.stderr, flush=True)
                raise SystemExit(2)
        else:
            raise SystemExit("Unsupported internal command")
        raise SystemExit(main())
    if len(sys.argv) == 1:
        gui()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        inputs = parser.add_mutually_exclusive_group(required=True)
        inputs.add_argument("--input", nargs="+")
        inputs.add_argument("--queue-file")
        parser.add_argument("--output")
        parser.add_argument("--validate-only", action="store_true", help="Check input ZIPs offline without Fish or output files")
        parser.add_argument("--language", choices=("auto", "zh", "en"), default="auto")
        parser.add_argument("--delay", type=int, default=DEFAULT_DELAY)
        parser.add_argument("--concurrency", type=int, choices=range(1, 5), default=DEFAULT_CONCURRENCY)
        parser.add_argument("--runtime-credentials-stdin", action="store_true")
        args = parser.parse_args()
        if not args.validate_only and not args.output:
            parser.error("--output is required for audio generation")
        cli_stop = threading.Event()
        for _sig_name in ("SIGINT", "SIGTERM"):
            _sig = getattr(signal, _sig_name, None)
            if _sig is not None:
                try:
                    signal.signal(_sig, lambda *_: cli_stop.set())
                except (OSError, ValueError):
                    pass
        try:
            sources = args.input or json.loads(Path(args.queue_file).read_text(encoding="utf-8"))
            if args.validate_only:
                failed = validate_only(sources, args.language, stop_event=cli_stop)
                raise SystemExit(1 if failed else 0)
            if args.runtime_credentials_stdin:
                from pipeline.runtime import hydrate_credentials
                hydrate_credentials(sys.stdin)
            batch(sources, args.output, args.language, args.delay, args.concurrency, stop_event=cli_stop)
        except _BatchCancelled:
            raise SystemExit(130)
        except Exception as exc:
            text = str(exc)
            if not text.startswith("["):
                print(f"队列已停止：{text}", file=sys.stderr, flush=True)
            raise SystemExit(2)
