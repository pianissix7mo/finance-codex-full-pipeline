"""Style 4 v2 ZIP validator: author beats once, render math with KaTeX + SVG.

No PNG overlays and no generated illustrations. Each Fish segment is exactly one
math beat. Only the final Fish timing decides when its actions become visible.
"""
import json
import math
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw

from .io import Blocked, digest, object_digest, read_json, write_json, script
from .math_board import _asset

_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_PATH = re.compile(r"^[0-9eE.,+\-\sMLHVCSQTAZmlhvcsqtaz]+$")
_ACTIONS = {"add_text", "add_latex", "add_svg", "highlight", "replace", "new_page"}
_GEOMETRIES = {"line", "point", "circle", "rect", "polyline", "polygon", "path", "text"}
_LIMIT = 10000
# Any mathematical notation in the ordinary-text lane will be shown literally,
# not typeset. Catch common TeX fragments and inline powers/subscripts early.
_UNRENDERED_MATH = re.compile(
    r"\\(?:frac|dfrac|tfrac|sqrt|sum|prod|sin|cos|tan|cdot|times|"
    r"left|right|boxed|begin|end|theta|pi|infty|text|lim|int)\b"
    r"|(?<!\w)[A-Za-z][A-Za-z0-9]*_(?:[A-Za-z0-9]|\{)"
    r"|(?<!\w)[A-Za-z0-9]+\^(?:[A-Za-z0-9]|\{)"
)


def _plain_math_text(value, field):
    if (_UNRENDERED_MATH.search(value) or "$" in value or re.search(r"\$[^$\n]+\$", value)
            or r"\(" in value or r"\[" in value):
        raise Blocked("MATH_LATEX_LANE", field + " contains unrendered math notation; move it into a KaTeX latex field.")


def _latex_source(value, field):
    if (not isinstance(value, str) or not value.strip()
            or "$" in value or r"\(" in value or r"\)" in value
            or r"\[" in value or r"\]" in value
            or any(ord(ch) < 32 and ch not in "\n\t" for ch in value)):
        raise Blocked("MATH_LATEX_SOURCE", field + " must contain a bare KaTeX expression, without Markdown math delimiters.")


def _validate_public_metadata(meta):
    if not isinstance(meta, dict):
        raise Blocked("MATH_METADATA", "metadata.json must be a JSON object.")
    required_text = ("title", "description", "source_type")
    if any(not isinstance(meta.get(k), str) or not meta[k].strip() for k in required_text):
        raise Blocked("MATH_METADATA", "metadata.json requires nonempty title, description and source_type.")
    if len(meta["title"]) > 100 or len(meta["description"]) > 5000:
        raise Blocked("MATH_METADATA", "YouTube title/description is too long.")
    if meta["source_type"] not in ("contest", "practice"):
        raise Blocked("MATH_METADATA", "source_type must be contest or practice.")
    for key in ("hashtags", "tags"):
        values = meta.get(key)
        if not isinstance(values, list) or not values or any(
            not isinstance(v, str) or not v.strip() for v in values
        ) or len(set(values)) != len(values):
            raise Blocked("MATH_METADATA", key + " must be a nonempty, nonduplicate string array.")
    if any(not re.fullmatch(r"#[A-Za-z0-9_]+", h) or h not in meta["description"]
           for h in meta["hashtags"]):
        raise Blocked("MATH_METADATA", "All #hashtags must be valid and present in description.")
    if any(t.startswith("#") for t in meta["tags"]):
        raise Blocked("MATH_METADATA", "Plain tags cannot contain hashtag prefixes.")
    if meta.get("contest") is not None and not isinstance(meta["contest"], str):
        raise Blocked("MATH_METADATA", "contest must be a string or null.")
    if meta.get("year") is not None and (type(meta["year"]) is not int or not 1000 <= meta["year"] <= 2100):
        raise Blocked("MATH_METADATA", "year must be an integer or null.")
    if meta.get("question_number") is not None and not isinstance(meta["question_number"], str):
        raise Blocked("MATH_METADATA", "question_number must be a string or null.")
    if not all(k in meta for k in ("contest", "year", "question_number")):
        raise Blocked("MATH_METADATA", "Source fields contest/year/question_number must be explicit (use null when unknown).")
    if meta["source_type"] == "contest" and not all(
        meta.get(k) for k in ("contest", "year", "question_number")
    ):
        raise Blocked("MATH_METADATA", "Verified contest videos require contest, year and question number.")
    info = meta.get("long")
    if not isinstance(info, dict) or info.get("title") != meta["title"] or info.get("description") != meta["description"]:
        raise Blocked("MATH_METADATA", "long.title and long.description must match top-level metadata exactly.")
    return {"long": {"title": meta["title"], "description": meta["description"]}}


def _bounded(value, name, low=-_LIMIT, high=_LIMIT):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise Blocked("MATH_SCRIPT_GEOMETRY", "Invalid numeric coordinate: " + name)



# Inline SVG is parsed as data, never injected as markup. No CSS, external
# resources, animation, event handlers, HTML, or executable SVG elements.
_SVG_NS = "http://www.w3.org/2000/svg"
_SVG_TAGS = set("svg g defs marker clipPath linearGradient radialGradient stop line circle ellipse rect polyline polygon path text tspan".split())
_SVG_ATTRS = set(("viewBox width height x y x1 y1 x2 y2 cx cy r rx ry dx dy "
    "d points transform id fill stroke stroke-width stroke-dasharray stroke-dashoffset "
    "stroke-linecap stroke-linejoin stroke-miterlimit fill-opacity stroke-opacity opacity "
    "fill-rule clip-rule clip-path font-size font-family font-weight font-style "
    "text-anchor dominant-baseline alignment-baseline baseline-shift letter-spacing "
    "textLength lengthAdjust rotate marker-start marker-mid marker-end markerWidth "
    "markerHeight markerUnits refX refY orient preserveAspectRatio clipPathUnits "
    "gradientUnits gradientTransform spreadMethod fx fy fr offset stop-color stop-opacity "
    "vector-effect").split())
_SVG_REF = re.compile(r"url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)\Z")
_SVG_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,79}\Z")
_SVG_PAINT = re.compile(r"(?:#[0-9a-fA-F]{3,8}|[A-Za-z]+|(?:rgba?|hsla?)\([0-9.,%+\-\s]+\))\Z")


def compile_inline_svg(value):
    """Validate an authored SVG and return a JSON-safe, inert React element tree."""
    def fail(message):
        raise Blocked("MATH_INLINE_SVG", message)

    if (not isinstance(value, str) or not value.strip() or len(value) > 250000
            or "<!" in value or "<?" in value):
        fail("Inline SVG must be bounded XML without declarations, DTDs or entities.")
    try:
        root = ET.fromstring(value)
    except (ET.ParseError, ValueError, UnicodeError):
        fail("Inline SVG is not well-formed XML.")
    def tag_name(tag):
        if tag.startswith("{" + _SVG_NS + "}"):
            return tag[len(_SVG_NS) + 2:]
        return tag
    if tag_name(root.tag) != "svg":
        fail("Inline SVG must have an svg root.")
    try:
        view = [float(v) for v in re.split(r"[\s,]+", root.attrib.get("viewBox", "").strip())]
    except ValueError:
        fail("Inline SVG requires a numeric viewBox.")
    if (len(view) != 4 or any(not math.isfinite(v) or abs(v) > _LIMIT for v in view)
            or view[2] <= 0 or view[3] <= 0):
        fail("Inline SVG requires a positive bounded viewBox.")
    ids, refs = set(), []
    count = 0
    def visit(node, depth=0):
        nonlocal count
        count += 1
        tag = tag_name(node.tag)
        if count > 3000 or depth > 32 or tag not in _SVG_TAGS or (tag == "svg" and depth):
            fail("Unsupported SVG element or excessive SVG complexity: " + tag)
        attrs = {}
        for key, val in node.attrib.items():
            if key not in _SVG_ATTRS or len(val) > 20000 or any(c in val for c in "<>\\"):
                fail("Unsupported SVG attribute: " + key)
            val = val.strip()
            ref = _SVG_REF.fullmatch(val)
            if key == "id":
                if not _SVG_ID.fullmatch(val) or val in ids:
                    fail("SVG IDs must be safe and unique.")
                ids.add(val)
            elif key in ("fill", "stroke", "stop-color"):
                if ref:
                    refs.append(ref.group(1))
                elif not _SVG_PAINT.fullmatch(val):
                    fail("SVG paint must be a color or local url(#id).")
            elif key in ("marker-start", "marker-mid", "marker-end", "clip-path"):
                if ref:
                    refs.append(ref.group(1))
                elif val != "none":
                    fail("SVG marker and clip references must be local.")
            elif re.search(r"url\s*\(|(?:javascript|data|https?|file)\s*:", val, re.I):
                fail("External SVG resources are forbidden.")
            # React uses camelCase for SVG presentation attributes.
            prop = re.sub(r"-([a-z])", lambda m: m.group(1).upper(), key)
            attrs[prop] = val
        children = []
        if node.text and (tag in ("text", "tspan") or node.text.strip()):
            if tag not in ("text", "tspan"):
                fail("Unexpected SVG text outside a text element.")
            children.append(node.text)
        for child in node:
            children.append(visit(child, depth + 1))
            if child.tail and (tag in ("text", "tspan") or child.tail.strip()):
                if tag not in ("text", "tspan"):
                    fail("Unexpected SVG text outside a text element.")
                children.append(child.tail)
        return {"tag": tag, "attrs": attrs, "children": children}

    tree = visit(root)
    if not set(refs).issubset(ids):
        fail("Inline SVG references an undefined local ID.")
    return tree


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
        _plain_math_text(intro["title"], "intro.title")
        _plain_math_text(intro["question"], "intro.question")
        formula = intro.get("formula")
        if formula is not None:
            if not isinstance(formula, str) or len(formula) > 500:
                raise Blocked("MATH_INTRO", "intro.formula must be a short LaTeX string.")
            _latex_source(formula, "intro.formula")
    pages = raw.get("pages")
    if not isinstance(pages, list) or not 1 <= len(pages) <= 100:
        raise Blocked("MATH_PAGES", "Provide 1-100 sequential page definitions.")
    for i, page in enumerate(pages, 1):
        if (not isinstance(page, dict) or page.get("id") != "page-" + str(i)
                or not isinstance(page.get("title"), str) or not 1 <= len(page["title"].strip()) <= 260):
            raise Blocked("MATH_PAGES", "Pages need page-N IDs and a question title.")
        _plain_math_text(page["title"], "pages.title")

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
                _plain_math_text(val, "SVG label")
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
        turning = index > 0 and page != beats[index - 1]["page"]
        if turning and (not actions or not isinstance(actions[0], dict) or actions[0].get("type") != "new_page"):
            raise Blocked("MATH_PAGE", "The first action on each new page must be new_page.")
        if sum(isinstance(a, dict) and a.get("type") == "new_page" for a in actions) != int(turning):
            raise Blocked("MATH_PAGE", "new_page must occur exactly once at the beginning of a page transition.")
        for action in actions:
            if not isinstance(action, dict) or action.get("type") not in _ACTIONS:
                raise Blocked("MATH_ACTIONS", "Invalid Math action.")
            kind = action["type"]
            if kind in ("add_text", "add_latex", "add_svg"):
                aid = action.get("id")
                if not isinstance(aid, str) or not _ID.fullmatch(aid) or aid in known:
                    raise Blocked("MATH_ACTIONS", "New elements need unique IDs per page.")
                if kind == "add_svg":
                    if "svg" in action:
                        if "data_ref" in action:
                            raise Blocked("MATH_INLINE_SVG", "Choose exactly one SVG format.")
                        compile_inline_svg(action["svg"])
                    elif not isinstance(action.get("data_ref"), str) or action["data_ref"] not in data:
                        raise Blocked("MATH_GRAPH_REF", "SVG action data_ref does not exist.")
                else:
                    content = action.get("text" if kind == "add_text" else "latex")
                    if not isinstance(content, str) or not content.strip() or len(content) > 3000:
                        raise Blocked("MATH_ACTIONS", "Text/LaTeX must be nonempty and bounded.")
                if kind == "add_text":
                    _plain_math_text(content, "add_text")
                elif kind == "add_latex":
                    _latex_source(content, "add_latex")
                known.add(aid)
            elif kind in ("highlight", "replace"):
                if action.get("target_id") not in known:
                    raise Blocked("MATH_ACTIONS", "Can only highlight/replace existing elements.")
                if kind == "replace":
                    if ("text" in action) == ("latex" in action):
                        raise Blocked("MATH_ACTIONS", "replace must specify exactly one of text or latex.")
                    text = action.get("text", action.get("latex"))
                    if not isinstance(text, str) or not text.strip() or len(text) > 3000:
                        raise Blocked("MATH_ACTIONS", "replace needs nonempty text or latex.")
                    if "latex" in action:
                        _latex_source(text, "replace.latex")
                    else:
                        _plain_math_text(text, "replace.text")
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

    # Fresh Style 4 v2 production ZIPs must be publishable as delivered:
    # a real thumbnail and complete metadata, not EXE-generated placeholders.
    thumb_files = [p for p in folder.iterdir() if p.name.casefold() in ("thumbnail.png", "thumbnail.jpg", "thumbnail.jpeg")]
    if len(thumb_files) != 1:
        raise Blocked("MATH_THUMBNAIL", "Provide exactly one real thumbnail.png/jpg/jpeg at the ZIP root.")
    thumbnail = thumb_files[0]
    try:
        with Image.open(thumbnail) as image:
            w, h = image.size
            if w < 1280 or h < 720 or abs(w / h - 16 / 9) > 0.015:
                raise Blocked("MATH_THUMBNAIL", "Math thumbnail must be at least 1280x720 and 16:9.")
            image.verify()
    except (OSError, ValueError, SyntaxError) as exc:
        raise Blocked("MATH_THUMBNAIL", "Math thumbnail must be a valid PNG/JPEG image.") from exc
    if thumbnail.stat().st_size > 50_000_000:
        raise Blocked("MATH_THUMBNAIL", "Thumbnail larger than 50 MB.")
    metadata_file = folder / "metadata.json"
    if not metadata_file.is_file():
        raise Blocked("MATH_METADATA", "Style 4 v2 ZIP requires metadata.json at its root.")
    meta = _validate_public_metadata(read_json(metadata_file))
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
    sources = [narration, manifest_source, script_source, thumbnail, validated_manifest, metadata_file]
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
