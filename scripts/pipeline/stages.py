"""Deterministic media operations for the local V2 controller."""
import json
import math
from pathlib import Path
import shutil
from concurrent.futures import ThreadPoolExecutor
import time
import re
from .io import Blocked, check_image, digest, object_digest, read_json, script, write_json
from .visual_cards import load_visual_cards, bind_cards
from .rendering import prepare_remotion, render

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


def bind_slideshow(ctx):
    """Copy verified visual media and extract an exact last frame for video holds.

    The original MP4 audio track is never sent to Remotion output; render uses
    OffthreadVideo(muted). Source hashes are checked before every copy.
    """
    import subprocess
    from .slideshow import playable_video_frames

    # Stage 5 has already frozen the Fish timings. Only short MP4 clips
    # need an extracted hold frame; long clips will be trimmed directly.
    timing = read_json(ctx['job'] / 'final-timing.json')
    scenes = ctx['input']['scenes']
    segments = timing['segments']
    if len(scenes) != len(segments) or any(
        scene['id'] != segment.get('scene_id') for scene, segment in zip(scenes, segments)
    ):
        raise Blocked('SLIDESHOW_TIMING', '图片素材与 Fish 时间轴不一致')
    starts = [0] + [round(seg['final_start'] * 30) for seg in segments[1:]]
    ends = starts[1:] + [math.ceil(float(timing['final_duration']) * 30)]
    plates, outputs = [], []
    for scene, start, end in zip(scenes, starts, ends):
        scene_frames = end - start
        if scene_frames <= 0:
            raise Blocked('SLIDESHOW_TIMING', '图片素材配音不足一帧')
        source = Path(scene['path'])
        if digest(source) != scene['sha256']:
            raise Blocked('SLIDESHOW_STALE', '图片类素材在输入验证后发生变化')
        dest = ctx['public'] / (scene['id'] + source.suffix.lower())
        shutil.copyfile(source, dest)
        outputs.append(dest)
        plate = {
            'id':scene['id'],
            'background':dest.relative_to(ctx['root']/'public').as_posix(),
            'media_type':scene['media_type'],
            'media_duration':scene['media_duration'],
        }
        if (scene['media_type'] == 'video'
                and playable_video_frames(scene['media_duration'], scene_frames) < scene_frames):
            frame = ctx['public'] / (scene['id'] + '-last.jpg')
            # Seek near the file's end, reverse only the short remaining tail,
            # and save the last decodable frame (no looping or slowed playback).
            offset = max(0.0, float(scene['media_duration']) - 0.7)
            from .slideshow import _image_valid
            import os
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            attempts = [
                ['-ss', f'{offset:.6f}'],
                ['-sseof', '-2'],
                ['-sseof', '-5'],
            ]
            last_error = None
            for seek_args in attempts:
                frame.unlink(missing_ok=True)
                try:
                    subprocess.run([
                        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin',
                        '-y', *seek_args, '-i', str(source),
                        '-map', '0:v:0', '-an', '-vf', 'reverse',
                        '-frames:v', '1', '-q:v', '2', str(frame),
                    ], check=True, capture_output=True, timeout=180, creationflags=creationflags)
                    _image_valid(frame)
                    last_error = None
                    break
                except (OSError, subprocess.SubprocessError, Blocked) as exc:
                    last_error = exc
            if last_error is not None:
                raise Blocked('SLIDESHOW_LAST_FRAME',
                              '无法提取视频最后一帧：'+source.name) from last_error
            plate['freeze'] = frame.relative_to(ctx['root']/'public').as_posix()
            outputs.append(frame)
        plates.append(plate)
    target = ctx['job']/'backgrounds.json'
    write_json(target,plates,compact=True)
    return [target, *outputs]


def bind_math_board(ctx):
    """Copy immutable transparent math overlays; timing is applied only later."""
    question = ctx["input"]["math_question"]
    scene_assets = ctx["input"]["scenes"]
    assets = [question, *scene_assets]
    plates = []
    copies = {}
    for index, asset in enumerate(assets):
        source = Path(asset["path"])
        if digest(source) != asset["sha256"]:
            raise Blocked("MATH_ASSET_STALE", "Math board input changed after verification.")
        target = ctx["public"] / ("math-question.png" if index == 0 else f"math-step-{index:03d}.png")
        shutil.copyfile(source, target)
        copies[str(source)] = target.relative_to(ctx["root"] / "public").as_posix()
    for scene in scene_assets:
        plates.append({"id": scene["id"], "page": scene["page"],
                       "question": copies[question["path"]], "overlay": copies[scene["path"]]})
    target = ctx["job"] / "backgrounds.json"
    write_json(target, plates, compact=True)
    return [target, *[ctx["root"] / "public" / path for path in copies.values()]]



def bind_math_script(ctx):
    """v2 math has no PNG layers: freeze the authored script for Remotion."""
    src = ctx["input"]["math_script"]
    if digest(src["path"]) != src["sha256"]:
        raise Blocked("MATH_ASSET_STALE", "math_script.json changed after input validation.")
    target = ctx["job"] / "math-bound.json"
    payload = read_json(src["path"])
    write_json(target, payload, compact=True)
    return [target]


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
    target = ctx['job'] / 'long-metadata.json'
    write_json(target, ctx['input']['provided_metadata']['long'], compact=True)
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


def _upload_identity(ctx, stage, video, metadata, media_sha256=None):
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
        'media_sha256': media_sha256 if media_sha256 is not None else digest(video),
        'metadata': payload,
        'metadata_sha256': object_digest(payload),
    }


def save_and_upload(ctx):
    """Only the upload slot is serialized; previous video render has finished."""
    root,job=ctx['root'],ctx['job']
    meta = read_json(job/'long-metadata.json')
    thumbnail = Path(ctx['input']['thumbnail']['path'])
    check_image(thumbnail)
    video = job/'final.mp4'
    qa = read_json(job/'audio-validation.json')
    # Authenticate source once before upload and local copy read the immutable file.
    source_sha = digest(video)
    if qa.get('ok') is not True or qa.get('sha256') != source_sha:
        raise Blocked('MP4_IDENTITY', '最终 MP4 已更改；停止上传')
    identity = _upload_identity(ctx, 11, video, meta, source_sha)
    desktop = __import__('os').environ.get('FINANCE_DESKTOP') == '1'
    if desktop:
        # Fail before any external request if E drive cannot hold this video.
        from studio.output import check_output_root, retain_mp4
        check_output_root(video.stat().st_size)
    target = job/'long-upload.json'
    raw_target = job/'long-upload.raw.json'
    upload_args = [
        video, '--timing', job/'final-timing.json',
        '--validation-receipt', job/'audio-validation.json',
        '--expected-media-sha256', source_sha,
        '--title', meta['title'], '--description', meta['description'],
        '--privacy', ctx['privacy'], '--category-id', '22',
        '--thumbnail', thumbnail, '--result', raw_target,
        '--run-id', ctx['run_id'], '--stage', '11',
        '--attempt-state', job/'stage_11.external-attempt.json',
    ]
    if ctx.get('publish_at'):
        upload_args.extend(['--publish-at', ctx['publish_at']])
    started = time.monotonic()
    if desktop:
        # The validated final.mp4 is never modified during these two readers.
        # Wait for BOTH results; a failed local save must not be marked complete.
        with ThreadPoolExecutor(max_workers=1) as pool:
            save_future = pool.submit(retain_mp4, ctx, source_sha)
            upload_error = None
            try:
                script(root, 'publish_finance.py', *upload_args, timeout=5400)
            except Exception as exc:
                upload_error = exc
            save_error = None
            try:
                save_future.result()
            except Exception as exc:
                save_error = exc
        if upload_error is not None:
            raise upload_error
        if save_error is not None:
            raise save_error
    else:
        script(root, 'publish_finance.py', *upload_args, timeout=5400)
    print('SAVE_UPLOAD_SECONDS '+str(round(time.monotonic()-started,3)),flush=True)
    receipt = upload_receipt(raw_target.read_text(),ctx['privacy'],identity)
    write_json(target,receipt,compact=True)
    return [target]



def _manifests_compatible(supplied, expected):
    """Accept exact match or pre-fix FishAudioZIPStudio manifests differing only by legacy 2->to links."""
    if supplied == expected:
        return True
    if not isinstance(supplied, dict) or not isinstance(expected, dict):
        return False
    if {k: v for k, v in supplied.items() if k != 'segments'} != {k: v for k, v in expected.items() if k != 'segments'}:
        return False
    sup_segs = supplied.get('segments')
    exp_segs = expected.get('segments')
    if not isinstance(sup_segs, list) or not isinstance(exp_segs, list) or len(sup_segs) != len(exp_segs):
        return False
    from validate_manifest import (
        _is_exact_2_to_spoken_link,
        apply_declared_replacements,
        extract_fish_tags,
        normalize_for_integrity,
        remove_fish_tags,
    )
    for sup, exp in zip(sup_segs, exp_segs):
        if sup == exp:
            continue
        if not isinstance(sup, dict) or not isinstance(exp, dict):
            return False
        if any(sup.get(k) != exp.get(k) for k in ('id', 'scene_id', 'display_text')):
            return False
        sup_tts = str(sup.get('tts_text', ''))
        exp_tts = str(exp.get('tts_text', ''))
        if extract_fish_tags(sup_tts) != extract_fish_tags(exp_tts):
            return False
        sup_reps = sup.get('tts_replacements')
        exp_reps = exp.get('tts_replacements')
        if not isinstance(sup_reps, list) or not isinstance(exp_reps, list):
            return False
        remaining = list(sup_reps)
        for rep in exp_reps:
            if rep not in remaining:
                return False
            remaining.remove(rep)
        if not remaining:
            return False
        for extra in remaining:
            if (
                not isinstance(extra, dict)
                or extra.get('kind') != 'spoken_link'
                or not _is_exact_2_to_spoken_link(str(extra.get('original', '')), str(extra.get('spoken', '')))
            ):
                return False
        try:
            expected_spoken = apply_declared_replacements(sup['display_text'], sup_reps, sup['id'])
        except ValueError:
            return False
        if normalize_for_integrity(remove_fish_tags(sup_tts)) != normalize_for_integrity(expected_spoken):
            return False
    return True


def import_precomputed_tts(ctx):
    """Import a FishAudioZIPStudio bundle without making any Fish API request.

    Stage 3 still rebuilds and validates the authoritative manifest. A present
    but invalid TTS directory is a hard error, never a reason to regenerate.
    """
    from fish_tts import MODEL, final_fish_text, strip_slide_headings, ffprobe_duration
    job = ctx['job']
    source = Path(ctx['input']['narration']).parent / 'tts'
    if not source.exists():
        return None
    try:
        if not source.is_dir() or source.is_symlink():
            raise ValueError('tts must be a regular directory')
        mode = ctx['input'].get('mode')
        if mode not in ('slideshow', 'math_board', 'math_board_v2'):
            raise ValueError('precomputed TTS requires slideshow or math board inputs')
        expected = read_json(job/'manifest.json')
        supplied_path = source/'manifest.json'
        supplied = read_json(supplied_path)
        validation = read_json(source/'manifest-validation.json')
        if validation.get('ok') is not True or validation.get('manifest_sha256') != digest(supplied_path):
            raise ValueError('exported manifest validation receipt does not match')
        # Math beats are authoritative: do not allow slideshow legacy rewrites.
        compatible = (_manifests_compatible(supplied, expected) if mode == 'slideshow'
                      else supplied == expected and supplied.get('mode') == mode)
        # A v2 math script may intentionally carry the legacy math_board manifest mode.
        if mode == 'math_board_v2' and supplied == expected and supplied.get('mode') == 'math_board':
            compatible = True
        if not compatible:
            raise ValueError('exported manifest differs from the validated narration, language or segments')
        portable = read_json(source/'rendered_segments.json')
        # Legacy free-model audio is import-only; new API requests use MODEL.
        if portable.get('model') not in (MODEL, 's2.1-pro-free'):
            raise ValueError('unexpected Fish model')
        if {k:v for k,v in portable.items() if k not in ('model','segments')} != {k:v for k,v in supplied.items() if k != 'segments'}:
            raise ValueError('rendered manifest metadata differs')
        segments = portable['segments']
        if not isinstance(segments, list) or not segments or len(segments) != len(supplied['segments']):
            raise ValueError('audio segment count differs')
        dest = job/'tts'
        copied = []
        result = []
        allowed = {'manifest.json', 'manifest-validation.json', 'rendered_segments.json'}
        staged = []
        for index, (segment, authored) in enumerate(zip(segments, supplied['segments']), 1):
            sid = authored['id']
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', sid):
                raise ValueError('unsafe segment id')
            name = f'{index:03d}-{sid}.mp3'
            audio = source/name
            receipt = audio.with_suffix('.receipt.json')
            allowed.update((audio.name, receipt.name))
            if segment.get('file') != 'tts/' + name:
                raise ValueError(f'nonportable or mismatched audio path: {sid}')
            stripped = strip_slide_headings(authored['tts_text'])
            allowed_tts = {
                final_fish_text(stripped, authored['display_text'], language=supplied['language']),
                final_fish_text(stripped, authored['display_text'], language=supplied['language'], legacy_compat=True),
            }
            if (
                {k:v for k,v in segment.items() if k not in ('file','raw_duration','tts_text')}
                != {k:v for k,v in authored.items() if k != 'tts_text'}
                or segment.get('tts_text') not in allowed_tts
            ):
                raise ValueError(f'rendered narration differs: {sid}')
            if not audio.is_file() or not receipt.is_file() or audio.is_symlink() or receipt.is_symlink():
                raise ValueError(f'missing or unsafe audio/receipt: {sid}')
            cached = read_json(receipt)
            if not re.fullmatch(r'[0-9a-f]{64}', str(cached.get('identity',''))):
                raise ValueError(f'invalid Fish receipt identity: {sid}')
            if cached.get('sha256') != digest(audio):
                raise ValueError(f'audio SHA256 mismatch: {sid}')
            staged.append((sid, name, segment, audio, receipt, cached))
        if {p.name for p in source.iterdir()} != allowed:
            raise ValueError('unexpected or incomplete TTS bundle contents')
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(staged)))) as pool:
            durations = list(pool.map(ffprobe_duration, [item[3] for item in staged]))
        for (sid, name, segment, audio, receipt, cached), duration in zip(staged, durations):
            for declared in (cached['duration'], segment['raw_duration']):
                if not isinstance(declared, (int, float)) or isinstance(declared, bool) or not math.isfinite(declared) or abs(duration - declared) > 0.02:
                    raise ValueError(f'audio duration mismatch: {sid}')
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError(f'invalid audio duration: {sid}')
            copied.extend(((audio, dest/audio.name, cached['sha256']),
                           (receipt, dest/receipt.name, digest(receipt))))
            result.append({**segment, 'file': str((dest/name).resolve()), 'raw_duration':duration})
        dest.mkdir(parents=True, exist_ok=True)
        # Do not overwrite conflicting data left by another Stage 4 attempt.
        for original, target, sha in copied:
            if target.exists() and (not target.is_file() or digest(target) != sha):
                raise ValueError(f'conflicting local Stage 4 output: {target.name}')
        for original, target, sha in copied:
            if not target.exists():
                temp = target.with_name(target.name + '.importing')
                shutil.copyfile(original, temp)
                if digest(temp) != sha:
                    temp.unlink(missing_ok=True)
                    raise ValueError(f'audio bundle changed during import: {original.name}')
                temp.replace(target)
        target = dest/'rendered_segments.json'
        local = {**portable, 'segments': result}
        if target.exists() and read_json(target) != local:
            raise ValueError('conflicting local rendered manifest')
        write_json(target, local, compact=True)
        print(f'Precomputed Fish TTS imported: {len(result)} segments; no API requests', flush=True)
        return [target, *[p for _,p,_ in copied]]
    except Exception as exc:
        if isinstance(exc, Blocked):
            raise
        raise Blocked('PRECOMPUTED_TTS_INVALID',
                      'ZIP 内预生成 TTS 不完整或与原稿不匹配；已停止，不会重新请求 Fish。',
                      detail=str(exc)) from exc

def execute_stage(number, ctx):
    root, job = ctx['root'], ctx['job']
    if number == 4:
        manifest_path = job/'manifest.json'
        receipt_path = job/'manifest-validation.json'
        if not receipt_path.is_file():
            raise Blocked('MANIFEST_VALIDATION_REQUIRED', 'Fish requires the successful Stage 3 validation receipt')
        receipt = read_json(receipt_path)
        if receipt.get('ok') is not True or receipt.get('manifest_sha256') != digest(manifest_path):
            raise Blocked('MANIFEST_VALIDATION_REQUIRED', 'Stage 3 receipt must match the current manifest before Fish')
        if ctx['input'].get('mode') == 'math_board_v2':
            from .rendering import preflight_math_layout
            preflight_math_layout(ctx)
        imported = import_precomputed_tts(ctx)
        if imported is not None:
            return imported
        from .concurrency import fish_slot
        with fish_slot(root):
            script(root, 'fish_tts.py', job/'manifest.json', '--out', job/'tts', '--resume', timeout=7200)
        target = job / 'tts/rendered_segments.json'
        return [target, *[Path(s['file']) for s in read_json(target)['segments']]]
    if number == 5:
        audio, timing = ctx['public']/'final-voice.m4a', job/'final-timing.json'
        speed_state = job/'voice-speed.json'
        voice_args = []
        if ctx['input'].get('mode') == 'math_board_v2':
            authored_math = read_json(ctx['input']['math_script']['path'])
            reading = authored_math.get('intro') or {}
            if reading.get('narration_segment_id'):
                voice_args = ['--reading-seconds', str(reading['duration_seconds']),
                              '--reading-segment-id', reading['narration_segment_id']]
        script(root, 'process_voice.py', job/'tts/rendered_segments.json',
               '--out-audio', audio, '--out-timing', timing, *voice_args, timeout=7200)
        if not speed_state.is_file():
            raise Blocked('VOICE_SPEED_STATE_MISSING', 'Stage 5 must persist the per-video voice speed before downstream timing/render work')
        state_speed = float(read_json(speed_state).get('speed', 0.0) or 0.0)
        timing_speed = float(read_json(timing).get('speed', 0.0) or 0.0)
        if state_speed != timing_speed or not float(read_json(speed_state)['speed_range'][0]) <= timing_speed <= float(read_json(speed_state)['speed_range'][1]):
            raise Blocked('VOICE_SPEED_STATE_MISMATCH', 'Final timing must use the exact persisted per-video speed in its frozen speed range')
        return [audio,timing,speed_state]
    if number == 6:
        if ctx['input'].get('mode') == 'math_board_v2':
            return bind_math_script(ctx)
        if ctx['input'].get('mode') == 'math_board':
            return bind_math_board(ctx)
        return bind_slideshow(ctx) if ctx['input'].get('mode') == 'slideshow' else bind_visual_cards(ctx)
    if number == 7:
        return prepare_remotion(ctx)
    if number == 8:
        return render(ctx)
    if number == 9:
        target = job / 'audio-validation.json'
        video = job/'final.mp4'
        rendered_job = read_json(job/'remotion-job.json')
        offset_seconds = float(rendered_job.get('audioStartFrame', 0)) / 30.0
        result = json.loads(script(root, 'validate_final.py', video, '--timing',
                                   job/'final-timing.json',
                                   '--audio-offset-seconds', str(offset_seconds), timeout=1800))
        result['sha256'] = digest(video)
        result['timing_sha256'] = digest(job/'final-timing.json')
        write_json(target,result,compact=True)
        return [target]
    if number == 10:
        return metadata(ctx)
    if number == 11:
        from .concurrency import upload_slot
        with upload_slot(root):
            return save_and_upload(ctx)
    raise Blocked('UNKNOWN_STAGE', 'Unknown stage number')

