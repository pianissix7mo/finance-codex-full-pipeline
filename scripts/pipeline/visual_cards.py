"""Deterministic authoritative card validation and Card i -> Fish Beat i binding."""
from __future__ import annotations

import copy
import re

from .io import Blocked, read_json

GEOMETRY = ((20,224,684,148),(20,392,684,148),(20,560,684,148),(20,728,684,148))
ALLOWED_FONTS = (38,36,34,32,30,28,26,24)
NUMBER_TOKEN_RE = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?(?:[%％]|bps|bp|万|亿|兆|倍|财年|年|美元|人民币|元)?", re.I)


def load_visual_cards(path, scene_ids):
    data = read_json(path)
    if not isinstance(data, dict) or data.get('schema_version') != 1:
        raise Blocked('VISUAL_CARDS_CONTRACT', 'schema_version must be 1')
    scenes = data.get('scenes')
    if not isinstance(scenes, list) or [s.get('id') for s in scenes if isinstance(s, dict)] != list(scene_ids):
        raise Blocked('VISUAL_CARDS_CONTRACT', 'Scene IDs/order must match narration')
    for scene in scenes:
        cards = scene.get('cards')
        if not isinstance(cards, list) or len(cards) != 4:
            raise Blocked('VISUAL_CARDS_CONTRACT', f"{scene.get('id')}: exactly four cards required")
        for card in cards:
            if not isinstance(card, dict) or set(card) != {'text','fontSize','emphasis_terms','count_up'}:
                raise Blocked('VISUAL_CARDS_CONTRACT', 'Card fields are not authoritative schema')
            text = card.get('text')
            if not isinstance(text, str) or not text.strip() or len(text.split('\n')) > 2:
                raise Blocked('CARD_LINE_LIMIT', 'Card copy must be nonempty and at most two explicit lines')
            font = card.get('fontSize')
            if font not in ALLOWED_FONTS or font < 24:
                raise Blocked('CARD_FONT', 'Card font must be an allowed value >=24')
            terms = card.get('emphasis_terms')
            if not isinstance(terms, list) or any(not isinstance(term, str) or not term or term not in text for term in terms):
                raise Blocked('CARD_EMPHASIS', 'Emphasis terms must be exact text substrings')
            if type(card.get('count_up')) is not bool:
                raise Blocked('CARD_COUNT_UP', 'count_up must be boolean')
    return data


def _weighted_units(text: str) -> float:
    return sum(.35 if ch.isspace() else .58 if ord(ch) <= 0x7F else 1.0 for ch in text)


def _styled_units(line: str, emphasis_terms: list[str]) -> float:
    number_ranges = [(match.start(), match.end()) for match in NUMBER_TOKEN_RE.finditer(line)]
    emphasis_ranges: list[tuple[int, int]] = []
    for term in emphasis_terms:
        start = 0
        while True:
            at = line.find(term, start)
            if at < 0:
                break
            emphasis_ranges.append((at, at + len(term)))
            start = at + len(term)

    total = 0.0
    for index, ch in enumerate(line):
        if any(a <= index < b for a, b in number_ranges):
            scale = 1.28
        elif any(a <= index < b for a, b in emphasis_ranges):
            scale = 1.18
        else:
            scale = 1.0
        total += _weighted_units(ch) * scale
    return total


def _fit(card):
    """Use the same width/height estimate as Pre-ZIP validation and the renderer."""
    lines = card['text'].split('\n')
    emphasis = card['emphasis_terms']
    for font in [f for f in ALLOWED_FONTS if f <= card['fontSize']]:
        px = max(36, round(font * .46))
        py = max(22, round(font * .32))
        width = 684 - 2 * px
        height = 148 - 2 * py
        needed_width = max(_styled_units(line, emphasis) * font * 1.02 for line in lines)
        needed_height = len(lines) * font * 1.44 + max(0, len(lines)-1) * max(6, font*.10)
        if needed_width <= width and needed_height <= height:
            return font
    raise Blocked('CARD_TEXT_OVERFLOW', 'Authoritative copy does not fit at >=24px in two lines')


def bind_cards(cards, manifest, timing):
    source = manifest.get('segments', [])
    segments = timing.get('segments', [])
    key = lambda rows: [(x.get('id'),x.get('scene_id'),x.get('display_text')) for x in rows if isinstance(x,dict)]
    if key(source) != key(segments):
        raise Blocked('TIMING_MANIFEST_MISMATCH', 'Timing must preserve manifest ID/Scene/text/order')
    scene_ids = [s['id'] for s in cards['scenes']]
    if [x.get('scene_id') for x in segments] != [sid for sid in scene_ids for _ in range(4)]:
        raise Blocked('FISH_BEAT_COUNT', 'Exactly four ordered Fish beats per Scene required')
    if len({x.get('id') for x in segments}) != len(segments):
        raise Blocked('FISH_BEAT_ID', 'Fish segment IDs must be unique')
    layouts=[]
    for scene_no, scene in enumerate(cards['scenes']):
        blocks=[]
        for i, card in enumerate(scene['cards']):
            block=copy.deepcopy(card)
            block['fontSize']=_fit(card)
            block.update(dict(zip(('x','y','width','height'),GEOMETRY[i])))
            block['segment_ids']=[segments[scene_no*4+i]['id']]
            blocks.append(block)
        layouts.append({'id':scene['id'],'blocks':blocks,'layout_family':'card_stack','variant':'long_stack','motion_family':'fish_reveal'})
    return layouts
