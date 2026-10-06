#!/usr/bin/env python3
"""Validate the P0 Fish plan against the frozen Long narration.

Ported from production Stage 2A validation rules. The validator is fail-closed:
Fish TTS must never run unless this validation passes.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

TAG_RE = re.compile(r"\[[A-Za-z_-]+\]")
HEADING_RE = re.compile(
    r"^[\s【\[]*(?:Slide|Scene)\s*(\d+)\s*[｜|]\s*(.+?)[】\]]?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
BOUNDARY_RE = re.compile(r"[。！？!?；;，,：:]\s*$")
ASCII_2_LINK_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z0-9]*[A-Za-z]2[A-Za-z][A-Za-z0-9]*)(?![A-Za-z0-9])"
)
ASCII_2_LINK_INNER_RE = re.compile(r"(?<=[A-Za-z])2(?=[A-Za-z])")
ARABIC_NUMBER_RE = re.compile(r"[+-]?(?:\d[\d,]*)(?:\.\d+)?")
CHINESE_NUMBER_RE = re.compile(
    r"(?:[正负+-]?百分之[正负+-]?[零〇一二两三四五六七八九十百千万亿兆点]+|"
    r"[正负+-]?[零〇一二两三四五六七八九十百千万亿兆点]+)"
)
CHINESE_DIGITS = {"零":0,"〇":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}
SMALL_UNITS = {"十":10,"百":100,"千":1000}
LARGE_UNITS = {"万":10_000,"亿":100_000_000,"兆":1_000_000_000_000}
ARABIC_SCALE = {"K":Decimal("1000"),"M":Decimal("1000000"),"B":Decimal("1000000000"),"T":Decimal("1000000000000")}
RANGE_GAP_RE = re.compile(r"\s*(?:-|–|—|~|～|至|到)\s*")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def remove_fish_tags(text: str) -> str:
    return TAG_RE.sub("", text)


def normalize_for_integrity(text: str) -> str:
    out: list[str] = []
    for i, ch in enumerate(text):
        if ch.isspace():
            continue
        prev = next((text[j] for j in range(i - 1, -1, -1) if not text[j].isspace()), "")
        nxt = next((text[j] for j in range(i + 1, len(text)) if not text[j].isspace()), "")
        if ch in ".．" and nxt.isdigit():
            out.append("."); continue
        if ch in "%％" and prev.isdigit():
            out.append("%"); continue
        if ch in "$＄¥￥€£" and (prev.isdigit() or nxt.isdigit()):
            out.append({"＄":"$","￥":"¥"}.get(ch, ch)); continue
        if ch in "+＋-−" and (prev.isdigit() or nxt.isdigit()):
            out.append("+" if ch in "+＋" else "-"); continue
        if ch in "/／:：" and prev.isdigit() and nxt.isdigit():
            out.append("/" if ch in "/／" else ":"); continue
        if unicodedata.category(ch).startswith("P"):
            continue
        out.append(ch)
    return "".join(out)


def _parse_chinese_integer(text: str) -> int:
    if not text:
        return 0
    if all(ch in CHINESE_DIGITS for ch in text):
        return int("".join(str(CHINESE_DIGITS[ch]) for ch in text))
    for unit, multiplier in (("兆",10**12),("亿",10**8),("万",10**4)):
        if unit in text:
            left, right = text.split(unit, 1)
            return (_parse_chinese_integer(left) if left else 1) * multiplier + (_parse_chinese_integer(right) if right else 0)
    total = number = 0
    for ch in text:
        if ch in CHINESE_DIGITS:
            number = CHINESE_DIGITS[ch]
        elif ch in SMALL_UNITS:
            total += (number or 1) * SMALL_UNITS[ch]
            number = 0
        else:
            raise ValueError(f"unsupported Chinese numeric token: {text!r}")
    return total + number


def _parse_chinese_number(token: str) -> tuple[Decimal, str, bool]:
    token = token.strip()
    sign = ""
    if token[:1] in {"正", "+", "负", "-"}:
        sign = "+" if token[0] in {"正", "+"} else "-"
        token = token[1:]
    percent = token.startswith("百分之")
    if percent:
        token = token[3:]
    if token[:1] in {"正", "+", "负", "-"}:
        sign = "+" if token[0] in {"正", "+"} else "-"
        token = token[1:]
    if "点" in token:
        left, right = token.split("点", 1)
        k = 0
        while k < len(right) and right[k] in CHINESE_DIGITS:
            k += 1
        frac, scale = right[:k], right[k:]
        if not frac or (scale and any(ch not in "十百千万亿兆" for ch in scale)):
            raise ValueError(f"ambiguous Chinese decimal token: {token!r}")
        value = Decimal(_parse_chinese_integer(left)) + Decimal("0." + "".join(str(CHINESE_DIGITS[ch]) for ch in frac))
        if scale:
            value *= Decimal(_parse_chinese_integer(scale))
    else:
        value = Decimal(_parse_chinese_integer(token))
    if sign == "-":
        value = -value
    return value, sign, percent


def _numeric_tokens(text: str) -> list[tuple[Decimal, str, bool]]:
    text = unicodedata.normalize("NFKC", text)
    found: list[tuple[int,int,Decimal,str,bool]] = []
    occupied: list[tuple[int,int]] = []
    for m in ARABIC_NUMBER_RE.finditer(text):
        raw = m.group(0)
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation as exc:
            raise ValueError(f"invalid numeric token {raw!r}") from exc
        sign = raw[0] if raw[:1] in "+-" else ""
        end = m.end()
        if end < len(text) and text[end].upper() in ARABIC_SCALE:
            value *= ARABIC_SCALE[text[end].upper()]
            end += 1
        else:
            scale_end = end
            while scale_end < len(text) and text[scale_end] in "十百千万亿兆":
                scale_end += 1
            if scale_end > end:
                value *= Decimal(_parse_chinese_integer(text[end:scale_end]))
                end = scale_end
        percent = text[end:].lstrip().startswith("%") or text[:m.start()].rstrip().endswith("百分之")
        found.append((m.start(), end, value, sign, percent))
        occupied.append((m.start(), end))
    for m in CHINESE_NUMBER_RE.finditer(text):
        if any(m.start() < b and m.end() > a for a,b in occupied):
            continue
        token = m.group(0)
        if token in LARGE_UNITS or token.strip("正负+-") == "点":
            continue
        value, sign, percent = _parse_chinese_number(token)
        found.append((m.start(),m.end(),value,sign,percent))
    found.sort(key=lambda x:x[0])
    if len(found) > 1 and found[-1][4] and not all(x[4] for x in found):
        gaps = [text[found[i][1]:found[i+1][0]] for i in range(len(found)-1)]
        if gaps and all(RANGE_GAP_RE.fullmatch(g) for g in gaps):
            found = [(a,b,v,s,True) for a,b,v,s,_ in found]
    return [(v,s,p) for _,_,v,s,p in found]


def _spoken_link_2_to(token: str) -> str:
    return ASCII_2_LINK_INNER_RE.sub("to", token)


def _required_2_to_links(text: str) -> list[tuple[str,str]]:
    return [(m.group(1), _spoken_link_2_to(m.group(1))) for m in ASCII_2_LINK_TOKEN_RE.finditer(text)]


def _validate_replacements(display: str, tts: str, replacements: list[dict], seg_id: str) -> None:
    expected = display
    for i, item in enumerate(replacements):
        if not isinstance(item, dict):
            raise ValueError(f"segment {seg_id} replacement {i} must be object")
        original = str(item.get("original", ""))
        spoken = str(item.get("spoken", ""))
        kind = str(item.get("kind", "pronunciation"))
        if not original or not spoken or kind not in {"pronunciation", "spoken_link"}:
            raise ValueError(f"segment {seg_id} replacement {i} is invalid")
        if original not in expected:
            raise ValueError(f"segment {seg_id} replacement original not found: {original!r}")
        if kind == "spoken_link":
            if (original, spoken) not in _required_2_to_links(original):
                raise ValueError(f"segment {seg_id} spoken_link must be exact embedded 2 -> to")
        else:
            original_nums = _numeric_tokens(original)
            spoken_nums = _numeric_tokens(spoken)
            if original_nums != spoken_nums:
                raise ValueError(f"segment {seg_id} replacement {i} changes numeric truth: {original!r} -> {spoken!r}")
        expected = expected.replace(original, spoken, 1)
    required = _required_2_to_links(display)
    declared = [(str(x.get("original","")), str(x.get("spoken",""))) for x in replacements if isinstance(x,dict) and x.get("kind") == "spoken_link"]
    for pair in required:
        if pair not in declared:
            raise ValueError(f"segment {seg_id} embedded 2-link {pair[0]!r} must be declared as {pair[1]!r}")
    if normalize_for_integrity(remove_fish_tags(tts)) != normalize_for_integrity(expected):
        raise ValueError(f"segment {seg_id} tts_text differs beyond declared TTS replacements")


def _scene_bodies(narration: str) -> list[tuple[str,str]]:
    """Split on structural headings and return only the spoken body for each Scene."""
    matches = list(HEADING_RE.finditer(narration))
    if not matches:
        raise ValueError("narration has no Slide/Scene headings")
    out: list[tuple[str,str]] = []
    for idx, match in enumerate(matches, 1):
        if int(match.group(1)) != idx:
            raise ValueError("Slide/Scene headings must be contiguous from 1")
        start = match.end()
        end = matches[idx].start() if idx < len(matches) else len(narration)
        body = narration[start:end]
        out.append((f"scene-{idx:03d}", body))
    return out


def _tagged_normalized(text: str) -> str:
    parts=[]; cursor=0
    for m in TAG_RE.finditer(text):
        parts.append(normalize_for_integrity(text[cursor:m.start()]))
        parts.append(f"<FISH:{m.group(0)}>")
        cursor=m.end()
    parts.append(normalize_for_integrity(text[cursor:]))
    return "".join(parts)


def validate_manifest_data(data: dict, narration_text: str, narration_sha256: str | None = None) -> dict:
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("fish_manifest schema_version must be 1")
    if data.get("closing_appended") not in {False, None}:
        raise ValueError("automatic closing is forbidden")
    if narration_sha256 and data.get("source_narration_sha256") != narration_sha256:
        raise ValueError("fish_manifest is not bound to the frozen original_narration.txt")
    if not isinstance(data.get("source_body_text"), str) or not data.get("source_body_text").strip():
        raise ValueError("fish_manifest must include source_body_text from the same semantic pass")
    segments = data.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("fish_manifest must contain ordered segments")

    scenes = _scene_bodies(narration_text)
    ids: set[str] = set()
    by_scene: dict[str,list[dict]] = {scene_id: [] for scene_id,_ in scenes}
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            raise ValueError(f"segment {i} must be object")
        seg_id = str(seg.get("id", "")).strip()
        scene_id = str(seg.get("scene_id", "")).strip()
        if not seg_id or seg_id in ids:
            raise ValueError(f"segment id missing/duplicate: {seg_id!r}")
        ids.add(seg_id)
        if scene_id not in by_scene:
            raise ValueError(f"segment {seg_id} has unknown scene_id {scene_id!r}")
        display = str(seg.get("display_text", "")).strip()
        tts = str(seg.get("tts_text", "")).strip()
        if not display or not tts:
            raise ValueError(f"segment {seg_id} text must be nonempty")
        if HEADING_RE.search(display) or HEADING_RE.search(tts):
            raise ValueError(f"segment {seg_id} contains a structural Slide/Scene heading; headings are not spoken or captioned")
        if TAG_RE.search(display):
            raise ValueError(f"segment {seg_id} display_text must not contain Fish tags")
        beat_index = seg.get("beat_index")
        card_index = seg.get("card_index")
        if beat_index not in {1,2,3,4} or card_index != beat_index:
            raise ValueError(f"segment {seg_id} requires beat_index == card_index in 1..4")
        replacements = seg.get("tts_replacements", [])
        if not isinstance(replacements, list):
            raise ValueError(f"segment {seg_id} tts_replacements must be list")
        _validate_replacements(display, tts, replacements, seg_id)
        by_scene[scene_id].append(seg)

    expected_scene_order = [scene_id for scene_id, _ in scenes for _ in range(4)]
    actual_scene_order = [str(seg.get("scene_id", "")) for seg in segments]
    if actual_scene_order != expected_scene_order:
        raise ValueError("Fish segments must be grouped in exact Scene order, four beats per Scene")

    for scene_id, raw_body in scenes:
        local = by_scene[scene_id]
        if len(local) != 4:
            raise ValueError(f"{scene_id} must contain exactly 4 Fish beats")
        if [s["beat_index"] for s in local] != [1,2,3,4]:
            raise ValueError(f"{scene_id} Fish beats must be ordered 1..4")
        expected_plain = normalize_for_integrity(remove_fish_tags(raw_body))
        actual_plain = normalize_for_integrity("".join(str(s["display_text"]) for s in local))
        if actual_plain != expected_plain:
            raise ValueError(f"{scene_id} display_text does not reconstruct the original narration body in order")
        expected_tags = TAG_RE.findall(raw_body)
        actual_tags = [tag for s in local for tag in TAG_RE.findall(str(s["tts_text"]))]
        if actual_tags != expected_tags:
            raise ValueError(f"{scene_id} Fish tags must be preserved in exact order")
        reconstructed_tts = "".join(str(s["tts_text"]) for s in local)
        for s in local:
            for repl in s.get("tts_replacements", []):
                reconstructed_tts = reconstructed_tts.replace(str(repl["spoken"]), str(repl["original"]), 1)
        if _tagged_normalized(reconstructed_tts) != _tagged_normalized(raw_body):
            raise ValueError(f"{scene_id} Fish tag anchors changed")
        body_no_tags = remove_fish_tags(raw_body)
        cursor = 0
        for beat_pos, s in enumerate(local):
            display = str(s["display_text"])
            at = body_no_tags.find(display, cursor)
            if at < 0 or body_no_tags[cursor:at].strip():
                raise ValueError(f"{scene_id} beat {s['beat_index']} is not an exact ordered source slice")
            cursor = at + len(display)
            if beat_pos < 3 and not BOUNDARY_RE.search(display.rstrip()):
                raise ValueError(f"{scene_id} beat {s['beat_index']} does not end at a natural clause/sentence boundary")
        if body_no_tags[cursor:].strip():
            raise ValueError(f"{scene_id} Fish beats do not consume the full source body")

    expected = "".join(body for _, body in scenes)
    if normalize_for_integrity(str(data["source_body_text"])) != normalize_for_integrity(expected):
        raise ValueError("source_body_text does not match narration bodies")

    return {"ok": True, "scenes": len(scenes), "segments": len(segments), "beats_per_scene": 4,
            "closing_appended": False, "body_integrity": True, "unique_segment_ids": True,
            "fish_tags_preserved": True, "tts_equivalence_valid": True, "structural_headings_excluded": True}


def validate_manifest_file(manifest_path: Path, narration_path: Path | None = None) -> dict:
    manifest_path = Path(manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if narration_path is None:
        narration_value = data.get("source_narration_path")
        if not narration_value:
            raise ValueError("narration path is required for manifest validation")
        narration_path = (manifest_path.parent / str(narration_value)).resolve()
    narration_path = Path(narration_path)
    raw = narration_path.read_bytes()
    narration = raw.decode("utf-8")
    return validate_manifest_data(data, narration, sha256_bytes(raw))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--narration")
    args = parser.parse_args()
    result = validate_manifest_file(Path(args.manifest), Path(args.narration) if args.narration else None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"manifest validation failed: {exc}", file=sys.stderr)
        raise SystemExit(2)