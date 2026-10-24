"""Style 4 math board: explicit Fish beats drive cumulative pre-rendered PNG overlays.

Math layout is authored in the ZIP, not invented after Fish synthesis.
All beat timestamps come exclusively from final-timing.json.
"""
import json
from pathlib import Path
import re
import shutil

from PIL import Image

from .io import Blocked, digest, object_digest, read_json, write_json, script

_SIZE = (1920, 1080)
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")


def _asset(folder, name):
    if (not isinstance(name, str) or not name or "\\" in name or ":" in name
            or Path(name).is_absolute() or ".." in Path(name).parts):
        raise Blocked("MATH_ASSET_PATH", "Math assets must be relative ZIP paths.")
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise Blocked("MATH_ASSET_MISSING", "Missing math asset: " + name)
    return path


def _png(path, *, alpha=True):
    if path.suffix.lower() != ".png":
        raise Blocked("MATH_ASSET_TYPE", "Math board assets must be PNG images.")
    try:
        with Image.open(path) as image:
            if image.size != _SIZE:
                raise ValueError("Expected 1920x1080")
            if alpha and image.mode != "RGBA":
                raise ValueError("Math layers need an RGBA transparency channel")
            image.verify()
    except (OSError, ValueError, SyntaxError) as exc:
        raise Blocked("MATH_ASSET_INVALID", "Invalid math board layer: " + path.name) from exc


def load_math_input(folder, root, validation_dir):
    folder = Path(folder).resolve()
    job = Path(validation_dir).resolve()
    job.mkdir(parents=True, exist_ok=True)

    narration = _asset(folder, "original_narration.txt")
    manifest_source = _asset(folder, "fish_manifest.json")
    # New authored Remotion math scripts take priority over legacy PNG layers.
    if (folder / "math_script.json").is_file():
        from .math_script import load_math_script_input
        return load_math_script_input(folder, root, validation_dir)
    visuals_source = _asset(folder, "math_visuals.json")
    try:
        lines = narration.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeError as exc:
        raise Blocked("MATH_NARRATION", "Narration must be UTF-8.") from exc
    title_index = next((i for i, line in enumerate(lines) if line.strip()), None)
    if title_index is None:
        raise Blocked("MATH_NARRATION", "Narration is empty.")
    title = lines[title_index].strip().lstrip("#").strip()
    if not title or len(title) > 100:
        raise Blocked("MATH_TITLE", "Math title must be between 1 and 100 characters.")
    source_body = "\n".join(lines[title_index + 1:])
    if not source_body.strip():
        raise Blocked("MATH_NARRATION", "Narration body is empty.")

    manifest = read_json(manifest_source)
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 2
            or manifest.get("mode") != "math_board"
            or manifest.get("source_sha256") != digest(narration)
            or manifest.get("source_body_text") != source_body
            or manifest.get("closing_appended") is not False
            or manifest.get("language", "en") not in ("en", "zh")):
        raise Blocked("MATH_MANIFEST", "Math Fish manifest does not match the frozen narration.")
    beats = manifest.get("segments")
    if not isinstance(beats, list) or not 1 <= len(beats) <= 150:
        raise Blocked("MATH_BEATS", "Math narration requires 1-150 Fish beats.")
    ids = []
    for i, beat in enumerate(beats, 1):
        scene_id = f"scene-{i:03d}"
        if (not isinstance(beat, dict) or not isinstance(beat.get("id"), str)
                or not _ID.fullmatch(beat["id"]) or beat.get("scene_id") != scene_id
                or not isinstance(beat.get("display_text"), str)
                or not isinstance(beat.get("tts_text"), str)
                or not isinstance(beat.get("tts_replacements"), list)):
            raise Blocked("MATH_BEATS", "Fish beat IDs and scene order must be exact.")
        ids.append(beat["id"])
    if len(set(ids)) != len(ids):
        raise Blocked("MATH_BEATS", "Duplicate Fish beat IDs are not allowed.")

    visuals = read_json(visuals_source)
    if (not isinstance(visuals, dict) or visuals.get("schema_version") != 1
            or not isinstance(visuals.get("beats"), list)
            or len(visuals["beats"]) != len(beats)):
        raise Blocked("MATH_VISUALS", "Every Fish beat requires exactly one math overlay.")
    question = _asset(folder, visuals.get("question"))
    _png(question)
    previous_page = 1
    overlay_paths = set()
    scenes = []
    for index, (source, visual) in enumerate(zip(beats, visuals["beats"]), 1):
        if (not isinstance(visual, dict) or visual.get("segment_id") != source["id"]
                or type(visual.get("page")) is not int):
            raise Blocked("MATH_VISUALS", "Math visuals must match Fish segment IDs in order.")
        page = visual["page"]
        if page < 1 or page > 100 or (index == 1 and page != 1) or page not in (previous_page, previous_page + 1):
            raise Blocked("MATH_PAGE", "Pages must start at 1 and advance at most one page per beat.")
        previous_page = page
        overlay = _asset(folder, visual.get("overlay"))
        _png(overlay)
        if overlay in overlay_paths or overlay == question:
            raise Blocked("MATH_VISUALS", "Overlays must be distinct from one another and the question.")
        overlay_paths.add(overlay)
        scenes.append({"id": source["scene_id"], "page": page,
                       "path": str(overlay), "sha256": digest(overlay)})

    thumbnail_candidates = [p for p in folder.iterdir()
                            if p.name.casefold() in ("thumbnail.png", "thumbnail.jpg", "thumbnail.jpeg")]
    if len(thumbnail_candidates) > 1:
        raise Blocked("MATH_THUMBNAIL", "Provide no more than one thumbnail.")
    if thumbnail_candidates:
        thumbnail = thumbnail_candidates[0]
        try:
            with Image.open(thumbnail) as img:
                if img.width < 80 or img.height < 80:
                    raise ValueError("Thumbnail too small")
                img.verify()
        except (OSError, ValueError, SyntaxError) as exc:
            raise Blocked("MATH_THUMBNAIL", "Invalid thumbnail.") from exc
    else:
        thumbnail = job / "generated-math-thumbnail.jpg"
        with Image.open(question) as src:
            backdrop = Image.new("RGB", _SIZE, (16, 24, 39))
            backdrop.paste(src.convert("RGBA"), mask=src.getchannel("A"))
            backdrop.resize((1280, 720)).save(thumbnail, format="JPEG", quality=90)
    if thumbnail.stat().st_size > 50_000_000:
        raise Blocked("MATH_THUMBNAIL", "Thumbnail is larger than 50 MB.")

    metadata_source = folder / "metadata.json"
    if metadata_source.is_file():
        raw = read_json(metadata_source)
        info = raw.get("long") if isinstance(raw, dict) else None
        if (not isinstance(info, dict) or not isinstance(info.get("title"), str)
                or not isinstance(info.get("description"), str)
                or not 1 <= len(info["title"]) <= 100 or len(info["description"]) > 5000):
            raise Blocked("MATH_METADATA", "Invalid YouTube title/description.")
        meta = {"long": {"title": info["title"], "description": info["description"]}}
    else:
        meta = {"long": {"title": title, "description": title}}

    validated_manifest = job / "manifest.json"
    shutil.copyfile(manifest_source, validated_manifest)
    try:
        result = json.loads(script(Path(root), "validate_manifest.py", validated_manifest))
    except Blocked as exc:
        raise Blocked("MATH_MANIFEST", "Fish segmentation does not reproduce the narration.", detail=exc.data) from exc
    if result.get("ok") is not True:
        raise Blocked("MATH_MANIFEST", "Fish manifest validation failed.")
    result["manifest_sha256"] = digest(validated_manifest)
    write_json(job / "manifest-validation.json", result)

    files = [narration, manifest_source, visuals_source, question, thumbnail,
             *overlay_paths]
    if metadata_source.is_file():
        files.append(metadata_source)
    identities = {str(p): digest(p) for p in files}
    identities[str(validated_manifest)] = digest(validated_manifest)
    payload = {
        "mode": "math_board",
        "narration": str(narration), "narration_sha256": digest(narration),
        "fish_manifest": {"path": str(validated_manifest), "sha256": digest(validated_manifest)},
        "math_question": {"path": str(question), "sha256": digest(question)},
        "scenes": scenes,
        "thumbnail": {"path": str(thumbnail), "sha256": digest(thumbnail)},
        "provided_metadata": meta, "identities": identities,
    }
    payload["input_fingerprint"] = object_digest(payload)
    payload["job_id"] = payload["input_fingerprint"][:20]
    return payload
