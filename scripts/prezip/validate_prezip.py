#!/usr/bin/env python3
"""Deterministic structural validation for Finance Long pre-ZIP artifacts.

Semantic numeric truth and visual layout correctness are model-reviewed and recorded in
qa_report.json. This script verifies that the review was completed and enforces the
machine-checkable contract: immutable narration, scene counts/order, image shape,
thumbnail size, card schema/line limits/font choices, renderer-fit estimate, and metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Iterable

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

ALLOWED_FONT_SIZES = {38, 36, 34, 32, 30, 28, 26, 24}
ALLOWED_CARD_KEYS = {"text", "fontSize", "emphasis_terms", "count_up"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
CARD_WIDTH = 684
CARD_HEIGHT = 148
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
FISH_TAG_RE = re.compile(r"\[(?:confident|curious|doubtful|excited|worried|emphasis)\]", re.I)
NUMBER_TOKEN_RE = re.compile(
    r"[+-]?\d[\d,]*(?:\.\d+)?(?:[%％]|bps|bp|万|亿|兆|倍|财年|年|美元|人民币|元)?",
    re.I,
)
HASHTAG_RE = re.compile(r"#[^\s#]+")
CLEAN_RE = re.compile(r"^clean_scene_(\d{3})\.(?:png|jpe?g|webp)$", re.I)

QA_FIELDS = (
    "original_narration_unchanged",
    "numeric_truth",
    "clean_images_visual_qa",
    "thumbnail_visual_qa",
    "cards_text_fit_visual_qa",
    "metadata_qa",
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path, errors: list[str]) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"missing required file: {path.name}")
    except (OSError, ValueError) as exc:
        errors.append(f"invalid JSON {path.name}: {exc}")
    return None


def image_size(path: Path, errors: list[str]) -> tuple[int, int] | None:
    if Image is None:
        errors.append("Pillow is required for image validation; run pip install -r requirements.txt")
        return None
    try:
        with Image.open(path) as image:
            size = image.size
            image.verify()
        return int(size[0]), int(size[1])
    except (OSError, ValueError) as exc:
        errors.append(f"unreadable image {path.name}: {exc}")
        return None


def check_16_9(path: Path, errors: list[str]) -> None:
    size = image_size(path, errors)
    if not size:
        return
    width, height = size
    if width <= 0 or height <= 0:
        errors.append(f"invalid image dimensions: {path.name} = {width}x{height}")
        return
    target = 16 / 9
    relative_error = abs((width / height) / target - 1)
    if relative_error > 0.02:
        errors.append(f"image is not 16:9 within 2% tolerance: {path.name} = {width}x{height}")


def weighted_text_units(text: str) -> float:
    total = 0.0
    for char in text:
        if char.isspace():
            total += 0.35
        elif ord(char) <= 0x7F:
            total += 0.58
        else:
            total += 1.0
    return total


def ranges_for(pattern: re.Pattern[str], text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in pattern.finditer(text)]


def styled_line_units(line: str, emphasis_terms: Iterable[str]) -> float:
    number_ranges = ranges_for(NUMBER_TOKEN_RE, line)
    emphasis_ranges: list[tuple[int, int]] = []
    for term in emphasis_terms:
        start = 0
        while True:
            index = line.find(term, start)
            if index < 0:
                break
            emphasis_ranges.append((index, index + len(term)))
            start = index + len(term)

    def multiplier(index: int) -> float:
        if any(start <= index < end for start, end in number_ranges):
            return 1.28
        if any(start <= index < end for start, end in emphasis_ranges):
            return 1.18
        return 1.0

    units = 0.0
    for index, char in enumerate(line):
        units += weighted_text_units(char) * multiplier(index)
    return units


def renderer_fit_at_requested_size(text: str, font_size: int, emphasis_terms: list[str]) -> tuple[bool, str]:
    lines = text.split("\n")
    padding_x = max(36, round(font_size * 0.46))
    padding_y = max(22, round(font_size * 0.32))
    content_width = max(1, CARD_WIDTH - padding_x * 2)
    content_height = max(1, CARD_HEIGHT - padding_y * 2)
    max_width = max(styled_line_units(line, emphasis_terms) * font_size * 1.02 for line in lines)
    line_height = font_size * 1.44
    needed_height = len(lines) * line_height + max(0, len(lines) - 1) * max(6, font_size * 0.10)
    if max_width > content_width:
        return False, f"estimated width {max_width:.1f}>{content_width}"
    if needed_height > content_height:
        return False, f"estimated height {needed_height:.1f}>{content_height}"
    return True, "ok"


def validate(workdir: Path) -> list[str]:
    errors: list[str] = []
    workdir = workdir.resolve()

    narration = workdir / "original_narration.txt"
    lock_path = workdir / "source_lock.json"
    cards_path = workdir / "visual_cards.json"
    title_path = workdir / "long_title.txt"
    description_path = workdir / "long_description.txt"
    qa_path = workdir / "qa_report.json"

    if not narration.is_file():
        errors.append("missing required file: original_narration.txt")

    lock = load_json(lock_path, errors)
    slide_count = 0
    if isinstance(lock, dict):
        if lock.get("schema_version") != 1:
            errors.append("source_lock.json schema_version must be 1")
        if narration.is_file():
            if lock.get("sha256") != sha256(narration):
                errors.append("original_narration.txt hash differs from source_lock.json")
            if lock.get("byte_length") != narration.stat().st_size:
                errors.append("original_narration.txt byte length differs from source_lock.json")
        slide_count = lock.get("slide_count") if isinstance(lock.get("slide_count"), int) else 0
        slides = lock.get("slides")
        if slide_count <= 0 or not isinstance(slides, list) or len(slides) != slide_count:
            errors.append("source_lock.json has invalid slide_count/slides")
        elif [item.get("id") for item in slides if isinstance(item, dict)] != [
            f"scene-{index:03d}" for index in range(1, slide_count + 1)
        ]:
            errors.append("source_lock.json scene IDs are not contiguous")

    clean_candidates: list[tuple[int, Path]] = []
    if workdir.is_dir():
        for path in workdir.iterdir():
            if not path.is_file():
                continue
            match = CLEAN_RE.match(path.name)
            if match:
                clean_candidates.append((int(match.group(1)), path))
    clean_candidates.sort(key=lambda item: item[0])
    clean_numbers = [number for number, _ in clean_candidates]
    expected_numbers = list(range(1, slide_count + 1)) if slide_count else []
    if clean_numbers != expected_numbers:
        errors.append(f"Clean image numbering/count mismatch: got {clean_numbers}, expected {expected_numbers}")
    for _, path in clean_candidates:
        check_16_9(path, errors)

    thumbnails = [
        path for path in workdir.iterdir()
        if path.is_file() and path.stem.casefold() == "thumbnail" and path.suffix.casefold() in IMAGE_EXTENSIONS
    ] if workdir.is_dir() else []
    if len(thumbnails) != 1:
        errors.append(f"need exactly one thumbnail image, found {len(thumbnails)}")
    else:
        thumbnail = thumbnails[0]
        check_16_9(thumbnail, errors)
        if thumbnail.stat().st_size >= MAX_THUMBNAIL_BYTES:
            errors.append(f"thumbnail must be smaller than 2MB: {thumbnail.stat().st_size} bytes")

    cards = load_json(cards_path, errors)
    if isinstance(cards, dict):
        if cards.get("schema_version") != 1:
            errors.append("visual_cards.json schema_version must be 1")
        scenes = cards.get("scenes")
        if not isinstance(scenes, list):
            errors.append("visual_cards.json scenes must be an array")
        else:
            if slide_count and len(scenes) != slide_count:
                errors.append(f"visual_cards scene count {len(scenes)} != narration slide count {slide_count}")
            for scene_index, scene in enumerate(scenes, start=1):
                prefix = f"scene-{scene_index:03d}"
                if not isinstance(scene, dict):
                    errors.append(f"{prefix}: scene must be an object")
                    continue
                if set(scene.keys()) != {"id", "cards"}:
                    errors.append(f"{prefix}: scene keys must be exactly id,cards")
                if scene.get("id") != prefix:
                    errors.append(f"{prefix}: wrong scene id {scene.get('id')!r}")
                scene_cards = scene.get("cards")
                if not isinstance(scene_cards, list) or len(scene_cards) != 4:
                    errors.append(f"{prefix}: must contain exactly 4 cards")
                    continue
                for card_index, card in enumerate(scene_cards, start=1):
                    label = f"{prefix}/card-{card_index}"
                    if not isinstance(card, dict):
                        errors.append(f"{label}: card must be an object")
                        continue
                    if set(card.keys()) != ALLOWED_CARD_KEYS:
                        errors.append(f"{label}: keys must be exactly {sorted(ALLOWED_CARD_KEYS)}")
                        continue
                    text = card.get("text")
                    font_size = card.get("fontSize")
                    emphasis = card.get("emphasis_terms")
                    count_up = card.get("count_up")
                    if not isinstance(text, str) or not text.strip():
                        errors.append(f"{label}: text must be nonempty")
                        continue
                    if "\r" in text:
                        errors.append(f"{label}: text must use only \\n for explicit line breaks")
                    lines = text.split("\n")
                    if len(lines) not in {1, 2} or any(not line.strip() for line in lines):
                        errors.append(f"{label}: text must be exactly 1 or 2 nonempty lines")
                    if FISH_TAG_RE.search(text):
                        errors.append(f"{label}: Fish Audio tag leaked into card text")
                    if font_size not in ALLOWED_FONT_SIZES:
                        errors.append(f"{label}: fontSize must be one of {sorted(ALLOWED_FONT_SIZES, reverse=True)}")
                    if not isinstance(emphasis, list) or any(not isinstance(term, str) or not term for term in emphasis):
                        errors.append(f"{label}: emphasis_terms must be an array of nonempty strings")
                        emphasis = []
                    else:
                        for term in emphasis:
                            if term not in text:
                                errors.append(f"{label}: emphasis term is not an exact substring: {term!r}")
                    if not isinstance(count_up, bool):
                        errors.append(f"{label}: count_up must be boolean")
                    elif count_up and not NUMBER_TOKEN_RE.search(text):
                        errors.append(f"{label}: count_up=true requires a numeric token")
                    if isinstance(font_size, int) and font_size in ALLOWED_FONT_SIZES and isinstance(emphasis, list):
                        fits, reason = renderer_fit_at_requested_size(text, font_size, emphasis)
                        if not fits:
                            errors.append(f"{label}: requested fontSize does not fit renderer estimate ({reason}); lower allowed font or compress copy")

    for path, label in ((title_path, "long_title.txt"), (description_path, "long_description.txt")):
        if not path.is_file():
            errors.append(f"missing required file: {label}")
        else:
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                errors.append(f"{label} must be nonempty")
            if FISH_TAG_RE.search(text):
                errors.append(f"{label} contains Fish Audio emotion tags")
    if description_path.is_file():
        description = description_path.read_text(encoding="utf-8")
        hashtags = HASHTAG_RE.findall(description)
        if len(hashtags) < 8:
            errors.append(f"long_description.txt requires at least 8 hashtags; found {len(hashtags)}")

    qa = load_json(qa_path, errors)
    if isinstance(qa, dict):
        if qa.get("schema_version") != 1:
            errors.append("qa_report.json schema_version must be 1")
        for field in QA_FIELDS:
            if qa.get(field) != "passed":
                errors.append(f"qa_report.json requires {field}=passed")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir", nargs="?", default="work/prezip")
    args = parser.parse_args()
    workdir = Path(args.workdir).expanduser()
    errors = validate(workdir)
    if errors:
        print("PREZIP_VALIDATION_FAILED", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 2
    print("PREZIP_VALIDATION_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
