"""Portable Stage 2 adapter: no inference and no model fallback."""
from pathlib import Path
from .io import Blocked, read_json, digest


def load_plan(inputs):
    candidates = list(Path(inputs['visual_cards']['path']).parent.rglob('stage2_plan.json'))
    if len(candidates) != 1:
        raise Blocked('STAGE2_REQUIRED', 'ZIP 必须包含唯一 stage2_plan.json；请在 ChatGPT 打包时补齐。')
    path = candidates[0]
    data = read_json(path)
    expected = {'narration_sha256': digest(inputs['narration']),
                'visual_cards_sha256': digest(inputs['visual_cards']['path'])}
    if not isinstance(data, dict) or data.get('schema_version') != 1 or data.get('input_identity') != expected:
        raise Blocked('STAGE2_IDENTITY', 'Stage 2 原稿或四卡 SHA256 不匹配')
    planning = data.get('planning')
    required = {'excluded_heading_lines', 'closing_in_source', 'segments', 'card_numeric_reviews'}
    if not isinstance(planning, dict) or not required.issubset(planning):
        raise Blocked('STAGE2_SCHEMA', 'Stage 2 缺少分段、标题排除或数字核对结果')
    ids = [s['id'] for s in inputs['scenes']]
    segments = planning['segments']
    if not isinstance(segments, list) or [s.get('scene_id') if isinstance(s, dict) else None for s in segments] != [sid for sid in ids for _ in range(4)]:
        raise Blocked('STAGE2_BEATS', '每个 Scene 必须按顺序包含恰好四段 Fish beats')
    for seg in segments:
        if not all(isinstance(seg.get(k), str) and seg[k].strip() for k in ('id', 'tts_text', 'display_text')) or not isinstance(seg.get('tts_replacements'), list):
            raise Blocked('STAGE2_TEXT', '每段必须包含 tts_text、display_text 和 tts_replacements')
    reviews = planning['card_numeric_reviews']
    if not isinstance(reviews, list) or len(reviews) != len(ids)*4:
        raise Blocked('STAGE2_REVIEWS', '每张卡片必须提供独立数字核对结果')
    for review, (sid, card) in zip(reviews, [(sid,i) for sid in ids for i in range(1,5)]):
        if not isinstance(review, dict) or set(review) != {'scene_id','card','supported','reason'} or review.get('scene_id') != sid or type(review.get('card')) is not int or review['card'] != card or review.get('supported') is not True or not isinstance(review.get('reason'), str):
            raise Blocked('STAGE2_REJECTED', '卡片核对缺失、不通过或顺序错误')
    meta = inputs.get('provided_metadata', {}).get('long', {})
    if not all(isinstance(meta.get(k), str) and meta[k].strip() for k in ('title','description')):
        raise Blocked('STAGE2_METADATA', 'ZIP 必须包含完整 Long title 和 description')
    return path, planning
