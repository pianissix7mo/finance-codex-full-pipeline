#!/usr/bin/env python3
"""Validate and create the allowlisted Finance Long pre-ZIP package."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys
import zipfile

from validate_prezip import validate

CLEAN_RE = re.compile(r"^clean_scene_(\d{3})\.(?:png|jpe?g|webp)$", re.I)
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def final_files(workdir: Path) -> list[Path]:
    narration = workdir / "original_narration.txt"
    cards = workdir / "visual_cards.json"
    title = workdir / "long_title.txt"
    description = workdir / "long_description.txt"

    clean: list[tuple[int, Path]] = []
    for path in workdir.iterdir():
        if not path.is_file():
            continue
        match = CLEAN_RE.match(path.name)
        if match:
            clean.append((int(match.group(1)), path))
    clean.sort(key=lambda item: item[0])

    thumbnails = sorted(
        path for path in workdir.iterdir()
        if path.is_file() and path.stem.casefold() == "thumbnail" and path.suffix.casefold() in IMAGE_EXTENSIONS
    )
    if len(thumbnails) != 1:
        raise ValueError(f"expected exactly one thumbnail, found {len(thumbnails)}")

    return [narration, *[path for _, path in clean], thumbnails[0], cards, title, description]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir", nargs="?", default="work/prezip")
    parser.add_argument("output", nargs="?", default="dist/final_package.zip")
    args = parser.parse_args()

    workdir = Path(args.workdir).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()

    errors = validate(workdir)
    if errors:
        print("PREZIP_VALIDATION_FAILED; ZIP NOT CREATED", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 2

    try:
        files = final_files(workdir)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    missing = [str(path) for path in files if not path.is_file()]
    if missing:
        print(f"ERROR: missing allowlisted final files: {missing}", file=sys.stderr)
        return 2

    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    if temp.exists():
        temp.unlink()

    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            # Flat package by design. source_lock.json, qa_report.json, temp/failed versions,
            # Full images and all Short assets are intentionally impossible to include here.
            archive.write(path, arcname=path.name)

    temp.replace(output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
