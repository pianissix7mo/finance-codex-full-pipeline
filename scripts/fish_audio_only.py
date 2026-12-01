#!/usr/bin/env python3
"""Fish-only batch producer. No rendering, publishing, or paid-model fallback."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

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
from studio.store import Profiles, Vault
from validate_manifest import TAG_RE

MODEL = "s2.1-pro-free"
DEFAULT_CONCURRENCY = 4
DEFAULT_DELAY = 1
_PREFS_FILENAME = "audio-only-prefs.json"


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


def run_checked(script, *args, capture=False):
    frozen = getattr(sys, "frozen", False)
    command = (
        [sys.executable, "--internal", script]
        if frozen
        else [sys.executable, "-u", str(ROOT / "scripts" / script)]
    )
    env = os.environ.copy()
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
    # which drops inherited handles in windowed grandchildren and swallows live progress.
    import threading

    timed_out = threading.Event()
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
    try:
        with child_process_job(proc):
            for line in iter(proc.stdout.readline, ""):
                sys.stdout.write(line)
                sys.stdout.flush()
            code = proc.wait()
    finally:
        timer.cancel()
        terminate_process_tree(proc)
        if proc.stdout and not proc.stdout.closed:
            proc.stdout.close()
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


def collect_inputs(sources, output):
    files = {}
    for item in sources:
        source = Path(item).resolve()
        if source.is_dir():
            if output.is_relative_to(source):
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
        if (output / relative).resolve() == file:
            raise ValueError("Input and output ZIP are the same")
    return list(files.items())


def batch(source, output, language="auto", delay=DEFAULT_DELAY, concurrency=DEFAULT_CONCURRENCY):
    # Keep the child batch process awake until completion or failure; the idle GUI is unaffected.
    delay, concurrency = int(delay), int(concurrency)
    if not 0 <= delay <= 60 or not 1 <= concurrency <= 4:
        raise ValueError("Delay must be 0–60 seconds; concurrency must be 1–4.")
    with keep_awake():
        return _batch(source, output, language, delay, concurrency)


def _batch(source, output, language, delay, concurrency):
    output = Path(output).resolve()
    sources = [source] if isinstance(source, (str, Path)) else source
    files = collect_inputs(sources, output)
    # At most four concurrent segment requests; one ZIP job at a time.
    os.environ["FISH_TTS_CONCURRENCY"] = str(concurrency)
    os.environ["FISH_TTS_REQUEST_DELAY"] = str(delay)
    os.environ["FISH_TTS_RETRY_INTERRUPTED"] = "1"
    os.environ["FISH_TTS_NO_402_RETRY"] = "1"
    os.environ.setdefault("FINANCE_RESOURCE_LOCK_DIR", str(shared_profile_directory() / "locks"))
    print(f"Fish batch concurrency={concurrency}; request delay={delay}s", flush=True)
    from fish_tts import MODEL as engine_model
    if engine_model != MODEL:
        raise RuntimeError("Refusing non-free Fish model")
    voice = os.environ.get("FISH_AUDIO_REFERENCE_ID", "").strip()
    if not voice or not os.environ.get("FISH_AUDIO_API_KEY", "").strip():
        raise RuntimeError("Fish API key and voice reference ID are required")
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe must be on PATH")
    output.mkdir(parents=True, exist_ok=True)
    failed = []
    with exclusive_file_lock(output / ".fish-batch.lock", wait=False):
        with fish_slot(ROOT):
            for index, (file, relative) in enumerate(files, 1):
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
                job.mkdir(parents=True, exist_ok=True)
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
                        print(f"[{index}/{len(files)}] Already complete: {relative}", flush=True)
                        continue
                    failed.append(str(relative))
                    print(f"Skipped: {relative}: output already exists and cannot be verified", flush=True)
                    continue
                try:
                    manifest, prefix, narration_name = prepare_zip(file, job, language)
                    manifest_path = job / "manifest.json"
                    if manifest_path.exists():
                        if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
                            raise ValueError("Manifest changed; reconcile before resuming")
                    else:
                        write_json(manifest_path, manifest, compact=True)
                    checked = json.loads(run_checked("validate_manifest.py", manifest_path, capture=True).stdout)
                    if checked.get("ok") is not True:
                        raise ValueError("Manifest failed validation")
                    checked["manifest_sha256"] = digest(manifest_path)
                    write_json(job / "manifest-validation.json", checked)
                except (
                    Blocked,
                    ValueError,
                    UnicodeError,
                    OSError,
                    zipfile.BadZipFile,
                    subprocess.CalledProcessError,
                ) as exc:
                    failed.append(str(relative))
                    print(f"Skipped: {relative}: {exc}", flush=True)
                    continue
                print(
                    f"[{index}/{len(files)}] {relative}: {narration_name} ({len(manifest['segments'])} segments)",
                    flush=True,
                )
                # Any API failure stops the queue, preserving receipts and pending markers.
                run_checked("fish_tts.py", manifest_path, "--out", job / "tts", "--resume")
                print(f"[{index}/{len(files)}] Packing ZIP: {relative}", flush=True)
                pack_zip(file, target, job, prefix, narration_name, source_hash, identity)
                _cleanup_exported_audio(job)
                print(f"[{index}/{len(files)}] Saved: {target}", flush=True)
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
    ttk.Label(config, text="Prevents sleep during batch; stops on unrecovered API errors.").grid(
        row=6, column=0, columnspan=3, sticky="w"
    )

    log_frame = ttk.Frame(window)
    log_frame.grid(row=4, column=0, sticky="nsew", padx=8, pady=8)
    log_frame.columnconfigure(0, weight=1)
    log_frame.rowconfigure(0, weight=1)
    log = tk.Text(log_frame, height=12, state="disabled", wrap="word")
    log.grid(row=0, column=0, sticky="nsew")
    log_bar = ttk.Scrollbar(log_frame, orient="vertical", command=log.yview)
    log_bar.grid(row=0, column=1, sticky="ns")
    log.config(yscrollcommand=log_bar.set)

    status = tk.StringVar(value="Ready")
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
        status.set("Stopping…")
        threading.Thread(target=terminate_active, daemon=True).start()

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
        button.config(state="disabled")
        stop_button.config(state="normal")
        status.set("Running")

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
                        messages.put(("done", "Stopped by user"))
                    else:
                        messages.put(("done", "Completed" if code == 0 else "Stopped; check log"))
            except Exception as exc:
                messages.put(("done", type(exc).__name__))

        threading.Thread(target=work, daemon=True).start()

    def poll():
        nonlocal busy
        lines = []
        done_value = None
        try:
            for _ in range(200):
                kind, value = messages.get_nowait()
                if kind == "done":
                    lines.append(value + "\n")
                    done_value = value
                    break
                lines.append(value)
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
        if done_value is not None:
            busy = False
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
                "批处理正在运行。是否立即停止当前进程并退出？（已完成的片段回执会保留）",
            ):
                return
            closing = True
            stop_batch()
            return
        window.destroy()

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
        parser.add_argument("--output", required=True)
        parser.add_argument("--language", choices=("auto", "zh", "en"), default="auto")
        parser.add_argument("--delay", type=int, default=DEFAULT_DELAY)
        parser.add_argument("--concurrency", type=int, choices=range(1, 5), default=DEFAULT_CONCURRENCY)
        parser.add_argument("--runtime-credentials-stdin", action="store_true")
        args = parser.parse_args()
        try:
            if args.runtime_credentials_stdin:
                from pipeline.runtime import hydrate_credentials
                hydrate_credentials(sys.stdin)
            sources = args.input or json.loads(Path(args.queue_file).read_text(encoding="utf-8"))
            batch(sources, args.output, args.language, args.delay, args.concurrency)
        except Exception as exc:
            print(f"Batch stopped: {exc}", file=sys.stderr, flush=True)
            raise SystemExit(2)
