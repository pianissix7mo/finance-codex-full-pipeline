#!/usr/bin/env python3
"""Deterministic Fish-only pronunciation normalization for mixed numeric/ASCII tokens."""
from decimal import Decimal
import re

_ZH = "零一二三四五六七八九"
_SMALL = ("", "十", "百", "千")
_BIG = ("", "万", "亿", "万亿")
_NUM = r"[+-]?\d[\d,]*(?:\.\d+)?"

_CURRENCY = {
    "USD": "美元", "CAD": "加元", "EUR": "欧元", "GBP": "英镑",
    "JPY": "日元", "CNY": "人民币", "RMB": "人民币",
    "HKD": "港元", "AUD": "澳元",
}
_UNIT = {
    "kWh": "千瓦时", "MWh": "兆瓦时", "GWh": "吉瓦时", "TWh": "太瓦时",
    "kW": "千瓦", "KW": "千瓦", "MW": "兆瓦", "GW": "吉瓦", "TW": "太瓦",
    "Wh": "瓦时", "W": "瓦",
    "kHz": "千赫兹", "MHz": "兆赫兹", "GHz": "吉赫兹", "Hz": "赫兹",
    "Kbps": "千比特每秒", "Mbps": "兆比特每秒",
    "Gbps": "吉比特每秒", "Tbps": "太比特每秒",
    "KB": "千字节", "MB": "兆字节", "GB": "吉字节",
    "TB": "太字节", "PB": "拍字节",
    "nm": "纳米", "mm": "毫米", "cm": "厘米", "km": "公里",
    "kg": "公斤", "ms": "毫秒", "mph": "英里每小时",
}
_TIME = {
    "h": "小时", "hr": "小时", "hrs": "小时",
    "d": "天", "day": "天", "days": "天",
    "y": "年", "yr": "年", "yrs": "年",
}
_EN_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
)
_EN_TENS = {
    20: "twenty", 30: "thirty", 40: "forty", 50: "fifty",
    60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety",
}


def _integer_to_chinese(value: int) -> str:
    value = int(value)
    if value == 0:
        return "零"
    if value < 0:
        return "负" + _integer_to_chinese(-value)
    if value >= 10 ** 16:
        return "".join(_ZH[int(ch)] for ch in str(value))

    groups = []
    remaining = value
    while remaining:
        groups.append(remaining % 10000)
        remaining //= 10000

    def group_text(group: int, out_prefix: bool) -> str:
        out = []
        zero_pending = False
        for pos in range(3, -1, -1):
            digit = (group // (10 ** pos)) % 10
            if digit:
                if zero_pending and out:
                    out.append("零")
                out.append(_ZH[digit] + _SMALL[pos])
                zero_pending = False
            elif out:
                zero_pending = True
        text = "".join(out)
        return text[1:] if text.startswith("一十") and not out_prefix else text

    out = []
    zero_pending = False
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if group == 0:
            if out:
                zero_pending = True
            continue
        if out and (zero_pending or group < 1000) and out[-1] != "零":
            out.append("零")
        out.append(group_text(group, bool(out)) + _BIG[index])
        zero_pending = False
    return "".join(out)


def _number_to_chinese(raw: str, *, digit_by_digit: bool = False) -> str:
    raw = str(raw).strip().replace(",", "")
    sign = ""
    if raw[:1] in "+-":
        sign = "正" if raw[0] == "+" else "负"
        raw = raw[1:]
    if digit_by_digit:
        return sign + "".join(
            "点" if ch == "." else _ZH[int(ch)]
            for ch in raw if ch.isdigit() or ch == "."
        )
    if "." in raw:
        whole, fraction = raw.split(".", 1)
        return (
            sign + _integer_to_chinese(int(whole or "0")) + "点"
            + "".join(_ZH[int(ch)] for ch in fraction)
        )
    return sign + _integer_to_chinese(int(raw or "0"))


def _percent_to_chinese(raw: str) -> str:
    raw = str(raw).strip()
    sign = ""
    if raw[:1] in "+-":
        sign = "正" if raw[0] == "+" else "负"
        raw = raw[1:]
    return sign + "百分之" + _number_to_chinese(raw)



# Repair calendar-year speech against the authoritative, unmodified narration.
# Stage 2 may already have expanded "2009年" into "两千零九年"; ordinary
# numeric normalization cannot recognize that as a four-digit year anymore.
_YEAR_SOURCE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:FY[ \t]*(?P<fy>\d{4})(?![A-Za-z0-9])"
    r"|(?P<date>\d{4})[/-]\d{1,2}[/-]\d{1,2}(?!\d)"
    r"|(?P<quarter>\d{4})[ \t]*Q[1-4](?![A-Za-z0-9])"
    r"|(?P<plain>\d{4})[ \t]*(?P<unit>财年|年度|年))",
    re.I,
)
_YEAR_TTS_RE = re.compile(
    r"(?<![0-9零〇一二两三四五六七八九十百千万亿])"
    r"(?:\d{4}|[零〇一二两三四五六七八九十百千万亿]{2,16})"
    r"[ \t]*(财年|年度|年)"
)


def normalize_calendar_years(text: str, display_text: str) -> str:
    """Restore digit-by-digit calendar years only when source-year spans align."""
    expected = [
        (match.group("fy") or match.group("date") or match.group("quarter")
         or match.group("plain"),
         "财年" if match.group("fy") else (match.group("unit") or "年"))
        for match in _YEAR_SOURCE_RE.finditer(display_text)
    ]
    if not expected:
        return text
    matches = list(_YEAR_TTS_RE.finditer(text))
    # Never guess which occurrence is a date if extra Chinese cardinal
    # "年" durations appear in the same beat.
    if len(matches) != len(expected) or any(
        match.group(1) != unit for match, (_, unit) in zip(matches, expected)
    ):
        return text
    pieces = []
    cursor = 0
    for match, (year, unit) in zip(matches, expected):
        pieces.extend((text[cursor:match.start()],
                       _number_to_chinese(year, digit_by_digit=True) + unit))
        cursor = match.end()
    pieces.append(text[cursor:])
    return "".join(pieces)


def _english_integer(value: int) -> str:
    if value < 20:
        return _EN_ONES[value]
    if value < 100:
        tens = (value // 10) * 10
        remainder = value % 10
        return _EN_TENS[tens] + (("-" + _EN_ONES[remainder]) if remainder else "")
    if value < 1000:
        remainder = value % 100
        return (
            _EN_ONES[value // 100] + " hundred"
            + ((" " + _english_integer(remainder)) if remainder else "")
        )
    return " ".join(_EN_ONES[int(ch)] for ch in str(value))


# Uppercase hyphenated IDs with at least three digits (e.g. a bacterial
# strain YLGB-1496) are identifiers, not English cardinal quantities.
# Preserve manuscript/subtitle spellings: this applies only to Fish input.
_IDENTIFIER_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Z]{2,})-(\d{3,6})(?![A-Za-z0-9])"
)
_IDENTIFIER_EN_WORDS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven",
    "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
    "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
    "eighty", "ninety", "hundred", "thousand", "million", "and",
)
_IDENTIFIER_EN_WORD = r"(?:" + "|".join(
    sorted(_IDENTIFIER_EN_WORDS, key=len, reverse=True)
) + r")(?![A-Za-z])"


def normalize_source_identifier_numbers(text: str, display_text: str) -> str:
    """Fix upstream English-expanded ID digits using authoritative display text.

    Only rewrite an English number-word sequence when the original has one
    unambiguous numeric suffix for that identifier prefix. This avoids
    mistaking ordinary English prose or multiple distinct codes for an ID.
    """
    codes: dict[str, set[str]] = {}
    for match in _IDENTIFIER_NUMBER_RE.finditer(display_text):
        codes.setdefault(match.group(1), set()).add(match.group(2))
    for prefix, values in codes.items():
        if len(values) != 1:
            continue
        digits = next(iter(values))
        spoken = prefix + " " + _number_to_chinese(digits, digit_by_digit=True)
        pattern = re.compile(
            rf"(?<![A-Za-z0-9]){re.escape(prefix)}"
            rf"(?:[ \t]*-[ \t]*|[ \t]+)"
            rf"{_IDENTIFIER_EN_WORD}(?:[ \t-]+{_IDENTIFIER_EN_WORD})*"
            rf"(?![A-Za-z0-9])",
            re.I,
        )
        text = pattern.sub(lambda _: spoken, text)
    return text


def _english_number(raw: str) -> str:
    if "." in raw:
        whole, fraction = raw.split(".", 1)
        return (
            _english_integer(int(whole or "0")) + " point "
            + " ".join(_EN_ONES[int(ch)] for ch in fraction)
        )
    if len(raw) > 1 and raw.startswith("0"):
        return " ".join(_EN_ONES[int(ch)] for ch in raw)
    return _english_integer(int(raw))


def _scale_to_chinese(raw: str, scale: str) -> str:
    scale = scale.upper()
    if scale == "T":
        return _number_to_chinese(raw) + "万亿"
    factor = {"K": 1000, "M": 1_000_000, "B": 1_000_000_000}[scale]
    value = Decimal(raw.replace(",", "")) * factor
    if value == value.to_integral_value():
        return _integer_to_chinese(int(value))
    return _number_to_chinese(raw) + " " + scale



# A deliberately small, deterministic vocabulary for common algorithmic
# complexity formulas. Only Fish-bound text changes; narration and subtitles
# still retain their exact source expressions.
_BIG_O_START_RE = re.compile(r"(?<![A-Za-z0-9_])O[ \t]*\(")
_TWO_POWER_RE = re.compile(
    r"(?<![A-Za-z0-9_])2\s*\^\s*"
    r"(?:\(\s*([-+−]?\d{1,4})\s*\)|\{\s*([-+−]?\d{1,4})\s*\}|([-+−]?\d{1,4}))"
    r"(?![A-Za-z0-9_])"
)


def _spoken_big_o_inner(expression: str) -> str | None:
    compact = re.sub(r"\s+", "", expression).lower()
    compact = compact.replace(r"\log", "log").replace(r"\kappa", "k")
    compact = compact.replace("κ", "k").replace("−", "-")
    compact = compact.replace("{", "(").replace("}", ")")
    compact = compact.replace("²", "^2").replace("³", "^3").replace("¹", "^1")
    compact = compact.replace("*", "").replace("×", "").replace("·", "")

    if compact == "n":
        return "N 的线性量级"
    if compact == "nlogn":
        return "N 乘以 N 的对数量级"
    if compact == "nlognloglogn":
        return "N 乘以 N 的对数，再乘以 N 的双重对数这个量级"
    if compact == "n(logn)^(1-k)":
        return "N 乘以 N 的对数的“一减 K”次方量级"

    power = re.fullmatch(r"n\^(\d+(?:\.\d+)?)", compact)
    if power is None:
        return None
    exponent = power.group(1)
    if exponent == "2":
        return "N 的平方量级"
    if exponent == "3":
        return "N 的立方量级"
    return "N 的" + _number_to_chinese(exponent) + "次方量级"


def normalize_big_o_formulas(text: str) -> str:
    """Speak supported Big-O formulas semantically, never their punctuation."""
    parts = []
    cursor = 0
    while match := _BIG_O_START_RE.search(text, cursor):
        opening = match.end() - 1
        depth = 0
        closing = None
        for index in range(opening, min(len(text), opening + 160)):
            if text[index] == "(":
                depth += 1
            elif text[index] == ")":
                depth -= 1
                if depth == 0:
                    closing = index
                    break
        if closing is None:
            parts.append(text[cursor:match.end()])
            cursor = match.end()
            continue
        spoken = _spoken_big_o_inner(text[opening + 1:closing])
        parts.append(text[cursor:match.start()])
        parts.append(spoken if spoken is not None else text[match.start():closing + 1])
        cursor = closing + 1
    parts.append(text[cursor:])
    return "".join(parts)


def normalize_simple_integer_powers(text: str) -> str:
    """Read the precise expression 2^(-182) as 二的负一百八十二次方."""
    def speak(match: re.Match) -> str:
        exponent = next(group for group in match.groups() if group is not None)
        return "二的" + _number_to_chinese(exponent.replace("−", "-")) + "次方"
    return _TWO_POWER_RE.sub(speak, text)


_CHEMICAL_2_EXCLUSION_RE = re.compile(
    r"^(?:H2O2?|H2S(?:O4)?|H2CO3|CO2e|N2O\d?|NO2x|CH2O|C2H\d+|"
    r"Fe2O3|Al2O3|Cr2O3|B2O3|P2O5|N2O5|Na2O|Na2CO3|K2O|K2CO3|"
    r"Li2O|Li2CO3|SO2Cl2|Cl2O)$"
)
_SIGNED_NUM = r"(?:(?<![A-Za-z0-9.,万亿兆%％])[+-])?\d[\d,]*(?:\.\d+)?"


def normalize_mixed_tts_text(text: str, *, legacy_compat: bool = False) -> str:
    """Normalize every Fish-bound mixed numeric/ASCII token without changing display text."""
    num_re = _NUM if legacy_compat else _SIGNED_NUM
    text = normalize_big_o_formulas(text)
    text = normalize_simple_integer_powers(text)
    # ID numbers are spoken digit-by-digit in Mandarin (YLGB-1496 -> YLGB 一四九六).
    text = _IDENTIFIER_NUMBER_RE.sub(
        lambda m: m.group(1) + " " + _number_to_chinese(m.group(2), digit_by_digit=True),
        text,
    )
    # English-only exceptions first.
    if legacy_compat:
        text = re.sub(r"(?<=[A-Za-z])2(?=[A-Za-z])", "to", text)
    else:
        text = re.sub(
            r"(?<![A-Za-z0-9])([A-Za-z0-9]*[A-Za-z]2[A-Za-z][A-Za-z0-9]*)(?![A-Za-z0-9])",
            lambda m: (
                m.group(1)
                if _CHEMICAL_2_EXCLUSION_RE.fullmatch(m.group(1))
                else re.sub(r"(?<=[A-Za-z])2(?=[A-Za-z])", "to", m.group(1))
            ),
            text,
        )
    text = re.sub(
        r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z][A-Za-z0-9]*)*-)"
        r"(\d+(?:\.\d+)?)(?![A-Za-z0-9])",
        lambda m: m.group(1) + _english_number(m.group(2)),
        text,
    )
    if not legacy_compat:
        # Hyphenated alphanumeric model/parameter identifiers with a letter suffix
        # (GPT-4o, GPT-4V, Qwen-72B, Llama-3.1-8B, F-16V): never parse "-" as minus
        # or "B/M/K" as a Chinese currency scale.
        text = re.sub(
            r"(?<=[A-Za-z])-(\d+(?:\.\d+)?)([A-Za-z]+)(?![A-Za-z0-9])",
            lambda m: "-" + _english_number(m.group(1)) + " " + m.group(2),
            text,
        )
    text = re.sub(
        r"(?<![A-Za-z0-9])10-([KQ])(?![A-Za-z0-9])",
        lambda m: "十 " + m.group(1).upper(),
        text,
        flags=re.I,
    )

    # Version/date/fiscal forms.
    text = re.sub(
        r"(?<![A-Za-z0-9])[vV](\d+(?:\.\d+){1,3})(?![A-Za-z0-9])",
        lambda m: "版本" + "点".join(_number_to_chinese(part) for part in m.group(1).split(".")),
        text,
    )
    text = re.sub(
        r"(?<!\d)(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?!\d)",
        lambda m: (
            _number_to_chinese(m.group(1), digit_by_digit=True) + "年"
            + _number_to_chinese(str(int(m.group(2)))) + "月"
            + _number_to_chinese(str(int(m.group(3)))) + "日"
        ),
        text,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9])(\d{4})[ \t]*Q([1-4])(?![A-Za-z0-9])",
        lambda m: (
            _number_to_chinese(m.group(1), digit_by_digit=True) + "年第"
            + _number_to_chinese(m.group(2)) + "季度"
        ),
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9])FY\s*(\d{4})(?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1), digit_by_digit=True) + "财年",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9])Q([1-4])(?![A-Za-z0-9])",
        lambda m: "第" + _number_to_chinese(m.group(1)) + "季度",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9])([12])H(\d{2,4})(?![A-Za-z0-9])",
        lambda m: (
            _number_to_chinese(
                ("20" + m.group(2)) if len(m.group(2)) == 2 else m.group(2),
                digit_by_digit=True,
            )
            + "年" + ("上半年" if m.group(1) == "1" else "下半年")
        ),
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9])([1-4])Q(\d{2,4})(?![A-Za-z0-9])",
        lambda m: (
            _number_to_chinese(
                ("20" + m.group(2)) if len(m.group(2)) == 2 else m.group(2),
                digit_by_digit=True,
            )
            + "年第" + _number_to_chinese(m.group(1)) + "季度"
        ),
        text,
        flags=re.I,
    )

    # Codes/model identifiers whose digits should not be read as cardinals.
    text = re.sub(
        r"(?<![A-Za-z0-9])HTTP\s*-?\s*(\d{3})(?![A-Za-z0-9])",
        lambda m: "HTTP " + _number_to_chinese(m.group(1), digit_by_digit=True),
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(?<![A-Za-z0-9])RTX\s*-?\s*(\d{4})(?![A-Za-z0-9])",
        lambda m: "RTX " + _number_to_chinese(m.group(1), digit_by_digit=True),
        text,
        flags=re.I,
    )

    # Currency and finance forms.
    text = re.sub(
        r"\$\s*(" + num_re + r")([KMBT])?(?![A-Za-z0-9])",
        lambda m: (
            (_scale_to_chinese(m.group(1), m.group(2)) if m.group(2)
             else _number_to_chinese(m.group(1))) + "美元"
        ),
        text,
    )
    codes = "|".join(_CURRENCY)
    text = re.sub(
        rf"(?<![A-Za-z0-9])({codes})\s*({num_re})([KMBT])?(?![A-Za-z0-9])",
        lambda m: (
            (_scale_to_chinese(m.group(2), m.group(3)) if m.group(3)
             else _number_to_chinese(m.group(2))) + _CURRENCY[m.group(1).upper()]
        ),
        text,
        flags=re.I,
    )
    text = re.sub(rf"(>=|≥)\s*({num_re})\s*%", lambda m: "大于等于" + _percent_to_chinese(m.group(2)), text)
    text = re.sub(rf"(<=|≤)\s*({num_re})\s*%", lambda m: "小于等于" + _percent_to_chinese(m.group(2)), text)
    text = re.sub(rf">\s*({num_re})\s*%", lambda m: "大于" + _percent_to_chinese(m.group(1)), text)
    text = re.sub(rf"<\s*({num_re})\s*%", lambda m: "小于" + _percent_to_chinese(m.group(1)), text)
    text = re.sub(rf"[~～]\s*({num_re})\s*%", lambda m: "大约" + _percent_to_chinese(m.group(1)), text)
    text = re.sub(
        rf"±\s*({num_re})\s*%",
        lambda m: "正负百分之" + _number_to_chinese(m.group(1).lstrip("+-")),
        text,
    )
    text = re.sub(
        rf"({num_re})\s*%\s*[-–—~～到至]\s*({num_re})\s*%",
        lambda m: _percent_to_chinese(m.group(1)) + "到" + _percent_to_chinese(m.group(2)),
        text,
    )
    text = re.sub(
        rf"({num_re})\s*[-–—~～到至]\s*({num_re})\s*%",
        lambda m: _percent_to_chinese(m.group(1)) + "到" + _percent_to_chinese(m.group(2)),
        text,
    )
    text = re.sub(rf"({num_re})\s*%", lambda m: _percent_to_chinese(m.group(1)), text)
    text = re.sub(
        rf"({num_re})\s*(?:bps?|BP|BPS)(?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1)) + "个基点",
        text,
        flags=re.I,
    )
    text = re.sub(
        rf"({num_re})\s*[-–—~～到至]\s*({num_re})\s*[xX×](?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1)) + "到" + _number_to_chinese(m.group(2)) + "倍",
        text,
    )
    text = re.sub(
        rf"({num_re})\s*[xX×](?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1)) + "倍",
        text,
    )

    # Time, physical/technical units and temperatures.
    if legacy_compat:
        time_pattern = "|".join(sorted(_TIME, key=len, reverse=True))
        text = re.sub(
            rf"({num_re})\s*({time_pattern})(?![A-Za-z0-9])",
            lambda m: _number_to_chinese(m.group(1)) + _TIME[m.group(2).lower()],
            text,
            flags=re.I,
        )
    else:
        # Keep single-letter "d" lowercase-only so dimensional terms like 2D/3D/4D
        # are never spoken as "二天/三天/四天".
        time_ci = "|".join(sorted((k for k in _TIME if k != "d"), key=len, reverse=True))
        text = re.sub(
            rf"({num_re})\s*({time_ci})(?![A-Za-z0-9])",
            lambda m: _number_to_chinese(m.group(1)) + _TIME[m.group(2).lower()],
            text,
            flags=re.I,
        )
        text = re.sub(
            rf"({num_re})\s*(d)(?![A-Za-z0-9])",
            lambda m: _number_to_chinese(m.group(1)) + "天",
            text,
        )
    unit_pattern = "|".join(sorted((re.escape(k) for k in _UNIT), key=len, reverse=True))
    text = re.sub(
        rf"({num_re})\s*({unit_pattern})(?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1)) + _UNIT[m.group(2)],
        text,
    )
    text = re.sub(
        rf"({num_re})\s*°\s*C(?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1)) + "摄氏度",
        text,
        flags=re.I,
    )
    text = re.sub(
        rf"({num_re})\s*°\s*F(?![A-Za-z0-9])",
        lambda m: _number_to_chinese(m.group(1)) + "华氏度",
        text,
        flags=re.I,
    )

    # Remaining uppercase scale suffixes in finance prose: 500M, 4B, 1T.
    text = re.sub(
        rf"({num_re})([KMBT])(?![A-Za-z0-9])",
        lambda m: _scale_to_chinese(m.group(1), m.group(2)),
        text,
    )

    # Common calendar-year forms that survive Stage 2. Unlike quantities,
    # each digit of a year must be spoken separately, including leading zeroes.
    text = re.sub(
        r"(?<!\d)(\d{4})([ \t]*[-–—~～到至][ \t]*)(\d{4})(?=[ \t]*(?:财年|年度|年))",
        lambda m: (
            _number_to_chinese(m.group(1), digit_by_digit=True) + m.group(2)
            + _number_to_chinese(m.group(3), digit_by_digit=True)
        ),
        text,
    )
    text = re.sub(
        r"(?<!\d)(\d{4})[ \t]*(?=财年|年度|年)",
        lambda m: _number_to_chinese(m.group(1), digit_by_digit=True),
        text,
    )

    if not legacy_compat:
        # Chinese-scale ranges (400万-500万, 100亿-200亿): read the dash as "到",
        # never as a negative sign on the upper bound.
        text = re.sub(
            rf"(?<![A-Za-z0-9.,-])({num_re})[ \t]*(万亿|亿|万)[ \t]*[-–—~～][ \t]*(\d[\d,]*(?:\.\d+)?)[ \t]*(万亿|亿|万)",
            lambda m: (
                _number_to_chinese(m.group(1)) + m.group(2) + "到"
                + _number_to_chinese(m.group(3)) + m.group(4)
            ),
            text,
        )

    # Fish may split Arabic figures before Chinese quantity scales (e.g.
    # 846万亿美元). Spell out only the numeric part; leave the original
    # display text, scale and currency unit unchanged. Calendar years and
    # English model identifiers have already been handled above.
    text = re.sub(
        rf"(?<![A-Za-z0-9.,-])({num_re})[ \t]*(?=(?:万亿|亿|万))",
        lambda m: _number_to_chinese(m.group(1)),
        text,
    )

    # Final safety net: never send a raw number glued to ASCII letters.
    if legacy_compat:
        text = re.sub(
            rf"({num_re})([A-Za-z]+)(?![A-Za-z0-9])",
            lambda m: _number_to_chinese(m.group(1)) + " " + m.group(2),
            text,
        )
    else:
        text = re.sub(
            rf"([A-Za-z]*)({num_re})([A-Za-z]+)(?![A-Za-z0-9])",
            lambda m: (
                (m.group(1) + " " if m.group(1) else "")
                + _number_to_chinese(m.group(2)) + " " + m.group(3)
            ),
            text,
        )
    text = re.sub(
        rf"(?<![A-Za-z0-9])([A-Za-z]+)({num_re})(?![A-Za-z0-9])",
        lambda m: m.group(1) + " " + _number_to_chinese(m.group(2)),
        text,
    )
    return text
