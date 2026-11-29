#!/usr/bin/env python3
"""Fish-only batch producer. No rendering, publishing, or paid-model fallback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import PurePosixPath
from extract_input_zip import validated_members

from pipeline.concurrency import exclusive_file_lock, fish_slot
from pipeline.io import Blocked, digest, is_narration_heading, write_json
from pipeline.slideshow import SLIDE_HEADING, detect_slideshow_language
from pipeline.slideshow_fish import build_slide_segment, load_slide_pronunciations
from validate_manifest import TAG_RE

ROOT = Path(__file__).resolve().parents[1]
MODEL = "s2.1-pro-free"


def prepare_manifest(raw, source_hash, language="auto", pronunciation_dir=None):
    lines = raw.splitlines()
    headings = [(i, int(m.group(1))) for i, line in enumerate(lines)
                if (m := SLIDE_HEADING.match(line.replace("**", "")))]
    if headings:
        if [n for _, n in headings] != list(range(1, len(headings) + 1)):
            raise ValueError("Slide numbers must be consecutive, starting at 1")
        prelude = [line for line in lines[:headings[0][0]]
                   if line.strip() and not re.fullmatch(r"\s*[-*_]{3,}\s*", line)]
        if len(prelude) > 1 or any(is_narration_heading(x) or TAG_RE.search(x) for x in prelude):
            raise ValueError("Unexpected pre-Slide content; preserve it in a numbered Slide")
        bodies = []
        for i, (start, _) in enumerate(headings):
            end = headings[i + 1][0] if i + 1 < len(headings) else len(lines)
            body = "\n".join(line for line in lines[start + 1:end]
                             if not re.fullmatch(r"\s*[-*_]{3,}\s*", line)).strip()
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


def run_checked(script, *args, capture=False):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *map(str, args)],
        cwd=ROOT, check=True, text=True, encoding="utf-8",
        capture_output=capture, timeout=7200,
    )


def locate_narration(archive, files):
    candidates = [item for item in files if PurePosixPath(item.filename).name.casefold()
                  in ("original_narration.txt", "narration.txt",
                      "original_narration.md", "narration.md")]
    if not candidates:
        candidates = [item for item in files if PurePosixPath(item.filename).suffix.lower()
                      in (".txt", ".md") and any(word in PurePosixPath(item.filename).stem.casefold()
                      for word in ("口播", "narration"))]
    if not candidates:
        candidates = [item for item in files if PurePosixPath(item.filename).suffix.lower()
                      in (".txt", ".md") and PurePosixPath(item.filename).stem.casefold()
                      not in ("readme", "license", "description", "metadata", "sources")]
    if len(candidates) != 1:
        raise ValueError("ZIP must contain one unambiguous narration TXT/MD file")
    item = candidates[0]
    if item.file_size > 2 * 1024 * 1024:
        raise ValueError("Narration exceeds 2 MiB")
    return item


def prepare_zip(source, job, language):
    with zipfile.ZipFile(source) as archive:
        files = validated_members(archive)
        narration = locate_narration(archive, files)
        parent = PurePosixPath(narration.filename).parent
        prefix = (parent / "tts").as_posix()
        if any(i.filename.rstrip("/").casefold() == prefix.casefold()
               or i.filename.casefold().startswith(prefix.casefold() + "/")
               for i in archive.infolist()):
            raise ValueError("Input already contains TTS; refusing to overwrite or regenerate")
        raw = archive.read(narration)
        pronunciation_files = [i for i in files if PurePosixPath(i.filename).name.casefold()
                               == "fish_pronunciation.json"]
        if len(pronunciation_files) > 1:
            raise ValueError("Multiple pronunciation files")
        override_dir = job / "pronunciation"
        override_dir.mkdir(exist_ok=True)
        if pronunciation_files:
            item = pronunciation_files[0]
            if item.file_size > 2 * 1024 * 1024:
                raise ValueError("Pronunciation file exceeds 2 MiB")
            (override_dir / "fish_pronunciation.json").write_bytes(archive.read(item))
        if language == "auto":
            metadata = [i for i in files if PurePosixPath(i.filename).name.casefold() == "metadata.json"]
            if len(metadata) == 1 and metadata[0].file_size <= 2 * 1024 * 1024:
                try:
                    value = json.loads(archive.read(metadata[0]).decode("utf-8-sig"))
                except (ValueError, UnicodeError):
                    value = None  # Metadata is optional for audio-only jobs.
                if isinstance(value, dict) and value.get("language") in ("zh", "en"):
                    language = value["language"]
        manifest = prepare_manifest(raw.decode("utf-8-sig"),
                                    hashlib.sha256(raw).hexdigest(), language, override_dir)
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
        write_json(job / "export.json", {"identity": identity, "input_sha256": source_hash,
                   "output_sha256": digest(temp), "narration": narration_name})
        if target.exists():
            raise RuntimeError("Output ZIP appeared during generation")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def batch(source, output, language="auto"):
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.exists() or (source.is_dir() and output.is_relative_to(source)):
        raise ValueError("Choose an existing input and an output outside the input folder")
    if source.is_file():
        files = [source] if source.suffix.lower() == ".zip" else []
        if output / source.name == source:
            raise ValueError("Choose a separate output folder")
    else:
        files = sorted(p for p in source.rglob("*") if p.is_file() and p.suffix.lower() == ".zip")
    if not files:
        raise ValueError("No input ZIP files found")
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
            for index, file in enumerate(files, 1):
                relative = file.relative_to(source) if source.is_dir() else Path(file.name)
                target = output / relative
                if target.resolve() == file.resolve():
                    raise RuntimeError("Input and output ZIP are the same")
                source_hash = digest(file)
                identity = hashlib.sha256(json.dumps(
                    [relative.as_posix(), source_hash, voice, MODEL, language],
                    ensure_ascii=False).encode("utf-8")).hexdigest()
                job = output / ".fish-work" / identity
                job.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    receipt = job / "export.json"
                    if receipt.is_file():
                        saved = json.loads(receipt.read_text(encoding="utf-8"))
                        if saved.get("identity") == identity and saved.get("output_sha256") == digest(target):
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
                except (Blocked, ValueError, UnicodeError, OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
                    failed.append(str(relative))
                    print(f"Skipped: {relative}: {exc}", flush=True)
                    continue
                print(f"[{index}/{len(files)}] {relative}: {narration_name}", flush=True)
                # Any API failure stops the queue, preserving receipts and pending markers.
                run_checked("fish_tts.py", manifest_path, "--out", job / "tts", "--resume")
                pack_zip(file, target, job, prefix, narration_name, source_hash, identity)
                print(f"Saved: {target}", flush=True)
    if failed:
        raise RuntimeError(f"{len(failed)} ZIP(s) skipped; see log. Valid ZIPs were processed.")


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import threading
    import queue
    window = tk.Tk()
    window.title("Fish Audio Only - ZIP Batch")
    window.geometry("720x480")
    fields = {key: tk.StringVar(value=os.environ.get(env, "")) for key, env in
              [("Input", ""), ("Output", ""), ("API key", "FISH_AUDIO_API_KEY"),
               ("Voice ID", "FISH_AUDIO_REFERENCE_ID")]}
    lang = tk.StringVar(value="auto")
    for row, (label, var) in enumerate(fields.items()):
        tk.Label(window, text=label).grid(row=row, column=0, padx=8, pady=6, sticky="w")
        tk.Entry(window, textvariable=var, show="*" if label == "API key" else "").grid(
            row=row, column=1, sticky="ew", padx=6)
        if label in ("Input", "Output"):
            def choose(v=var):
                path = filedialog.askdirectory()
                if path:
                    v.set(path)
            tk.Button(window, text="Folder...", command=choose).grid(row=row, column=2)
    tk.Button(window, text="File...", command=lambda: fields["Input"].set(
        filedialog.askopenfilename(filetypes=[("ZIP archives", "*.zip")]) or fields["Input"].get()
    )).grid(row=0, column=3)
    tk.Label(window, text="Language").grid(row=4, column=0, sticky="w", padx=8)
    tk.OptionMenu(window, lang, "auto", "zh", "en").grid(row=4, column=1, sticky="w")
    log = tk.Text(window, height=14, state="disabled")
    log.grid(row=6, column=0, columnspan=4, sticky="nsew", padx=8, pady=8)
    window.grid_columnconfigure(1, weight=1)
    window.grid_rowconfigure(6, weight=1)
    messages = queue.Queue()

    def start():
        values = {k: v.get().strip() for k, v in fields.items()}
        if not all(values.values()):
            messagebox.showerror("Missing input", "Choose folders and enter Fish credentials.")
            return
        env = os.environ.copy()
        env.update(FISH_AUDIO_API_KEY=values["API key"], FISH_AUDIO_REFERENCE_ID=values["Voice ID"],
                   PYTHONUTF8="1")
        args = [sys.executable, "-u", __file__, "--input", values["Input"],
                "--output", values["Output"], "--language", lang.get()]
        button.config(state="disabled")

        def work():
            try:
                with subprocess.Popen(args, env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                      errors="replace") as proc:
                    for line in proc.stdout:
                        messages.put(("log", line))
                    messages.put(("done", "Completed" if proc.wait() == 0 else "Stopped; check log"))
            except Exception as exc:
                messages.put(("done", type(exc).__name__))
        threading.Thread(target=work, daemon=True).start()

    def poll():
        try:
            while True:
                kind, value = messages.get_nowait()
                log.config(state="normal")
                log.insert("end", value + ("\n" if kind == "done" else ""))
                log.see("end")
                log.config(state="disabled")
                if kind == "done":
                    button.config(state="normal")
        except queue.Empty:
            pass
        window.after(100, poll)

    def close():
        if str(button["state"]) == "disabled":
            messagebox.showinfo("Batch running", "Wait for the batch to stop before closing.")
            return
        window.destroy()

    button = tk.Button(window, text="Generate Fish Audio", command=start)
    button.grid(row=5, column=1, pady=8)
    window.protocol("WM_DELETE_WINDOW", close)
    window.after(100, poll)
    window.mainloop()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        gui()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--input", required=True)
        parser.add_argument("--output", required=True)
        parser.add_argument("--language", choices=("auto", "zh", "en"), default="auto")
        args = parser.parse_args()
        try:
            batch(args.input, args.output, args.language)
        except Exception as exc:
            print(f"Batch stopped: {exc}", file=sys.stderr)
            raise SystemExit(2)
