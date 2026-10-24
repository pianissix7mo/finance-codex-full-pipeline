"""Style 4 v2 ZIP validator: author beats once, render math with KaTeX + SVG.

No PNG overlays and no generated illustrations. Each Fish segment is exactly one
math beat. Only the final Fish timing decides when its actions become visible.
"""
import json
import math
import re
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from .io import Blocked, digest, object_digest, read_json, write_json, script
from .math_board import _asset

_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_PATH = re.compile(r"^[0-9eE.,+\-\sMLHVCSQTAZmlhvcsqtaz]+$")
_ACTIONS = {"add_text", "add_latex", "add_svg", "highlight", "replace", "new_page"}
_GEOMETRIES = {"line", "point", "circle", "rect", "polyline", "polygon", "path", "text"}
_LIMIT = 10000


def _bounded(value, name, low=-_LIMIT, high=_LIMIT):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise Blocked("MATH_SCRIPT_GEOMETRY", "Invalid numeric coordinate: " + name)


def validate_math_script(raw, segment_ids):
    """Return normalized, JSON-safe board script; reject actions before Fish API calls."""
    if not isinstance(raw, dict) or raw.get("schema_version") != 2 or raw.get("mode") != "math_board_v2":
        raise Blocked("MATH_SCRIPT_SCHEMA", "math_script.json requires schema_version=2 and mode=math_board_v2.")
    layout = raw.get("layout", {})
    if not isinstance(layout, dict):
        raise Blocked("MATH_LAYOUT", "layout must be an object.")
    title_height = layout.get("title_height", 150)
    left = layout.get("left_ratio", 0.62)
    right = layout.get("right_ratio", 0.38)
    _bounded(title_height, "title_height", 110, 260)
    _bounded(left, "left_ratio", 0.5, 0.85)
    _bounded(right, "right_ratio", 0.15, 0.5)
    if abs(left + right - 1) > 0.00001 or layout.get("hide_right_if_empty", True) is not True:
        raise Blocked("MATH_LAYOUT", "Left/right ratios must sum to 1; empty graphs must be hidden.")

    # Optional read-only opening page. No Fish segment: it is real silent screen time.
    intro = raw.get("intro")
    if intro is not None:
        if not isinstance(intro, dict):
            raise Blocked("MATH_INTRO", "intro must be an object.")
        seconds = intro.get("duration_seconds")
        if type(seconds) is not int or not 5 <= seconds <= 30:
            raise Blocked("MATH_INTRO", "intro.duration_seconds must be an integer 5-30.")
        for field, limit in (("title", 120), ("question", 800)):
            val = intro.get(field)
            if not isinstance(val, str) or not val.strip() or len(val) > limit:
                raise Blocked("MATH_INTRO", "intro." + field + " is required and must fit the reading page.")
        voice_id = intro.get("narration_segment_id")
        if voice_id is not None:
            if not isinstance(voice_id, str) or not _ID.fullmatch(voice_id):
                raise Blocked("MATH_INTRO", "intro.narration_segment_id must be a safe Fish segment ID.")
            if len(segment_ids) < 2 or voice_id != segment_ids[0]:
                raise Blocked("MATH_INTRO", "The opening voice must be the first Fish segment, followed by a teaching segment.")
        formula = intro.get("formula")
        if formula is not None and (not isinstance(formula, str) or len(formula) > 500):
            raise Blocked("MATH_INTRO", "intro.formula must be a short LaTeX string.")
    pages = raw.get("pages")
    if not isinstance(pages, list) or not 1 <= len(pages) <= 100:
        raise Blocked("MATH_PAGES", "Provide 1-100 sequential page definitions.")
    for i, page in enumerate(pages, 1):
        if (not isinstance(page, dict) or page.get("id") != "page-" + str(i)
                or not isinstance(page.get("title"), str) or not 1 <= len(page["title"].strip()) <= 260):
            raise Blocked("MATH_PAGES", "Pages need page-N IDs and a question title.")

    data = raw.get("data", {})
    if not isinstance(data, dict) or len(data) > 300:
        raise Blocked("MATH_DATA", "data must be a small object of SVG geometries.")
    for key, geom in data.items():
        if not isinstance(key, str) or not _ID.fullmatch(key) or not isinstance(geom, dict) or geom.get("kind") != "svg_geometry":
            raise Blocked("MATH_DATA", "Each SVG data entry needs kind=svg_geometry and a safe ID.")
        elements = geom.get("elements")
        if not isinstance(elements, list) or len(elements) > 1000:
            raise Blocked("MATH_DATA", "SVG geometry elements must be an array of at most 1000 items.")
        view = geom.get("view_box", [0, 0, 600, 650])
        if not isinstance(view, list) or len(view) != 4:
            raise Blocked("MATH_DATA", "view_box must be [x, y, width, height].")
        for j, n in enumerate(view):
            _bounded(n, "view_box[" + str(j) + "]", -_LIMIT, _LIMIT)
        if view[2] <= 0 or view[3] <= 0:
            raise Blocked("MATH_DATA", "SVG viewport must be positive.")
        for element in elements:
            if not isinstance(element, dict) or element.get("type") not in _GEOMETRIES:
                raise Blocked("MATH_DATA", "Unsupported SVG element.")
            kind = element["type"]
            attrs = {"line": ("x1", "y1", "x2", "y2"), "point": ("x", "y"),
                     "circle": ("cx", "cy", "r"), "rect": ("x", "y", "width", "height"),
                     "text": ("x", "y")}.get(kind, ())
            for attr in attrs:
                _bounded(element.get(attr), kind + "." + attr)
            if kind in ("circle", "rect") and any(element[k] <= 0 for k in (("r",) if kind == "circle" else ("width", "height"))):
                raise Blocked("MATH_DATA", "Radius and dimensions must be positive.")
            if kind in ("polygon", "polyline"):
                points = element.get("points")
                if not isinstance(points, list) or not 2 <= len(points) <= 2000:
                    raise Blocked("MATH_DATA", "Polyline requires 2-2000 point pairs.")
                for pair in points:
                    if not isinstance(pair, list) or len(pair) != 2:
                        raise Blocked("MATH_DATA", "Points must contain [x,y].")
                    for n in pair:
                        _bounded(n, "point")
            if kind == "path" and (not isinstance(element.get("d"), str) or
                    len(element["d"]) > 20000 or not _PATH.fullmatch(element["d"])):
                raise Blocked("MATH_DATA", "SVG path must contain numeric SVG path commands only.")
            if kind in ("point", "text") and ("label" in element or "text" in element):
                val = element.get("label" if kind == "point" else "text")
                if not isinstance(val, str) or len(val) > 120:
                    raise Blocked("MATH_DATA", "SVG labels must be short plain text.")
            for attr in ("stroke", "fill"):
                if attr in element and (not isinstance(element[attr], str) or
                        not re.fullmatch(r"#[0-9a-fA-F]{3,8}|none", element[attr])):
                    raise Blocked("MATH_DATA", "SVG colours must be hex or none.")
            if "stroke_width" in element:
                _bounded(element["stroke_width"], "stroke_width", 0, 20)

    beats = raw.get("beats")
    if not isinstance(beats, list) or len(beats) != len(segment_ids):
        raise Blocked("MATH_BEATS", "math_script beats must match every Fish segment.")
    known = set()
    previous_page = 1
    for index, (beat, sid) in enumerate(zip(beats, segment_ids)):
        if (not isinstance(beat, dict) or beat.get("segment_id") != sid or
                type(beat.get("page")) is not int):
            raise Blocked("MATH_BEATS", "Fish segment IDs must match beats in exact order.")
        page = beat["page"]
        if not 1 <= page <= len(pages) or page not in (previous_page, previous_page + 1):
            raise Blocked("MATH_PAGE", "Page starts at 1 and advances only one at a time.")
        if index == 0 and page != 1:
            raise Blocked("MATH_PAGE", "First beat must be on page 1.")
        if page != previous_page:
            known = set()
        previous_page = page
        actions = beat.get("actions")
        if not isinstance(actions, list) or len(actions) > 30:
            raise Blocked("MATH_ACTIONS", "Every beat needs an actions array (up to 30).")
        for action in actions:
            if not isinstance(action, dict) or action.get("type") not in _ACTIONS:
                raise Blocked("MATH_ACTIONS", "Invalid Math action.")
            kind = action["type"]
            if kind in ("add_text", "add_latex", "add_svg"):
                aid = action.get("id")
                if not isinstance(aid, str) or not _ID.fullmatch(aid) or aid in known:
                    raise Blocked("MATH_ACTIONS", "New elements need unique IDs per page.")
                if kind == "add_svg":
                    if action.get("data_ref") not in data:
                        raise Blocked("MATH_GRAPH_REF", "SVG action data_ref does not exist.")
                else:
                    content = action.get("text" if kind == "add_text" else "latex")
                    if not isinstance(content, str) or not content.strip() or len(content) > 3000:
                        raise Blocked("MATH_ACTIONS", "Text/LaTeX must be nonempty and bounded.")
                known.add(aid)
            elif kind in ("highlight", "replace"):
                if action.get("target_id") not in known:
                    raise Blocked("MATH_ACTIONS", "Can only highlight/replace existing elements.")
                if kind == "replace":
                    text = action.get("text", action.get("latex"))
                    if not isinstance(text, str) or not text.strip() or len(text) > 3000:
                        raise Blocked("MATH_ACTIONS", "replace needs nonempty text or latex.")
            elif kind == "new_page" and (index == 0 or index > 0 and page == beats[index - 1]["page"]):
                raise Blocked("MATH_PAGE", "new_page is only valid when page advances.")
    if intro and intro.get("narration_segment_id"):
        first = beats[0]
        if first.get("actions") != []:
            raise Blocked("MATH_INTRO", "Narrated reading beat must have empty actions; its question is shown by intro.")
    if previous_page != len(pages):
        raise Blocked("MATH_PAGES", "All declared pages must be used.")
    return raw


def load_math_script_input(folder, root, validation_dir):
    folder = Path(folder).resolve()
    job = Path(validation_dir).resolve()
    job.mkdir(parents=True, exist_ok=True)
    narration = _asset(folder, "original_narration.txt")
    manifest_source = _asset(folder, "fish_manifest.json")
    script_source = _asset(folder, "math_script.json")
    if script_source.stat().st_size > 4_000_000:
        raise Blocked("MATH_SCRIPT_SIZE", "math_script.json must be smaller than 4 MB.")
    lines = narration.read_text(encoding="utf-8-sig").splitlines()
    idx = next((i for i, line in enumerate(lines) if line.strip()), None)
    if idx is None:
        raise Blocked("MATH_NARRATION", "Narration must have a title.")
    title = lines[idx].strip().lstrip("#").strip()
    if not title or len(title) > 100:
        raise Blocked("MATH_TITLE", "Narration title must be 1-100 characters.")
    body = "\n".join(lines[idx+1:])
    if not body.strip():
        raise Blocked("MATH_NARRATION", "Narration body is empty.")
    manifest = read_json(manifest_source)
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 2
            or manifest.get("mode") not in ("math_board", "math_board_v2")
            or manifest.get("source_sha256") != digest(narration)
            or manifest.get("source_body_text") != body
            or manifest.get("closing_appended") is not False
            or manifest.get("language", "en") not in ("en", "zh")):
        raise Blocked("MATH_MANIFEST", "Frozen narration and Fish manifest mismatch.")
    segments = manifest.get("segments")
    if not isinstance(segments, list) or not 1 <= len(segments) <= 150:
        raise Blocked("MATH_BEATS", "Provide 1-150 Fish narration segments.")
    ids = []
    for i, seg in enumerate(segments, 1):
        if (not isinstance(seg, dict) or not isinstance(seg.get("id"), str)
                or not _ID.fullmatch(seg["id"]) or seg.get("scene_id") != "scene-%03d" % i
                or not isinstance(seg.get("display_text"), str)
                or not isinstance(seg.get("tts_text"), str)
                or not isinstance(seg.get("tts_replacements"), list)):
            raise Blocked("MATH_BEATS", "Fish manifest needs sequential scene IDs and safe segment IDs.")
        ids.append(seg["id"])
    if len(set(ids)) != len(ids):
        raise Blocked("MATH_BEATS", "Fish segment IDs must be unique.")
    raw = validate_math_script(read_json(script_source), ids)

    thumb_files = [p for p in folder.iterdir() if p.name.casefold() in ("thumbnail.png", "thumbnail.jpg", "thumbnail.jpeg")]
    if len(thumb_files) > 1:
        raise Blocked("MATH_THUMBNAIL", "Provide at most one thumbnail.")
    if thumb_files:
        thumbnail = thumb_files[0]
        with Image.open(thumbnail) as image:
            if min(image.size) < 80:
                raise Blocked("MATH_THUMBNAIL", "Thumbnail is too small.")
            image.verify()
    else:
        thumbnail = job / "generated-math-thumbnail.jpg"
        img = Image.new("RGB", (1280, 720), (16, 24, 39))
        ImageDraw.Draw(img).line((76, 140, 1204, 140), fill=(88, 144, 190), width=3)
        img.save(thumbnail, "JPEG", quality=90)
    if thumbnail.stat().st_size > 50_000_000:
        raise Blocked("MATH_THUMBNAIL", "Thumbnail larger than 50 MB.")
    metadata_file = folder / "metadata.json"
    meta = {"long": {"title": title, "description": title}}
    if metadata_file.is_file():
        supplied = read_json(metadata_file)
        info = supplied.get("long") if isinstance(supplied, dict) else None
        if (not isinstance(info, dict) or not isinstance(info.get("title"), str)
                or not isinstance(info.get("description"), str) or
                not 1 <= len(info["title"]) <= 100 or len(info["description"]) > 5000):
            raise Blocked("MATH_METADATA", "Invalid metadata.json.")
        meta = {"long": {"title": info["title"], "description": info["description"]}}
    validated_manifest = job / "manifest.json"
    shutil.copyfile(manifest_source, validated_manifest)
    try:
        receipt = json.loads(script(Path(root), "validate_manifest.py", validated_manifest))
    except Blocked as exc:
        raise Blocked("MATH_MANIFEST", "Fish source validation failed.", detail=exc.data) from exc
    if receipt.get("ok") is not True:
        raise Blocked("MATH_MANIFEST", "Fish source validation failed.")
    receipt["manifest_sha256"] = digest(validated_manifest)
    write_json(job / "manifest-validation.json", receipt)
    sources = [narration, manifest_source, script_source, thumbnail, validated_manifest]
    if metadata_file.is_file():
        sources.append(metadata_file)
    identities = {str(p): digest(p) for p in sources}
    payload = {
        "mode": "math_board_v2",
        "narration": str(narration), "narration_sha256": digest(narration),
        "fish_manifest": {"path": str(validated_manifest), "sha256": digest(validated_manifest)},
        "math_script": {"path": str(script_source), "sha256": digest(script_source)},
        "scenes": [{"id": seg["scene_id"], "page": beat["page"]}
                   for seg, beat in zip(segments, raw["beats"])],
        "thumbnail": {"path": str(thumbnail), "sha256": digest(thumbnail)},
        "provided_metadata": meta, "identities": identities,
    }
    payload["input_fingerprint"] = object_digest(payload)
    payload["job_id"] = payload["input_fingerprint"][:20]
    return payload
