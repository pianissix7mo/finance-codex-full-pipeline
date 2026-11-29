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

from pipeline.concurrency import exclusive_file_lock, fish_slot
from pipeline.io import digest, is_narration_heading, write_json
from pipeline.slideshow import SLIDE_HEADING, detect_slideshow_language
from pipeline.slideshow_fish import build_slide_segment
from validate_manifest import TAG_RE

ROOT = Path(__file__).resolve().parents[1]
MODEL = "s2.1-pro-free"


def prepare_manifest(raw, source_hash, language="auto"):
    lines = raw.splitlines()
    headings = [(i, int(m.group(1))) for i, line in enumerate(lines)
                if (m := SLIDE_HEADING.match(line))]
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
            body = "\n".join(lines[start + 1:end]).strip()
            if any(is_narration_heading(x) for x in body.splitlines()):
                raise ValueError("Unexpected structural heading within Slide")
            bodies.append(body)
    else:
        if any(is_narration_heading(x) for x in lines):
            raise ValueError("Unsupported structural heading; use consecutive numbered Slides")
        bodies = [raw.strip()]
    if any(not TAG_RE.sub("", body).strip() for body in bodies):
        raise ValueError("Empty narration segment")
    segments = [build_slide_segment(i, body) for i, body in enumerate(bodies, 1)]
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


def batch(source, output, language="auto"):
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.exists() or (source.is_dir() and output.is_relative_to(source)):
        raise ValueError("Choose an existing input and an output outside the input folder")
    if source.is_file():
        files = [source] if source.suffix.lower() in (".txt", ".md") else []
    else:
        files = sorted(p for p in source.rglob("*") if p.is_file()
                       and p.suffix.lower() in (".txt", ".md"))
    if not files:
        raise ValueError("No TXT/MD narration files found")
    from fish_tts import MODEL as engine_model
    if engine_model != MODEL:
        raise RuntimeError("Refusing non-free Fish model")
    voice = os.environ.get("FISH_AUDIO_REFERENCE_ID", "").strip()
    if not voice or not os.environ.get("FISH_AUDIO_API_KEY", "").strip():
        raise RuntimeError("Fish API key and voice reference ID are required")
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe must be on PATH")
    output.mkdir(parents=True, exist_ok=True)
    with exclusive_file_lock(output / ".fish-batch.lock", wait=False):
        with fish_slot(ROOT):
            for index, file in enumerate(files, 1):
                raw = file.read_bytes()
                source_hash = hashlib.sha256(raw).hexdigest()
                manifest = prepare_manifest(raw.decode("utf-8-sig"), source_hash, language)
                relative = file.relative_to(source).as_posix() if source.is_dir() else file.name
                identity = hashlib.sha256(json.dumps(
                    [relative, source_hash, voice, MODEL, manifest["language"]],
                    ensure_ascii=False).encode("utf-8")).hexdigest()[:20]
                stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", file.stem).strip(" .")[:48] or "narration"
                job = output / (stem + "-" + identity)
                job.mkdir(exist_ok=True)
                original = job / "original_narration.txt"
                if original.exists() and digest(original) != source_hash:
                    raise RuntimeError("Existing source has changed; refusing overwrite")
                if not original.exists():
                    original.write_bytes(raw)
                manifest_path = job / "manifest.json"
                if manifest_path.exists():
                    if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
                        raise RuntimeError("Manifest changed; reconcile before resuming")
                else:
                    write_json(manifest_path, manifest, compact=True)
                checked = json.loads(run_checked("validate_manifest.py", manifest_path, capture=True).stdout)
                if checked.get("ok") is not True:
                    raise RuntimeError("Manifest failed validation")
                checked["manifest_sha256"] = digest(manifest_path)
                write_json(job / "manifest-validation.json", checked)
                print(f"[{index}/{len(files)}] {relative}", flush=True)
                run_checked("fish_tts.py", manifest_path, "--out", job / "tts", "--resume")
                print(f"Saved: {job}", flush=True)


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import threading
    import queue
    window = tk.Tk()
    window.title("Fish Audio Only")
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
        filedialog.askopenfilename(filetypes=[("Narration", "*.txt *.md")]) or fields["Input"].get()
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
