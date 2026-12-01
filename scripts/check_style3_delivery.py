"""Offline producer QA for one finished Style 3 ZIP. Run from a source checkout."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from extract_input_zip import extract
from pipeline.contract import load_input
from pipeline.io import Blocked, digest
from pipeline.slideshow import MEDIA_NAME


ROOT = Path(__file__).resolve().parents[1]
# The last nonempty line may contain a sentence followed by one or more hashtags.
FINAL_HASHTAG = re.compile(r"(?:^|\s)#[^\W_][\w]*\s*$")


def check_photos(directory, scenes):
    pages = set()
    hashes = set()
    for path in sorted(directory.iterdir()):
        match = MEDIA_NAME.fullmatch(path.name)
        if not path.is_file() or not match or path.suffix.lower() == ".mp4":
            raise ValueError(f"Keep only approved numbered photos in the reference directory: {path.name}")
        page = int(match.group(1))
        if page in pages or not 1 <= page <= len(scenes):
            raise ValueError(f"Duplicate or out-of-range approved Slide: {page}")
        scene = scenes[page - 1]
        photo_hash = digest(path)
        if scene["media_type"] != "image" or scene["sha256"] != photo_hash:
            raise ValueError(f"Slide {page}: final media differs from the approved photo")
        if photo_hash in hashes:
            raise ValueError(f"Slide {page}: the same photo was used twice")
        with Image.open(path) as photo:
            width, height = ImageOps.exif_transpose(photo).size
        # A native 16:9 crop can reach 1920x1080 only if both bounds fit.
        if width < 1920 or height < 1080:
            raise ValueError(f"Slide {page}: insufficient pixels for an HD crop ({width}x{height})")
        pages.add(page)
        hashes.add(photo_hash)

    minimum = (3 * len(scenes) + 4) // 5
    if len(pages) < minimum:
        raise ValueError(f"Approved photos cover {len(pages)}/{len(scenes)} Slides; need {minimum}")
    return sorted(pages)


def check_delivery(source, approved_photos=None, require_precomputed_tts=False):
    with TemporaryDirectory(prefix="style3-delivery-") as temp:
        folder = extract(Path(source), Path(temp))
        job = Path(temp) / "job"
        inputs = load_input(folder, ROOT, job, visual_theme="style3")
        scenes = inputs["scenes"]
        result = {"ok": True, "slides": len(scenes)}
        if approved_photos is not None:
            result["approved_photo_slides"] = check_photos(Path(approved_photos), scenes)
            cover = Path(inputs["thumbnail"]["path"])
            if not cover.resolve().is_relative_to(folder.resolve()) or inputs["thumbnail"]["sha256"] in {
                scene["sha256"] for scene in scenes
            }:
                raise ValueError("Include a separate thumbnail in the ZIP")
            description = inputs["provided_metadata"]["long"]["description"].strip()
            if not FINAL_HASHTAG.search(description):
                raise ValueError("End the description with relevant hashtags")
            if not re.sub(r"(?:^|\s)#[\w]+", "", description).strip():
                raise ValueError("Include a written description before the hashtags")

        if require_precomputed_tts or (Path(inputs["narration"]).parent / "tts").exists():
            from pipeline.stages import import_precomputed_tts
            with redirect_stdout(sys.stderr):
                imported = import_precomputed_tts({"job": job, "input": inputs})
            if not imported:
                raise ValueError("Expected precomputed TTS beside the narration; no audio imported")
            result["precomputed_tts_imported"] = True
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--approved-photos", type=Path, help="External directory of accepted final numbered photo files")
    parser.add_argument("--require-precomputed-tts", action="store_true", help="Required whenever the original input was pre-voiced")
    args = parser.parse_args()
    if args.approved_photos is None and not args.require_precomputed_tts:
        parser.error("select --approved-photos and/or --require-precomputed-tts")
    try:
        result = check_delivery(args.zip, args.approved_photos, args.require_precomputed_tts)
    except Exception as exc:
        detail = exc.data if isinstance(exc, Blocked) else str(exc)
        print(json.dumps({"ok": False, "error": detail}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
