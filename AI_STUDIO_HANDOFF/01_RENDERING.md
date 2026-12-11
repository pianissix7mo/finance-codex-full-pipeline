# Part 1 — Rendering core

Baseline: 74fc6c13e64b0cf4014df3d857eb8e9def91f347

## FILE: `scripts/pipeline/rendering.py`

Blob SHA: aab5d46b6342d38ef109e7b95b4ff4305733b83b

```python
"""Deterministic Remotion preparation and local rendering/runtime recovery."""
import math
import time
import os
import re
import json
from pathlib import Path
import shutil
from .io import Blocked, digest, read_json, run, run_streamed, write_json
from .display import _normalize_display_text
from .math_script import compile_inline_svg
from .concurrency import RENDER_CONCURRENCY

FIRST_INFO_MAX_FRAME = 6
CARD_SHELL_LEAD_FRAMES = 10
CARD_TEXT_REVEAL_TARGET_FRAMES = 45
HIGHLIGHT_TAIL_FRAMES = 5 * 30  # Keep the final five seconds (thanks) unhighlighted.

def _local_browser():
    return next(
        (shutil.which(name) for name in ('google-chrome-stable', 'google-chrome', 'chromium', 'chromium-browser')
         if shutil.which(name)),
        None,
    )

def _extend_hook_last_frame(source_hook, target, required_frames):
    """Pad a short Hook by holding its last decoded frame, leaving input unchanged."""
    import subprocess
    if required_frames <= 0:
        raise Blocked('HOOK_TIMING', 'Hook duration must be positive')
    target = Path(target)
    temporary = target.with_name(target.stem + '.partial.mp4')
    temporary.unlink(missing_ok=True)
    # Normalize to Remotion's 30 fps timeline before cloning the last frame.
    # Two spare frames ensure the final requested render frame can be decoded.
    required_frames_with_margin = required_frames + 2
    video_filter = (
        f'fps=30,tpad=stop_mode=clone:stop_duration={required_frames / 30 + 1:.6f},'
        f'trim=end_frame={required_frames_with_margin},setpts=PTS-STARTPTS'
    )
    try:
        subprocess.run(
            ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
             '-i', str(source_hook), '-map', '0:v:0', '-an', '-vf', video_filter,
             '-frames:v', str(required_frames_with_margin), '-c:v', 'libx264',
             '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
             '-movflags', '+faststart', str(temporary)],
            check=True, capture_output=True, text=True, timeout=1800,
        )
        probe = json.loads(subprocess.run(
            ['ffprobe', '-v', 'error', '-show_streams', '-show_format',
             '-of', 'json', str(temporary)],
            check=True, capture_output=True, text=True, timeout=120,
        ).stdout)
        videos = [stream for stream in probe.get('streams', [])
                  if stream.get('codec_type') == 'video']
        if (len(videos) != 1 or
                (videos[0].get('width'), videos[0].get('height')) != (1920, 1080) or
                int(videos[0].get('nb_frames', 0)) < required_frames_with_margin or
                float(probe.get('format', {}).get('duration', 0)) < required_frames / 30):
            raise ValueError('Padded Hook failed frame count, format or duration verification')
        os.replace(temporary, target)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, 'stderr', '') or str(exc)
        raise Blocked('HOOK_EXTEND_FAILED',
                      'Could not freeze the Hook final frame to cover Fish timing',
                      detail=str(detail)[-3000:]) from exc
    finally:
        temporary.unlink(missing_ok=True)
    return target


def prepare_slideshow_remotion(ctx):
    """Create one image/video-only Remotion scene per Chinese or English Fish segment."""
    from .slideshow import playable_video_frames
    timing = read_json(ctx['job']/'final-timing.json')
    plates = read_json(ctx['job']/'backgrounds.json')
    segments = timing['segments']
    if len(segments) != len(plates) or any(
        seg.get('scene_id') != plate['id'] for seg, plate in zip(segments,plates)
    ):
        raise Blocked('SLIDESHOW_TIMING', '每个 Slide 必须对应唯一、按顺序排列的 Fish 配音段')
    duration = math.ceil(float(timing['final_duration']) * 30)
    if duration <= 0:
        raise Blocked('SLIDESHOW_TIMING', '配音时长必须大于零')
    scenes, captions = [], []
    starts = [0] + [round(seg['final_start']*30) for seg in segments[1:]]
    ends = starts[1:] + [duration]
    for index,(plate,seg,start,end) in enumerate(zip(plates,segments,starts,ends)):
        scene_frames = end-start
        if scene_frames <= 0:
            raise Blocked('SLIDESHOW_TIMING', f'Slide {index+1} 配音不足一帧')
        entry = {
            'background':plate['background'],
            'startFrame':start,
            'durationInFrames':scene_frames,
            'blocks':[],
            'layoutFamily':'slideshow',
            'layoutVariant':'full_screen',
            'motionFamily':'slow_zoom',
            'mediaType':plate['media_type'],
        }
        if plate['media_type'] == 'video':
            entry['videoFrames'] = playable_video_frames(plate['media_duration'], scene_frames)
            if entry['videoFrames'] < scene_frames:
                if not plate.get('freeze'):
                    raise Blocked('SLIDESHOW_LAST_FRAME', '短 MP4 缺少冻结末帧')
                entry['freezeImage'] = plate['freeze']
        scenes.append(entry)
        captions.append({
            'text':str(seg['display_text']),
            'startFrame':round(seg['final_start']*30),
            'endFrame':round(seg['final_end']*30),
        })
    target=ctx['job']/'remotion-job.json'
    props={
        'visualTheme':'style3',
        'audio':(ctx['public']/'final-voice.m4a').relative_to(ctx['root']/'public').as_posix(),
        'durationInFrames':duration, 'scenes':scenes, 'captions':captions,
    }
    write_json(target,props,compact=True)
    return [target]


def prepare_math_remotion(ctx):
    """One Fish beat introduces one math overlay; prior overlays persist per page."""
    timing = read_json(ctx["job"] / "final-timing.json")
    plates = read_json(ctx["job"] / "backgrounds.json")
    segments = timing["segments"]
    if len(segments) != len(plates) or any(
        seg["scene_id"] != plate["id"] for seg, plate in zip(segments, plates)
    ):
        raise Blocked("MATH_TIMING", "Math visuals must match ordered Fish beat timings.")
    duration = math.ceil(float(timing["final_duration"]) * 30)
    starts = [0] + [round(seg["final_start"] * 30) for seg in segments[1:]]
    ends = starts[1:] + [duration]
    scenes = []
    current_page = None
    layers = []
    for plate, seg, start, end in zip(plates, segments, starts, ends):
        if end <= start or seg["final_end"] <= seg["final_start"]:
            raise Blocked("MATH_TIMING", "Fish beat must have a positive duration.")
        if plate["page"] != current_page:
            layers = []
            current_page = plate["page"]
        layers.append(plate["overlay"])
        scenes.append({
            "background": plate["question"],
            "startFrame": start, "durationInFrames": end - start,
            "blocks": [], "layoutFamily": "math_board",
            "layoutVariant": "full_screen", "motionFamily": "fish_reveal",
            "mathLayers": layers.copy(),
            # First beat starts after the controller's one-second intro silence.
            "mathRevealFrame": max(0, round(seg["final_start"] * 30) - start),
        })
    target = ctx["job"] / "remotion-job.json"
    props = {
        "visualTheme": "style4",
        "audio": (ctx["public"] / "final-voice.m4a").relative_to(ctx["root"] / "public").as_posix(),
        "durationInFrames": duration, "scenes": scenes, "captions": [],
    }
    write_json(target, props, compact=True)
    return [target]



def prepare_math_script_remotion(ctx, *, preflight=False):
    """Expand authored Fish beats into immutable Remotion board-state snapshots."""
    from .io import digest
    src = ctx["input"]["math_script"]
    if digest(src["path"]) != src["sha256"]:
        raise Blocked("MATH_ASSET_STALE", "math_script.json changed during processing.")
    authored = read_json(src["path"]) if preflight else read_json(ctx["job"] / "math-bound.json")
    if authored != read_json(src["path"]):
        raise Blocked("MATH_ASSET_STALE", "Bound math script differs from frozen input.")
    fish = read_json(ctx["job"] / "manifest.json")["segments"]
    if preflight:
        intro = authored.get("intro") or {}
        narrated = intro.get("narration_segment_id")
        position = 0
        synthetic = []
        for segment in fish:
            length = intro["duration_seconds"] if segment["id"] == narrated else 1
            synthetic.append({"id": segment["id"], "scene_id": segment["scene_id"],
                              "final_start": position, "final_end": position + length})
            position += length
        timings = {"segments": synthetic, "final_duration": position,
                   "narrated_reading_segment_id": narrated,
                   "narrated_reading_seconds": intro.get("duration_seconds")}
    else:
        timings = read_json(ctx["job"] / "final-timing.json")
    beats = authored["beats"]
    segments = timings["segments"]
    if not len(fish) == len(beats) == len(segments):
        raise Blocked("MATH_TIMING", "Fish and math beat counts differ.")
    for f, b, t in zip(fish, beats, segments):
        if (f["id"] != b["segment_id"] or t["id"] != f["id"]
                or t["scene_id"] != f["scene_id"]):
            raise Blocked("MATH_TIMING", "Fish and math segment IDs must match in order.")
    intro = authored.get("intro")
    narrated_intro = bool(intro and intro.get("narration_segment_id"))
    if narrated_intro:
        if fish[0]["id"] != intro["narration_segment_id"]:
            raise Blocked("MATH_INTRO", "First Fish segment must narrate the question-reading invitation.")
        if (timings.get("narrated_reading_segment_id") != intro["narration_segment_id"]
                or timings.get("narrated_reading_seconds") != intro["duration_seconds"]
                or abs(float(segments[1]["final_start"]) - intro["duration_seconds"]) > 0.035):
            raise Blocked("MATH_INTRO_TIMING", "Fish voice must reserve exactly the first 15 seconds for reading.")
    duration = math.ceil(float(timings["final_duration"]) * 30)
    starts = [0] + [round(s["final_start"] * 30) for s in segments[1:]]
    ends = starts[1:] + [duration]
    if duration <= 0:
        raise Blocked("MATH_TIMING", "Math video must have positive duration.")
    scenes, remotion_beats = [], []
    left, right, current_page = [], [], 0
    page_has_graph = {
        page: any(b["page"] == page and
                  any(a["type"] == "add_svg" for a in b["actions"]) for b in beats)
        for page in range(1, len(authored["pages"]) + 1)
    }
    def mutate(items, action):
        target = next((item for item in items if item["id"] == action["target_id"]), None)
        if target is None:
            return False
        if action["type"] == "replace":
            if "latex" in action:
                target["kind"] = "latex"
                target["latex"] = action["latex"]
                target.pop("text", None)
            else:
                target["kind"] = "text"
                target["text"] = action["text"]
                target.pop("latex", None)
        return True

    for idx, (b, seg, start, end) in enumerate(zip(beats, segments, starts, ends)):
        if (end <= start or float(seg["final_end"]) <= float(seg["final_start"])
                or round(seg["final_start"] * 30) < start):
            raise Blocked("MATH_TIMING", "Math segments require positive, ordered durations.")
        if narrated_intro and idx == 0:
            # The intro voice has a Fish segment and beat, but the entire
            # first 15s show the full rewritten question, never teaching steps.
            remotion_beats.append({
                "segment_id": b["segment_id"], "page": 0,
                "actions": [], "startFrame": round(float(seg["final_start"]) * 30),
                "endFrame": round(float(seg["final_end"]) * 30),
            })
            continue
        page = b["page"]
        page_entry = page != current_page
        if page_entry:
            left, right, current_page = [], [], page
        active = []
        for action in b["actions"]:
            kind = action["type"]
            if kind in ("add_text", "add_latex"):
                item = {"id": action["id"], "kind": "text" if kind == "add_text" else "latex",
                        "text": action["text"]} if kind == "add_text" else {
                            "id": action["id"], "kind": "latex", "latex": action["latex"]}
                left.append(item)
                active.append(action["id"])
            elif kind == "add_svg":
                item = {"id": action["id"], "kind": "svg"}
                if "svg" in action:
                    item["svgTree"] = compile_inline_svg(action["svg"])
                else:
                    item["data_ref"] = action["data_ref"]
                right.append(item)
                active.append(action["id"])
            elif kind in ("highlight", "replace"):
                if not mutate(left, action) and not mutate(right, action):
                    raise Blocked("MATH_ACTIONS", "Unknown target during Remotion preparation.")
                active.append(action["target_id"])
        reveal_frame = round(float(seg["final_start"]) * 30) - start
        remotion_beats.append({
            "segment_id": b["segment_id"], "page": page,
            "actions": b["actions"], "startFrame": round(float(seg["final_start"]) * 30),
            "endFrame": round(float(seg["final_end"]) * 30),
        })
        scenes.append({
            "background": "", "startFrame": start, "durationInFrames": end - start,
            "blocks": [], "layoutFamily": "math_board_v2",
            "layoutVariant": "full_screen", "motionFamily": "fish_reveal",
            "mathBoard": {
                "page": page,
                "title": authored["pages"][page - 1]["title"],
                "left": [dict(item) for item in left],
                "right": [dict(item) for item in right],
                "activeIds": active,
                "revealFrame": reveal_frame,
                "pageEntry": page_entry,
                "hasGraph": page_has_graph[page],
            },
        })
    # Both intro modes show a real 15s question slate. Narrated mode reserves
    # that time inside processed Fish audio; older silent mode prepends it.
    intro_frames = 0
    if intro:
        intro_frames = int(intro["duration_seconds"]) * 30
        question_items = [{"id": "intro-question", "kind": "text", "text": intro["question"]}]
        if intro.get("formula"):
            question_items.append({
                "id": "intro-formula", "kind": "latex", "latex": intro["formula"],
            })
        opening = {
            "background": "", "startFrame": 0, "durationInFrames": intro_frames,
            "blocks": [], "layoutFamily": "math_board_v2",
            "layoutVariant": "full_screen", "motionFamily": "fish_reveal",
            "mathBoard": {
                "page": 0, "title": intro["title"],
                "left": question_items, "right": [], "activeIds": [],
                "revealFrame": 0, "hasGraph": False,
                "readingPrompt": "Pause if you'd like to try it.",
                "readingCountdownSeconds": 5 if intro["duration_seconds"] == 15 else 0,
                "readingDurationSeconds": int(intro["duration_seconds"]),
            },
        }
        if not narrated_intro:
            for scene in scenes:
                scene["startFrame"] += intro_frames
            for beat in remotion_beats:
                beat["startFrame"] += intro_frames
                beat["endFrame"] += intro_frames
            duration += intro_frames
        scenes.insert(0, opening)
    props = {
        "visualTheme": "style4", "mathMode": "math_board_v2",
        "audioStartFrame": 0 if narrated_intro else intro_frames,
        "mathLayout": {
            "title_height": authored.get("layout", {}).get("title_height", 150),
            "left_ratio": authored.get("layout", {}).get("left_ratio", 0.62),
            "right_ratio": authored.get("layout", {}).get("right_ratio", 0.38),
            "hide_right_if_empty": True,
        },
        "mathData": authored.get("data", {}),
        "mathBeats": remotion_beats,
        "audio": "" if preflight else (ctx["public"] / "final-voice.m4a").relative_to(ctx["root"] / "public").as_posix(),
        "durationInFrames": duration, "scenes": scenes, "captions": [],
    }
    target = ctx["job"] / ("math-preflight-props.json" if preflight else "remotion-job.json")
    write_json(target, props, compact=True)
    return [target]



def prepare_remotion(ctx):
    if ctx['input'].get('mode') == 'math_board_v2':
        return prepare_math_script_remotion(ctx)
    if ctx['input'].get('mode') == 'math_board':
        return prepare_math_remotion(ctx)
    if ctx['input'].get('mode') == 'slideshow':
        return prepare_slideshow_remotion(ctx)
    timing = read_json(ctx['job'] / 'final-timing.json')
    plates = read_json(ctx['job'] / 'backgrounds.json')
    plan = read_json(ctx['job'] / 'bound-cards.json')
    layouts = plan['layouts']
    cards = ctx['input']['visual_cards']
    if plan.get('visual_cards_sha256') != digest(cards['path']):
        raise Blocked('VISUAL_CARDS_STALE', 'Card input changed after deterministic binding')
    manifest_path = ctx['job'] / 'manifest.json'
    if not manifest_path.is_file() or plan.get('manifest_sha256') != digest(manifest_path):
        raise Blocked('VISUAL_MANIFEST_STALE', 'deterministic card binding must be bound to the exact validated Stage 2A manifest bytes')
    saved_timing_sha = plan.get('timing_sha256')
    if saved_timing_sha != digest(ctx['job'] / 'final-timing.json'):
        raise Blocked('VISUAL_TIMING_STALE', 'deterministic card binding must be bound to the exact finalized Fish timing bytes')
    if [x.get('id') for x in layouts] != [x['id'] for x in plates]:
        raise Blocked('LAYOUT_SCENES', 'Saved card binding must cover input scenes in order')
    segments = timing['segments']
    segments_by_scene = {}
    for seg in segments:
        segments_by_scene.setdefault(seg.get('scene_id'), []).append(seg)
    missing_scene_ids = [
        plate['id'] for plate in plates if not segments_by_scene.get(plate['id'])
    ]
    if missing_scene_ids:
        raise Blocked(
            'TIMING_SCENE',
            'No processed audio for one or more scenes',
            scene_ids=missing_scene_ids,
        )
    duration = math.ceil(timing['final_duration'] * 30)
    hook = ctx['input'].get('hook')
    hook_prop = None
    if hook:
        hooked = segments_by_scene.get('hook', [])
        if len(hooked) != 1 or segments[0].get('scene_id') != 'hook':
            raise Blocked('HOOK_TIMING','Hook must own exactly one leading Fish timing segment')
        frames = round(hooked[0]['final_end'] * 30)
        if frames <= 0:
            raise Blocked('HOOK_TIMING', 'Hook timing must be positive')
        source_hook = ctx['public'] / 'hook.mp4'
        if (not source_hook.is_file() or digest(source_hook) != hook['sha256']
                or digest(hook['path']) != hook['sha256']):
            raise Blocked('HOOK_STALE','Hook input or job-local render copy changed')
        render_hook = source_hook
        if frames / 30 > hook['duration'] + 0.000001:
            render_hook = _extend_hook_last_frame(
                source_hook, ctx['public'] / 'hook-extended.mp4', frames)
        hook_prop = {'file':render_hook.relative_to(ctx['root']/'public').as_posix(),
                     'durationInFrames':frames}
    elif segments_by_scene.get('hook'):
        raise Blocked('HOOK_UNPAIRED','Hook audio cannot exist without the supplied video')
    scenes, captions = [], []
    for seg in segments:
        captions.append({'text':_normalize_display_text(str(seg['display_text'])),
                         'startFrame':round(seg['final_start']*30),
                         'endFrame':round(seg['final_end']*30)})
    for index, (plate, layout) in enumerate(zip(plates, layouts)):
        local = segments_by_scene[plate['id']]
        # Keep the first Clean background visible during the fixed opening
        # buffer; narration/captions/blocks still begin at their audio timing.
        start = 0 if index == 0 and not hook else round(local[0]['final_start'] * 30)
        next_ids = [p['id'] for p in plates[index+1:index+2]]
        end = round(segments_by_scene[next_ids[0]][0]['final_start'] * 30) if next_ids else duration
        layout_blocks = layout.get('blocks', [])
        scene_frames = end - start

        blocks = []
        last_text_end = -1
        for block_index, block in enumerate(layout_blocks):
            # The only binding is ordered 1:1, generated by the controller.
            segment = local[block_index]
            desired_start = max(0, round(segment['final_start'] * 30) - start)
            # final_end is an exclusive audio boundary. Fish owns the cue
            # point, while the renderer owns a short smooth reveal duration.
            spoken_end = min(scene_frames - 1, round(segment['final_end'] * 30) - start - 1)
            if spoken_end <= desired_start:
                raise Blocked('BLOCK_TIMING', 'Referenced Fish segment must have a positive Scene-local duration')

            # Start every card shell shortly before its spoken beat so the
            # left-fly can settle by the time text starts. The first card may
            # enter even earlier to avoid a long empty-background opening.
            enter_frame = max(0, desired_start - CARD_SHELL_LEAD_FRAMES)
            if block_index == 0:
                enter_frame = min(enter_frame, FIRST_INFO_MAX_FRAME)

            # Text is locked to Fish only at its start. Do not stretch a
            # reveal across the full spoken beat: target 1.5s (45 frames),
            # clipping only when the spoken window itself is shorter.
            text_start = desired_start
            text_end = min(spoken_end, text_start + CARD_TEXT_REVEAL_TARGET_FRAMES)
            # Highlight ends one frame before the NEXT CARD ENTERS, not its
            # Fish speech start. The fourth card ends at the next Scene boundary.
            if block_index + 1 < len(layout_blocks):
                next_beat_start = max(0, round(local[block_index + 1]['final_start'] * 30) - start)
                next_card_enter = max(0, next_beat_start - CARD_SHELL_LEAD_FRAMES)
            else:
                next_card_enter = scene_frames
            # Reserve the entire video's final five seconds for an unhighlighted closing.
            highlight_end = min(next_card_enter - 1, duration - HIGHLIGHT_TAIL_FRAMES - start - 1)
            if text_end <= text_start:
                raise Blocked('BLOCK_TIMING', 'Card reveal window must remain positive')
            if block_index > 0 and text_start < last_text_end:
                raise Blocked('CARD_TEXT_OVERLAP', 'One card must finish revealing before the next card begins')
            last_text_end = text_end

            # ZIP copy, explicit line breaks and emphasis are authoritative.
            visual_text = block['text']
            normalized_terms = block['emphasis_terms']
            out = {k:block[k] for k in ['x','y','width','height','fontSize']}
            out.update(
                text=visual_text,
                enterFrame=enter_frame,
                textStartFrame=text_start,
                textEndFrame=text_end,
                spokenEndFrame=highlight_end,
                segmentId=segment['id'],
                emphasisTerms=normalized_terms,
                countUp=bool(block.get('count_up', False)),
            )
            blocks.append(out)
        scene_props = {
            'id':plate['id'],
            'background':plate['background'],
            'startFrame':start,
            'durationInFrames':end-start,
            'blocks':blocks,
            'layoutFamily':'card_stack',
            'layoutVariant':'long_stack',
            'motionFamily':'fish_reveal',
        }
        scenes.append(scene_props)
    target = ctx['job'] / 'remotion-job.json'
    props = {'visualTheme':ctx.get('visual_theme','style1'),
             'audio':(ctx['public']/'final-voice.m4a').relative_to(ctx['root']/'public').as_posix(),
             'durationInFrames':duration,'scenes':scenes,'captions':captions}
    if hook_prop:
        if not scenes or scenes[0]['startFrame'] != hook_prop['durationInFrames']:
            raise Blocked('HOOK_SLIDE_SYNC','Slide 1 must start at the Hook end frame')
        props['hook'] = hook_prop
    write_json(target,props,compact=True)
    return [target, render_hook] if hook_prop and render_hook != source_hook else [target]


_CJK_FONT_FILES = (
    'node_modules/@fontsource/noto-sans-sc/400.css',
    'node_modules/@fontsource/noto-sans-sc/600.css',
    'node_modules/@fontsource/noto-sans-sc/700.css',
    'node_modules/@fontsource/noto-sans-sc/800.css',
)


def _prepare_render_font(root):
    """Recover only the pinned render-local CJK font when its imported files are missing."""
    missing = [rel for rel in _CJK_FONT_FILES if not (root / rel).is_file()]
    if not missing:
        return
    npm = shutil.which('npm')
    if not npm:
        raise Blocked('CJK_FONT_MISSING', 'Bundled Noto Sans SC is missing and npm is unavailable for targeted recovery',
                      stage=8, missing=missing, recoverable=True, user_input_required=False)
    run([
        npm, 'install', '--no-save', '--package-lock=false', '--ignore-scripts',
        '--no-audit', '--no-fund', '@fontsource/noto-sans-sc@5.3.0',
    ], root, timeout=300)
    missing = [rel for rel in _CJK_FONT_FILES if not (root / rel).is_file()]
    if missing:
        raise Blocked('CJK_FONT_MISSING', 'Targeted Noto Sans SC recovery completed but required files are still missing',
                      stage=8, missing=missing, recoverable=True, user_input_required=False)


def _known_network_sandbox_failure(exc):
    if not isinstance(exc, Blocked):
        return False
    evidence = ' '.join(
        str(exc.data.get(key, '')) for key in ('message', 'detail', 'stdout', 'stderr')
    ).casefold()
    return (
        'uv_interface_addresses' in evidence or
        ('networkinterfaces' in evidence and
         ('operation not permitted' in evidence or 'unknown system error' in evidence))
    )


def _math_render_error(exc):
    if not isinstance(exc, Blocked):
        return None
    evidence = '\n'.join(str(exc.data.get(k, '')) for k in ('message', 'stdout', 'stderr'))
    evidence = re.sub(r'\x1b\[[0-9;]*m', '', evidence)
    match = re.search(r'MATH_(?:BOARD|TITLE|SVG)_OVERFLOW[^\r\n]*', evidence)
    if match:
        return Blocked(match.group(0).split(':', 1)[0], match.group(0),
                       render_log=exc.data.get('render_log'))
    return None


def _render_graphics_batch(run_command, command, backend, *, cleanup=None, **kwargs):
    """Retry a graphics startup/context failure without abandoning the hybrid path."""
    from studio.gpu import graphics_failure, graphics_flags
    try:
        return run_command([*command, *graphics_flags(backend)], **kwargs), backend
    except Blocked as exc:
        if backend != 'angle' or _math_render_error(exc) or not graphics_failure(exc):
            raise
        if cleanup:
            cleanup()
        print('REMOTION_GRAPHICS_FALLBACK angle -> swangle', flush=True)
        return run_command([*command, *graphics_flags('swangle')], **kwargs), 'swangle'


def _clear_frame_batch(folder, frames):
    wanted = set(frames)
    for path in folder.glob('frame_*.png'):
        match = re.fullmatch(r'frame_(\d+)\.png', path.name)
        if match and int(match.group(1)) in wanted:
            path.unlink()


def preflight_math_layout(ctx):
    """Render every authored board state locally before paid narration."""
    props_file, = prepare_math_script_remotion(ctx, preflight=True)
    props = read_json(props_file)
    cli = ctx['root'] / 'node_modules/.bin/remotion'
    _prepare_render_font(ctx['root'])
    browser_args = _prepare_remotion_browser(ctx, cli)
    folder = ctx['job'] / 'math-preflight-frames'
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    try:
        # MathBoardScene overflow checks depend only on board state, not opacity animation.
        frames = sorted({s['startFrame'] + min(10, max(0, s['durationInFrames'] - 1)) for s in props['scenes']})
        preflight_concurrency = min(4, max(1, int(ctx.get('render_concurrency', 4))), max(1, (os.cpu_count() or 2) // 2))
        from studio.gpu import graphics_backend
        backend = graphics_backend()
        for start in range(0, len(frames), 200):
            batch = frames[start:start + 200]
            command = [cli, 'render', 'src/index.ts', 'FinanceVideo', folder,
                       '--props', props_file, '--frames=' + ','.join(map(str, batch)),
                       '--sequence', '--image-format=png',
                       '--image-sequence-pattern=frame_[frame].[ext]',
                       f'--concurrency={preflight_concurrency}',
                       *browser_args]
            try:
                _, backend = _render_graphics_batch(
                    lambda cmd, **kw: _run_remotion(cmd, ctx['root'], **kw),
                    command, backend, cleanup=lambda: _clear_frame_batch(folder, batch),
                    timeout=1800)
            except Blocked as exc:
                layout = _math_render_error(exc)
                if layout:
                    raise layout from exc
                raise Blocked('MATH_PREFLIGHT_FAILED', 'Math board preflight failed before Fish Audio.',
                              detail=exc.data) from exc
        from .math_hybrid import _frame_map
        _frame_map(folder, frames)
        print('MATH_PREFLIGHT_OK ' + str(len(frames)), flush=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _run_remotion(cmd, root, timeout, on_line=None):
    if os.name == 'nt' and Path(str(cmd[0])).name.lower() in {'remotion', 'remotion.cmd'}:
        node = shutil.which('node')
        cli_js = Path(root) / 'node_modules/@remotion/cli/remotion-cli.js'
        if node and cli_js.is_file():
            cmd = [node, cli_js, *cmd[1:]]
    def invoke(extra_env=None):
        args = [str(x) for x in cmd]
        if '--props' in args:
            import time
            props = Path(args[args.index('--props') + 1])
            log_path = props.parent / ('remotion-' + str(time.time_ns()) + '.log')
            with log_path.open('w', encoding='utf-8') as log:
                def record(line):
                    log.write(line)
                    log.flush()
                    if on_line:
                        on_line(line)
                try:
                    return run_streamed(cmd, root, timeout=timeout, env=extra_env, on_line=record)
                except Blocked as exc:
                    exc.data['render_log'] = str(log_path)
                    raise
        if on_line is None:
            return run(cmd, root, timeout=timeout, env=extra_env)
        return run_streamed(cmd, root, timeout=timeout, env=extra_env, on_line=on_line)
    try:
        return invoke()
    except Blocked as exc:
        if not _known_network_sandbox_failure(exc):
            raise
        compat = Path(root) / 'scripts/remotion_network_compat.cjs'
        if not compat.is_file():
            raise Blocked(
                'REMOTION_NETWORK_COMPAT_MISSING',
                'Known sandbox network-interface failure occurred but the minimal compatibility preload is missing',
                stage=8, recoverable=False, user_input_required=False,
            ) from exc
        preload = f'--require={compat}'
        current = os.environ.get('NODE_OPTIONS', '').strip()
        node_options = current if preload in current.split() else ' '.join(
            part for part in (current, preload) if part
        )
        return invoke({'NODE_OPTIONS': node_options})


def _prepare_remotion_browser(ctx, cli):
    """Resolve the browser only when render actually needs it."""
    root = ctx['root']
    browser = _local_browser()
    if browser:
        return ['--browser-executable', browser]
    _run_remotion([cli, 'browser', 'ensure'], root, timeout=300)
    return []


def render(ctx):
    props = ctx['job'] / 'remotion-job.json'
    cli = ctx['root'] / 'node_modules/.bin/remotion'
    _prepare_render_font(ctx['root'])
    browser_args = _prepare_remotion_browser(ctx, cli)
    output = ctx['job'] / 'final.mp4'
    # Style 3: FFmpeg performs continuous slow zoom; Remotion paints captions
    # only where the spoken text changes. Video scenes use normal Remotion.
    # FINANCE_STYLE3_HYBRID=0 permits old/new comparison and safe opt-out.
    render_concurrency = ctx.get('render_concurrency', RENDER_CONCURRENCY)
    if (ctx['input'].get('mode') == 'slideshow'
            and os.getenv('FINANCE_STYLE3_HYBRID', '1') != '0'):
        try:
            from .style3_hybrid import render_hybrid_style3
            render_hybrid_style3(ctx, cli, props, output, browser_args,
                                 render_concurrency)
            return [output]
        except Exception as exc:
            print('STYLE3_HYBRID_FALLBACK ' + str(exc)[-1500:], flush=True)
            print('REMOTION_RENDER_RESET', flush=True)
            output.unlink(missing_ok=True)
    # Style 4 v2: sample frames at actual visual changes and hold the
    # intervening intervals in FFmpeg. Preserve full Remotion as a safe fallback.
    # FINANCE_MATH_HYBRID=0 allows a deterministic old-vs-new benchmark.
    render_concurrency = ctx.get('render_concurrency', RENDER_CONCURRENCY)
    if (ctx['input'].get('mode') == 'math_board_v2'
            and os.getenv('FINANCE_MATH_HYBRID', '1') != '0'):
        try:
            from .math_hybrid import render_hybrid_math
            render_hybrid_math(ctx, cli, props, output, browser_args,
                               render_concurrency)
            return [output]
        except Exception as exc:
            layout = _math_render_error(exc)
            if layout:
                raise layout from exc
            print('MATH_HYBRID_FALLBACK ' + str(exc)[-1500:], flush=True)
            print('REMOTION_RENDER_RESET', flush=True)
            output.unlink(missing_ok=True)
    command = [cli, 'render', 'src/index.ts', 'FinanceVideo', output,
               '--props', props, '--codec=h264', '--pixel-format=yuv420p']
    render_concurrency = ctx.get('render_concurrency', RENDER_CONCURRENCY)
    command.append(f'--concurrency={int(render_concurrency)}')
    command.extend(browser_args)
    if os.getenv('FINANCE_DESKTOP') == '1':
        return _desktop_render(command, ctx, output)
    _run_remotion(command, ctx['root'], timeout=7200)
    return [output]



def _desktop_render(command, ctx, output):
    from studio.gpu import Monitor, detect, graphics_backend, graphics_failure, graphics_flags
    mode = os.getenv('FINANCE_GPU_MODE', 'Auto')
    use_gpu = mode != 'CPU Only' and detect().get('available', False)
    gpu_flags = ['--hardware-acceleration=required','--video-bitrate=16M','--log=verbose']
    cpu_flags = ['--hardware-acceleration=disable','--gl=swangle','--log=verbose']
    requested_backend = graphics_backend(use_gpu)
    backend = requested_backend if use_gpu else 'swangle'
    flags = [*gpu_flags, *graphics_flags(backend)] if use_gpu else cpu_flags
    started=time.monotonic()
    # Remotion's non-interactive verbose logger reports actual "Rendered N/TOTAL"
    # frame counts. Stream only these counts to the desktop UI, never an ETA.
    frame_pattern = re.compile(r'\bRendered\s+(\d+)\s*/\s*(\d+)\b')
    last_percent = -1
    last_frames = 0
    last_total = 0

    def reset_progress():
        nonlocal last_percent, last_frames, last_total
        last_percent, last_frames, last_total = -1, 0, 0
        print('REMOTION_RENDER_RESET', flush=True)

    def render_line(line):
        nonlocal last_percent, last_frames, last_total
        match = frame_pattern.search(line)
        if not match:
            return
        frames, total = int(match.group(1)), int(match.group(2))
        if not (total > 0 and 0 <= frames <= total):
            return
        # 100% is reserved for the successful final MP4, not frame completion
        # before mux/encode. Report at most one UI update per whole percent.
        percent = min(99, frames * 100 // total)
        if percent == last_percent:
            return
        last_percent, last_frames, last_total = percent, frames, total
        print('REMOTION_RENDER_PROGRESS '+json.dumps(
            {'percent':percent, 'frames':frames, 'total':total}), flush=True)

    reset_progress()
    with Monitor() as monitor:
        fallback = None
        try:
            logs = _run_remotion([*command,*flags], ctx['root'], timeout=7200,
                                on_line=render_line)
        except Blocked as exc:
            def encoder_or_gpu_error(error):
                evidence = ' '.join(str(error.data.get(k,'')) for k in ('stdout','stderr','message')).lower()
                return graphics_failure(error) or any(k in evidence for k in ('hardware','nvenc','cuda','gpu','angle','encoder'))

            if not use_gpu or _math_render_error(exc) or not encoder_or_gpu_error(exc):
                raise
            # GPU rasterization and NVENC are independent. A graphics-only
            # failure should not unnecessarily disable hardware encoding.
            if backend == 'angle' and graphics_failure(exc):
                fallback = 'ANGLE 图形启动失败，回退软件绘图，保留 NVIDIA 编码'
                output.unlink(missing_ok=True)
                reset_progress()
                backend = 'swangle'
                try:
                    logs = _run_remotion([*command,*gpu_flags,*graphics_flags(backend)], ctx['root'],
                                         timeout=7200, on_line=render_line)
                except Blocked as retry:
                    if _math_render_error(retry) or not encoder_or_gpu_error(retry):
                        raise
                    use_gpu = False
            else:
                use_gpu = False
            if not use_gpu:
                fallback = 'GPU 编码或图形启动失败，安全回退 CPU'
                backend = 'swangle'
                output.unlink(missing_ok=True)
                reset_progress()
                logs = _run_remotion([*command,*cpu_flags], ctx['root'], timeout=7200,
                                    on_line=render_line)
    if output.is_file():
        print('REMOTION_RENDER_PROGRESS '+json.dumps(
            {'percent':100, 'frames':last_total, 'total':last_total}), flush=True)
    report = monitor.report()
    report.update(render_concurrency=ctx.get('render_concurrency',8), elapsed_seconds=round(time.monotonic()-started,3), chromium_gl=backend, chromium_gl_requested=requested_backend, mode=mode, hardware_requested=mode != 'CPU Only', fallback=fallback,
                  encoder_confirmed=use_gpu and ('h264_nvenc' in logs.lower()),
                  output_bytes=output.stat().st_size)
    report['status'] = ('NVIDIA H.264 编码已确认' if report['encoder_confirmed'] else
                        fallback or 'CPU 编码' if not use_gpu else 'GPU 请求已完成；实际编码器尚未确认')
    write_json(ctx['job']/'render-diagnostics.json',report)
    (ctx['job']/'render-encoder.log').write_text(logs,encoding='utf-8')
    print('GPU_RENDER_STATUS '+report['status'],flush=True)
    return [output]
```

## FILE: `scripts/pipeline/style3_hybrid.py`

Blob SHA: ad8d5026c6b24e996e77f475eb3f4cc52ba6cd08

```python
"""Style 3 image-only hybrid rendering with original Remotion subtitle pixels.

Chromium samples only frames where subtitle text changes; FFmpeg performs
fractional-pixel 1.00x-1.06x center zoom and assembles exact 30fps video.
On any unsupported asset or failure, rendering.py runs full Remotion instead.
"""
import json
import math
import os
import shutil
import subprocess
import time
from pathlib import Path

from PIL import Image

from .io import read_json, write_json
from .math_hybrid import (
    _concat_manifest,
    _emit_render_progress,
    _frame_map,
    _render_batched_frames,
    _run_ffmpeg_with_progress,
    _verify_muxed_streams,
    caption_visible,
    split_caption,
)

FPS = 30
WIDTH, HEIGHT = 1920, 1080


def caption_change_frames(props):
    """Find each caption transition (including blank) at source 30fps times."""
    if props.get("visualTheme") != "style3" or props.get("mathMode") or props.get("hook"):
        raise ValueError("Not a hook-free Style 3 slideshow")
    total, scenes, captions = (props.get(x) for x in ("durationInFrames", "scenes", "captions"))
    if type(total) is not int or total < 1 or not isinstance(scenes, list) or not scenes:
        raise ValueError("Invalid slideshow scenes")
    if not isinstance(captions, list):
        raise ValueError("Invalid captions")
    position = 0
    for scene in scenes:
        if scene.get("layoutFamily") != "slideshow" or scene.get("mediaType") != "image":
            raise ValueError("Non-image scene requires full Remotion")
        start, length = scene.get("startFrame"), scene.get("durationInFrames")
        if type(start) is not int or type(length) is not int or start != position or length < 1:
            raise ValueError("Non-contiguous slideshow scenes")
        position += length
    if position != total:
        raise ValueError("Scene timeline does not match video duration")
    prepared = []
    last_end = 0
    for cap in captions:
        start, end, value = cap.get("startFrame"), cap.get("endFrame"), cap.get("text")
        if (type(start) is not int or type(end) is not int or not isinstance(value, str)
                or not 0 <= start < end <= total or start < last_end):
            raise ValueError("Invalid or overlapping caption timing")
        prepared.append((start, end, split_caption(value)))
        last_end = end
    points = [0]
    previous = None
    index = 0
    for frame in range(total):
        while index < len(prepared) and frame >= prepared[index][1]:
            index += 1
        current = None
        if index < len(prepared):
            start, end, chunks = prepared[index]
            if start <= frame < end:
                current = (index, caption_visible(
                    {"startFrame": start, "endFrame": end}, frame, chunks))
        if frame == 0:
            previous = current
        elif current != previous:
            points.append(frame)
            previous = current
    return points


def _media_file(root, name, *, audio=False):
    if not isinstance(name, str) or not name:
        raise ValueError("Missing media filename")
    base = (Path(root) / "public").resolve()
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise ValueError("Unsafe or missing media: " + name)
    if not audio:
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            raise ValueError("Expected a still image")
        with Image.open(path) as obj:
            obj.verify()
    return path


def _input_image(root, name):
    return _media_file(root, name)


def _validate_caption_plates(paths, frames, captions):
    for frame in frames:
        active = next((c for c in captions if c["startFrame"] <= frame < c["endFrame"]), None)
        value = (caption_visible(active, frame, split_caption(active["text"])) if active else "")
        with Image.open(paths[frame]) as img:
            if img.size != (WIDTH, HEIGHT) or img.mode != "RGBA":
                raise ValueError("Caption image must be transparent 1920x1080 RGBA")
            amin, amax = img.getchannel("A").getextrema()
            if amin != 0:
                raise ValueError("Caption background not transparent")
            if bool(value) != (amax != 0):
                raise ValueError("Caption visibility differs from Remotion")


def _scene_zoom_filter(index, frames, width=WIDTH, height=HEIGHT):
    """Smooth 6% center zoom using fractional-pixel sampling, not zoompan.

    zoompan rounds its crop origin to integer/chroma-aligned pixels, making a
    slow zoom visibly hold and then jump. Perspective interpolates a fractional
    source rectangle on every output frame. The repeated still gets an exact
    30fps time base before the per-frame transform.
    """
    if type(frames) is not int or frames < 1:
        raise ValueError("Invalid slideshow scene duration")
    zoom = f"(1+0.06*on/{max(1, frames - 1)})"
    left = f"W/2*(1-1/{zoom})"
    top = f"H/2*(1-1/{zoom})"
    return (
        f"[{index}:v]scale={width}:{height}:"
        "force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},setsar=1,"
        f"loop=loop={frames - 1}:size=1:start=0,"
        f"settb=1/{FPS},setpts=N,fps={FPS},"
        "perspective="
        f"x0='{left}':y0='{top}':"
        f"x1='W-({left})':y1='{top}':"
        f"x2='{left}':y2='H-({top})':"
        f"x3='W-({left})':y3='H-({top})':"
        "sense=source:eval=frame:interpolation=linear,"
        f"trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p[s{index}]"
    )


def _encode(ctx, props, images, concat, dest, use_gpu, *, progress_range=None):
    """FFmpeg resamples every zoom frame at fractional pixel positions."""
    root = Path(ctx["root"])
    audio = _media_file(root, props.get("audio"), audio=True)
    if props.get("audioStartFrame", 0) != 0:
        raise ValueError("Unexpected audio offset")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg executable not found")
    count = len(images)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y"]
    for path in images:
        cmd.extend(["-i", str(path)])
    cmd.extend(["-f", "concat", "-safe", "0", "-i", str(concat)])
    cmd.extend(["-i", str(audio)])
    filters = [_scene_zoom_filter(idx, scene["durationInFrames"])
               for idx, scene in enumerate(props["scenes"])]
    filters.append("".join(f"[s{i}]" for i in range(count)) +
                   f"concat=n={count}:v=1:a=0[background]")
    filters.append(f"[{count}:v]fps={FPS},format=rgba[caption]")
    filters.append("[background][caption]overlay=0:0:format=auto:"
                   "eof_action=repeat:shortest=0,format=yuv420p[out]")
    filter_file = Path(ctx["job"]) / "style3-ffmpeg-filters.txt"
    filter_file.write_text(";\n".join(filters) + "\n", encoding="utf-8")
    duration = props["durationInFrames"] / FPS
    cmd.extend(["-filter_complex_script", str(filter_file),
                "-map", "[out]", "-map", f"{count+1}:a:0",
                "-r", str(FPS), "-fps_mode", "cfr",
                "-frames:v", str(props["durationInFrames"]),
                "-pix_fmt", "yuv420p",
                "-af", "aresample=async=1:first_pts=0,apad,atrim=duration=%.9f" % duration])
    if use_gpu:
        cmd.extend(["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "20", "-b:v", "0", "-maxrate", "16M", "-preset", "p4"])
    else:
        cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"])
    cmd.extend(["-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(dest)])
    try:
        if progress_range is not None:
            code, stderr = _run_ffmpeg_with_progress(
                cmd, root, props["durationInFrames"], progress_range[0], progress_range[1], timeout=7200
            )
        else:
            done = subprocess.run(
                cmd, cwd=root, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=7200,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            code, stderr = done.returncode, done.stderr
        if code:
            raise RuntimeError("FFmpeg hybrid error: " + stderr[-3000:])
        if not dest.is_file() or dest.stat().st_size < 2048:
            raise RuntimeError("FFmpeg did not produce valid-looking output")
        _verify_muxed_streams(dest, props["durationInFrames"], duration)
        return stderr
    finally:
        filter_file.unlink(missing_ok=True)


def render_hybrid_style3(ctx, cli, props_file, output, browser_args, concurrency):
    from .rendering import _run_remotion
    from studio.gpu import Monitor, detect, graphics_backend
    started = time.monotonic()
    props = read_json(props_file)
    frames = caption_change_frames(props)
    total = props["durationInFrames"]
    if len(frames) >= math.ceil(total * 0.75):
        raise ValueError("Too many changing caption frames")
    images = [_input_image(ctx["root"], s["background"]) for s in props["scenes"]]
    job = Path(ctx["job"])
    folder = job / "style3-caption-frames"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    concat = job / "style3-caption.ffconcat"
    cap_props = job / "style3-caption-props.json"
    write_json(cap_props, dict(props, captionOnly=True), compact=True)
    gpu = os.getenv("FINANCE_GPU_MODE", "Auto") != "CPU Only" and detect().get("available", False)
    graphics = {'chromium_gl_requested': graphics_backend(gpu)}
    try:
        print("STYLE3_HYBRID_SAMPLE " + json.dumps({
            "caption_frames": len(frames), "source_frames": total}), flush=True)
        with Monitor() as monitor:
            render_log = _render_batched_frames(
                lambda cmd, **kw: _run_remotion(cmd, ctx["root"], **kw),
                cli, cap_props, folder, frames, browser_args, concurrency, total, end_pct=35, graphics=graphics,
            )
            paths = _frame_map(folder, frames)
            _validate_caption_plates(paths, frames, props["captions"])
            _concat_manifest(concat, paths, frames, total)
            try:
                encode_log = _encode(ctx, props, images, concat, output, gpu, progress_range=(35, 99))
            except RuntimeError:
                if not gpu:
                    raise
                print("STYLE3_HYBRID_GPU_FALLBACK CPU encoding", flush=True)
                output.unlink(missing_ok=True)
                encode_log = _encode(ctx, props, images, concat, output, False, progress_range=(35, 99))
                gpu = False
        report = monitor.report()
        report.update({
            **graphics, "mode": "style3_hybrid", "render_concurrency": int(concurrency),
            "elapsed_seconds": round(time.monotonic()-started, 3),
            "caption_frames": len(frames), "source_frames": total,
            "browser_frames_skipped": total-len(frames),
            "encoder_confirmed": gpu, "output_bytes": output.stat().st_size,
            "status": "NVIDIA H.264 编码已确认" if gpu else "CPU H.264 编码",
        })
        write_json(job / "render-diagnostics.json", report)
        (job / "render-encoder.log").write_text(
            "Remotion caption screenshots:\n" + render_log[-16000:] +
            "\nFFmpeg composition:\n" + encode_log[-16000:], encoding="utf-8")
        print("GPU_RENDER_STATUS " + report["status"], flush=True)
        _emit_render_progress(100, total, total)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        concat.unlink(missing_ok=True)
        cap_props.unlink(missing_ok=True)
```

## FILE: `scripts/pipeline/math_hybrid.py`

Blob SHA: 2fcbf7eebb1cf5158fbd790a1564413db5d17728

```python
"""Style 4 v2: render only changing Remotion frames; FFmpeg holds static frames.

Preserves source 30fps timing and the actual React-rendered captions, SVG and
KaTeX pixels. No intermediate screenshots are supplied in the input ZIP.
"""
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .io import Blocked, read_json, write_json


FPS = 30
CAPTION_LIMIT = 40
CAPTION_BREAK = set("。！？!?；;，,、：:")
_FRAME_FILE = re.compile(r"^frame_(\d+)\.png$")


def split_caption(text, max_chars=CAPTION_LIMIT):
    """Match src/video.tsx splitCaption() on code points."""
    remaining = list(text.strip())
    if len(remaining) <= max_chars:
        return ["".join(remaining)]
    chunks = []
    while len(remaining) > max_chars:
        cut = max_chars
        floor = max(1, int(max_chars * 0.55))
        for i in range(max_chars - 1, floor - 2, -1):
            if remaining[i] in CAPTION_BREAK:
                cut = i + 1
                break
        if cut == max_chars:
            for i in range(max_chars - 1, floor - 2, -1):
                if remaining[i].isspace():
                    cut = i + 1
                    break
        chunk = "".join(remaining[:cut]).strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:]
        while remaining and remaining[0].isspace():
            remaining = remaining[1:]
    tail = "".join(remaining).strip()
    if tail:
        chunks.append(tail)
    return chunks


def caption_visible(caption, frame, chunks):
    if not caption or not caption["startFrame"] <= frame < caption["endFrame"]:
        return None
    if len(chunks) <= 1:
        return chunks[0] if chunks else ""
    weights = [max(1, len(chunk)) for chunk in chunks]
    total = sum(weights)
    duration = max(1, caption["endFrame"] - caption["startFrame"])
    target = min(0.999999, max(0.0, (frame - caption["startFrame"]) / duration)) * total
    running = 0
    for chunk, weight in zip(chunks, weights):
        running += weight
        if target < running:
            return chunk
    return chunks[-1]


def _has_animated_active_item(board):
    active_ids = board.get("activeIds") or []
    if not active_ids or board.get("pageEntry") is True:
        return False
    left = board.get("left")
    right = board.get("right")
    if left is None and right is None:
        return True
    active_set = set(active_ids)
    items = [*(left or ()), *(right or ())]
    if not items:
        return True
    return any(item.get("id") in active_set and item.get("kind") != "svg" for item in items)


def changing_frames(props):
    """Return every frame where the browser-painted image can change.

    Style 4 v2 has no burned-in captions. Only scene changes,
    ten-frame formula reveals and the intro countdown can change
    pixels. Ignore any obsolete caption data in cached props.
    """
    if props.get("mathMode") != "math_board_v2" or props.get("visualTheme") != "style4":
        raise ValueError("Hybrid renderer accepts Style 4 v2 only")
    if props.get("hook"):
        raise ValueError("Hybrid renderer does not support an embedded video hook")
    total = props.get("durationInFrames")
    scenes = props.get("scenes", [])
    if type(total) is not int or total < 1 or not scenes:
        raise ValueError("Invalid Remotion duration or scenes")
    if any(scene.get("layoutFamily") != "math_board_v2" for scene in scenes):
        raise ValueError("Unexpected non-math scene; use standard Remotion")
    if scenes[0]["startFrame"] != 0 or any(
        s["startFrame"] + s["durationInFrames"] != next_s["startFrame"]
        for s, next_s in zip(scenes, scenes[1:])
    ) or scenes[-1]["startFrame"] + scenes[-1]["durationInFrames"] != total:
        raise ValueError("Math scenes must exactly tile the frame timeline")
    frames = []
    prev = None
    scene_index = 0
    for frame in range(total):
        while scene_index + 1 < len(scenes) and frame >= scenes[scene_index + 1]["startFrame"]:
            scene_index += 1
        scene = scenes[scene_index]
        board = scene["mathBoard"]
        local = frame - scene["startFrame"]
        if _has_animated_active_item(board):
            reveal = int(board.get("revealFrame", 0))
            # ActionPlayer.interpolate clamps before reveal and after frame 10.
            motion = max(0, min(10, local - reveal))
        else:
            motion = -1
        countdown = None
        if board.get("page") == 0 and board.get("readingCountdownSeconds"):
            reading_seconds = max(1, int(board.get("readingDurationSeconds") or 15))
            countdown_start = max(0, (reading_seconds - board["readingCountdownSeconds"]) * FPS)
            if countdown_start <= local < reading_seconds * FPS:
                countdown = board["readingCountdownSeconds"] - (local - countdown_start) // FPS
        signature = (scene_index, motion, countdown)
        if signature != prev:
            frames.append(frame)
            prev = signature
    return frames


def _frame_map(folder, frames):
    paths = {}
    for file in folder.iterdir():
        matched = _FRAME_FILE.fullmatch(file.name)
        if matched:
            frame = int(matched.group(1))
            if frame in paths:
                raise ValueError("Duplicate Remotion frame number")
            paths[frame] = file
    if set(paths) != set(frames):
        missing = sorted(set(frames) - set(paths))
        raise ValueError("Remotion did not produce all selected frames: " + str(missing[:8]))
    for p in paths.values():
        if p.stat().st_size < 1000:
            raise ValueError("Empty Remotion screenshot: " + p.name)
    return paths


def _concat_manifest(path, paths, frames, total):
    """Use precise video frame timestamps with a final sentinel image."""
    lines = ["ffconcat version 1.0"]
    for i, frame in enumerate(frames):
        image = paths[frame].resolve().as_posix().replace("'", "'\\''")
        end = frames[i + 1] if i + 1 < len(frames) else total
        if end <= frame:
            raise ValueError("Non-positive frame hold")
        lines += ["file '" + image + "'", "duration %.9f" % ((end - frame) / FPS)]
    sentinel = paths[frames[-1]].resolve().as_posix().replace("'", "'\\''")
    lines.append("file '" + sentinel + "'")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _emit_render_progress(percent, frames, total):
    print("REMOTION_RENDER_PROGRESS " + json.dumps({
        "percent": int(percent), "frames": int(frames), "total": int(total),
    }), flush=True)


def _run_ffmpeg_with_progress(command, cwd, total_frames, start_pct, end_pct, timeout=3600):
    """Run FFmpeg with -progress pipe:1 to drive live Studio progress bars without hanging."""
    progress_cmd = [command[0], "-progress", "pipe:1", "-nostats", *command[1:]]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        progress_cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=creationflags,
    )
    stderr_chunks = []

    def drain_stderr():
        try:
            for chunk in iter(lambda: proc.stderr.read(4096), ""):
                stderr_chunks.append(chunk)
        except OSError:
            pass

    import threading
    reader = threading.Thread(target=drain_stderr, daemon=True)
    reader.start()
    last_pct = start_pct
    deadline = time.monotonic() + timeout
    try:
        for line in proc.stdout:
            if time.monotonic() > deadline:
                proc.kill()
                raise subprocess.TimeoutExpired(progress_cmd, timeout)
            if line.startswith("frame="):
                raw = line.split("=", 1)[1].strip()
                if raw.isdigit() and total_frames > 0:
                    encoded = min(total_frames, int(raw))
                    pct = min(end_pct, start_pct + int((end_pct - start_pct) * encoded / total_frames))
                    if pct > last_pct:
                        last_pct = pct
                        _emit_render_progress(pct, encoded, total_frames)
        remaining = max(1.0, deadline - time.monotonic())
        code = proc.wait(timeout=remaining)
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise
    finally:
        reader.join(timeout=5)
        for stream in (proc.stdout, proc.stderr):
            if stream and not stream.closed:
                stream.close()
    stderr = "".join(stderr_chunks)
    return code, stderr


def _verify_muxed_streams(dest, expected_frames, expected_duration):
    """Verify exact frame count and audio/video stream durations after FFmpeg composition."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFprobe not found for hybrid output verification")
    verified = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries",
         "stream=codec_type,nb_frames,duration", "-of", "json", str(dest)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if verified.returncode:
        raise RuntimeError("FFprobe could not verify hybrid output: " + verified.stderr[-1000:])
    try:
        streams = json.loads(verified.stdout)["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video")
        narration = next(s for s in streams if s.get("codec_type") == "audio")
        frame_count = int(video["nb_frames"])
        video_seconds = float(video["duration"])
        audio_seconds = float(narration["duration"])
    except (ValueError, KeyError, StopIteration, TypeError) as exc:
        raise RuntimeError("Invalid hybrid output stream metadata") from exc
    if (frame_count != expected_frames or
            abs(video_seconds - expected_duration) > 0.10 or
            abs(audio_seconds - expected_duration) > 0.15):
        raise RuntimeError(
            "Hybrid output truncated: "
            f"frames={frame_count}/{expected_frames}, "
            f"video={video_seconds:.3f}s, audio={audio_seconds:.3f}s, "
            f"expected={expected_duration:.3f}s"
        )


def _encode_ffmpeg(ctx, concat_file, props, dest, use_gpu, *, progress_range=None):
    audio_name = props.get("audio")
    if not isinstance(audio_name, str) or not audio_name:
        raise ValueError("No processed narration audio")
    root = Path(ctx["root"])
    audio = (root / "public" / audio_name).resolve()
    public = (root / "public").resolve()
    if not audio.is_file() or not audio.is_relative_to(public):
        raise ValueError("Unsafe or missing math narration path")
    offset = int(props.get("audioStartFrame", 0))
    if offset < 0:
        raise ValueError("Invalid narration offset")
    duration = props["durationInFrames"] / FPS
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg not found")
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
    ]
    if offset:
        command += ["-itsoffset", "%.9f" % (offset / FPS)]
    command += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                "-r", str(FPS), "-fps_mode", "cfr",
                "-frames:v", str(props["durationInFrames"]),
                "-pix_fmt", "yuv420p", "-vf", "format=yuv420p",
                "-af", "aresample=async=1:first_pts=0,apad,atrim=duration=%.9f" % duration]
    if use_gpu:
        command += ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "20", "-b:v", "0", "-maxrate", "16M", "-preset", "p4"]
    else:
        command += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
    command += ["-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(dest)]
    if progress_range is not None:
        code, stderr = _run_ffmpeg_with_progress(
            command, root, props["durationInFrames"], progress_range[0], progress_range[1], timeout=3600
        )
    else:
        done = subprocess.run(
            command, cwd=root, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=3600,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        code, stderr = done.returncode, done.stderr
    if code:
        raise RuntimeError("FFmpeg hybrid encoding failed: " + stderr[-2500:])
    if not dest.is_file() or dest.stat().st_size < 2048:
        raise RuntimeError("FFmpeg hybrid video is empty")
    _verify_muxed_streams(dest, props["durationInFrames"], duration)
    return stderr


def _render_batched_frames(run_remotion, cli, props_file, folder, frames, browser_args, concurrency, total, *, end_pct=60, graphics=None):
    """Render selected Remotion frames in CLI-safe chunks with live progress updates."""
    frame_pattern = re.compile(r"\bRendered\s+(\d+)\s*/\s*(\d+)\b")
    from studio.gpu import graphics_backend
    from .rendering import _render_graphics_batch, _clear_frame_batch
    graphics = graphics if graphics is not None else {}
    backend = graphics.get('chromium_gl_requested') or graphics_backend()
    graphics['chromium_gl_requested'] = backend
    chunk_size = 400
    logs = []
    completed_before = 0
    last_pct = -1
    for start in range(0, len(frames), chunk_size):
        batch = frames[start:start + chunk_size]
        cmd = [cli, "render", "src/index.ts", "FinanceVideo", folder,
               "--props", str(props_file), "--frames=" + ",".join(map(str, batch)),
               "--sequence", "--image-format=png",
               "--image-sequence-pattern=frame_[frame].[ext]",
               "--concurrency=" + str(int(concurrency)), "--log=verbose", *browser_args]
        def on_line(line, base=completed_before):
            nonlocal last_pct
            match = frame_pattern.search(line)
            if not match:
                return
            rendered = base + int(match.group(1))
            pct = min(end_pct, int(end_pct * rendered / max(1, len(frames))))
            if pct > last_pct:
                last_pct = pct
                _emit_render_progress(pct, min(total, int(total * pct / 100)), total)

        log, backend = _render_graphics_batch(
            run_remotion, cmd, backend, cleanup=lambda: _clear_frame_batch(folder, batch),
            timeout=7200, on_line=on_line,
        )
        logs.append(log)
        completed_before += len(batch)
    graphics['chromium_gl'] = backend
    graphics['graphics_fallback'] = backend != graphics['chromium_gl_requested']
    return "\n".join(logs)


def render_hybrid_math(ctx, cli, props_file, output, browser_args, concurrency):
    """Render only event frames, then encode an exact-length 30fps MP4.

    Any rendering/encoder failure propagates for the standard Remotion fallback.
    Intermediate source PNGs are always removed (final MP4 is not removed).
    """
    from .rendering import _run_remotion
    from studio.gpu import detect, Monitor, graphics_backend
    started = time.monotonic()
    props = read_json(props_file)
    frames = changing_frames(props)
    total = props["durationInFrames"]
    if len(frames) >= math.ceil(total * 0.75):
        raise ValueError("Too many changing frames for hybrid rendering")
    folder = Path(ctx["job"]) / "math-hybrid-frames"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    concat_file = Path(ctx["job"]) / "math-hybrid.ffconcat"
    log = ""
    use_gpu = os.getenv("FINANCE_GPU_MODE", "Auto") != "CPU Only" and detect().get("available", False)
    graphics = {'chromium_gl_requested': graphics_backend(use_gpu)}
    try:
        print("MATH_HYBRID_SAMPLE " + json.dumps({
            "selected": len(frames), "total": total,
            "skipped_browser_frames": total - len(frames),
        }), flush=True)
        # Remotion renders no encoded audio/video at this stage: only screenshots.
        with Monitor() as monitor:
            log = _render_batched_frames(
                lambda cmd, **kw: _run_remotion(cmd, ctx["root"], **kw),
                cli, props_file, folder, frames, browser_args, concurrency, total, end_pct=65, graphics=graphics,
            )
            paths = _frame_map(folder, frames)
            _concat_manifest(concat_file, paths, frames, total)
            try:
                encode_log = _encode_ffmpeg(ctx, concat_file, props, output, use_gpu, progress_range=(65, 99))
            except RuntimeError:
                if not use_gpu:
                    raise
                print("MATH_HYBRID_GPU_FALLBACK CPU encoding", flush=True)
                output.unlink(missing_ok=True)
                encode_log = _encode_ffmpeg(ctx, concat_file, props, output, False, progress_range=(65, 99))
                use_gpu = False
        report = monitor.report()
        report.update({
            **graphics, "mode": "math_hybrid", "render_concurrency": int(concurrency),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "selected_frames": len(frames), "source_frames": total,
            "skipped_browser_frames": total - len(frames),
            "encoder_confirmed": use_gpu, "output_bytes": output.stat().st_size,
            "status": "NVIDIA H.264 编码已确认" if use_gpu else "CPU H.264 编码",
        })
        write_json(Path(ctx["job"]) / "render-diagnostics.json", report)
        (Path(ctx["job"]) / "render-encoder.log").write_text(
            "Hybrid screenshot render:\n" + log[-16000:] +
            "\nFFmpeg:\n" + encode_log[-16000:], encoding="utf-8")
        print("GPU_RENDER_STATUS " + report["status"], flush=True)
        _emit_render_progress(100, total, total)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        concat_file.unlink(missing_ok=True)
```

## FILE: `src/video.tsx`

Blob SHA: ba074cbf232c2f83c2f5141be7777567169d6a8d

```typescript
import React from 'react';
import '@fontsource/noto-sans-sc/400.css';
import '@fontsource/noto-sans-sc/600.css';
import '@fontsource/noto-sans-sc/700.css';
import '@fontsource/noto-sans-sc/800.css';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import type {InfoBlock, Scene, VideoJob, VisualThemeName} from './job';
import {STYLE_2_THEME} from './visual-themes';
import {MathBoardScene} from './math/MathBoardScene';

// Bundle the Chinese font with the Remotion app so fresh sandboxes do not
// depend on OS-installed CJK fonts or runtime web-font downloads.
const CJK_FONT_FAMILY = '"Noto Sans SC", sans-serif';

const weightedTextUnits = (text: string): number =>
  Array.from(text).reduce((sum, ch) => {
    if (/\s/.test(ch)) return sum + 0.35;
    if (/[\x00-\x7F]/.test(ch)) return sum + 0.58;
    return sum + 1;
  }, 0);

type PanelStyle = {
  accent: string;
  tint: string;
  border: string;
};

type CountSpec = {
  start: number;
  length: number;
  target: number;
  decimals: number;
  forcePlus: boolean;
};

const NUMBER_TOKEN = /[+-]?\d[\d,]*(?:\.\d+)?/g;
const RATIO_LINE = /^\s*[+-]?\d[\d,]*(?:\.\d+)?\s*\/\s*\d[\d,]*(?:\.\d+)?(?:\s*位)?\s*$/;

const countSpecForLine = (line: string): CountSpec | null => {
  const trimmed = line.trim();
  if (!trimmed || /^(?:19|20)\d{2}$/.test(trimmed) || /(?:19|20)\d{2}\s*年/.test(trimmed)) return null;

  const matches = Array.from(line.matchAll(NUMBER_TOKEN));
  if (!matches.length) return null;
  if (matches.length > 1 && !RATIO_LINE.test(trimmed)) return null;

  const remainder = trimmed
    .replace(NUMBER_TOKEN, '')
    .replace(/[%％+\-–—/：:·×xX倍bBpPsSkKmMtT万亿兆位\s]/g, '');
  if (matches.length === 1 && weightedTextUnits(remainder) > 3) return null;

  const first = matches[0];
  if (first.index == null) return null;
  const raw = first[0];
  const target = Number(raw.replace(/,/g, ''));
  if (!Number.isFinite(target)) return null;

  const decimalPart = raw.replace(/[+-]/g, '').split('.')[1] ?? '';
  return {
    start: first.index,
    length: raw.length,
    target,
    decimals: decimalPart.length,
    forcePlus: raw.startsWith('+'),
  };
};

const formatAnimatedNumber = (
  value: number,
  decimals: number,
  forcePlus: boolean,
): string => {
  const rounded = Math.abs(value).toFixed(decimals);
  const [integerPart, decimalPart] = rounded.split('.');
  const grouped = integerPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const sign = value < 0 ? '-' : forcePlus ? '+' : '';
  return `${sign}${grouped}${decimalPart == null ? '' : `.${decimalPart}`}`;
};

const animatedMetricText = (line: string, localFrame: number): string => {
  const spec = countSpecForLine(line);
  if (!spec) return line;

  const progress = interpolate(localFrame, [3, 29], [0, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const replacement = formatAnimatedNumber(spec.target * progress, spec.decimals, spec.forcePlus);
  return `${line.slice(0, spec.start)}${replacement}${line.slice(spec.start + spec.length)}`;
};

// Display-only formatting: source card JSON and Fish narration remain unchanged.
const formatCardNumbers = (text: string, preserveStandaloneYear = true): string =>
  text.replace(
    /(?<![A-Za-z0-9_.,])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![A-Za-z0-9_]|,\d)/g,
    (value, _number, offset: number, original: string) => {
      if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(value)) return value;
      const digits = value.replace(/^[+-]/, '').split('.')[0].replace(/,/g, '');
      const trailingText = original.slice(offset + value.length);
      if (/^(?:19|20)\d{2}$/.test(digits) &&
          (/^(?:年|年度|财年|Q[1-4])/.test(trailingText) || (preserveStandaloneYear && original.trim() === value))) {
        return value;
      }
      const sign = /^[+-]/.test(value) ? value[0] : '';
      const decimal = value.includes('.') ? '.' + value.split('.')[1] : '';
      return sign + digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + decimal;
    },
  );

const CARD_STACK_STYLES: PanelStyle[] = [
  {accent: '#f4c65f', tint: 'rgba(244,198,95,0.105)', border: 'rgba(145,181,211,0.25)'},
  {accent: '#ff6b73', tint: 'rgba(255,107,115,0.10)', border: 'rgba(145,181,211,0.25)'},
  {accent: '#83dcff', tint: 'rgba(131,220,255,0.10)', border: 'rgba(145,181,211,0.25)'},
  {accent: '#7be0a2', tint: 'rgba(123,224,162,0.095)', border: 'rgba(145,181,211,0.25)'},
];

type StyledRun = {
  text: string;
  kind: 'normal' | 'emphasis' | 'number';
};

const CARD_NUMBER_TOKEN = /[+-]?\d[\d,]*(?:\.\d+)?(?:[%％]|bps|bp|万|亿|兆|倍|财年|年|美元|人民币|元)?/gi;

const styledRunsForLine = (line: string, emphasisTerms: string[]): StyledRun[] => {
  const numberRanges = Array.from(line.matchAll(CARD_NUMBER_TOKEN))
    .filter((match) => match.index != null)
    .map((match) => ({start: match.index as number, end: (match.index as number) + match[0].length}));
  const emphasisRanges: Array<{start: number; end: number}> = [];
  for (const term of emphasisTerms) {
    if (!term) continue;
    let from = 0;
    while (from < line.length) {
      const at = line.indexOf(term, from);
      if (at < 0) break;
      emphasisRanges.push({start: at, end: at + term.length});
      from = at + term.length;
    }
  }
  const kindAt = (index: number): StyledRun['kind'] => {
    if (numberRanges.some((range) => index >= range.start && index < range.end)) return 'number';
    if (emphasisRanges.some((range) => index >= range.start && index < range.end)) return 'emphasis';
    return 'normal';
  };
  const runs: StyledRun[] = [];
  for (let i = 0; i < line.length; i += 1) {
    const kind = kindAt(i);
    const last = runs[runs.length - 1];
    if (last?.kind === kind) last.text += line[i];
    else runs.push({text: line[i], kind});
  }
  return runs;
};

const styledLineUnits = (line: string, emphasisTerms: string[]): number =>
  styledRunsForLine(line, emphasisTerms).reduce((sum, run) => {
    const multiplier = run.kind === 'number' ? 1.28 : run.kind === 'emphasis' ? 1.18 : 1;
    return sum + weightedTextUnits(run.text) * multiplier;
  }, 0);

const fittedCardFontSize = (
  lines: string[],
  requested: number,
  width: number,
  height: number,
  emphasisTerms: string[],
): number => {
  let base = Math.max(24, requested);
  while (base >= 24) {
    const paddingX = Math.max(36, Math.round(base * 0.46));
    const paddingY = Math.max(22, Math.round(base * 0.32));
    const contentWidth = Math.max(1, width - paddingX * 2);
    const contentHeight = Math.max(1, height - paddingY * 2);
    const maxWidth = Math.max(...lines.map((line) => styledLineUnits(line, emphasisTerms) * base * 1.02));
    const lineHeight = base * 1.44;
    const neededHeight = lines.length * lineHeight + Math.max(0, lines.length - 1) * Math.max(6, base * 0.10);
    if (maxWidth <= contentWidth && neededHeight <= contentHeight) return base;
    base -= 2;
  }
  return 24;
};

const clampProgress = (frame: number, start: number, end: number): number =>
  interpolate(frame, [start, end], [0, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

const CardStackBlock: React.FC<{block: InfoBlock; index: number; theme: VisualThemeName}> = ({block, index, theme}) => {
  const frame = useCurrentFrame();
  const textStart = block.textStartFrame;
  const textEnd = Math.max(textStart + 1, block.textEndFrame);
  const enterProgress = clampProgress(frame, block.enterFrame, block.enterFrame + 10);
  const translateX = interpolate(enterProgress, [0, 1], [-120, 0], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const revealProgress = interpolate(frame, [textStart, textEnd], [0, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const revealRight = Math.max(0, (1 - revealProgress) * 100);
  const textOpacity = interpolate(revealProgress, [0, 0.16, 1], [0, 1, 1], {
    easing: Easing.out(Easing.cubic),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  // Follow the Fish beat; cached older jobs without timing stay visually unchanged.
  const spokenEndFrame = Number.isFinite(block.spokenEndFrame) ? block.spokenEndFrame : textStart - 1;
  const focusDuration = spokenEndFrame - textStart + 1;
  const focusFadeFrames = Math.min(5, Math.max(1, Math.floor(focusDuration / 3)));
  const focus = focusDuration <= 1 ? 0 : Math.min(
    clampProgress(frame, textStart, textStart + focusFadeFrames),
    1 - clampProgress(frame, spokenEndFrame - focusFadeFrames + 1, spokenEndFrame + 1),
  );
  const paper = theme === 'style2'
    ? STYLE_2_THEME.palette[index % STYLE_2_THEME.palette.length]
    : null;
  const panel = CARD_STACK_STYLES[index % CARD_STACK_STYLES.length];
  // Style 1 only: a dim, wide light pool makes a gentle elliptical sweep
  // well inside the card. Keeping its center away from the clipped top/bottom
  // edges prevents the bright horizontal stripe seen in actual renders.
  // Style 2 retains its unchanged still paper border.
  const glowAngle = (Math.max(0, frame - textStart) / (30 * 10)) * Math.PI * 2 - Math.PI / 2;
  const glowX = 50 + 34 * Math.cos(glowAngle);
  const glowY = 50 + 16 * Math.sin(glowAngle);
  const lines = block.text.split('\n').map((line) => formatCardNumbers(line.trim())).filter(Boolean);
  const visibleLines = lines.length ? lines : [formatCardNumbers(block.text)];
  const visibleEmphasisTerms = (block.emphasisTerms ?? []).map((term) => {
    const grouped = formatCardNumbers(term, false);
    return visibleLines.some((line) => line.includes(grouped)) ? grouped : formatCardNumbers(term);
  });
  const boxHeight = block.height;
  const baseFont = fittedCardFontSize(
    visibleLines,
    block.fontSize,
    block.width,
    boxHeight,
    visibleEmphasisTerms,
  );
  const paddingX = Math.max(36, Math.round(baseFont * 0.46));
  const paddingY = Math.max(22, Math.round(baseFont * 0.32));
  const totalChars = Math.max(1, visibleLines.reduce((sum, line) => sum + Array.from(line).length, 0));
  let globalOffset = 0;
  let countUpUsed = false;

  return (
    <div
      style={{
        position: 'absolute',
        left: block.x,
        top: block.y,
        width: block.width,
        height: boxHeight,
        boxSizing: 'border-box',
        padding: `${paddingY}px ${paddingX}px`,
        border: paper
          ? `1.5px solid ${focus > 0.08 ? paper.accent : paper.edge}`
          : `1.25px solid rgba(${Math.round(145 + 60 * focus)}, ${Math.round(181 + 42 * focus)}, ${Math.round(211 + 28 * focus)}, ${(0.25 + 0.49 * focus).toFixed(3)})`,
        borderRadius: paper ? STYLE_2_THEME.cornerRadius : 22,
        background: paper
          ? `linear-gradient(110deg, ${paper.tint} 0%, ${paper.surface} 38%, ${paper.surface} 100%)`
          // Deep blue-gray remains opaque over white Clean images so white labels stay readable.
          // The four accents still appear in the edge rail, key figures and subtle light wash.
          : `linear-gradient(112deg, rgba(32,53,72,0.97) 0%, rgba(18,37,56,0.98) 45%, rgba(7,19,35,0.99) 100%)`,
        boxShadow: paper
          ? `0 9px 24px rgba(33,39,44,0.12), inset 0 1px 0 rgba(255,255,255,0.94), 0 0 ${Math.round(13 * focus)}px ${paper.tint}`
          : `0 12px 30px rgba(0,0,0,0.30), inset 0 1px 0 rgba(255,255,255,${(0.028 + 0.16 * focus).toFixed(3)}), 0 0 ${Math.round(17 * focus)}px rgba(130,190,255,${(0.24 * focus).toFixed(3)})`,
        fontFamily: CJK_FONT_FAMILY,
        color: paper?.ink ?? 'white',
        textShadow: paper ? 'none' : '0 2px 10px rgba(0,0,0,0.58)',
        opacity: enterProgress,
        transform: `translateX(${translateX}px)`,
        fontVariantNumeric: 'tabular-nums',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        alignItems: 'flex-start',
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: -1.25,
          top: -1.25,
          bottom: -1.25,
          width: 8,
          borderRadius: paper ? '26px 0 0 26px' : '22px 0 0 22px',
          background: paper?.accent ?? panel.accent,
          filter: `brightness(${(1 + 0.42 * focus).toFixed(3)})`,
          boxShadow: paper ? 'none' : `0 0 12px ${panel.tint}, 0 0 ${Math.round(16 * focus)}px rgba(255,255,255,${(0.35 * focus).toFixed(3)})`,
        }}
      />
      {/* Style 1 only: a soft moving light wash, never a visible orbiting line. */}
      {!paper && <div
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: 0,
          zIndex: 0,
          pointerEvents: 'none',
          opacity: focus,
          mixBlendMode: 'screen',
          background: [
            `radial-gradient(ellipse 255px 115px at ${glowX.toFixed(2)}% ${glowY.toFixed(2)}%, ${panel.accent}1b 0%, ${panel.accent}0e 40%, transparent 100%)`,
            `radial-gradient(ellipse 330px 140px at ${glowX.toFixed(2)}% ${glowY.toFixed(2)}%, rgba(218,233,255,0.032) 0%, transparent 100%)`,
          ].join(', '),
        }}
      />}
      <div
        style={{
          width: '100%',
          position: 'relative',
          zIndex: 1,
          clipPath: `inset(0 ${revealRight}% 0 0)`,
          opacity: textOpacity,
          filter: `brightness(${(1 + (paper ? 0.09 : 0.08) * focus).toFixed(3)})`,
          textShadow: paper ? 'none' : `0 2px 10px rgba(0,0,0,0.58), 0 0 ${Math.round(5 * focus)}px rgba(255,255,255,${(0.12 * focus).toFixed(3)})`,
        }}
      >
      {visibleLines.map((line, lineIndex) => {
        const lineRuns = styledRunsForLine(line, visibleEmphasisTerms);
        let runOffset = globalOffset;
        const rendered = lineRuns.map((run, runIndex) => {
          const chars = Array.from(run.text);
          const startOffset = runOffset;
          runOffset += chars.length;
          const scale = run.kind === 'number' ? 1.28 : run.kind === 'emphasis' ? 1.18 : 1;
          const weight = run.kind === 'normal' ? 600 : (paper ? 700 : 800);
          const color = paper ? (run.kind === 'normal' ? paper.ink : paper.secondaryInk) : (run.kind === 'normal' ? 'rgba(250,252,255,0.98)' : panel.accent);
          if (block.countUp && run.kind === 'number' && !countUpUsed) {
            countUpUsed = true;
            const runStartProgress = startOffset / totalChars;
            const runEndProgress = Math.max(runStartProgress + 0.001, runOffset / totalChars);
            const countProgress = interpolate(revealProgress, [runStartProgress, runEndProgress], [0, 1], {
              easing: Easing.out(Easing.cubic),
              extrapolateLeft: 'clamp',
              extrapolateRight: 'clamp',
            });
            return (
              <span
                key={`${lineIndex}-${runIndex}-count`}
                style={{
                  opacity: 1,
                  fontSize: baseFont * scale,
                  fontWeight: weight,
                  color,
                  lineHeight: 1.08,
                }}
              >
                {animatedMetricText(run.text, countProgress * 29)}
              </span>
            );
          }
          return (
            <span
              key={`${lineIndex}-${runIndex}`}
              style={{
                display: 'inline-block',
                fontSize: baseFont * scale,
                fontWeight: weight,
                color,
                lineHeight: 1.08,
              }}
            >
              {run.text}
            </span>
          );
        });
        globalOffset = runOffset;
        return (
          <div
            key={`${lineIndex}-${line}`}
            style={{
              width: '100%',
              minHeight: baseFont * 1.36,
              marginTop: lineIndex === 0 ? 0 : Math.max(6, Math.round(baseFont * 0.10)),
              textAlign: 'left',
              whiteSpace: 'nowrap',
            }}
          >
            {rendered}
          </div>
        );
      })}
      </div>
    </div>
  );
};

const SceneVisual: React.FC<{scene: Scene; theme: VisualThemeName}> = ({scene, theme}) => {
  if (scene.layoutFamily !== 'card_stack' || scene.layoutVariant !== 'long_stack' || scene.motionFamily !== 'fish_reveal') {
    throw new Error('CARD_LAYOUT_FAMILY');
  }
  if (scene.blocks.length !== 4) throw new Error('CARD_COUNT');
  scene.blocks.forEach((block, index) => {
    if (block.x !== 60 || block.y !== [224, 392, 560, 728][index] || block.width !== 684 || block.height !== 148) {
      throw new Error('CARD_FIXED_GEOMETRY');
    }
  });
  return <>{scene.blocks.map((block, index) => <CardStackBlock key={index} block={block} index={index} theme={theme} />)}</>;
};

// Style 3: one entire-frame image or silent video, no four-card overlays.
// Video frames beyond the Fish segment are trimmed. A shorter video is
// followed by its separately decoded final frame rather than looping it.
const SlideshowVisual: React.FC<{scene: Scene}> = ({scene}) => {
  const frame = useCurrentFrame();
  if (scene.layoutFamily !== 'slideshow') throw new Error('SLIDESHOW_LAYOUT_FAMILY');
  if (scene.mediaType === 'video') {
    const playing = Math.min(scene.durationInFrames, Math.max(1, scene.videoFrames ?? 1));
    if (playing < scene.durationInFrames && !scene.freezeImage) {
      throw new Error('SLIDESHOW_FREEZE_MISSING');
    }
    return (
      <AbsoluteFill style={{backgroundColor:'#000'}}>
        <Sequence from={0} durationInFrames={playing}>
          <OffthreadVideo src={staticFile(scene.background)} muted
            style={{width:'100%',height:'100%',objectFit:'cover'}} />
        </Sequence>
        {playing < scene.durationInFrames && scene.freezeImage && <Sequence from={playing}
          durationInFrames={scene.durationInFrames - playing}>
          <Img src={staticFile(scene.freezeImage)}
            style={{width:'100%',height:'100%',objectFit:'cover'}} />
        </Sequence>}
      </AbsoluteFill>
    );
  }
  const progress = Math.max(0, Math.min(1, frame / Math.max(1, scene.durationInFrames - 1)));
  return <AbsoluteFill style={{backgroundColor:'#000', overflow:'hidden'}}>
    <Img src={staticFile(scene.background)} style={{
      width:'100%', height:'100%', objectFit:'cover',
      transform:`scale(${1 + 0.06 * progress})`,
      transformOrigin:'center center',
    }} />
  </AbsoluteFill>;
};

// Math images are deterministic transparent PNG overlays generated before the ZIP.
// Each Fish beat makes precisely one new layer visible; older layers remain on the board.
const MathBoardVisual: React.FC<{scene: Scene}> = ({scene}) => {
  const frame = useCurrentFrame();
  if (scene.layoutFamily !== 'math_board') throw new Error('MATH_LAYOUT_FAMILY');
  const layers = scene.mathLayers ?? [];
  if (!layers.length) throw new Error('MATH_LAYER_COUNT');
  const revealAt = scene.mathRevealFrame ?? 0;
  const opacity = interpolate(frame, [revealAt, revealAt + 10], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const imageStyle: React.CSSProperties = {
    width: '100%',
    height: '100%',
    objectFit: 'contain',
    position: 'absolute',
    inset: 0,
  };
  return (
    <AbsoluteFill style={{backgroundColor: '#101827', overflow: 'hidden'}}>
      <Img src={staticFile(scene.background)} style={imageStyle} />
      {layers.map((layer, index) => (
        <Img key={layer} src={staticFile(layer)} style={{
          ...imageStyle,
          opacity: index === layers.length - 1 ? opacity : 1,
        }} />
      ))}
    </AbsoluteFill>
  );
};

const CAPTION_MAX_CHARS = 40;
const CAPTION_BREAK = /[。！？!?；;，,、：:]/;

const splitCaption = (text: string, maxChars = CAPTION_MAX_CHARS): string[] => {
  let remaining = Array.from(text.trim());
  if (remaining.length <= maxChars) return [remaining.join('')];
  const chunks: string[] = [];
  while (remaining.length > maxChars) {
    let cut = maxChars;
    const preferredFloor = Math.max(1, Math.floor(maxChars * 0.55));
    for (let i = maxChars - 1; i >= preferredFloor - 1; i -= 1) {
      if (CAPTION_BREAK.test(remaining[i])) {
        cut = i + 1;
        break;
      }
    }
    if (cut === maxChars) {
      for (let i = maxChars - 1; i >= preferredFloor - 1; i -= 1) {
        if (/\s/.test(remaining[i])) {
          cut = i + 1;
          break;
        }
      }
    }
    const chunk = remaining.slice(0, cut).join('').trim();
    if (chunk) chunks.push(chunk);
    remaining = remaining.slice(cut);
    while (remaining.length && /\s/.test(remaining[0])) remaining = remaining.slice(1);
  }
  const tail = remaining.join('').trim();
  if (tail) chunks.push(tail);
  return chunks;
};

const captionChunkForFrame = (
  text: string,
  frame: number,
  startFrame: number,
  endFrame: number,
): string => {
  const chunks = splitCaption(text);
  if (chunks.length <= 1) return chunks[0] ?? '';
  const weights = chunks.map((chunk) => Math.max(1, Array.from(chunk).length));
  const total = weights.reduce((sum, value) => sum + value, 0);
  const duration = Math.max(1, endFrame - startFrame);
  const progress = Math.min(0.999999, Math.max(0, (frame - startFrame) / duration));
  const target = progress * total;
  let accumulated = 0;
  for (let i = 0; i < chunks.length; i += 1) {
    accumulated += weights[i];
    if (target < accumulated) return chunks[i];
  }
  return chunks[chunks.length - 1];
};

const CaptionLayer: React.FC<{captions: VideoJob['captions']}> = ({captions}) => {
  const frame = useCurrentFrame();
  const active = captions.find((c) => frame >= c.startFrame && frame < c.endFrame);
  if (!active) return null;
  const visibleText = captionChunkForFrame(active.text, frame, active.startFrame, active.endFrame);

  return (
    <div
      style={{
        position: 'absolute',
        left: 130,
        right: 130,
        bottom: 44,
        minHeight: 88,
        maxHeight: 116,
        overflow: 'hidden',
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        textAlign: 'center',
        fontFamily: CJK_FONT_FAMILY,
        fontSize: 40,
        fontWeight: 600,
        lineHeight: 1.35,
        color: 'white',
        textShadow: '-2px -2px 2px #000, 2px -2px 2px #000, -2px 2px 2px #000, 2px 2px 2px #000',
      }}
    >
      {visibleText}
    </div>
  );
};

export const FinanceVideo: React.FC<VideoJob> = ({audio, audioStartFrame = 0, scenes, captions, hook, visualTheme = 'style3', mathMode, mathLayout, mathData, captionOnly = false}) => {
  // All Style 4 math videos are narration + authored board only: never burn in captions.
  const showCaptions = visualTheme !== 'style4';
  if (captionOnly) return <AbsoluteFill style={{backgroundColor: 'transparent'}}>{showCaptions && <CaptionLayer captions={captions} />}</AbsoluteFill>;
  return (
    <AbsoluteFill style={{backgroundColor: '#000'}}>
      {(audio || mathMode !== 'math_board_v2') && (audioStartFrame > 0
        ? <Sequence from={audioStartFrame}><Audio src={staticFile(audio)} /></Sequence>
        : <Audio src={staticFile(audio)} />)}
      {hook && <Sequence from={0} durationInFrames={hook.durationInFrames}>
        <AbsoluteFill><OffthreadVideo src={staticFile(hook.file)} muted style={{width:'100%',height:'100%',objectFit:'cover'}} /></AbsoluteFill>
      </Sequence>}
      {scenes.map((scene, index) => (
        <Sequence
          key={`${scene.background}-${index}`}
          from={scene.startFrame}
          durationInFrames={scene.durationInFrames}
        >
          <AbsoluteFill style={{backgroundColor: '#000'}}>
            {mathMode === 'math_board_v2' && visualTheme === 'style4' && scene.mathBoard && mathLayout
              ? <MathBoardScene board={scene.mathBoard} layout={mathLayout} data={mathData ?? {}} />
              : visualTheme === 'style3' ? <SlideshowVisual scene={scene} />
              : visualTheme === 'style4' ? <MathBoardVisual scene={scene} /> : <>
              <Img
                className="finance-clean-background"
                src={staticFile(scene.background)}
                style={{width: '100%', height: '100%', objectFit: 'contain'}}
              />
              <SceneVisual scene={scene} theme={visualTheme} />
            </>}
          </AbsoluteFill>
        </Sequence>
      ))}
      {showCaptions && <CaptionLayer captions={captions} />}
    </AbsoluteFill>
  );
};
```

## FILE: `src/job.ts`

Blob SHA: 049dd4459b3a78c8cae26ac14c205f039ce0a04f

```typescript
export type LayoutFamily = 'card_stack' | 'slideshow' | 'math_board' | 'math_board_v2';
export type LayoutVariant = 'long_stack' | 'full_screen';
export type MotionFamily = 'fish_reveal' | 'slow_zoom';
export type VisualThemeName = 'style1' | 'style2' | 'style3' | 'style4';


export type MathAction =
  | {type: 'add_text'; id: string; text: string}
  | {type: 'add_latex'; id: string; latex: string}
  | {type: 'add_svg'; id: string; data_ref: string; svg?: never}
  | {type: 'add_svg'; id: string; svg: string; data_ref?: never}
  | {type: 'highlight'; target_id: string}
  | {type: 'replace'; target_id: string; text?: string; latex?: string}
  | {type: 'new_page'};

export type MathBoardPage = {
  id: string;
  title: string;
};

export type InlineSvgNode = {tag: string; attrs: Record<string, string>; children: (InlineSvgNode | string)[]};

export type MathBoardItem = {
  id: string;
  kind: 'text' | 'latex' | 'svg';
  text?: string;
  latex?: string;
  data_ref?: string;
  svgTree?: InlineSvgNode;
};

export type MathBoardState = {
  page: number;
  title: string;
  left: MathBoardItem[];
  right: MathBoardItem[];
  activeIds: string[];
  revealFrame: number;
  // First beat of a new page: render content immediately, never fade from blank.
  pageEntry?: boolean;
  hasGraph: boolean;
  readingPrompt?: string;
  readingCountdownSeconds?: number;
  readingDurationSeconds?: number;
};

export type MathSvgElement = {
  type: 'line' | 'point' | 'circle' | 'rect' | 'polyline' | 'polygon' | 'path' | 'text';
  x?: number; y?: number; x1?: number; y1?: number; x2?: number; y2?: number;
  cx?: number; cy?: number; r?: number; width?: number; height?: number;
  points?: number[][];
  d?: string; text?: string; label?: string;
  stroke?: string; fill?: string; stroke_width?: number;
};
export type MathSvgData = {
  kind: 'svg_geometry';
  view_box?: [number, number, number, number];
  elements: MathSvgElement[];
};
export type MathBoardLayout = {title_height: number; left_ratio: number; right_ratio: number; hide_right_if_empty: true};
export type MathBeatTiming = {segment_id: string; page: number; actions: MathAction[]; startFrame: number; endFrame: number};
export type MathBoardV2Job = VideoJob & {
  mathMode: 'math_board_v2';
  mathLayout: MathBoardLayout;
  mathData: Record<string, MathSvgData>;
  mathBeats: MathBeatTiming[];
};

export type InfoBlock = {
  text: string;
  x: number;
  y: number;
  width: number;
  fontSize: number;
  height: number;
  enterFrame: number;
  textStartFrame: number;
  textEndFrame: number;
  spokenEndFrame: number;
  segmentId: string;
  emphasisTerms: string[];
  countUp: boolean;
};

export type Caption = {
  text: string;
  startFrame: number;
  endFrame: number;
};

export type Scene = {
  background: string;
  mediaType?: 'image' | 'video';
  videoFrames?: number;
  freezeImage?: string;
  mathLayers?: string[];
  mathRevealFrame?: number;
  mathBoard?: MathBoardState;
  startFrame: number;
  durationInFrames: number;
  blocks: InfoBlock[];
  layoutFamily: LayoutFamily;
  layoutVariant: LayoutVariant;
  motionFamily: MotionFamily;
};

export type VideoJob = {
  audio: string;
  captionOnly?: boolean;
  audioStartFrame?: number;
  visualTheme?: VisualThemeName;
  mathMode?: 'math_board_v2';
  mathLayout?: MathBoardLayout;
  mathData?: Record<string, MathSvgData>;
  mathBeats?: MathBeatTiming[];
  hook?: {file: string; durationInFrames: number};
  durationInFrames: number;
  scenes: Scene[];
  captions: Caption[];
};

// Studio defaults only. Production passes generated JSON with --props; no per-video source edits.
// Paths are relative to Remotion's public/ directory.
export const job: VideoJob = {
  audio: 'jobs/current/final-voice.m4a',
  durationInFrames: 300,
  scenes: [
    {
      background: 'jobs/current/scene-01.png',
      startFrame: 0,
      durationInFrames: 300,
      blocks: [],
      layoutFamily: 'card_stack',
      layoutVariant: 'long_stack',
      motionFamily: 'fish_reveal',
    },
  ],
  captions: [],
};
```

## FILE: `src/root.tsx`

Blob SHA: 570b966fcc3e6a267484665ff0fddc72b76a4c18

```typescript
import React from 'react';
import {Composition, useCurrentFrame} from 'remotion';
import {FinanceVideo} from './video';
import {job} from './job';
import type {VideoJob} from './job';

const BackgroundMotionFinanceVideo: React.FC<VideoJob> = (props) => {
  // Caption-only PNGs must retain alpha for FFmpeg compositing.
  if (props.captionOnly) return <FinanceVideo {...props} />;
  const frame = useCurrentFrame();
  const activeScene = props.scenes.find(
    (scene) => frame >= scene.startFrame && frame < scene.startFrame + scene.durationInFrames,
  );

  const sceneProgress = activeScene
    ? Math.min(
        1,
        Math.max(
          0,
          (frame - activeScene.startFrame) / Math.max(1, activeScene.durationInFrames - 1),
        ),
      )
    : 0;

  // Long-only background motion: each scene slowly pushes from 1.00x to 1.06x.
  const backgroundScale = 1 + sceneProgress * 0.06;

  return (
    <div
      className="finance-background-motion"
      style={{position: 'absolute', inset: 0, overflow: 'hidden', background: '#000'}}
    >
      <style>{`
        .finance-background-motion img.finance-clean-background {
          transform: scale(${backgroundScale});
          transform-origin: 50% 50%;
          will-change: transform;
        }
      `}</style>
      <FinanceVideo {...props} />
    </div>
  );
};

export const Root: React.FC = () => {
  return (
    <Composition
      id="FinanceVideo"
      component={BackgroundMotionFinanceVideo}
      durationInFrames={job.durationInFrames}
      fps={30}
      width={1920}
      height={1080}
      defaultProps={job}
      calculateMetadata={({props}: {props: VideoJob}) => ({durationInFrames: props.durationInFrames})}
    />
  );
};
```

## FILE: `studio/gpu.py`

Blob SHA: 18f5fce0de66a443e712fea3472639faaf8cb195

```python
"""Actual NVIDIA sampling; requested options never count as GPU usage evidence."""
import os
import shutil
import subprocess
import threading
import time
import psutil


def command(args, timeout=10):
    return subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

def detect():
    cli = shutil.which('nvidia-smi')
    if not cli and os.name == 'nt':
        from pathlib import Path
        path = Path(os.environ.get('WINDIR','C:/Windows'))/'System32'/'nvidia-smi.exe'
        if path.exists(): cli = str(path)
    if not cli: return {'available':False,'reason':'未找到 NVIDIA 驱动 nvidia-smi'}
    try:
        r = command([cli,'--query-gpu=name,driver_version','--format=csv,noheader'])
        return {'available':r.returncode == 0,'adapter':r.stdout.strip(),'cli':cli}
    except (OSError,subprocess.SubprocessError): return {'available':False,'reason':'NVIDIA 驱动检测失败'}

def graphics_backend(gpu_available=None):
    """Desktop NVIDIA defaults to ANGLE; CPU Only always requests software GL.

    FINANCE_GPU_GL=default retains Chromium's legacy selection for A/B tests.
    A requested backend is not evidence that hardware rasterization succeeded.
    """
    if os.getenv('FINANCE_GPU_MODE', 'Auto') == 'CPU Only':
        return 'swangle'
    override = os.getenv('FINANCE_GPU_GL', '').strip().lower()
    if override in ('angle', 'swangle', 'default'):
        return override
    if os.getenv('FINANCE_DESKTOP') != '1':
        return 'default'
    if gpu_available is None:
        gpu_available = detect().get('available', False)
    return 'angle' if gpu_available else 'swangle'


def graphics_failure(exc):
    data = getattr(exc, 'data', {})
    evidence = ' '.join(str(data.get(k, '')) for k in ('message', 'stdout', 'stderr', 'detail')) + ' ' + str(exc)
    evidence = evidence.lower()
    return any(marker in evidence for marker in (
        'gpu process', 'gpu initialization', 'gpu process isn\'t usable',
        'failed to initialize angle', 'angle initialization', 'egl_not_initialized',
        'egl initialization', 'failed to create context', 'context lost',
        'failed to launch the browser', 'browser has disconnected',
        'target closed', 'browser closed', 'gpu channel',
        'd3d11 device', 'failed to create d3d', 'webgl context',
    ))


def graphics_flags(backend):
    return [] if backend == 'default' else ['--gl=' + backend]


class Monitor:
    def __init__(self):
        self.samples=[]; self.stop_event=threading.Event(); self.gpu=detect()
    def __enter__(self):
        self.start=time.perf_counter(); self.thread=threading.Thread(target=self.collect,daemon=True);self.thread.start();return self
    def collect(self):
        while not self.stop_event.is_set():
            sample={'cpu_percent':psutil.cpu_percent(),'ram_used_bytes':psutil.virtual_memory().used}
            if self.gpu.get('available'):
                try:
                    r=command([self.gpu['cli'],'--query-gpu=utilization.gpu,utilization.encoder,memory.used','--format=csv,noheader,nounits'])
                    if r.returncode == 0:
                        row=r.stdout.splitlines()[0].split(','); sample.update(gpu_percent=float(row[0]),encoder_percent=float(row[1]),vram_mib=float(row[2]))
                except (ValueError,IndexError,OSError,subprocess.SubprocessError): pass
            self.samples.append(sample);self.stop_event.wait(1)
    def __exit__(self,*args):
        self.stop_event.set();self.thread.join(timeout=12)
    def report(self):
        return {'elapsed_seconds':time.perf_counter()-self.start,'gpu':self.gpu,'samples':self.samples,
                'encoder_activity_observed':any(x.get('encoder_percent',0)>0 for x in self.samples),
                'note':'系统级采样；编码器确认仍需要 Remotion 编码日志。'}
```

## FILE: `scripts/pipeline/concurrency.py`

Blob SHA: 48837e4dff84cdcd8170ecf7d527e9a16c3897f8

```python
"""Local task, Fish and upload locks; no CPU credits."""
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    from . import windows_lock as fcntl
import os
import subprocess
import tempfile
from pathlib import Path

RENDER_CONCURRENCY = 8


def _lock_dir(root: Path) -> Path:
    # Worktrees of the same repository must share slots across branches.
    configured = os.getenv('FINANCE_RESOURCE_LOCK_DIR')
    if configured:
        path = Path(configured).expanduser().resolve()
    else:
        root = Path(root).resolve()
        try:
            result = subprocess.run(['git', '-C', str(root), 'rev-parse', '--git-common-dir'],
                                    capture_output=True, text=True, check=False)
            common = result.stdout.strip() if result.returncode == 0 else ''
        except OSError:
            common = ''
        git_dir = (root / common).resolve() if common else None
        path = (git_dir.parent if git_dir else root) / 'work' / 'locks'
        if git_dir:
            remote = subprocess.run(['git', '-C', str(root), 'remote', 'get-url', 'origin'],
                                    capture_output=True, text=True, check=False)
            if remote.returncode == 0 and 'pianissix7mo/youtube-short-publisher' in remote.stdout:
                path = Path(tempfile.gettempdir()) / f'finance-youtube-short-publisher-{getattr(os, 'getuid', lambda: os.getlogin())()}' / 'locks'
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def exclusive_file_lock(path: Path, *, wait: bool, on_wait=None):
    """Hold one advisory flock; optionally wait after one nonblocking probe."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open('a+')
    waited = False
    acquired = False
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                raise
            waited = True
            if on_wait is not None:
                on_wait()
            fcntl.flock(handle, fcntl.LOCK_EX)
        acquired = True
        yield {'path': path, 'waited': waited}
    finally:
        try:
            if acquired:
                fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            handle.close()


@contextmanager
def job_lock(job: Path):
    """Prevent two controllers from executing the same run_id concurrently."""
    job = Path(job)
    # Windows cannot delete an open lock file during verified job cleanup.
    lock = job.parent / '.job-locks' / (job.name + '.lock') if os.name == 'nt' else job / 'pipeline.lock'
    with exclusive_file_lock(lock, wait=False) as lease:
        yield lease


@contextmanager
def upload_slot(root: Path, *, on_wait=None):
    """One Finance upload per local shared resource lock directory.

    The lease covers Stage 11/15 media transfer only, not rendering, processing
    or cleanup. All branches/worktrees and clones using the same lock directory
    share the slot; isolated cloud sandboxes cannot be coordinated by flock.
    """
    with exclusive_file_lock(_lock_dir(root) / 'upload.lock', wait=True, on_wait=on_wait) as lease:
        yield lease


@contextmanager
def fish_slot(root: Path, *, on_wait=None):
    """Exactly one Finance job may own Fish at a time.

    This does not change Fish's existing per-job segment concurrency.
    """
    with exclusive_file_lock(_lock_dir(root) / 'fish.lock', wait=True, on_wait=on_wait) as lease:
        yield lease
```
