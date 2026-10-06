#!/usr/bin/env python3
"""Reduce an already-approved Thumbnail below 2MB without resizing or redesigning it."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

try:
    from PIL import Image
except ImportError:  # Pillow is used only for compression, never visual generation.
    Image = None

LIMIT = 2 * 1024 * 1024


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thumbnail")
    args = parser.parse_args()

    source = Path(args.thumbnail).expanduser().resolve()
    if not source.is_file():
        print(f"ERROR: thumbnail not found: {source}", file=sys.stderr)
        return 2
    if source.stat().st_size < LIMIT:
        print(source)
        return 0
    if Image is None:
        print("ERROR: Pillow is required for compression (install Pillow); do not redesign the Thumbnail", file=sys.stderr)
        return 2

    try:
        with Image.open(source) as opened:
            image = opened.copy()
            original_size = opened.size
            original_format = opened.format
    except OSError as exc:
        print(f"ERROR: cannot open thumbnail: {exc}", file=sys.stderr)
        return 2

    # First try format-native optimization. Dimensions and composition remain unchanged.
    native_tmp = source.with_name(source.stem + ".optimized" + source.suffix.lower())
    try:
        save_kwargs = {"optimize": True}
        if (original_format or "").upper() in {"JPEG", "JPG"}:
            save_kwargs.update({"quality": 92, "progressive": True})
        image.save(native_tmp, **save_kwargs)
        if native_tmp.stat().st_size < LIMIT:
            native_tmp.replace(source)
            print(source)
            return 0
    except (OSError, ValueError):
        pass
    finally:
        if native_tmp.exists():
            native_tmp.unlink()

    # If native optimization is insufficient, change compression format only. Never resize/crop.
    target = source.with_name("thumbnail.webp")
    for quality in (95, 92, 90, 88, 85, 82, 80, 76, 72, 68):
        tmp = target.with_name("thumbnail.tmp.webp")
        try:
            image.save(tmp, format="WEBP", quality=quality, method=6)
        except (OSError, ValueError) as exc:
            if tmp.exists():
                tmp.unlink()
            print(f"ERROR: WebP compression unavailable: {exc}", file=sys.stderr)
            return 2
        if tmp.stat().st_size < LIMIT:
            with Image.open(tmp) as check:
                if check.size != original_size:
                    tmp.unlink()
                    print("ERROR: compression unexpectedly changed image dimensions", file=sys.stderr)
                    return 2
            tmp.replace(target)
            if source != target and source.exists():
                source.unlink()
            print(target)
            return 0
        tmp.unlink()

    print("ERROR: thumbnail remains >=2MB without resizing; do not redesign automatically", file=sys.stderr)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
