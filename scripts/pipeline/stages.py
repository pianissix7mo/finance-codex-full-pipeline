"""Finance pipeline stages with authoritative ZIP cards and deterministic production."""
import json
from pathlib import Path
import re
import shutil

from .io import (Blocked, Handoff, check_image, digest, object_digest, read_json,
                 run, script, write_json, is_narration_heading)
from .metadata import normalize_metadata

STAGES = [
    ('PREFLIGHT', 'repo/runtime', 'runtime report'),
    ('INPUT_DISCOVERY', 'narration + Clean backgrounds + thumbnail + visual_cards.json', 'inputs.json + validated visual_cards.json'),
    ('STAGE_2A_PLAN', 'main Work narration planning only', 'manifest.json + stage-2a-plan.json'),
    ('VALIDATE_MANIFEST', 'manifest.json', 'manifest-validation.json'),
    ('FISH_AUDIO', 'validated manifest', 'tts/rendered_segments.json'),
    ('PROCESS_VOICE', 'ordered Fish segments', 'final-voice.m4a + compact final-timing.json'),
    ('BIND_VISUAL_CARDS', 'authoritative cards + four final Fish beats', 'bound-cards.json + backgrounds.json'),
    ('PREPARE_REMOTION', 'deterministic cards + final timing', 'remotion-job.json'),
    ('RENDER', 'deterministic Remotion props', 'final.mp4'),
    ('VALIDATE_FINAL_MEDIA', 'final.mp4 + compact timing', 'audio-validation.json'),
    ('LONG_METADATA', 'frozen Stage 2A metadata', 'long-metadata.json'),
    ('UPLOAD_LONG', 'validated video + metadata + supplied thumbnail', 'long-upload.json'),
]
MODEL_STAGES = {2}
EXTERNAL_STAGES = {4, 11}

from .visual_cards import load_visual_cards, bind_cards
from .visual_assets import hook_body
from .rendering import prepare_remotion, render

def handoff(ctx, stage, task, inputs, schema, *, rules, handoff_id=None, executor=None):
    """Current Work model handoff; bind the saved response to its exact request."""
    folder = ctx['job'] / 'handoffs'
    handoff_id = handoff_id or f'stage_{stage}'
    request_path = folder / f'{handoff_id}.request.json'
    response_path = folder / f'{handoff_id}.response.json'
    request = {'version': 4, 'job_id': ctx['input']['job_id'], 'stage': stage,
               'handoff_id': handoff_id, 'task': task, 'inputs': inputs,
               'response_schema': schema, 'rules': rules, 'executor': executor}
    request_hash = object_digest(request)
    request['request_sha256'] = request_hash
    if not request_path.is_file() or read_json(request_path) != request:
        write_json(request_path, request, compact=True)
    if __import__('os').environ.get('FINANCE_DESKTOP') == '1':
        if handoff_id != 'stage_2_plan':
            raise Blocked('MODEL_FALLBACK_DISABLED', '本地软件禁止模型 handoff')
        from .precomputed import load_plan
        _, planning = load_plan(ctx['input'])
        write_json(response_path, {'request_sha256': request_hash, 'data': planning}, compact=True)
    if not response_path.is_file():
        raise Handoff('MODEL_HANDOFF_REQUIRED', task, request=str(request_path),
                      response=str(response_path), handoff_id=handoff_id,
                      executor=executor, action='EXECUTE_HANDOFF')
    response = read_json(response_path)
    if not isinstance(response, dict) or response.get('request_sha256') != request_hash:
        raise Handoff('MODEL_HANDOFF_STALE', 'Respond to the current request hash only',
                      request=str(request_path), response=str(response_path),
                      handoff_id=handoff_id, executor=executor)
    data = response.get('data')
    if not isinstance(data, dict):
        raise Blocked('HANDOFF_SCHEMA', 'Response must contain a data object')
    return data


def _planning_inputs(ctx):
    return {
        'narration': ctx['input']['narration'],
        'scenes': [{'scene_id': s['id']} for s in ctx['input']['scenes']],
        'ordered_card_text': [[card['text'] for card in scene['cards']]
                              for scene in load_visual_cards(ctx['input']['visual_cards']['path'],
                              [s['id'] for s in ctx['input']['scenes']])['scenes']],
        'provided_metadata': ctx['input'].get('provided_metadata', {}),
    }


def _provided_metadata(ctx, kind):
    value = ctx['input'].get('provided_metadata', {}).get(kind)
    if not isinstance(value, dict):
        return {}
    result = {}
    if 'title' in value:
        title = value.get('title')
        if not isinstance(title, str) or not title.strip() or len(title) > 100:
            raise Blocked('METADATA_TITLE', f'Provided {kind} title must contain 1–100 characters')
        result['title'] = title
    if 'description' in value:
        description = value.get('description')
        if not isinstance(description, str) or len(description) > 5000:
            raise Blocked('METADATA_DESCRIPTION', f'Provided {kind} description must be at most 5000 characters')
        if description.strip():
            result['description'] = description
    return result


def _metadata_request_schema(supplied):
    missing_title = 'title' not in supplied
    missing_description = 'description' not in supplied
    if not (missing_title or missing_description):
        return None
    schema = {'hashtags': ['topic']}
    if missing_title:
        schema['title'] = ''
    if missing_description:
        schema['description'] = ''
    return schema


def _finalize_metadata(supplied, generated):
    if 'title' in supplied and 'description' in supplied:
        return {'title': supplied['title'], 'description': supplied['description']}
    combined = dict(generated) if isinstance(generated, dict) else {}
    combined.update(supplied)
    normalized = normalize_metadata(combined)
    for field in ('title', 'description'):
        if field in supplied:
            normalized[field] = supplied[field]
    return normalized


def frozen_metadata(ctx, stage2a):
    """Metadata was validated and frozen before Fish."""
    if 'long_metadata' not in stage2a:
        raise Blocked('METADATA_MISSING', 'Current Stage 2A must freeze Long metadata before Fish')
    return stage2a['long_metadata']


def _ensure_manifest_validation(ctx, manifest_path):
    """Stage 3 narration/TTS gate; reuse its receipt while manifest bytes are unchanged."""
    target = ctx['job'] / 'manifest-validation.json'
    manifest_sha256 = digest(manifest_path)
    if target.is_file():
        saved = read_json(target)
        if saved.get('ok') is True and saved.get('manifest_sha256') == manifest_sha256:
            return target
    result = json.loads(script(ctx['root'], 'validate_manifest.py', manifest_path))
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise Blocked('MANIFEST_VALIDATION_FAILED', 'Stage 3 must confirm narration/TTS validation before Fish')
    result['manifest_sha256'] = manifest_sha256
    write_json(target, result, compact=True)
    return target


def _review_card_numeric_truth(ctx, segments, precomputed=None):
    """Use model semantic judgment for card numeric truth; never rewrite card copy."""
    scene_ids = [s['id'] for s in ctx['input']['scenes']]
    cards = load_visual_cards(ctx['input']['visual_cards']['path'], scene_ids)
    review_scenes = []
    expected = []
    for scene in cards['scenes']:
        narration = ' '.join(
            str(seg.get('display_text', ''))
            for seg in segments
            if isinstance(seg, dict) and seg.get('scene_id') == scene['id']
        ).strip()
        if not narration:
            raise Blocked('CARD_SOURCE_MISSING', 'Card Scene has no authoritative narration', scene_id=scene['id'])
        review_scenes.append({
            'scene_id': scene['id'],
            'narration': narration,
            'cards': [{'card': i, 'text': card['text']} for i, card in enumerate(scene['cards'], 1)],
        })
        expected.extend((scene['id'], i) for i in range(1, 5))

    schema = {
        'reviews': [
            {'scene_id': scene_id, 'card': card, 'supported': True, 'reason': ''}
            for scene_id, card in expected
        ]
    }
    result = {'reviews': precomputed} if isinstance(precomputed, list) else handoff(
        ctx, 2,
        'Numeric-truth review only. For every supplied Visual Card, judge whether every numeric or quantitative claim is semantically supported by that same Scene narration. Use meaning, not literal token equality. Accept readable display-format equivalents when the quantity is unchanged, including Chinese spoken numbers versus Arabic numerals, 百分之六十 versus 60%, 每一股 versus 1 股, 两个季度 versus 2 个季度, and direction-aware notation such as 上涨百分之六 versus +6% or 下跌百分之六 versus -6%. Exact notation/scale conversions are allowed only when they preserve the same value and financial meaning. Reject changed or invented values, direction/sign, percentage meaning, currency, unit, quantity scale, bp/bps meaning, multiple, date, year/fiscal year, or unsupported arithmetic/inference. A card with no numeric or quantitative claim is supported. Do not rewrite, normalize, repair, or redesign any card. Return exactly one verdict for every card in the supplied order.',
        {'scenes': review_scenes},
        schema,
        handoff_id='card_numeric_truth',
        executor={'kind':'main_work','model':'current'},
        rules=[
            'skills/finance-remotion-video/references/visual-design.md',
        ],
    )
    reviews = result.get('reviews')
    if not isinstance(reviews, list) or len(reviews) != len(expected):
        raise Blocked('CARD_NUMERIC_REVIEW_SCHEMA', 'Numeric review must return exactly one verdict per Visual Card')
    issues = []
    for item, (scene_id, card) in zip(reviews, expected):
        if (
            not isinstance(item, dict)
            or set(item) != {'scene_id', 'card', 'supported', 'reason'}
            or item.get('scene_id') != scene_id
            or item.get('card') != card
            or type(item.get('supported')) is not bool
            or not isinstance(item.get('reason'), str)
        ):
            raise Blocked('CARD_NUMERIC_REVIEW_SCHEMA', 'Numeric review verdicts must match every Scene/Card in exact order')
        if not item['supported']:
            issues.append({'scene_id': scene_id, 'card': card, 'reason': item['reason']})
    if issues:
        raise Blocked('CARD_NUMERIC_TRUTH', 'Model semantic numeric-truth review found unsupported Visual Card content', issues=issues)
    return result


def manifest(ctx):
    """Stage 2A: freeze narration-safe beats and model-review card numeric truth before Fish."""
    supplied_long = _provided_metadata(ctx, 'long')
    scene_ids = [s['id'] for s in ctx['input']['scenes']]

    planning_schema = {
        'excluded_heading_lines': [1],
        'closing_in_source': False,
        'segments': [
            {'id':'seg-001','scene_id':'scene-001','display_text':'beat 1 without Fish tags',
             'tts_text':'beat 1 with source Fish tags preserved','tts_replacements':[]},
            {'id':'seg-002','scene_id':'scene-001','display_text':'beat 2 without Fish tags',
             'tts_text':'beat 2 with source Fish tags preserved','tts_replacements':[]},
            {'id':'seg-003','scene_id':'scene-001','display_text':'beat 3 without Fish tags',
             'tts_text':'beat 3 with source Fish tags preserved','tts_replacements':[]},
            {'id':'seg-004','scene_id':'scene-001','display_text':'beat 4 without Fish tags',
             'tts_text':'beat 4 with source Fish tags preserved','tts_replacements':[]},
        ],
    }
    # New runs review cards in the existing Stage 2A model response.
    # Legacy in-flight handoffs without this field still use the old review fallback.
    saved_planning_request = ctx['job'] / 'handoffs' / 'stage_2_plan.request.json'
    legacy_inflight_handoff = (
        saved_planning_request.is_file()
        and 'card_numeric_reviews' not in
        read_json(saved_planning_request).get('response_schema', {})
    )
    if not legacy_inflight_handoff:
        planning_schema['card_numeric_reviews'] = [
            {'scene_id': sid, 'card': i, 'supported': True, 'reason': ''}
            for sid in scene_ids for i in range(1, 5)
        ]
    long_metadata_schema = _metadata_request_schema(supplied_long)
    if long_metadata_schema is not None:
        planning_schema['long_metadata'] = long_metadata_schema

    planning_task = 'Stage 2A only: segment each Scene of the supplied final narration into exactly 4 natural, ordered narration-preserving Fish timing beats for the fixed four-card structure. Split only at natural sentence/clause boundaries without changing, omitting, duplicating, or reordering source text. Keep closing_in_source as a source observation only; include any existing source closing in the final narration segment like ordinary text, with no per-segment closing flag and no added closing. Preserve source Fish tags exactly in tts_text; prepare only TTS pronunciation changes and missing metadata. In addition to numeric pronunciation, any ASCII word/token whose 2 has English letters on both sides must send that embedded 2 to Fish as lowercase "to" via a spoken_link replacement (for example TakeMe2Space -> TakeMetoSpace), while display_text keeps the original spelling. Use the supplied card order only to align beat i with card i where natural narration boundaries permit; never edit or design card copy. Do not design visuals or call Fish.'
    if ctx['input'].get('hook'):
        planning_task += (' HOOK is separate. The controller itself creates the one unchanged Hook Fish segment. Do not return a HOOK segment; produce four narration beats only for normal Slides. Include HOOK heading in excluded_heading_lines using original source line numbers. Never move Hook speech into Slide 1.')
    if not legacy_inflight_handoff:
        planning_task += (
            ' In the same response, also return card_numeric_reviews for every'
            ' supplied Scene/Card in order. Check whether each numeric or'
            ' quantitative claim is supported by that Scene narration.'
            ' Accept equivalent formatting only when scale, direction, units,'
            ' percentage meaning, period and financial interpretation agree.'
            ' Reject invented or changed values; never rewrite any Card.'
            ' Return one supported boolean and reason per Card.'
        )
    planning = handoff(
        ctx, 2,
        planning_task,
        _planning_inputs(ctx),
        planning_schema,
        handoff_id='stage_2_plan',
        executor={'kind':'main_work','model':'current'},
        rules=[
            'skills/finance-remotion-video/references/narration-tts.md',
        ],
    )

    lines = Path(ctx['input']['narration']).read_text(encoding='utf-8').splitlines()
    excluded = planning.get('excluded_heading_lines', [])
    if not isinstance(excluded, list) or any(type(n) is not int for n in excluded):
        raise Blocked('NARRATION_EXCLUSION', 'Heading exclusions must be source line numbers')
    expected_exclusions = [n for n, line in enumerate(lines, 1) if is_narration_heading(line)]
    if sorted(excluded) != expected_exclusions:
        raise Blocked('NARRATION_EXCLUSION', 'Exclude every standalone Slide title/separator exactly once, and no body lines')
    source = '\n'.join(line for n, line in enumerate(lines, 1) if n not in excluded)
    segments = planning.get('segments', [])
    if not isinstance(segments, list) or not segments:
        raise Blocked('SEGMENTS_MISSING', 'Semantic segments are required')
    seen_order, seen_segment_ids = [], set()
    scene_segment_counts = {scene_id: 0 for scene_id in scene_ids}
    for seg in segments:
        if not isinstance(seg, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(seg.get('id', ''))):
            raise Blocked('SEGMENT_ID', 'Use safe unique segment ids')
        if seg['id'] in seen_segment_ids:
            raise Blocked('SEGMENT_ID', 'Segment ids must be unique')
        seen_segment_ids.add(seg['id'])
        sid = seg.get('scene_id')
        if sid not in scene_ids:
            raise Blocked('SCENE_MAPPING', 'Every segment must reference an input scene id')
        scene_segment_counts[sid] += 1
        if not seen_order or sid != seen_order[-1]:
            seen_order.append(sid)
    if seen_order != scene_ids:
        raise Blocked('SCENE_MAPPING', 'Segments must cover all scenes once, in original order')
    invalid_counts = {sid: count for sid, count in scene_segment_counts.items() if count != 4}
    if invalid_counts:
        raise Blocked(
            'SCENE_SEGMENT_COUNT',
            'Before Fish starts, every Scene must contain exactly four ordered narration-preserving timing beats',
            scene_segment_counts=invalid_counts,
        )
    if ctx['input'].get('hook'):
        from validate_manifest import remove_fish_tags
        spoken = hook_body(Path(ctx['input']['narration']).read_text(encoding='utf-8'))
        if not spoken:
            raise Blocked('HOOK_NARRATION_STALE', 'Hook speech changed after input validation')
        segments = [{'id':'hook-intro','scene_id':'hook',
                     'display_text':remove_fish_tags(spoken).strip(),
                     'tts_text':spoken,'tts_replacements':[]},*segments]
    if type(planning.get('closing_in_source')) is not bool:
        raise Blocked('CLOSING_DECISION', 'Model must identify whether source already contains a closing')
    # Deterministic metadata failures must be recoverable before paid TTS starts.
    long_meta = _finalize_metadata(supplied_long, planning.get('long_metadata', {}))
    _review_card_numeric_truth(ctx, segments, planning.get('card_numeric_reviews'))
    manifest_data = {
        'source_body_text': source,
        'excluded_heading_lines': excluded,
        'closing_in_source': planning['closing_in_source'],
        'closing_appended': False,
        'segments': segments,
        'job_id': ctx['input']['job_id'],
    }
    manifest_target = ctx['job'] / 'manifest.json'
    write_json(manifest_target, manifest_data)

    stage2a_target = ctx['job'] / 'stage-2a-plan.json'
    write_json(stage2a_target, {
        'generated_long_metadata': planning.get('long_metadata', {}),
        'long_metadata': long_meta,
    }, compact=True)
    return [manifest_target, stage2a_target]


def bind_visual_cards(ctx):
    """Build controller-owned layouts from the ZIP cards and ordered Fish timing."""
    scene_ids = [s['id'] for s in ctx['input']['scenes']]
    card_path = ctx['input']['visual_cards']['path']
    manifest_path = ctx['job'] / 'manifest.json'
    timing_path = ctx['job'] / 'final-timing.json'
    cards = load_visual_cards(card_path, scene_ids)
    layouts = bind_cards(cards, read_json(manifest_path), read_json(timing_path))
    binding = {'visual_cards_sha256': digest(card_path),
            'manifest_sha256': digest(manifest_path), 'timing_sha256': digest(timing_path),
            'layouts': layouts}
    target = ctx['job'] / 'bound-cards.json'
    write_json(target, binding, compact=True)
    return [target, *backgrounds(ctx)]


def backgrounds(ctx):
    results, paths = [], []
    for scene in ctx['input']['scenes']:
        source = Path(scene['clean_background'])
        check_image(source)
        if digest(source) != scene['clean_sha256']:
            raise Blocked('BACKGROUND_STALE', 'Clean background changed after Stage 1')
        target = ctx['public'] / (scene['id'] + source.suffix.lower())
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
        paths.append(target)
        plate = {'id':scene['id'],'background':target.relative_to(ctx['root']/'public').as_posix()}
        results.append(plate)
    hook = ctx['input'].get('hook')
    if hook:
        source_hook = Path(hook['path'])
        if digest(source_hook) != hook['sha256']:
            raise Blocked('HOOK_VIDEO_STALE','Hook video changed after Stage 1')
        dest = ctx['public'] / 'hook.mp4'
        shutil.copyfile(source_hook,dest)
        paths.append(dest)
    target = ctx['job'] / 'backgrounds.json'
    write_json(target, results, compact=True)
    return [target, *paths]


def metadata(ctx):
    value = frozen_metadata(ctx, read_json(ctx['job'] / 'stage-2a-plan.json'))
    if not isinstance(value, dict) or not value:
        raise Blocked('METADATA_MISSING', 'Stage 2A is missing frozen publishing metadata')
    target = ctx['job'] / 'long-metadata.json'
    write_json(target, value, compact=True)
    return [target]


def upload_receipt(raw, privacy, expected_identity=None):
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise Blocked('UPLOAD_UNCONFIRMED', 'Upload did not return valid JSON; do not blindly retry') from exc
    if not isinstance(data, dict):
        raise Blocked('UPLOAD_UNCONFIRMED', 'Upload returned non-object JSON; reconcile before retry')
    if data.get('ok') is not True or data.get('video_uploaded') is not True or not re.fullmatch(r'[A-Za-z0-9_-]{11}', str(data.get('video_id',''))) or data.get('channel') != 'finance' or data.get('privacy') != privacy:
        raise Blocked('UPLOAD_UNCONFIRMED', 'Require confirmed video upload, video_id, finance channel and requested privacy; reconcile before retry')
    if expected_identity and expected_identity.get('stage') == 11 and data.get('thumbnail_uploaded') is not True:
        raise Blocked('THUMBNAIL_UPLOAD_PENDING',
                      'Long video is uploaded but its custom thumbnail has not been confirmed; do not clean the job')
    if expected_identity:
        for key in ('run_id','stage','media_sha256','metadata_sha256'):
            if data.get(key) != expected_identity.get(key):
                raise Blocked('UPLOAD_IDENTITY_MISMATCH', 'Saved upload receipt does not match the current run/media/metadata identity',
                              field=key)
        if (
            'metadata' in data
            and 'metadata' in expected_identity
            and data.get('metadata') != expected_identity.get('metadata')
        ):
            raise Blocked('UPLOAD_IDENTITY_MISMATCH', 'Saved upload receipt metadata conflicts with the current upload payload',
                          field='metadata')
    expected_publish_at = None
    if expected_identity and isinstance(expected_identity.get('metadata'), dict):
        expected_publish_at = expected_identity['metadata'].get('publish_at')
        actual_publish_at = data.get('publish_at')
        if actual_publish_at is None and isinstance(data.get('metadata'), dict):
            actual_publish_at = data['metadata'].get('publish_at')
        if actual_publish_at != expected_publish_at:
            raise Blocked('UPLOAD_IDENTITY_MISMATCH', 'Saved upload receipt publishAt does not match the current schedule',
                          field='publish_at')

    if __import__('os').environ.get('FINANCE_DESKTOP') == '1':
        expected_channel = __import__('os').environ['EXPECTED_FINANCE_CHANNEL_ID']
        if data.get('channel_id') != expected_channel:
            raise Blocked('UPLOAD_CHANNEL_MISMATCH', '上传回执频道与冻结目标不符')
    result = {'ok':True,'video_uploaded':True,'video_id':data['video_id'],
              'url':'https://www.youtube.com/watch?v=' + data['video_id'],
              'channel':'finance','privacy':privacy}
    for key in ('run_id','stage','media_sha256','metadata','metadata_sha256'):
        if key in data:
            result[key] = data.get(key)
    # Informational only: processing may finish after the upload receipt is saved.
    for key in ('processing_status','youtube_processing_status','processing_reason','checked_at','upload_status'):
        if key in data:
            result[key] = data[key]
    for key in ('thumbnail_requested','thumbnail_uploaded','thumbnail_failed','transport','channel_id'):
        if key in data:
            result[key] = data.get(key)
    if expected_publish_at:
        result['publish_at'] = expected_publish_at
        result['scheduled'] = True
    return result


def _upload_identity(ctx, stage, video, metadata):
    payload = {
        'title': metadata['title'],
        'description': metadata.get('description', ''),
        'privacy': ctx['privacy'],
        'category_id': '22',
        'channel': 'finance',
    }
    if __import__('os').environ.get('FINANCE_DESKTOP') == '1':
        payload['target_channel_id'] = __import__('os').environ['EXPECTED_FINANCE_CHANNEL_ID']
    if ctx.get('publish_at'):
        payload['publish_at'] = ctx['publish_at']
    return {
        'run_id': ctx['run_id'],
        'stage': stage,
        'media_sha256': digest(video),
        'metadata': payload,
        'metadata_sha256': object_digest(payload),
    }


def execute_stage(number, ctx):
    root, job = ctx['root'], ctx['job']
    if number == 0:
        return []
    if number == 1:
        target = job / 'inputs.json'
        write_json(target, ctx['input'], compact=True)
        return [target]
    if number == 2:
        return manifest(ctx)
    if number == 3:
        return [_ensure_manifest_validation(ctx, job/'manifest.json')]
    if number == 4:
        manifest_path = job/'manifest.json'
        receipt_path = job/'manifest-validation.json'
        if not receipt_path.is_file():
            raise Blocked('MANIFEST_VALIDATION_REQUIRED', 'Fish requires the successful Stage 3 validation receipt')
        receipt = read_json(receipt_path)
        if receipt.get('ok') is not True or receipt.get('manifest_sha256') != digest(manifest_path):
            raise Blocked('MANIFEST_VALIDATION_REQUIRED', 'Stage 3 receipt must match the current manifest before Fish')
        script(root, 'fish_tts.py', job/'manifest.json', '--out', job/'tts', '--resume', timeout=7200)
        target = job / 'tts/rendered_segments.json'
        return [target, *[Path(s['file']) for s in read_json(target)['segments']]]
    if number == 5:
        audio, timing = ctx['public']/'final-voice.m4a', job/'final-timing.json'
        speed_state = job/'voice-speed.json'
        script(root, 'process_voice.py', job/'tts/rendered_segments.json', '--out-audio', audio, '--out-timing', timing, timeout=7200)
        if not speed_state.is_file():
            raise Blocked('VOICE_SPEED_STATE_MISSING', 'Stage 5 must persist the per-video voice speed before downstream timing/render work')
        state_speed = float(read_json(speed_state).get('speed', 0.0) or 0.0)
        timing_speed = float(read_json(timing).get('speed', 0.0) or 0.0)
        if state_speed != timing_speed or not 1.08 <= timing_speed <= 1.11:
            raise Blocked('VOICE_SPEED_STATE_MISMATCH', 'Final timing must use the exact persisted per-video speed in the 1.08-1.11 range')
        return [audio,timing,speed_state]
    if number == 6:
        return bind_visual_cards(ctx)
    if number == 7:
        return prepare_remotion(ctx)
    if number == 8:
        return render(ctx)
    if number == 9:
        target = job / 'audio-validation.json'
        video = job/'final.mp4'
        result = json.loads(script(root, 'validate_final.py', video, '--timing', job/'final-timing.json', timeout=1800))
        result['sha256'] = digest(video)
        result['timing_sha256'] = digest(job/'final-timing.json')
        write_json(target,result,compact=True)
        return [target]
    if number == 10:
        return metadata(ctx)
    if number == 11:
        if __import__('os').environ.get('FINANCE_DESKTOP') == '1':
            from studio.output import retain_mp4
            retain_mp4(ctx)
        meta = read_json(job/'long-metadata.json')
        thumbnail = Path(ctx['input']['thumbnail']['path'])
        check_image(thumbnail)
        video = job/'final.mp4'
        target = job/'long-upload.json'
        raw_target = job/'long-upload.raw.json'
        identity = _upload_identity(ctx, 11, video, meta)
        upload_args = [
            video, '--timing', job/'final-timing.json',
            '--validation-receipt', job/'audio-validation.json',
            '--title', meta['title'], '--description', meta['description'],
            '--privacy', ctx['privacy'], '--category-id', '22',
            '--thumbnail', thumbnail, '--result', raw_target,
            '--run-id', ctx['run_id'], '--stage', '11',
            '--attempt-state', job/'stage_11.external-attempt.json',
        ]
        if ctx.get('publish_at'):
            upload_args.extend(['--publish-at', ctx['publish_at']])
        script(root, 'publish_finance.py', *upload_args, timeout=5400)
        receipt = upload_receipt(raw_target.read_text(),ctx['privacy'],identity)
        write_json(target,receipt,compact=True)
        return [target]
    raise Blocked('UNKNOWN_STAGE', 'Unknown stage number')

