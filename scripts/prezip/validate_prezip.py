#!/usr/bin/env python3
"""Validate machine-checkable Finance Long pre-ZIP requirements."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

try:
    from PIL import Image
except ImportError:  # Pillow is used only for inspection/compression, never visual generation.
    Image = None

ALLOWED_FONT_SIZES = {38, 36, 34, 32, 30, 28, 26, 24}
ALLOWED_CARD_KEYS = {"text", "fontSize", "emphasis_terms", "count_up"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
CARD_WIDTH, CARD_HEIGHT = 684, 148
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
FISH_TAG_RE = re.compile(r"\[(?:confident|curious|doubtful|excited|worried|emphasis)\]", re.I)
NUMBER_TOKEN_RE = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?(?:[%％]|bps|bp|万|亿|兆|倍|财年|年|美元|人民币|元)?", re.I)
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


def load_json(path: Path, errors: list[str]):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"missing required file: {path.name}")
    except (OSError, ValueError) as exc:
        errors.append(f"invalid JSON {path.name}: {exc}")
    return None


def check_16_9(path: Path, errors: list[str]) -> None:
    if Image is None:
        errors.append("Pillow is required for image inspection (install Pillow); it is not used to generate visuals")
        return
    try:
        with Image.open(path) as image:
            width, height = image.size
            image.verify()
    except (OSError, ValueError) as exc:
        errors.append(f"unreadable image {path.name}: {exc}")
        return
    if width <= 0 or height <= 0 or abs((width / height) / (16 / 9) - 1) > 0.02:
        errors.append(f"image is not 16:9 within 2% tolerance: {path.name} = {width}x{height}")


def weighted_units(text: str) -> float:
    total = 0.0
    for char in text:
        total += 0.35 if char.isspace() else 0.58 if ord(char) <= 0x7F else 1.0
    return total


def styled_units(line: str, emphasis: list[str]) -> float:
    number_ranges = [(m.start(), m.end()) for m in NUMBER_TOKEN_RE.finditer(line)]
    emphasis_ranges: list[tuple[int, int]] = []
    for term in emphasis:
        start = 0
        while True:
            pos = line.find(term, start)
            if pos < 0:
                break
            emphasis_ranges.append((pos, pos + len(term)))
            start = pos + len(term)

    total = 0.0
    for index, char in enumerate(line):
        if any(a <= index < b for a, b in number_ranges):
            scale = 1.28
        elif any(a <= index < b for a, b in emphasis_ranges):
            scale = 1.18
        else:
            scale = 1.0
        total += weighted_units(char) * scale
    return total


def renderer_fit(text: str, font_size: int, emphasis: list[str]) -> tuple[bool, str]:
    lines = text.split("\n")
    padding_x = max(36, round(font_size * 0.46))
    padding_y = max(22, round(font_size * 0.32))
    available_width = CARD_WIDTH - padding_x * 2
    available_height = CARD_HEIGHT - padding_y * 2
    required_width = max(styled_units(line, emphasis) * font_size * 1.02 for line in lines)
    required_height = len(lines) * font_size * 1.44 + max(0, len(lines) - 1) * max(6, font_size * 0.10)
    if required_width > available_width:
        return False, f"width {required_width:.1f}>{available_width}"
    if required_height > available_height:
        return False, f"height {required_height:.1f}>{available_height}"
    return True, "ok"


def validate(workdir: Path) -> list[str]:
    errors: list[str] = []
    workdir = workdir.resolve()
    narration = workdir / "original_narration.txt"
    lock = load_json(workdir / "source_lock.json", errors)

    if not narration.is_file():
        errors.append("missing required file: original_narration.txt")

    slide_count = 0
    if isinstance(lock, dict):
        if lock.get("schema_version") != 1:
            errors.append("source_lock.json schema_version must be 1")
        if narration.is_file():
            if lock.get("sha256") != sha256(narration):
                errors.append("original_narration.txt changed after freeze")
            if lock.get("byte_length") != narration.stat().st_size:
                errors.append("original_narration.txt byte length changed after freeze")
        slide_count = lock.get("slide_count") if isinstance(lock.get("slide_count"), int) else 0
        slides = lock.get("slides")
        expected_ids = [f"scene-{i:03d}" for i in range(1, slide_count + 1)]
        actual_ids = [item.get("id") for item in slides] if isinstance(slides, list) and all(isinstance(item, dict) for item in slides) else []
        if slide_count <= 0 or actual_ids != expected_ids:
            errors.append("source_lock.json has invalid/ non-contiguous scenes")

    clean: list[tuple[int, Path]] = []
    if workdir.is_dir():
        for path in workdir.iterdir():
            match = CLEAN_RE.match(path.name) if path.is_file() else None
            if match:
                clean.append((int(match.group(1)), path))
    clean.sort(key=lambda item: item[0])
    got = [number for number, _ in clean]
    expected = list(range(1, slide_count + 1)) if slide_count else []
    if got != expected:
        errors.append(f"Clean image numbering/count mismatch: got {got}, expected {expected}")
    for _, path in clean:
        check_16_9(path, errors)

    thumbnails = [
        path for path in workdir.iterdir()
        if path.is_file() and path.stem.casefold() == "thumbnail" and path.suffix.casefold() in IMAGE_EXTENSIONS
    ] if workdir.is_dir() else []
    if len(thumbnails) != 1:
        errors.append(f"need exactly one thumbnail image, found {len(thumbnails)}")
    else:
        check_16_9(thumbnails[0], errors)
        if thumbnails[0].stat().st_size >= MAX_THUMBNAIL_BYTES:
            errors.append(f"thumbnail must be smaller than 2MB: {thumbnails[0].stat().st_size} bytes")

    cards = load_json(workdir / "visual_cards.json", errors)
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
                scene_id = f"scene-{scene_index:03d}"
                if not isinstance(scene, dict):
                    errors.append(f"{scene_id}: scene must be an object")
                    continue
                if set(scene) != {"id", "cards"} or scene.get("id") != scene_id:
                    errors.append(f"{scene_id}: scene must contain exact id/cards fields and matching id")
                scene_cards = scene.get("cards")
                if not isinstance(scene_cards, list) or len(scene_cards) != 4:
                    errors.append(f"{scene_id}: must contain exactly 4 cards")
                    continue
                for card_index, card in enumerate(scene_cards, start=1):
                    label = f"{scene_id}/card-{card_index}"
                    if not isinstance(card, dict) or set(card) != ALLOWED_CARD_KEYS:
                        errors.append(f"{label}: fields must be exactly {sorted(ALLOWED_CARD_KEYS)}")
                        continue
                    text = card.get("text")
                    font_size = card.get("fontSize")
                    emphasis = card.get("emphasis_terms")
                    count_up = card.get("count_up")
                    if not isinstance(text, str) or not text.strip():
                        errors.append(f"{label}: text must be nonempty")
                        continue
                    lines = text.split("\n")
                    if "\r" in text or len(lines) not in {1, 2} or any(not line.strip() for line in lines):
                        errors.append(f"{label}: text must use exactly 1 or 2 nonempty lines; two lines use one explicit newline")
                    if FISH_TAG_RE.search(text):
                        errors.append(f"{label}: Fish Audio tag leaked into card text")
                    if font_size not in ALLOWED_FONT_SIZES:
                        errors.append(f"{label}: invalid fontSize {font_size!r}")
                    if not isinstance(emphasis, list) or any(not isinstance(term, str) or not term for term in emphasis):
                        errors.append(f"{label}: emphasis_terms must be nonempty strings or []")
                        emphasis = []
                    else:
                        for term in emphasis:
                            if term not in text:
                                errors.append(f"{label}: emphasis term is not an exact substring: {term!r}")
                    if not isinstance(count_up, bool):
                        errors.append(f"{label}: count_up must be boolean")
                    elif count_up and not NUMBER_TOKEN_RE.search(text):
                        errors.append(f"{label}: count_up=true requires a numeric token")
                    if font_size in ALLOWED_FONT_SIZES and isinstance(emphasis, list):
                        fits, reason = renderer_fit(text, font_size, emphasis)
                        if not fits:
                            errors.append(f"{label}: requested fontSize fails renderer fit estimate ({reason})")

    title_path = workdir / "long_title.txt"
    description_path = workdir / "long_description.txt"
    for path in (title_path, description_path):
        if not path.is_file():
            errors.append(f"missing required file: {path.name}")
            continue
        value = path.read_text(encoding="utf-8").strip()
        if not value:
            errors.append(f"{path.name} must be nonempty")
        if FISH_TAG_RE.search(value):
            errors.append(f"{path.name} contains Fish Audio emotion tags")
    if description_path.is_file() and len(HASHTAG_RE.findall(description_path.read_text(encoding="utf-8"))) < 8:
        errors.append("long_description.txt requires at least 8 hashtags")

    qa = load_json(workdir / "qa_report.json", errors)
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
    errors = validate(Path(args.workdir).expanduser())
    if errors:
        print("PREZIP_VALIDATION_FAILED", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 2
    print("PREZIP_VALIDATION_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
