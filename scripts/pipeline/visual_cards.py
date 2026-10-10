"""Authoritative ZIP card contract and ordered Fish binding."""
import copy
import math
import re

from .io import Blocked, read_json

EXPECTED_CARD_GEOMETRY = tuple((60, y, 684, 148) for y in (224, 392, 560, 728))
MAX_RENDERED_CARD_LINES = 2
_NUMBER = re.compile(r'[+-]?\d[\d,]*(?:\.\d+)?(?:[%％]|bps|bp|万|亿|兆|倍|财年|年|美元|人民币|元)?', re.I)
_LITERAL_NEWLINE_ESCAPE = re.compile(r'\\+n')


def _normalize_card_newlines(value):
    """Treat one or more literal backslashes before n as one real newline."""
    return _LITERAL_NEWLINE_ESCAPE.sub('\n', value)


def load_visual_cards(path, scene_ids):
    return validate_visual_cards(read_json(path), scene_ids)


def validate_visual_cards(data, scene_ids):
    def fail(message):
        raise Blocked('VISUAL_CARDS_CONTRACT', message)

    if not isinstance(data, dict) or set(data) != {'schema_version', 'scenes'}:
        fail('visual_cards.json requires only schema_version and scenes')
    if type(data['schema_version']) is not int or data['schema_version'] != 1:
        fail('Supported visual_cards schema_version is 1')
    scenes = data['scenes']
    if not isinstance(scenes, list) or len(scenes) != len(scene_ids):
        fail('Visual Scene count must match Long backgrounds/narration')
    for scene, scene_id in zip(scenes, scene_ids):
        if (not isinstance(scene, dict) or set(scene) != {'id', 'cards'} or scene['id'] != scene_id):
            fail('Visual Scenes must match Long Scene IDs in exact order')
        cards = scene['cards']
        if not isinstance(cards, list) or len(cards) != 4:
            fail(f'{scene_id}: exactly four ordered cards are required')
        for i, card in enumerate(cards, 1):
            if not isinstance(card, dict) or set(card) != {'text', 'fontSize', 'emphasis_terms', 'count_up'}:
                fail(f'{scene_id} card {i}: only text/fontSize/emphasis_terms/count_up are allowed')
            text, font = card['text'], card['fontSize']
            if not isinstance(text, str):
                fail(f'{scene_id} card {i}: text must be a nonempty string')
            text = _normalize_card_newlines(text)
            card['text'] = text
            if not text.strip():
                fail(f'{scene_id} card {i}: text must be a nonempty string')
            if type(font) not in {int, float} or not math.isfinite(font) or font < 24:
                fail(f'{scene_id} card {i}: fontSize must be finite and >=24')
            terms = card['emphasis_terms']
            if isinstance(terms, list):
                terms = [
                    _normalize_card_newlines(term) if isinstance(term, str) else term
                    for term in terms
                ]
                card['emphasis_terms'] = terms
            if not isinstance(terms, list) or any(
                    not isinstance(term, str) or not term.strip() or term not in text for term in terms):
                fail(f'{scene_id} card {i}: emphasis_terms must be exact text substrings')
            if type(card['count_up']) is not bool:
                fail(f'{scene_id} card {i}: count_up must be boolean')
    return data


# Match the display-only grouping performed in src/video.tsx.
# Never change the authoritative ZIP card copy or emphasis_terms.
_CARD_DISPLAY_NUMBER = re.compile(r'(?<![A-Za-z0-9_.,])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![A-Za-z0-9_]|,\d)')


def _format_card_numbers(line, preserve_standalone_year=True):
    def replace(match):
        value = match.group(1)
        if not re.fullmatch(r'[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', value):
            return value
        digits = value.lstrip('+-').split('.')[0].replace(',', '')
        after = match.string[match.end():]
        if (re.fullmatch(r'(?:19|20)\d{2}', digits) and
                (re.match(r'(?:年|年度|财年|Q[1-4])', after) or (preserve_standalone_year and line.strip() == value))):
            return value
        sign = value[0] if value.startswith(('+', '-')) else ''
        fraction = '.' + value.split('.', 1)[1] if '.' in value else ''
        grouped = re.sub(r'\B(?=(\d{3})+(?!\d))', ',', digits)
        return sign + grouped + fraction
    return _CARD_DISPLAY_NUMBER.sub(replace, line)


def _styled_units(line, terms):
    ranges = [(m.start(), m.end()) for m in _NUMBER.finditer(line)]
    emphasis = []
    for term in terms:
        start = 0
        while term and start < len(line):
            at = line.find(term, start)
            if at < 0:
                break
            emphasis.append((at, at + len(term)))
            start = at + len(term)
    return sum((0.35 if ch.isspace() else 0.58 if ord(ch) < 128 else 1.0) *
               (1.28 if any(a <= i < b for a, b in ranges) else
                1.18 if any(a <= i < b for a, b in emphasis) else 1.0)
               for i, ch in enumerate(line))


def _font_candidates(requested):
    candidates = [requested]
    font = requested - 2
    if font > 72:
        font -= math.ceil((font - 72) / 2) * 2
    while font > 24:
        candidates.append(font)
        font -= 2
    if candidates[-1] != 24:
        candidates.append(24.0)
    return candidates


def _fit_lines(lines, terms, requested):
    if not lines or len(lines) > MAX_RENDERED_CARD_LINES:
        return None
    # Measure what Remotion actually draws, including grouping commas.
    visible_lines = [_format_card_numbers(line) for line in lines]
    visible_terms = []
    for term in terms:
        grouped = _format_card_numbers(term, preserve_standalone_year=False)
        visible_terms.append(grouped if any(grouped in line for line in visible_lines)
                             else _format_card_numbers(term))
    units = max(_styled_units(line, visible_terms) for line in visible_lines)
    for font in _font_candidates(requested):
        px = max(36, math.floor(font * 0.46 + 0.5))
        py = max(22, math.floor(font * 0.32 + 0.5))
        width = max(1.0, 684 - px * 2)
        height = max(1.0, 148 - py * 2)
        needed = len(lines) * font * 1.44 + max(0, len(lines) - 1) * max(6.0, font * 0.10)
        if units * font * 1.02 <= width and needed <= height:
            return font
    return None


def _join_source_lines(lines):
    """Merge source line breaks only; preserve non-whitespace characters and order."""
    if not lines:
        return ''
    out = lines[0]
    for right in lines[1:]:
        left = out[-1:] if out else ''
        first = right[:1]
        separator = ' ' if left.isascii() and left.isalnum() and first.isascii() and first.isalnum() else ''
        out += separator + right
    return out


def _compact_to_two_lines(lines, terms, requested):
    """Collapse 3+ supplied source rows to exactly two rendered rows without rewriting copy."""
    candidates = []
    for split in range(1, len(lines)):
        compact = [_join_source_lines(lines[:split]), _join_source_lines(lines[split:])]
        fitted = _fit_lines(compact, terms, requested)
        if fitted is not None:
            balance = abs(_styled_units(compact[0], terms) - _styled_units(compact[1], terms))
            candidates.append((fitted, -balance, -split, '\n'.join(compact)))
    if not candidates:
        return None
    fitted, _, _, text = max(candidates, key=lambda item: item[:3])
    return fitted, text


def fit_card(card):
    """Fit copy mechanically with a hard two-line render limit."""
    lines = [line.strip() for line in card['text'].split('\n') if line.strip()]
    requested = float(card['fontSize'])
    terms = card['emphasis_terms']

    if len(lines) <= MAX_RENDERED_CARD_LINES:
        font = _fit_lines(lines, terms, requested)
        if font is not None:
            return font, card['text']
    else:
        compact = _compact_to_two_lines(lines, terms, requested)
        if compact is not None:
            return compact

    raise Blocked(
        'CARD_TEXT_OVERFLOW',
        'ZIP card text cannot fit within the hard two-line limit at the 24px minimum; correct the input package',
    )


def bind_cards(cards, manifest, timing):
    """The controller supplies all geometry, recipes and card i → beat i IDs."""
    scene_ids = [s['id'] for s in cards['scenes']]
    source = manifest.get('segments', [])
    segments = timing.get('segments', [])
    identity = lambda rows: [(s.get('id'), s.get('scene_id'), s.get('display_text')) for s in rows if isinstance(s, dict)]
    if not isinstance(source, list) or not isinstance(segments, list) or identity(source) != identity(segments):
        raise Blocked('TIMING_MANIFEST_MISMATCH', 'Final timing must preserve manifest segment IDs, Scenes, display text and order')
    expected = [scene_id for scene_id in scene_ids for _ in range(4)]
    normal_segments = segments[1:] if source and source[0].get('scene_id') == 'hook' else segments
    if [s.get('scene_id') for s in normal_segments if isinstance(s, dict)] != expected:
        raise Blocked('FISH_BEAT_COUNT', 'Exactly four ordered Fish beats per input Scene are required')
    if len({s.get('id') for s in segments}) != len(segments) or any(not isinstance(s.get('id'), str) or not s['id'] for s in segments):
        raise Blocked('FISH_BEAT_ID', 'Final Fish segment IDs must be unique nonempty strings')
    duration = timing.get('final_duration')
    if type(duration) not in {int, float} or not math.isfinite(duration) or duration <= 0:
        raise Blocked('FINAL_TIMING', 'Final duration must be finite and positive')
    previous_end = 0.0
    for seg in segments:
        start, end = seg.get('final_start'), seg.get('final_end')
        if any(type(x) not in {int, float} or not math.isfinite(x) for x in (start, end)):
            raise Blocked('FINAL_TIMING', 'Final beat boundaries must be finite')
        if start < previous_end or end <= start or end > duration:
            raise Blocked('FINAL_TIMING', 'Final beats must be positive, ordered, nonoverlapping and inside final duration')
        previous_end = end
    layouts = []
    for scene_index, scene in enumerate(cards['scenes']):
        blocks = []
        for i, card in enumerate(scene['cards']):
            block = copy.deepcopy(card)
            fitted_font, fitted_text = fit_card(card)
            block['fontSize'] = fitted_font
            block['text'] = fitted_text
            if len([line for line in fitted_text.split('\n') if line.strip()]) > MAX_RENDERED_CARD_LINES:
                raise Blocked('CARD_LINE_LIMIT', 'Controller produced more than two rendered card lines')
            block.update(zip(('x', 'y', 'width', 'height'), EXPECTED_CARD_GEOMETRY[i]))
            block['segment_ids'] = [normal_segments[scene_index * 4 + i]['id']]
            blocks.append(block)
        row = {'id':scene['id'],'blocks':blocks,'layout_family':'card_stack',
               'variant':'long_stack','motion_family':'fish_reveal'}
        layouts.append(row)
    return layouts
