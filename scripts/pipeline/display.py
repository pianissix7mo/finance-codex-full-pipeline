"""Display normalization and narration-grounded numeric truth. Never rewrite card copy."""
import re
from .io import Blocked

_CN_DIGITS = {
    '零': 0, '〇': 0, '○': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
    '五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
}
_CN_SMALL_UNITS = {'十': 10, '百': 100, '千': 1000}
_CN_LARGE_UNITS = {'万': 10_000, '亿': 100_000_000, '兆': 1_000_000_000_000}
_CN_NUMBER_CHARS = '零〇○一二两三四五六七八九十百千万亿兆点负正'
_CN_NUMBER_RE = rf'[{_CN_NUMBER_CHARS}]+'
_CN_EXACT_NUMBER_START = rf'(?<![0-9{_CN_NUMBER_CHARS}数几多余来])'


def _parse_chinese_integer(value):
    if not value:
        return 0
    if all(ch in _CN_DIGITS for ch in value):
        return int(''.join(str(_CN_DIGITS[ch]) for ch in value))

    for unit_char in ('兆', '亿', '万'):
        if unit_char in value:
            left, right = value.split(unit_char, 1)
            left_value = _parse_chinese_integer(left) if left else 1
            right_value = _parse_chinese_integer(right) if right else 0
            return left_value * _CN_LARGE_UNITS[unit_char] + right_value

    total = 0
    number = 0
    for ch in value:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch in _CN_SMALL_UNITS:
            if number == 0:
                number = 1
            total += number * _CN_SMALL_UNITS[ch]
            number = 0
        else:
            raise ValueError(f'Unsupported Chinese numeric character: {ch}')
    return total + number


def _chinese_number_to_ascii(token, *, preserve_terminal_large=False, group=False):
    token = token.strip()
    sign = ''
    if token.startswith('负'):
        sign, token = '-', token[1:]
    elif token.startswith('正'):
        sign, token = '+', token[1:]
    if not token:
        raise ValueError('Empty Chinese number')

    if preserve_terminal_large:
        for unit in ('万亿', '兆', '亿', '万'):
            if token.endswith(unit):
                prefix = token[:-len(unit)]
                if prefix and not any(ch in _CN_LARGE_UNITS for ch in prefix):
                    return sign + _chinese_number_to_ascii(prefix, group=False) + unit
                break

    if '点' in token:
        if token.count('点') != 1:
            raise ValueError('Invalid Chinese decimal')
        integer_part, decimal_part = token.split('点', 1)
        if not decimal_part or any(ch not in _CN_DIGITS for ch in decimal_part):
            raise ValueError('Invalid Chinese decimal fraction')
        integer_value = _parse_chinese_integer(integer_part) if integer_part else 0
        fraction = ''.join(str(_CN_DIGITS[ch]) for ch in decimal_part)
        return f'{sign}{integer_value}.{fraction}'

    integer_value = _parse_chinese_integer(token)
    rendered = f'{integer_value:,}' if group else str(integer_value)
    return sign + rendered


def _normalize_display_text(text):
    """Use readable Arabic numerals in visible text only; narration/TTS stays untouched."""
    def percent_repl(match):
        token = match.group(1)
        if re.fullmatch(r'[+-]?\d[\d,]*(?:\.\d+)?', token):
            value = token
        else:
            value = _chinese_number_to_ascii(token)
        return value + '%'

    text = re.sub(
        rf'百分之\s*([+-]?\d[\d,]*(?:\.\d+)?|{_CN_NUMBER_RE})',
        percent_repl,
        text,
    )

    def year_repl(match):
        try:
            return _chinese_number_to_ascii(match.group(1)) + match.group(2)
        except ValueError:
            # '一点年龄' is prose, not a decimal year. Preserve original text.
            return match.group(0)

    text = re.sub(
        rf'{_CN_EXACT_NUMBER_START}({_CN_NUMBER_RE})(财年|年)',
        year_repl,
        text,
    )

    currency = r'(?:美元|加元|日元|人民币|欧元|英镑|港元|澳元|韩元|新台币|台币|瑞郎|新加坡元|元)'
    def money_repl(match):
        token = match.group(1)
        return _chinese_number_to_ascii(token, preserve_terminal_large=True, group=True) + match.group(2)

    # A Chinese scale unit after an approximate Arabic amount is not a
    # standalone number: keep "500多亿美元" instead of "500多100,000,000美元".
    # Likewise protect "200余万美元" and "30来万人民币".
    money_number_start = rf'(?<![0-9{_CN_NUMBER_CHARS}数几多余来])'
    text = re.sub(
        rf'{money_number_start}({_CN_NUMBER_RE})({currency})',
        money_repl,
        text,
    )

    # Technical/product identifiers written as mixed Latin + Chinese numerals:
    # V九百 -> V900, Qwen四点五 -> Qwen4.5, HBM四E -> HBM4E.
    def technical_repl(match):
        return match.group(1) + match.group(2) + _chinese_number_to_ascii(
            match.group(3), preserve_terminal_large=True
        )

    technical_prefixes = r'(?:Qwen|GPT|Luna|Astra|Claude|Gemini|iPhone|RTX|NVL|HBM|MI|S&P|V)'
    text = re.sub(
        rf'(?<![A-Za-z0-9])({technical_prefixes})(\s*)({_CN_NUMBER_RE})',
        technical_repl,
        text,
        flags=re.I,
    )

    # Convert common measurable quantities/counters while leaving idioms such as
    # “一口气” or list markers such as “一是/二是” in Chinese.
    natural_counter_units = (
        r'(?:个|张|家|台|层|颗|枚|条|项|人|名|位|套|份|次|只|座|架|笔|款)'
    )
    quantity_units = (
        r'(?:倍|个|张|家|台|层|颗|枚|条|项|人|天|小时|分钟|秒|基点|参数|'
        r'GW|MW|kW|W|GB|TB|PB|GHz|MHz|nm)'
    )
    def quantity_repl(match):
        token = match.group(1)
        # Natural phrases such as “点个赞 / 点个关注” can match the broad
        # Chinese-number character class because 点 is also a decimal marker.
        # Require at least one actual numeric digit/unit before converting.
        if token.startswith('点') or not any(
                ch in _CN_DIGITS or ch in _CN_SMALL_UNITS or ch in _CN_LARGE_UNITS
                for ch in token):
            return token
        # Adjacent non-zero Chinese digits commonly express an approximate
        # range (两三家、三五家、七八个), not a positional integer like 23/35/78.
        if re.match(r'^[一二两三四五六七八九]{2}', token):
            return token
        # Keep small ordinary counts in natural Chinese rather than "1家/2个".
        if '点' not in token and not token.startswith(('负', '正')):
            amount = _parse_chinese_integer(token)
            if 1 <= amount <= 9 and re.match(rf'\s*{natural_counter_units}', match.string[match.end():]):
                if token == '二' and match.string[match.start()-1:match.start()] != '第':
                    return '两'
                return token
        return _chinese_number_to_ascii(token, preserve_terminal_large=True)

    text = re.sub(
        rf'{_CN_EXACT_NUMBER_START}({_CN_NUMBER_RE})(?=\s*{quantity_units})',
        quantity_repl,
        text,
        flags=re.I,
    )
    # Also handle manifests that already supply "1个/2家" as digits.
    # Decimal quantities, years, amounts and identifiers remain unchanged.
    digits = {'1': '一', '2': '两', '3': '三', '4': '四', '5': '五',
              '6': '六', '7': '七', '8': '八', '9': '九'}
    text = re.sub(
        rf'(?<![A-Za-z0-9_.+-])([1-9])(?=\s*{natural_counter_units})',
        lambda m: ('二' if m.string[m.start()-1:m.start()] == '第' and m.group(1) == '2'
                   else digits[m.group(1)]),
        text,
    )
    return text
