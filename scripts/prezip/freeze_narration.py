#!/usr/bin/env python3
"""Freeze the approved narration so downstream pre-ZIP work cannot mutate it silently."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

HEADING_RE = re.compile(
    r"^[\s【\[]*(?:Slide|Scene)\s*(\d+)\s*[｜|]\s*(.+?)[】\]]?\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_slides(text: str) -> list[dict[str, object]]:
    slides: list[dict[str, object]] = []
    for match in HEADING_RE.finditer(text):
        number = int(match.group(1))
        title = match.group(2).strip()
        slides.append({"number": number, "title": title})
    if not slides:
        raise ValueError("No Slide/Scene headings found in narration")
    expected = list(range(1, len(slides) + 1))
    actual = [int(item["number"]) for item in slides]
    if actual != expected:
        raise ValueError(f"Slide/Scene numbering must be contiguous from 1; got {actual}")
    return slides


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("narration", help="Path to original_narration.txt")
    parser.add_argument("--lock", help="Optional source_lock.json path")
    args = parser.parse_args()

    narration = Path(args.narration).expanduser().resolve()
    if not narration.is_file():
        print(f"ERROR: narration not found: {narration}", file=sys.stderr)
        return 2
    data = narration.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        print("ERROR: narration must be UTF-8", file=sys.stderr)
        return 2

    try:
        slides = parse_slides(text)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    lock_path = Path(args.lock).expanduser().resolve() if args.lock else narration.parent / "source_lock.json"
    payload = {
        "schema_version": 1,
        "narration_file": narration.name,
        "sha256": sha256_bytes(data),
        "byte_length": len(data),
        "slide_count": len(slides),
        "slides": [
            {"id": f"scene-{index:03d}", "number": item["number"], "title": item["title"]}
            for index, item in enumerate(slides, start=1)
        ],
    }

    if lock_path.exists():
        try:
            current = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"ERROR: cannot read existing lock: {exc}", file=sys.stderr)
            return 2
        if current != payload:
            print("ERROR: source_lock.json exists and does not match narration; narration changed after freeze", file=sys.stderr)
            return 3
        print(lock_path)
        return 0

    lock_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(lock_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
