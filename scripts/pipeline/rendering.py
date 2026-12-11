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
    # Style 3 routing:
    # - Pure image slideshows use style3_hybrid (FFmpeg 6% slow zoom + sampled captions).
    # - All-MP4 and mixed image+MP4 slideshows use style3_direct (FFmpeg direct/mixed
    #   composition + sampled captions), independently toggleable via FINANCE_STYLE3_DIRECT=0.
    # - FINANCE_STYLE3_HYBRID=0 disables all Style 3 fast paths and runs full Remotion.
    render_concurrency = ctx.get('render_concurrency', RENDER_CONCURRENCY)
    prior_fallback = None
    if (ctx['input'].get('mode') == 'slideshow'
            and os.getenv('FINANCE_STYLE3_HYBRID', '1') != '0'):
        route = None
        try:
            from .style3_direct import classify_style3_props
            route = classify_style3_props(read_json(props))
        except Exception as exc:
            print('STYLE3_ROUTE_FALLBACK ' + str(exc)[-1500:], flush=True)
            prior_fallback = {'from': 'style3_route', 'reason': str(exc)[-1500:]}
        if route == 'image_only':
            try:
                from .style3_hybrid import render_hybrid_style3
                render_hybrid_style3(ctx, cli, props, output, browser_args,
                                     render_concurrency)
                return [output]
            except Exception as exc:
                print('STYLE3_HYBRID_FALLBACK ' + str(exc)[-1500:], flush=True)
                print('REMOTION_RENDER_RESET', flush=True)
                output.unlink(missing_ok=True)
                prior_fallback = {'from': 'style3_hybrid', 'reason': str(exc)[-1500:]}
        elif route in ('direct', 'mixed'):
            if os.getenv('FINANCE_STYLE3_DIRECT', '1') != '0':
                try:
                    from .style3_direct import render_direct_style3
                    render_direct_style3(ctx, cli, props, output, browser_args,
                                         render_concurrency)
                    return [output]
                except Exception as exc:
                    print('STYLE3_DIRECT_FALLBACK ' + str(exc)[-1500:], flush=True)
                    print('REMOTION_RENDER_RESET', flush=True)
                    output.unlink(missing_ok=True)
                    prior_fallback = {
                        'from': 'style3_direct' if route == 'direct' else 'style3_mixed_hybrid',
                        'reason': str(exc)[-1500:],
                    }
            else:
                print('STYLE3_DIRECT_DISABLED FINANCE_STYLE3_DIRECT=0', flush=True)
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
        if prior_fallback is not None:
            return _desktop_render(command, ctx, output, prior_fallback=prior_fallback)
        return _desktop_render(command, ctx, output)
    _run_remotion(command, ctx['root'], timeout=7200)
    return [output]



def _desktop_render(command, ctx, output, *, prior_fallback=None):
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
    report.update(render_path='full_remotion', render_concurrency=ctx.get('render_concurrency',8), elapsed_seconds=round(time.monotonic()-started,3), chromium_gl=backend, chromium_gl_requested=requested_backend, mode=mode, hardware_requested=mode != 'CPU Only', fallback=fallback,
                  prior_fallback=prior_fallback, source_frames=last_total, output_frames=last_total,
                  encoder_requested='h264_nvenc' if mode != 'CPU Only' else 'libx264',
                  encoder_used='h264_nvenc' if (use_gpu and ('h264_nvenc' in logs.lower())) else ('libx264' if not use_gpu else 'unconfirmed'),
                  encoder_confirmed=use_gpu and ('h264_nvenc' in logs.lower()),
                  output_bytes=output.stat().st_size)
    report['status'] = ('NVIDIA H.264 编码已确认' if report['encoder_confirmed'] else
                        fallback or 'CPU 编码' if not use_gpu else 'GPU 请求已完成；实际编码器尚未确认')
    write_json(ctx['job']/'render-diagnostics.json',report)
    (ctx['job']/'render-encoder.log').write_text(logs,encoding='utf-8')
    print('GPU_RENDER_STATUS '+report['status'],flush=True)
    return [output]
