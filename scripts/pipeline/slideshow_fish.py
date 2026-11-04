"""Prepaid Fish text preparation for one-media-per-slide projects.

Keep the user's authored narration and captions immutable. Spoken substitutions
are declared and validated before calling the paid Fish API.
"""
import re

from validate_manifest import (
    TAG_RE,
    _required_2_to_links,
    _required_english_hyphen_numbers,
    _replace_normalized_once,
)
from .io import Blocked, read_json


def load_slide_pronunciations(folder, slide_count, *, files=None):
    """Optional overrides; a supplied ZIP file inventory avoids redundant scans."""
    if files is None:
        files = [p for p in folder.rglob("*") if p.is_file()]
    files = [p for p in files if p.name.casefold() == "fish_pronunciation.json"]
    if len(files) > 1:
        raise Blocked("SLIDESHOW_PRONUNCIATION", "fish_pronunciation.json 只能有一个")
    if not files:
        return {}, []
    path = files[0]
    data = read_json(path)
    if not isinstance(data, dict) or set(data) != {"slides"} or not isinstance(data["slides"], dict):
        raise Blocked("SLIDESHOW_PRONUNCIATION", "fish_pronunciation.json 需要 slides 对象")
    overrides = {}
    for key, values in data["slides"].items():
        if not isinstance(key, str) or not re.fullmatch(r"[1-9]\d*", key):
            raise Blocked("SLIDESHOW_PRONUNCIATION", "自定义读音的 Slide 编号必须是正整数")
        number = int(key)
        if number > slide_count or not isinstance(values, list):
            raise Blocked("SLIDESHOW_PRONUNCIATION", "自定义读音必须对应现有 Slide 的替换列表")
        if any(not isinstance(v, dict) or not isinstance(v.get("original"), str)
               or not isinstance(v.get("spoken"), str)
               or v.get("kind", "pronunciation") not in ("pronunciation", "spoken_link", "english_number")
               for v in values):
            raise Blocked("SLIDESHOW_PRONUNCIATION", "自定义读音需包含 original、spoken 和合法 kind")
        overrides[number] = values
    return overrides, [path]


def build_slide_segment(number, body, overrides=()):
    """Reapply legacy English code/link rules; verify all substitutions upstream."""
    scene_id = f"scene-{number:03d}"
    seg_id = f"seg-{number:03d}"
    display_text = TAG_RE.sub("", body)
    tts_text = body
    replacements = []
    # Hyphen-number tokens must stay English (GLP-1, GPT-4, COVID-19).
    # The embedded 2 linker must pronounce 'to' (B2B, P2P, TakeMe2Space).
    for kind, pairs in (
        ("english_number", _required_english_hyphen_numbers(display_text)),
        ("spoken_link", _required_2_to_links(display_text)),
    ):
        for original, spoken in pairs:
            try:
                tts_text = _replace_normalized_once(tts_text, original, spoken, seg_id)
            except ValueError as exc:
                raise Blocked("SLIDESHOW_FISH_REPLACEMENT",
                              f"Slide {number} 自动读音替换无法安全应用：{original}") from exc
            replacements.append({"original": original, "spoken": spoken, "kind": kind})
    for item in overrides:
        original, spoken = item["original"], item["spoken"]
        try:
            tts_text = _replace_normalized_once(tts_text, original, spoken, seg_id)
        except ValueError as exc:
            raise Blocked("SLIDESHOW_FISH_REPLACEMENT",
                          f"Slide {number} 自定义读音替换未匹配原稿：{original}") from exc
        replacements.append({"original": original, "spoken": spoken,
                             "kind": item.get("kind", "pronunciation")})
    return {"id": seg_id, "scene_id": scene_id,
            "display_text": display_text, "tts_text": tts_text,
            "tts_replacements": replacements}
