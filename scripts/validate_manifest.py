#!/usr/bin/env python3
import argparse
from decimal import Decimal, InvalidOperation
import json
import re
import sys
import unicodedata
from pathlib import Path

# Fish S2/S2.1 accepts open-ended, multilingual inline instructions.
# Require a word character other than a digit/underscore so numeric-only
# brackets (e.g. [1, 2] in math narration) remain ordinary source text.
# No whitelist, no length cap, no crossing a line or another bracket.
TAG_RE = re.compile(r"\[(?=[^\[\]\r\n]*[^\W\d_])[^\[\]\r\n]+\]")


def _nearest_nonspace(text: str, index: int, step: int) -> str:
    cursor = index + step
    while 0 <= cursor < len(text):
        if not text[cursor].isspace():
            return text[cursor]
        cursor += step
    return ""


def _semantic_numeric_symbol(text: str, index: int) -> str | None:
    ch = text[index]
    prev_ch = _nearest_nonspace(text, index, -1)
    next_ch = _nearest_nonspace(text, index, 1)
    prev_digit = prev_ch.isdigit()
    next_digit = next_ch.isdigit()
    # Preserve both ordinary decimals and omitted-leading-zero decimals such as .5.
    if ch in {".", "．"} and next_digit:
        return "."
    if ch in {"%", "％"} and prev_digit:
        return "%"
    if ch in {"$", "＄", "¥", "￥", "€", "£"} and (prev_digit or next_digit):
        return {"＄": "$", "￥": "¥"}.get(ch, ch)
    if ch in {"+", "＋", "-", "−"} and (prev_digit or next_digit):
        return "+" if ch in {"+", "＋"} else "-"
    if ch in {"/", "／", ":", "："} and prev_digit and next_digit:
        return "/" if ch in {"/", "／"} else ":"
    return None


def normalize_for_integrity(text: str) -> str:
    """Ignore cosmetic punctuation, but preserve symbols that can change numeric meaning."""
    out = []
    for index, ch in enumerate(text):
        if ch.isspace():
            continue
        semantic = _semantic_numeric_symbol(text, index)
        if semantic is not None:
            out.append(semantic)
            continue
        category = unicodedata.category(ch)
        if category.startswith("P"):
            continue
        out.append(ch)
    return "".join(out)


def _normalized_units(text: str, *, strip_tags: bool) -> list[tuple[str, int]]:
    tag_ranges = {match.start(): match.end() for match in TAG_RE.finditer(text)} if strip_tags else {}
    units: list[tuple[str, int]] = []
    index = 0
    while index < len(text):
        tag_end = tag_ranges.get(index)
        if tag_end is not None:
            index = tag_end
            continue
        ch = text[index]
        if ch.isspace():
            index += 1
            continue
        semantic = _semantic_numeric_symbol(text, index)
        if semantic is not None:
            units.append((semantic, index))
        elif not unicodedata.category(ch).startswith("P"):
            units.append((ch, index))
        index += 1
    return units


def _source_segments_with_tags(source_body: str, segments: list[dict]) -> list[str]:
    units = _normalized_units(source_body, strip_tags=True)
    unit_cursor = 0
    source_cursor = 0
    spans: list[str] = []
    for index, seg in enumerate(segments):
        expected = normalize_for_integrity(str(seg.get("display_text", "")))
        if not expected:
            raise ValueError(f"segment {index} has no integrity-significant display text")
        selected = units[unit_cursor:unit_cursor + len(expected)]
        actual = "".join(value for value, _ in selected)
        if len(selected) != len(expected) or actual != expected:
            raise ValueError(
                f"segment {seg.get('id', index)} display_text does not align to its original source span"
            )
        end = selected[-1][1] + 1
        spans.append(source_body[source_cursor:end])
        source_cursor = end
        unit_cursor += len(expected)
    if unit_cursor != len(units):
        raise ValueError("display_text segments do not consume the full supplied narration body")
    if spans:
        spans[-1] += source_body[source_cursor:]
    return spans


def _normalize_tagged_for_integrity(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in TAG_RE.finditer(text):
        parts.append(normalize_for_integrity(text[cursor:match.start()]))
        parts.append(f"<FISH:{match.group(0)}>")
        cursor = match.end()
    parts.append(normalize_for_integrity(text[cursor:]))
    return "".join(parts)


def _replace_normalized_once(text: str, original: str, spoken: str, seg_id: str) -> str:
    target = normalize_for_integrity(original)
    if not target:
        raise ValueError(f"segment {seg_id} replacement original has no integrity-significant text")
    units = _normalized_units(text, strip_tags=True)
    values = "".join(value for value, _ in units)
    start_unit = values.find(target)
    if start_unit < 0:
        raise ValueError(
            f"segment {seg_id} Fish tag placement splits or obscures declared replacement {original!r}"
        )
    selected = units[start_unit:start_unit + len(target)]
    if len(selected) != len(target):
        raise ValueError(f"segment {seg_id} replacement span is incomplete")
    raw_start = selected[0][1]
    raw_end = selected[-1][1] + 1
    if any(match.start() < raw_end and match.end() > raw_start for match in TAG_RE.finditer(text)):
        raise ValueError(
            f"segment {seg_id} Fish tag placement splits or obscures declared replacement {original!r}"
        )
    return text[:raw_start] + spoken + text[raw_end:]


def validate_fish_tag_positions(source_body: str, segments: list[dict]) -> None:
    """Preserve every source Fish tag at its exact normalized text anchor."""
    source_spans = _source_segments_with_tags(source_body, segments)
    for index, (seg, source_span) in enumerate(zip(segments, source_spans)):
        expected_tts = source_span
        seg_id = str(seg.get("id", index))
        for replacement in seg.get("tts_replacements", []) or []:
            original = str(replacement.get("original", ""))
            spoken = str(replacement.get("spoken", ""))
            expected_tts = _replace_normalized_once(expected_tts, original, spoken, seg_id)
        actual_tts = str(seg.get("tts_text", ""))
        if _normalize_tagged_for_integrity(actual_tts) != _normalize_tagged_for_integrity(expected_tts):
            raise ValueError(
                f"segment {seg.get('id', index)} Fish tags must remain at their original source positions"
            )

def remove_fish_tags(text: str) -> str:
    return TAG_RE.sub("", text)


def extract_fish_tags(text: str) -> list[str]:
    return TAG_RE.findall(text)



_ARABIC_NUMBER_RE = re.compile(r"[+-]?(?:\d[\d,]*)(?:\.\d+)?")
_CHINESE_NUMBER_RE = re.compile(
    r"(?:[正负+-]?百分之[正负+-]?[零〇一二两三四五六七八九十百千万亿兆点]+|"
    r"[正负+-]?[零〇一二两三四五六七八九十百千万亿兆点]+)"
)
_CHINESE_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_SMALL_CHINESE_UNITS = {"十": 10, "百": 100, "千": 1000}
_LARGE_CHINESE_UNITS = {"万": 10_000, "亿": 100_000_000, "兆": 1_000_000_000_000}
_ARABIC_SCALE_SUFFIXES = {
    "K": Decimal("1000"),
    "M": Decimal("1000000"),
    "B": Decimal("1000000000"),
    "T": Decimal("1000000000000"),
}
_CHINESE_SCALE_CHARS = set("十百千万亿兆")
_RANGE_GAP_RE = re.compile(r"\s*(?:-|–|—|~|～|至|到)\s*")


def _previous_nonspace(text: str, index: int) -> str:
    cursor = index - 1
    while cursor >= 0:
        if not text[cursor].isspace():
            return text[cursor]
        cursor -= 1
    return ""


def _explicit_sign(text: str, start: int, token: str) -> tuple[str, str]:
    if not token or token[0] not in "+-":
        return "", token
    previous = _previous_nonspace(text, start)
    # A hyphen/plus between numeric expressions is an operator/range separator,
    # not the sign of the following value (for example 10%-20% or 2026-09-25).
    if previous and (
        previous.isdigit()
        or previous in "%％"
        or previous in _CHINESE_DIGITS
        or (previous.isascii() and previous.isalpha())
    ):
        return "", token[1:]
    return token[0], token[1:]


def _parse_chinese_integer(text: str) -> int:
    if not text:
        return 0
    if all(ch in _CHINESE_DIGITS for ch in text):
        return int("".join(str(_CHINESE_DIGITS[ch]) for ch in text))

    # Split on the largest unit first so compound scales such as 万亿 and
    # 十万亿 keep their multiplicative meaning.
    for unit, multiplier in (("兆", 1_000_000_000_000), ("亿", 100_000_000), ("万", 10_000)):
        if unit in text:
            left, right = text.split(unit, 1)
            left_value = _parse_chinese_integer(left) if left else 1
            right_value = _parse_chinese_integer(right) if right else 0
            return left_value * multiplier + right_value

    total = 0
    number = 0
    for ch in text:
        if ch in _CHINESE_DIGITS:
            number = _CHINESE_DIGITS[ch]
        elif ch in _SMALL_CHINESE_UNITS:
            total += (number or 1) * _SMALL_CHINESE_UNITS[ch]
            number = 0
        else:
            raise ValueError(f"unsupported Chinese numeric token: {text!r}")
    return total + number


def _parse_chinese_number(token: str) -> tuple[Decimal, str, bool]:
    token = token.strip()
    outer_sign = ""
    if token[:1] in {"正", "+", "负", "-"}:
        outer_sign = "+" if token[0] in {"正", "+"} else "-"
        token = token[1:]

    is_percent = token.startswith("百分之")
    if is_percent:
        token = token[3:]

    inner_sign = ""
    if token[:1] in {"正", "+", "负", "-"}:
        inner_sign = "+" if token[0] in {"正", "+"} else "-"
        token = token[1:]
    sign = inner_sign or outer_sign

    if "点" in token:
        if token.count("点") != 1:
            raise ValueError(f"ambiguous Chinese decimal token: {token!r}")
        integer_text, remainder = token.split("点", 1)
        split_at = 0
        while split_at < len(remainder) and remainder[split_at] in _CHINESE_DIGITS:
            split_at += 1
        fraction_text = remainder[:split_at]
        scale_text = remainder[split_at:]
        if (
            not fraction_text
            or (scale_text and not all(ch in _CHINESE_SCALE_CHARS for ch in scale_text))
        ):
            raise ValueError(f"ambiguous Chinese decimal token: {token!r}")
        integer = Decimal(_parse_chinese_integer(integer_text))
        fraction = Decimal("0." + "".join(str(_CHINESE_DIGITS[ch]) for ch in fraction_text))
        scale = Decimal(_parse_chinese_integer(scale_text)) if scale_text else Decimal(1)
        value = (integer + fraction) * scale
    else:
        value = Decimal(_parse_chinese_integer(token))

    if sign == "-":
        value = -value
    return value, sign, is_percent


def _numeric_tokens(text: str) -> list[tuple[Decimal, str, bool]]:
    normalized = unicodedata.normalize("NFKC", text)
    found: list[tuple[int, int, Decimal, str, bool]] = []
    occupied: list[tuple[int, int]] = []
    unit_word_spans = [
        (match.start(), match.end())
        for marker in ("百分点", "百分比", "百分之", "基点")
        for match in re.finditer(marker, normalized)
    ]

    for match in _ARABIC_NUMBER_RE.finditer(normalized):
        sign, numeric_text = _explicit_sign(normalized, match.start(), match.group(0))
        if not numeric_text:
            continue
        try:
            value = Decimal(numeric_text.replace(",", ""))
        except InvalidOperation as exc:
            raise ValueError(f"invalid numeric token: {match.group(0)!r}") from exc
        start = match.start()
        if match.group(0)[:1] in {"+", "-"} and not sign:
            start += 1
        end = match.end()
        if end < len(normalized) and normalized[end] in _ARABIC_SCALE_SUFFIXES:
            value *= _ARABIC_SCALE_SUFFIXES[normalized[end]]
            end += 1
        elif not normalized[end:].startswith(("百分点", "百分比")):
            scale_end = end
            while scale_end < len(normalized) and normalized[scale_end] in _CHINESE_SCALE_CHARS:
                scale_end += 1
            if scale_end > end:
                value *= Decimal(_parse_chinese_integer(normalized[end:scale_end]))
                end = scale_end
        if sign == "-":
            value = -abs(value)
        percent = normalized[end:].lstrip().startswith("%") or normalized[:start].rstrip().endswith("百分之")
        found.append((start, end, value, sign, percent))
        occupied.append((start, end))

    for match in _CHINESE_NUMBER_RE.finditer(normalized):
        if any(match.start() < end and match.end() > start for start, end in occupied):
            continue
        if any(
            match.start() >= start and match.end() <= end
            for start, end in unit_word_spans
        ):
            continue
        token = match.group(0)
        # Do not treat a scale character already consumed by an Arabic token,
        # or the standalone 点 in a unit word, as a numeric expression.
        if token in _LARGE_CHINESE_UNITS or token.strip("正负+-") == "点":
            continue
        value, sign, percent = _parse_chinese_number(token)
        found.append((match.start(), match.end(), value, sign, percent))

    found.sort(key=lambda item: item[0])
    # A trailing percent sign applies to the whole shorthand range in forms
    # such as 3-5% / 3到5%, matching the spoken 百分之三到百分之五.
    if len(found) > 1 and found[-1][4] and not all(item[4] for item in found):
        gaps = [
            normalized[found[index][1]:found[index + 1][0]]
            for index in range(len(found) - 1)
        ]
        if gaps and all(_RANGE_GAP_RE.fullmatch(gap) for gap in gaps):
            found = [
                (start, end, value, sign, True)
                for start, end, value, sign, _ in found
            ]
    return [(value, sign, percent) for _, _, value, sign, percent in found]


def _financial_units(text: str) -> tuple[tuple[str, ...], int, int]:
    normalized = unicodedata.normalize("NFKC", text)
    units: list[str] = []
    patterns = [
        ("USD", r"\$|美元|美金|\bUSD\b"),
        ("CAD", r"加币|加元|\bCAD\b"),
        ("HKD", r"港币|港元|\bHKD\b"),
        ("AUD", r"澳币|澳元|\bAUD\b"),
        ("EUR", r"€|欧元|\bEUR\b"),
        ("GBP", r"£|英镑|\bGBP\b"),
        ("JPY", r"日元|\bJPY\b"),
        ("KRW", r"韩元|\bKRW\b"),
        ("TWD", r"新台币|台币|\bTWD\b"),
        ("CHF", r"瑞郎|\bCHF\b"),
        ("SGD", r"新币|新加坡元|\bSGD\b"),
        ("CNY", r"人民币|\bCNY\b|\bRMB\b"),
    ]
    for label, pattern in patterns:
        units.extend([label] * len(re.findall(pattern, normalized, flags=re.IGNORECASE)))
    basis_points = len(re.findall(r"(?<![A-Za-z])bps?\b|基点", normalized, flags=re.IGNORECASE))
    percentage_points = len(re.findall(r"百分点", normalized))
    return tuple(sorted(units)), basis_points, percentage_points


_CURRENCY_WORDS = (
    "美元", "美金", "加币", "加元", "港币", "港元", "澳币", "澳元",
    "欧元", "英镑", "日元", "韩元", "新台币", "台币", "瑞郎",
    "新币", "新加坡元", "人民币",
)


def _currency_word_tokens(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", text)
    return tuple(sorted(
        token
        for token in _CURRENCY_WORDS
        for _ in re.finditer(re.escape(token), normalized)
    ))


# Brand/product/technical tokens such as TakeMe2Space, B2B or P2P should
# pronounce the embedded linker "2" as English "to" for Fish only. Keep the
# source/display/subtitle spelling unchanged.
_ASCII_2_LINK_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z0-9]*[A-Za-z]2[A-Za-z][A-Za-z0-9]*)(?![A-Za-z0-9])"
)
_ASCII_2_LINK_INNER_RE = re.compile(r"(?<=[A-Za-z])2(?=[A-Za-z])")
# Chemical formulas and ESG gas notations where "2" is a subscript digit, not English "to".
_CHEMICAL_2_EXCLUSION_RE = re.compile(
    r"^(?:H2O2?|H2S(?:O4)?|H2CO3|CO2e|N2O\d?|NO2x|CH2O|C2H\d+|"
    r"Fe2O3|Al2O3|Cr2O3|B2O3|P2O5|N2O5|Na2O|Na2CO3|K2O|K2CO3|"
    r"Li2O|Li2CO3|SO2Cl2|Cl2O)$"
)


def _spoken_link_2_to(token: str) -> str:
    return _ASCII_2_LINK_INNER_RE.sub("to", token)


def _is_exact_2_to_spoken_link(original: str, spoken: str) -> bool:
    return (
        _ASCII_2_LINK_TOKEN_RE.fullmatch(original) is not None
        and _spoken_link_2_to(original) == spoken
        and spoken != original
    )


def _required_2_to_links(text: str) -> list[tuple[str, str]]:
    return [
        (match.group(1), _spoken_link_2_to(match.group(1)))
        for match in _ASCII_2_LINK_TOKEN_RE.finditer(text)
        if _CHEMICAL_2_EXCLUSION_RE.fullmatch(match.group(1)) is None
    ]


# ASCII English/alphanumeric tokens whose numeric suffix is joined by a hyphen
# stay English inside Fish TTS. Examples: GLP-1 -> GLP-one, GPT-4 -> GPT-four,
# COVID-19 -> COVID-nineteen. This rule is TTS-only and takes precedence over
# the generic Chinese numeric-pronunciation conversion for the matched token.
_ASCII_ENGLISH_HYPHEN_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z][A-Za-z0-9]*)*-(\d+(?:\.\d+)?))(?![A-Za-z0-9])"
)
_ENGLISH_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen",
)
_ENGLISH_TENS = {
    20: "twenty", 30: "thirty", 40: "forty", 50: "fifty",
    60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety",
}
_ENGLISH_SCALES = (
    (1_000_000_000_000, "trillion"),
    (1_000_000_000, "billion"),
    (1_000_000, "million"),
    (1_000, "thousand"),
)
_ENGLISH_DIGIT_WORDS = tuple(_ENGLISH_ONES[:10])


def _english_integer_words(value: int) -> str:
    if value < 0:
        return "minus " + _english_integer_words(-value)
    if value < 20:
        return _ENGLISH_ONES[value]
    if value < 100:
        tens = (value // 10) * 10
        remainder = value % 10
        return _ENGLISH_TENS[tens] + (f"-{_ENGLISH_ONES[remainder]}" if remainder else "")
    if value < 1000:
        hundreds = value // 100
        remainder = value % 100
        return f"{_ENGLISH_ONES[hundreds]} hundred" + (
            f" {_english_integer_words(remainder)}" if remainder else ""
        )
    for scale, name in _ENGLISH_SCALES:
        if value >= scale:
            leading, remainder = divmod(value, scale)
            return f"{_english_integer_words(leading)} {name}" + (
                f" {_english_integer_words(remainder)}" if remainder else ""
            )
    raise ValueError(f"English TTS integer suffix is too large: {value}")


def _english_number_words(number_text: str) -> str:
    if "." in number_text:
        integer_text, fractional_text = number_text.split(".", 1)
        integer_words = _english_integer_words(int(integer_text or "0"))
        fractional_words = " ".join(_ENGLISH_DIGIT_WORDS[int(ch)] for ch in fractional_text)
        return f"{integer_words} point {fractional_words}"
    if len(number_text) > 1 and number_text.startswith("0"):
        return " ".join(_ENGLISH_DIGIT_WORDS[int(ch)] for ch in number_text)
    return _english_integer_words(int(number_text))


def _spoken_english_hyphen_number(token: str) -> str:
    match = _ASCII_ENGLISH_HYPHEN_NUMBER_RE.fullmatch(token)
    if match is None:
        return token
    number_text = match.group(2)
    prefix = token[:-len(number_text)]
    return prefix + _english_number_words(number_text)


def _is_exact_english_hyphen_number(original: str, spoken: str) -> bool:
    return (
        _ASCII_ENGLISH_HYPHEN_NUMBER_RE.fullmatch(original) is not None
        and _spoken_english_hyphen_number(original) == spoken
        and spoken != original
    )


def _required_english_hyphen_numbers(text: str) -> list[tuple[str, str]]:
    return [
        (match.group(1), _spoken_english_hyphen_number(match.group(1)))
        for match in _ASCII_ENGLISH_HYPHEN_NUMBER_RE.finditer(text)
    ]


def _validate_pronunciation_numeric_equivalence(
    original: str, spoken: str, seg_id: str, replacement_index: int
) -> None:
    # Stage 2 uses pronunciation replacements for both Arabic and Chinese numeric
    # forms. Only skip replacements whose original contains no numeric meaning.
    original_tokens = _numeric_tokens(original)
    if not original_tokens:
        return
    spoken_tokens = _numeric_tokens(spoken)
    if not spoken_tokens or original_tokens != spoken_tokens:
        raise ValueError(
            f"segment {seg_id} replacement {replacement_index} changes numeric meaning: "
            f"{original!r} -> {spoken!r}"
        )

    if _financial_units(original) != _financial_units(spoken):
        raise ValueError(
            f"segment {seg_id} replacement {replacement_index} changes numeric unit meaning: "
            f"{original!r} -> {spoken!r}"
        )

    # TTS-only numeric pronunciation may render a symbol/code as a spoken
    # currency name, but an existing currency name in the source is wording,
    # not a numeric pronunciation target. Preserve that exact wording.
    original_currency_words = _currency_word_tokens(original)
    if original_currency_words and original_currency_words != _currency_word_tokens(spoken):
        raise ValueError(
            f"segment {seg_id} replacement {replacement_index} changes currency wording: "
            f"{original!r} -> {spoken!r}"
        )


def apply_declared_replacements(display_text: str, replacements: list[dict], seg_id: str) -> str:
    expected = display_text
    for index, replacement in enumerate(replacements):
        if not isinstance(replacement, dict):
            raise ValueError(f"segment {seg_id} replacement {index} must be an object")
        original = str(replacement.get("original", ""))
        spoken = str(replacement.get("spoken", ""))
        kind = str(replacement.get("kind", "pronunciation"))
        if kind not in {"pronunciation", "spoken_link", "english_number"}:
            raise ValueError(
                f"segment {seg_id} replacement {index} kind must be pronunciation, spoken_link or english_number"
            )
        if not original or not spoken:
            raise ValueError(f"segment {seg_id} replacement {index} needs original and spoken")
        # Numeric meaning is immutable regardless of replacement label, except
        # for the two narrowly defined Fish-only English rules: embedded 2 -> to
        # and an English/alphanumeric hyphen-number suffix -> English number words.
        if kind == "spoken_link":
            if not _is_exact_2_to_spoken_link(original, spoken):
                _validate_pronunciation_numeric_equivalence(original, spoken, seg_id, index)
        elif kind == "english_number":
            if not _is_exact_english_hyphen_number(original, spoken):
                raise ValueError(
                    f"segment {seg_id} replacement {index} must preserve an English hyphen-number token "
                    f"with its numeric suffix spoken in English: {original!r} -> {spoken!r}"
                )
        else:
            _validate_pronunciation_numeric_equivalence(original, spoken, seg_id, index)
        if original not in expected:
            raise ValueError(
                f"segment {seg_id} replacement {index} original text not found: {original!r}"
            )
        expected = expected.replace(original, spoken, 1)
    return expected


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate narration manifest against the original supplied body text"
    )
    parser.add_argument("manifest")
    args = parser.parse_args()

    path = Path(args.manifest)
    data = json.loads(path.read_text(encoding="utf-8"))
    source_body = str(data.get("source_body_text", "")).strip()
    from pipeline.io import is_narration_heading
    if any(is_narration_heading(line) for line in source_body.splitlines()):
        raise ValueError("Slide/Scene headings must be excluded from narration before Fish")
    if not source_body:
        raise ValueError("manifest must include non-empty source_body_text copied from the user's narration")

    if data.get("closing_appended"):
        raise ValueError("pipeline-owned closing text is forbidden; narration must come only from the supplied source")

    segments = data.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("manifest must contain ordered segments")

    ids: set[str] = set()
    body_display_parts: list[str] = []
    declared_replacement_count = 0
    tts_tags: list[str] = []

    for index, seg in enumerate(segments):
        if not isinstance(seg, dict):
            raise ValueError(f"segment {index} must be an object")

        seg_id = str(seg.get("id", "")).strip()
        if not seg_id:
            raise ValueError(f"segment {index} is missing id")
        if seg_id in ids:
            raise ValueError(f"duplicate segment id: {seg_id}")
        ids.add(seg_id)

        display_text = str(seg.get("display_text", "")).strip()
        tts_text = str(seg.get("tts_text", "")).strip()
        if not display_text:
            raise ValueError(f"segment {seg_id} has empty display_text")
        if not tts_text:
            raise ValueError(f"segment {seg_id} has empty tts_text")

        tts_tags.extend(extract_fish_tags(tts_text))

        replacements = seg.get("tts_replacements", [])
        if replacements is None:
            replacements = []
        if not isinstance(replacements, list):
            raise ValueError(f"segment {seg_id} tts_replacements must be a list")
        declared_replacement_count += len(replacements)

        required_links = ([] if seg.get('scene_id') == 'hook' else _required_2_to_links(display_text))
        declared_links = [
            (str(item.get("original", "")), str(item.get("spoken", "")))
            for item in replacements
            if isinstance(item, dict) and str(item.get("kind", "pronunciation")) == "spoken_link"
            and _is_exact_2_to_spoken_link(
                str(item.get("original", "")), str(item.get("spoken", ""))
            )
        ]
        remaining_links = list(declared_links)
        for required in required_links:
            if required not in remaining_links:
                raise ValueError(
                    f"segment {seg_id} embedded English 2-link {required[0]!r} must be "
                    f"sent to Fish as {required[1]!r} using a spoken_link replacement"
                )
            remaining_links.remove(required)

        required_english_numbers = ([] if seg.get('scene_id') == 'hook' else _required_english_hyphen_numbers(display_text))
        declared_english_numbers = [
            (str(item.get("original", "")), str(item.get("spoken", "")))
            for item in replacements
            if isinstance(item, dict) and str(item.get("kind", "pronunciation")) == "english_number"
            and _is_exact_english_hyphen_number(
                str(item.get("original", "")), str(item.get("spoken", ""))
            )
        ]
        remaining_english_numbers = list(declared_english_numbers)
        for required in required_english_numbers:
            if required not in remaining_english_numbers:
                raise ValueError(
                    f"segment {seg_id} English hyphen-number token {required[0]!r} must be "
                    f"sent to Fish as {required[1]!r} using an english_number replacement"
                )
            remaining_english_numbers.remove(required)

        expected_spoken = apply_declared_replacements(display_text, replacements, seg_id)
        actual_spoken = remove_fish_tags(tts_text)
        if normalize_for_integrity(actual_spoken) != normalize_for_integrity(expected_spoken):
            raise ValueError(
                f"segment {seg_id} tts_text differs from display_text beyond declared "
                "pronunciation/spoken-link replacements"
            )

        body_display_parts.append(display_text)

    source_tags = extract_fish_tags(source_body)
    if tts_tags != source_tags:
        raise ValueError(
            "Fish tags in tts_text must exactly preserve the supplied narration tags in order"
        )
    validate_fish_tag_positions(source_body, segments)

    actual_body = normalize_for_integrity("".join(body_display_parts))
    expected_body = normalize_for_integrity(remove_fish_tags(source_body))
    if actual_body != expected_body:
        mismatch_at = 0
        for mismatch_at, (a, b) in enumerate(zip(actual_body, expected_body)):
            if a != b:
                break
        else:
            mismatch_at = min(len(actual_body), len(expected_body))
        context_start = max(0, mismatch_at - 30)
        context_end = mismatch_at + 30
        raise ValueError(
            "body display_text does not reconstruct source_body_text in the same order "
            f"(first mismatch near normalized char {mismatch_at}; "
            f"actual={actual_body[context_start:context_end]!r}, "
            f"expected={expected_body[context_start:context_end]!r})"
        )

    result = {
        "ok": True,
        "segments": len(segments),
        "closing_appended": False,
        "body_integrity": True,
        "unique_segment_ids": True,
        "fish_tags_preserved": True,
        "tts_equivalence_valid": True,
        "declared_tts_replacements": declared_replacement_count,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"manifest validation failed: {exc}", file=sys.stderr)
        raise SystemExit(2)
