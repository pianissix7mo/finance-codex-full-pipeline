#!/usr/bin/env python3
"""Import an existing Long-only Finance ZIP into a task-local Codex Pre-ZIP workspace.

The supplied narration and assets are authoritative. Never perform Fish or upload here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MAX_FILES = 500
MAX_BYTES = 2 * 1024 * 1024 * 1024
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
CLEAN_RE = re.compile(r"(?:^|[_ -])(?:clean|background|bg|底板|背景)(?:[_ -]|$)", re.I)
THUMB_RE = re.compile(r"(?:^|[_ -])(?:thumbnail|thumb|cover|封面|缩略图)(?:[_ -]|$)", re.I)
SHORT_RE = re.compile(r"(?:^|[_ -])short(?:[_ -]|\d|$)", re.I)
HOOK_RE = re.compile(r"^\s*(?:【\s*HOOK\s*】|\[\s*HOOK\s*\]|HOOK\s*[:：]?)\s*$", re.I)


def file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_checked(source: Path, root: Path) -> None:
    with zipfile.ZipFile(source) as archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if not (1 <= len(members) <= MAX_FILES):
            raise ValueError("ZIP must contain 1–500 files")
        if sum(item.file_size for item in members) > MAX_BYTES:
            raise ValueError("ZIP exceeds 2 GiB uncompressed safety limit")
        used: set[str] = set()
        for member in archive.infolist():
            name = member.filename.replace("\\", "/")
            path = PurePosixPath(name)
            win = PureWindowsPath(member.filename)
            mode = (member.external_attr >> 16) & 0o170000
            if (path.is_absolute() or win.is_absolute() or ".." in path.parts or
                    "." in path.parts or ":" in name or
                    mode in {stat.S_IFLNK, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK}):
                raise ValueError(f"Unsafe ZIP path/type: {member.filename!r}")
            key = name.rstrip("/").casefold()
            if key in used:
                raise ValueError(f"Duplicate ZIP member: {member.filename!r}")
            used.add(key)
            output = root.joinpath(*path.parts)
            if not output.resolve().is_relative_to(root.resolve()):
                raise ValueError("ZIP path escapes extraction root")
            if member.is_dir():
                output.mkdir(parents=True, exist_ok=True)
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as read, output.open("wb") as write:
                shutil.copyfileobj(read, write, length=1024 * 1024)


def _unique(files: list[Path], label: str, *, required: bool = True) -> Path | None:
    if not files and not required:
        return None
    if len(files) != 1:
        raise ValueError(f"{label}: expected exactly one, got {[str(p) for p in files]}")
    return files[0]


def _metadata(source_files: list[Path], output: Path) -> None:
    meta_files = [p for p in source_files if p.name.casefold() in {"metadata.json", "long_metadata.json"}]
    if len(meta_files) > 1:
        raise ValueError("More than one metadata JSON")
    metadata = {}
    if meta_files:
        raw = json.loads(meta_files[0].read_text(encoding="utf-8"))
        metadata = raw.get("long", raw) if isinstance(raw, dict) else {}
        if not isinstance(metadata, dict):
            raise ValueError("Invalid Long metadata in JSON")
    for kind in ("title", "description"):
        candidates = [p for p in source_files if p.name.casefold() in
                      {f"long_{kind}.txt", f"long_{kind}.md", f"{kind}.txt"}]
        if len(candidates) > 1:
            raise ValueError(f"Conflicting Long {kind} files")
        provided = candidates[0].read_text(encoding="utf-8") if candidates else metadata.get(kind)
        if provided is not None:
            if not isinstance(provided, str) or not provided.strip():
                raise ValueError(f"Invalid Long {kind}")
            (output / f"long_{kind}.txt").write_text(provided, encoding="utf-8")


def import_zip(source: Path, destination_root: Path) -> Path:
    if source.suffix.lower() != ".zip" or not source.is_file():
        raise ValueError("Please provide one existing .zip file")
    identity = file_sha(source)
    dest = destination_root / identity[:20]
    receipt = dest / ".finance-zip-import.json"
    if receipt.is_file():
        data = json.loads(receipt.read_text(encoding="utf-8"))
        if data.get("zip_sha256") != identity:
            raise ValueError("Existing import identity mismatch")
        if not (dest / "original_narration.txt").is_file():
            raise ValueError("Previously imported ZIP is incomplete")
        return dest
    if dest.exists():
        raise ValueError("Incomplete ZIP import exists; inspect before retrying")
    destination_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".finance-import-", dir=destination_root) as tmp:
        scratch = Path(tmp)
        expanded = scratch / "expanded"
        expanded.mkdir()
        extract_checked(source, expanded)
        files = sorted(p for p in expanded.rglob("*") if p.is_file())
        if len(files) > MAX_FILES:
            raise ValueError("Too many files")
        sidecar_names = {"long_title", "long_description", "title", "description", "metadata", "long_metadata", "title_description"}
        texts = [p for p in files if p.suffix.lower() in {".txt", ".md"} and
                 p.stem.casefold() not in sidecar_names and
                 p.name.casefold() != "readme.md" and not SHORT_RE.search(p.stem)]
        known = [p for p in texts if p.stem.casefold() in
                 {"original_narration", "final_narration", "narration", "script", "口播稿", "最终口播稿"}]
        narration = _unique(known or texts, "authoritative narration")
        content = narration.read_bytes().decode("utf-8")
        leading = content.splitlines()
        if any(HOOK_RE.fullmatch(x) for x in leading[:3]) or any(p.name.casefold() == "hook.mp4" for p in files):
            raise ValueError("HOOK_PAIR_UNSUPPORTED: current Codex Long pipeline lacks paired HOOK video/audio timing. Keep source unchanged; do not silently drop hook.mp4.")
        images = [p for p in files if p.suffix.lower() in IMAGE_EXTS and
                  not SHORT_RE.search(p.stem)]
        cover = _unique([p for p in images if THUMB_RE.search(p.stem)], "thumbnail")
        clean = [p for p in images if CLEAN_RE.search(p.stem) and p != cover]
        indexed: dict[int, Path] = {}
        for image in clean:
            numbers = re.findall(r"\d+", image.stem)
            if not numbers:
                raise ValueError(f"Clean image missing Scene number: {image.name}")
            index = int(numbers[0])
            if index in indexed:
                raise ValueError(f"Duplicate Clean Scene {index}")
            indexed[index] = image
        if not indexed or sorted(indexed) != list(range(1, len(indexed) + 1)):
            raise ValueError("Clean images must be numbered sequentially from 1")
        output = scratch / "prezip"
        output.mkdir()
        shutil.copy2(narration, output / "original_narration.txt")
        shutil.copy2(cover, output / ("thumbnail" + cover.suffix.lower()))
        for number, image in sorted(indexed.items()):
            shutil.copy2(image, output / f"clean_scene_{number:03d}{image.suffix.lower()}")
        cards = _unique([p for p in files if p.name.casefold() == "visual_cards.json"], "visual_cards.json")
        shutil.copy2(cards, output / "visual_cards.json")
        _metadata(files, output)
        # These are model-produced checks. Copy only if supplied; missing items remain
        # visible handoffs to the existing pipeline, never fabricated passing QA.
        for optional_name in ("fish_manifest.json", "qa_report.json"):
            matched = [p for p in files if p.name.casefold() == optional_name]
            optional = _unique(matched, optional_name, required=False)
            if optional:
                shutil.copy2(optional, output / optional_name)
        receipt_data = {
            "zip_sha256": identity, "narration_sha256": file_sha(output / "original_narration.txt"),
            "clean_scenes": len(indexed), "source_zip_filename": source.name,
            "requires_model_artifacts": [n for n in ("fish_manifest.json", "qa_report.json") if not (output / n).exists()],
        }
        (output / ".finance-zip-import.json").write_text(json.dumps(receipt_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        output.replace(dest)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip_path", help="Uploaded Finance Long-only ZIP")
    parser.add_argument("--output-root", default=str(ROOT / "work/prezip_imports"))
    args = parser.parse_args()
    dest = import_zip(Path(args.zip_path).expanduser().resolve(), Path(args.output_root).expanduser().resolve())
    print(dest)
    print("Run: python scripts/run_long_pipeline.py --execute --prezip " + str(dest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
