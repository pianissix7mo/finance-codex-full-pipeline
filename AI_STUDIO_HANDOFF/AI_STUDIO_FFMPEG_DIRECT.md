# FinanceVideoStudio — AI Studio FFmpeg Direct 开发任务与源码

基线：74fc6c13e64b0cf4014df3d857eb8e9def91f347（main；已包含 ANGLE/NVENC 与 Auto 并发优化）
仓库：https://github.com/pianissix7mo/finance-codex-full-pipeline

本文件包括 24 个相关源文件的完整内容及 blob SHA（不是整个仓库）。请先读需求，再按原路径理解代码。

## AI Studio 任务指令

直接实施代码，不要只给建议。目标：Style 3 已预渲染 MP4 或图片+MP4 的 ZIP 尽可能跳过 Chromium 全量逐帧渲染，采用 FFmpeg Direct / Mixed Hybrid，保留原始视频规范、字幕、配音和所有生产机制。

### 真实输入背景

示例 ZIP 01_58比50以色列变天.zip 包含 original_narration.txt、metadata.json、thumbnail.jpg、slide1.mp4 到 slide10.mp4，无独立 MP3；视频规格为 1920×1080、30fps、H.264、yuv420p、无音轨。其他 ZIP 可能已有预配音或不同媒体规格。当前图片-only Hybrid 遇 MP4 会回退完整 Remotion。不要假定原视频和最终旁白时长相等，不要误判预配音输入。示例 ZIP 不在本 MD 内。

### A. 实现范围

1. 先根据实际代码确认 props、背景类型、路径、字幕、冻结时长和原视频场景行为。不得发明第二套输入协议。
2. Stage 8 自动分流：纯图片沿用现有 Style 3 Hybrid；全 MP4 与混合输入新增 FFmpeg Direct / Mixed Hybrid（例如 scripts/pipeline/style3_direct.py，或合理扩展现有模块）；数学 Style 4 与历史兼容路径不变。
3. FFmpeg 直接读取源视频，按现有 startFrame/durationInFrames 及冻结 Fish/预配音时间轴逐段对齐。长视频按原定起点裁剪，短视频使用实际最后一帧停留补齐，不循环、不擅自变速；原媒体音轨不得混入旁白。遵循原 video.tsx/slideshow.py 的 cover、裁切、构图等规则；如概述与代码不一致，以现行行为为准并说明。图片延续既有 6% 小数像素连续缩放，不破坏画质。
4. 保留现有烧录字幕：复用 captionOnly 透明字幕 PNG 及字幕变化帧采样，FFmpeg 合成。字幕字体、位置、样式、透明度、中文英文规则及时间保持一致。不得关闭字幕或用外置字幕代替。浏览器只渲染必要字幕变化帧，不再逐帧处理已经制作好的 MP4。
5. 最终使用现有 h264_nvenc 参数，失败时 libx264 回退。保持 1080p、30fps、yuv420p、音频、码率约束、faststart、现有 final media QA。避免重复编码。只有在原契约允许无字幕、无需时长调整、所有媒体参数一致、concat/音画验证通过时，才可考虑 stream-copy（非必做）。有滤镜或烧录字幕时不可声称无损直接复制视频流。
6. 不引入必须安装的新依赖或外部服务；兼容 Windows bundled FFmpeg/Node/Chromium/Python。支持中文/空格路径、不同分辨率和帧率的视频、带音轨输入。控制长视频资源占用，避免无限制同时打开所有媒体；避免额外重复编码。CUDA 滤镜不是本次必要工作，除非能证明画质与现有算法等价、有明确回退与测试。
7. 新路径异常时删除未完成输出和临时文件，清楚记录失败原因，并按现有机制回退完整 Remotion。不得重跑收费 TTS、丢失配音缓存/冻结状态或吞掉紧急停止及真实布局错误。不得绕过最终 QA、SHA256 检查点与防重复上传。
8. 保留 Stage 8 真实进度协议及 render-diagnostics.json / render-encoder.log，区分 direct/mixed/image hybrid/full remotion，记录采样帧数、源/输出帧数、各阶段耗时、实际编码器确认及回退。新增 FINANCE_STYLE3_DIRECT=0 独立禁用开关用于 A/B；原有 FINANCE_STYLE3_HYBRID 开关含义不要破坏（若需明确交互，记录并测试）。
9. 保留最新 ANGLE + NVENC 优化、CPU 安全回退、Auto=最多4并发、手动2/4/6/8。不要修改 GUI、Fish API/发音/语速/预配音复用、队列、YouTube 上传/预约、目录、ZIP 契约、封面、数学板书、旧任务恢复或发布机制。若极少量集成改动必要，说明理由。
10. 不要处理或重新制作用户素材、不要调用 Fish/YouTube、不要提交 GitHub、不要构建 EXE。

### B. 测试验收

- Unit tests：纯图片、全MP4、混合、非Style3、opt-out、异常回退；精确帧数/分段边界、长短相等视频、最后帧停留、原音轨静音、字幕采样/时间、精确音频长度、Windows路径、异常清理。
- 实际 FFmpeg smoke/integration：用合成小 PNG、短 MP4（不同长度/分辨率、最后帧可区分、带原音轨）、合成旁白与既有 Remotion 透明字幕板。验证成品帧数、fps、尺寸、音频时长、字幕覆盖/边界、最后帧保持、裁剪、混合、无原音轨、无黑帧和明显接缝。不调用付费服务。
- 保持现有离线测试与 smoke 全部通过；新增测试应纳入现有测试发现或 CI（最小修改）。保持 compileall、tsc、scripts/test_offline.py 及已有 Style3/4 smoke。不降低测试标准，不宣称未经实际运行的测试通过。
- 性能 A/B：同一输入与冻结配音，原 full Remotion vs 新路径；记录总时长、Chromium 渲染帧数、可测的 CPU/GPU/RAM。减少浏览器帧数为核心目标，实测才能确认速度提升。没有 RTX3070 不得虚构该卡数据。

### C. 交付给 ChatGPT 审查和上传

返回 ZIP（保持真实仓库相对路径，只包含新增/修改文件）或 PATCH_RETURN.md（按真实相对路径独立列出每个完整可替换文件，也可附 unified diff）。禁止省略号、伪代码或只有建议。附 CHANGES.md：基线 commit、改动列表、原因、测试命令/实际结果、未验证事项、fallback 与兼容说明。若缺少 MD 未包含的相关文件，列出确切路径，不要猜写。ChatGPT 会核对最新 main、审查差异、处理冲突并触发 GitHub Actions。

---

# 源码快照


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

# Part 2 — Input, frozen timeline, pipeline and QA

Baseline: 74fc6c13e64b0cf4014df3d857eb8e9def91f347

## FILE: `scripts/pipeline/slideshow.py`

Blob SHA: 52e6b8a5cee223c6299e5c9b76c18f6fe7b6dba5

```python
"""Bilingual slideshow ZIP: original narration + one numbered image/video per Slide.

This mode handles new finance, science and story videos with one Fish beat
per slide. Retired four-card jobs can resume using their frozen checkpoints.
"""
import json
import math
from pathlib import Path
import re
import subprocess

from PIL import Image, ImageOps

from .io import Blocked, check_image, digest, object_digest, read_json, write_json, script
from .slideshow_fish import build_slide_segment, load_slide_pronunciations
from validate_manifest import TAG_RE as FISH_TAG

MEDIA_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.mp4'}
VIDEO_EXTENSIONS = {'.mp4'}
SLIDE_HEADING = re.compile(
    r'^\s*#{0,6}\s*(?:【|\[)?\s*(?:Slide|Scene)\s*(\d+)'
    r'(?:\s*[｜|:：\-–—]\s*.*|\s*[】\]]\s*|\s*)$', re.I,
)
MEDIA_NAME = re.compile(
    r'^(?:slide|scene)[-_ ]*0*([1-9]\d*)(?:[-_ ][^.]*)?\.(png|jpg|jpeg|webp|mp4)$',
    re.I,
)
HAN_CHARACTER = re.compile(r'[\u3400-\u9fff]')
LATIN_WORD = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*")


def detect_slideshow_language(segments) -> str:
    """Infer the speech language from bodies, not headings or emotion tags.

    Chinese narration can mention English model names; English narration may
    mention Chinese proper nouns. The metadata.json language override resolves
    deliberately ambiguous mixed-language narration.
    """
    speech = FISH_TAG.sub('', '\n'.join(seg['display_text'] for seg in segments))
    han_count = len(HAN_CHARACTER.findall(speech))
    latin_words = len(LATIN_WORD.findall(speech))
    return 'zh' if han_count >= 8 and han_count >= latin_words else 'en'


def _video_duration(source: Path) -> float:
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_streams', '-show_format',
             '-of', 'json', str(source)],
            check=True, capture_output=True, text=True, timeout=90,
        )
        probe = json.loads(result.stdout)
        streams = [s for s in probe.get('streams', []) if s.get('codec_type') == 'video']
        if len(streams) != 1:
            raise ValueError('expected exactly one video stream')
        video = streams[0]
        if int(video.get('width', 0)) <= 0 or int(video.get('height', 0)) <= 0:
            raise ValueError('invalid video dimensions')
        durations = [float(x) for x in (
            video.get('duration'), probe.get('format', {}).get('duration'),
        ) if x is not None]
        durations = [d for d in durations if math.isfinite(d) and d > 0]
        if not durations or max(durations) > 7200:
            raise ValueError('video duration must be positive and <= 2h')
        return min(durations)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Blocked('SLIDESHOW_VIDEO', 'MP4 素材无法解析或格式不合格：' + source.name) from exc


def playable_video_frames(media_duration: float, scene_frames: int) -> int:
    """Use one consistent video cutoff for hold planning and Remotion props."""
    return min(scene_frames, max(1, math.floor(float(media_duration) * 30) - 1))


def _image_valid(path: Path) -> None:
    try:
        with Image.open(path) as img:
            if img.width < 80 or img.height < 80:
                raise ValueError('image too small')
            img.verify()
    except (OSError, ValueError, SyntaxError) as exc:
        raise Blocked('SLIDESHOW_IMAGE', '图片素材损坏或尺寸太小：' + path.name) from exc


def _thumbnail(path: Path, target: Path) -> Path:
    try:
        if path.suffix.lower() in VIDEO_EXTENSIONS:
            subprocess.run([
                'ffmpeg', '-nostdin', '-y', '-v', 'error', '-i', str(path),
                '-map', '0:v:0', '-frames:v', '1', '-vf',
                'scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720',
                str(target),
            ], check=True, capture_output=True, timeout=120)
        else:
            with Image.open(path) as source:
                image = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'), (1280, 720))
                image.save(target, format='JPEG', quality=90)
        _image_valid(target)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Blocked('SLIDESHOW_THUMBNAIL', '无法从第一张图片或视频生成缩略图') from exc
    return target


_HORIZONTAL_RULE = re.compile(r'\s*[-*_]{3,}\s*')


def _is_ignored_junk(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).parts
    return any(part == '__MACOSX' for part in rel) or path.name.startswith('._') or path.name == '.DS_Store'


def load_slideshow_input(folder, root, validation_dir):
    folder = Path(folder).resolve()
    job = Path(validation_dir).resolve()
    job.mkdir(parents=True, exist_ok=True)
    # Scan ZIP contents once, then reuse this fixed inventory for all input checks.
    files = [p for p in folder.rglob('*') if p.is_file() and not _is_ignored_junk(p, folder)]
    hashes = {}

    def frozen_hash(path):
        path = Path(path)
        if path not in hashes:
            hashes[path] = digest(path)
        return hashes[path]

    narration_candidates = [
        p for p in files
        if p.name.casefold() in ('original_narration.txt', 'narration.txt')
    ]
    if len(narration_candidates) != 1:
        raise Blocked('SLIDESHOW_NARRATION',
                      '图片+视频 ZIP 必须包含唯一的 original_narration.txt 或 narration.txt')
    narration = narration_candidates[0]
    try:
        lines = narration.read_text(encoding='utf-8-sig').splitlines()
    except UnicodeError as exc:
        raise Blocked('SLIDESHOW_NARRATION', '口播稿必须使用 UTF-8') from exc
    title_index = next((i for i, line in enumerate(lines) if line.strip()), None)
    if title_index is None:
        raise Blocked('SLIDESHOW_NARRATION', '口播稿为空')
    title = lines[title_index].strip().lstrip('#').strip()
    if not title or len(title) > 100 or SLIDE_HEADING.match(lines[title_index].replace('**', '')) or FISH_TAG.fullmatch(title):
        raise Blocked('SLIDESHOW_TITLE', '第一非空行必须是最多 100 字符的视频主标题')
    if any(re.search(r'(?i)\bHOOK\b', line) and re.match(r'^\s*(?:#+\s*)?[【\[]?\s*HOOK', line)
           for line in lines):
        raise Blocked('SLIDESHOW_HOOK', '图片+视频模式不使用独立 HOOK')
    headings = [(i, int(match.group(1)))
                for i, line in enumerate(lines)
                if (match := SLIDE_HEADING.match(line.replace('**', '')))]
    if not headings or [num for _, num in headings] != list(range(1, len(headings) + 1)):
        raise Blocked('SLIDESHOW_SCENES', '口播稿必须包含连续编号的 Slide 1、Slide 2……标题')
    if any(line.strip() and not _HORIZONTAL_RULE.fullmatch(line)
           for line in lines[title_index + 1:headings[0][0]]):
        raise Blocked('SLIDESHOW_PRELUDE', '标题与 Slide 1 之间不能有未归属的口播（本模式无 HOOK）')
    sources = {}
    for p in files:
        if p.suffix.lower() not in MEDIA_EXTENSIONS:
            continue
        match = MEDIA_NAME.fullmatch(p.name)
        if not match:
            if p.stem.casefold() == 'thumbnail':
                continue
            raise Blocked('SLIDESHOW_MEDIA_NAME', '图片+视频素材请使用 slide1.png、slide2.mp4 等命名：' + p.name)
        number = int(match.group(1))
        if number in sources:
            raise Blocked('SLIDESHOW_MEDIA_DUPLICATE', f'Slide {number} 有多份素材，请每页只保留一份')
        sources[number] = p.resolve()
    if set(sources) != set(range(1, len(headings) + 1)):
        raise Blocked('SLIDESHOW_MEDIA_COUNT', '每个 Slide 必须对应一张图片或一个 MP4 视频，不得缺少或多出',
                      expected=len(headings), actual=sorted(sources))
    pronunciations, pronunciation_files = load_slide_pronunciations(folder, len(headings), files=files)
    segments = []
    scenes = []
    source_bodies = []
    for index, (start, number) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(lines)
        body = '\n'.join(
            line for line in lines[start + 1:end]
            if not _HORIZONTAL_RULE.fullmatch(line)
        ).strip()
        if not body or not FISH_TAG.sub('', body).strip():
            raise Blocked('SLIDESHOW_BODY', f'Slide {number} 没有可配音正文')
        if any(SLIDE_HEADING.match(line.replace('**', '')) for line in body.splitlines()):
            raise Blocked('SLIDESHOW_BODY', f'Slide {number} 正文中包含标题')
        scene_id = f'scene-{number:03d}'
        segments.append(build_slide_segment(number, body, pronunciations.get(number, ())))
        source_bodies.append(body)
        source = sources[number]
        if source.suffix.lower() in VIDEO_EXTENSIONS:
            duration = _video_duration(source)
            media_type = 'video'
        else:
            _image_valid(source)
            duration = None
            media_type = 'image'
        scenes.append({'id':scene_id, 'path':str(source), 'sha256':frozen_hash(source),
                       'media_type':media_type, 'media_duration':duration})
    language = detect_slideshow_language(segments)
    metadata_files = [p for p in files if p.name.casefold() == 'metadata.json']
    if not metadata_files:
        raise Blocked('SLIDESHOW_METADATA', '图片+视频 ZIP 必须包含 metadata.json（long.title 和 long.description）')
    if len(metadata_files) > 1:
        raise Blocked('SLIDESHOW_METADATA', 'metadata.json 只能有一个')
    supplied = read_json(metadata_files[0])
    declared_language = supplied.get('language') if isinstance(supplied, dict) else None
    if declared_language is not None:
        if declared_language not in ('zh', 'en'):
            raise Blocked('SLIDESHOW_LANGUAGE',
                          'metadata.json 的 language 只能为 zh 或 en')
        language = declared_language
    info = supplied.get('long') if isinstance(supplied, dict) else None
    if not isinstance(info, dict) or not isinstance(info.get('title'), str) or not isinstance(info.get('description'), str):
        raise Blocked('SLIDESHOW_METADATA', 'metadata.json 需要 long.title 和 long.description')
    if not 1 <= len(info['title']) <= 100 or len(info['description']) > 5000:
        raise Blocked('SLIDESHOW_METADATA', 'YouTube 标题或描述超出长度上限')
    metadata = {'long':{'title':info['title'], 'description':info['description']}}
    manifest = {
        'schema_version':3, 'source_sha256':frozen_hash(narration),
        'closing_appended':False, 'mode':'slideshow', 'language':language,
        'source_body_text':'\n\n'.join(source_bodies), 'segments':segments,
    }
    manifest_path = job/'manifest.json'
    write_json(manifest_path, manifest, compact=True)
    # Run the original, strict Fish validator before any paid request. This
    # catches modified narration, misplaced tags and invalid numeric speech.
    try:
        receipt = json.loads(script(Path(root), 'validate_manifest.py', manifest_path))
    except (Blocked, ValueError) as exc:
        raise Blocked('SLIDESHOW_FISH_VALIDATION',
                      '图片+视频 Fish 原稿、情绪标签或读音替换未通过验证') from exc
    receipt.update({'mode':'slideshow', 'manifest_sha256':frozen_hash(manifest_path)})
    write_json(job/'manifest-validation.json', receipt, compact=True)
    thumbnails = [p for p in files
                  if p.stem.casefold() == 'thumbnail' and p.suffix.lower() in {'.png','.jpg','.jpeg'}]
    if len(thumbnails) > 1:
        raise Blocked('SLIDESHOW_THUMBNAIL', '缩略图只能有一张')
    thumbnail = thumbnails[0] if thumbnails else _thumbnail(sources[1], job/'generated-thumbnail.jpg')
    _image_valid(thumbnail)
    check_image(thumbnail)
    if thumbnail.stat().st_size > 50_000_000:
        raise Blocked('SLIDESHOW_THUMBNAIL', '缩略图不能超过 50 MB')
    originals = [narration, *sources.values(), *metadata_files, *thumbnails,
                 *pronunciation_files]
    identities = {str(path):frozen_hash(path) for path in originals}
    # Freeze generated files too, so resume cannot silently use modified content.
    identities[str(manifest_path)] = frozen_hash(manifest_path)
    identities[str(thumbnail)] = frozen_hash(thumbnail)
    result = {
        'mode':'slideshow',
        'narration':str(narration), 'narration_sha256':frozen_hash(narration),
        'fish_manifest':{'path':str(manifest_path), 'sha256':frozen_hash(manifest_path)},
        'scenes':scenes, 'thumbnail':{'path':str(thumbnail),'sha256':frozen_hash(thumbnail)},
        'provided_metadata':metadata, 'identities':identities,
    }
    result['input_fingerprint'] = object_digest(result)
    result['job_id'] = result['input_fingerprint'][:20]
    return result
```

## FILE: `scripts/pipeline/slideshow_fish.py`

Blob SHA: f27a947242d2d3cff63949babf612bcfd8a82500

```python
"""Prepaid Fish text preparation for one-media-per-slide projects.

Keep the user's authored narration and captions immutable. Spoken substitutions
are declared and validated before calling the paid Fish API.
"""
import re

from validate_manifest import (
    TAG_RE,
    _required_2_to_links,
    _required_english_hyphen_numbers,
    _replace_normalized_once,
)
from .io import Blocked, read_json


def load_slide_pronunciations(folder, slide_count, *, files=None):
    """Optional overrides; a supplied ZIP file inventory avoids redundant scans."""
    if files is None:
        files = [p for p in folder.rglob("*") if p.is_file()]
    files = [p for p in files if p.name.casefold() == "fish_pronunciation.json"]
    if len(files) > 1:
        raise Blocked("SLIDESHOW_PRONUNCIATION", "fish_pronunciation.json 只能有一个")
    if not files:
        return {}, []
    path = files[0]
    data = read_json(path)
    if not isinstance(data, dict) or set(data) != {"slides"} or not isinstance(data["slides"], dict):
        raise Blocked("SLIDESHOW_PRONUNCIATION", "fish_pronunciation.json 需要 slides 对象")
    overrides = {}
    for key, values in data["slides"].items():
        if not isinstance(key, str) or not re.fullmatch(r"[1-9]\d*", key):
            raise Blocked("SLIDESHOW_PRONUNCIATION", "自定义读音的 Slide 编号必须是正整数")
        number = int(key)
        if number > slide_count or not isinstance(values, list):
            raise Blocked("SLIDESHOW_PRONUNCIATION", "自定义读音必须对应现有 Slide 的替换列表")
        if any(not isinstance(v, dict) or not isinstance(v.get("original"), str)
               or not isinstance(v.get("spoken"), str)
               or v.get("kind", "pronunciation") not in ("pronunciation", "spoken_link", "english_number")
               for v in values):
            raise Blocked("SLIDESHOW_PRONUNCIATION", "自定义读音需包含 original、spoken 和合法 kind")
        overrides[number] = values
    return overrides, [path]


def build_slide_segment(number, body, overrides=()):
    """Reapply legacy English code/link rules; verify all substitutions upstream."""
    scene_id = f"scene-{number:03d}"
    seg_id = f"seg-{number:03d}"
    display_text = TAG_RE.sub("", body)
    tts_text = body
    replacements = []
    # Hyphen-number tokens must stay English (GLP-1, GPT-4, COVID-19).
    # The embedded 2 linker must pronounce 'to' (B2B, P2P, TakeMe2Space).
    for kind, pairs in (
        ("english_number", _required_english_hyphen_numbers(display_text)),
        ("spoken_link", _required_2_to_links(display_text)),
    ):
        for original, spoken in pairs:
            try:
                tts_text = _replace_normalized_once(tts_text, original, spoken, seg_id)
            except ValueError as exc:
                raise Blocked("SLIDESHOW_FISH_REPLACEMENT",
                              f"Slide {number} 自动读音替换无法安全应用：{original}") from exc
            replacements.append({"original": original, "spoken": spoken, "kind": kind})
    for item in overrides:
        original, spoken = item["original"], item["spoken"]
        try:
            tts_text = _replace_normalized_once(tts_text, original, spoken, seg_id)
        except ValueError as exc:
            raise Blocked("SLIDESHOW_FISH_REPLACEMENT",
                          f"Slide {number} 自定义读音替换未匹配原稿：{original}") from exc
        replacements.append({"original": original, "spoken": spoken,
                             "kind": item.get("kind", "pronunciation")})
    return {"id": seg_id, "scene_id": scene_id,
            "display_text": display_text, "tts_text": tts_text,
            "tts_replacements": replacements}
```

## FILE: `scripts/pipeline/contract.py`

Blob SHA: 3d6140bb90a0cd219a4a116e02ea0a142200470c

```python
"""V2 ZIP contract: supplied final text and segmentation, verified before Fish."""
from pathlib import Path
import re
from .io import Blocked, digest, read_json, write_json, object_digest, check_image, script, is_narration_heading, slide_heading_number, THUMBNAIL_UPLOAD_LIMIT_BYTES
from .visual_cards import load_visual_cards
from validate_manifest import TAG_RE


def load_input(folder, root, validation_dir, visual_theme=None):
    if visual_theme == 'style4':
        from .math_board import load_math_input
        return load_math_input(folder, root, validation_dir)
    # Style 3 owns its separate one-media-per-slide contract.
    if visual_theme == 'style3':
        from .slideshow import load_slideshow_input
        return load_slideshow_input(folder, root, validation_dir)
    folder = Path(folder).resolve()
    descriptor = read_json(folder/'finance_input.json')
    if not isinstance(descriptor, dict) or descriptor.get('schema_version') != 2:
        raise Blocked('ZIP_SCHEMA', 'finance_input.json 必须声明 schema_version: 2。')
    def file(name):
        if (not isinstance(name, str) or not name or '\\' in name or ':' in name
                or Path(name).is_absolute() or '..' in Path(name).parts):
            raise Blocked('ZIP_PATH', '素材必须使用 ZIP 内的相对路径。')
        p = (folder/name).resolve()
        if not p.is_relative_to(folder) or not p.is_file():
            raise Blocked('ZIP_MISSING', 'ZIP 缺少文件：'+name)
        return p
    narration = file(descriptor.get('narration'))
    manifest = file(descriptor.get('fish_manifest'))
    cards = file(descriptor.get('visual_cards'))
    thumb = file(descriptor.get('thumbnail')); check_image(thumb)
    if thumb.stat().st_size > THUMBNAIL_UPLOAD_LIMIT_BYTES:
        raise Blocked('THUMBNAIL_SIZE', 'thumbnail 不得超过 50 MB（50,000,000 字节）。')
    meta_file = file(descriptor.get('metadata'))
    meta = read_json(meta_file)
    value = meta.get('long') if isinstance(meta, dict) else None
    if not isinstance(value, dict) or set(value) != {'title','description'}:
        raise Blocked('METADATA', 'metadata.json 需要完整 long.title 和 long.description。')
    if not isinstance(value['title'], str) or not 1 <= len(value['title']) <= 100 or not isinstance(value['description'], str) or len(value['description']) > 5000:
        raise Blocked('METADATA', '标题或 Description 格式不合法。')
    scene_data = descriptor.get('scenes')
    if not isinstance(scene_data, list) or not scene_data:
        raise Blocked('SCENES', 'scenes 不能为空。')
    scenes=[]
    for i,item in enumerate(scene_data,1):
        if not isinstance(item,dict) or item.get('id') != f'scene-{i:03d}':
            raise Blocked('SCENES', 'Scene ID 必须从 scene-001 连续编号。')
        p=file(item.get('clean_background'));check_image(p, clean=True)
        sha=digest(p)
        scenes.append({'id':item['id'],'path':str(p),'sha256':sha,'clean_background':str(p),'clean_sha256':sha})
    from .visual_cards import fit_card
    supplied_cards=load_visual_cards(cards,[s['id'] for s in scenes])
    for scene in supplied_cards['scenes']:
        for card in scene['cards']:
            if len(card['text'].splitlines())>2:raise Blocked('CARD_LINES','每张卡片必须仅有 1–2 行。')
            fit_card(card)
    data=read_json(manifest)
    if not isinstance(data,dict) or data.get('schema_version') != 2 or data.get('source_sha256') != digest(narration):
        raise Blocked('SOURCE_HASH', 'Fish Manifest 的 source_sha256 必须对应原稿字节。')
    lines=narration.read_text(encoding='utf-8-sig').splitlines()
    title=next((line.strip() for line in lines if line.strip()),'')
    if not title or is_narration_heading(title) or TAG_RE.fullmatch(title):
        raise Blocked('NARRATION_TITLE','原稿首个非空行必须是独立完整主标题。')
    if data.get('closing_appended') is not False:
        raise Blocked('CLOSING_APPENDED','Fish Manifest 必须明确声明 closing_appended: false。')
    excluded=data.get('excluded_heading_lines')
    if not isinstance(excluded,list) or any(type(n) is not int or not 1 <= n <= len(lines) for n in excluded) or len(set(excluded)) != len(excluded):
        raise Blocked('HEADINGS', 'excluded_heading_lines 必须是唯一原稿行号。')
    heading_lines=[n for n,line in enumerate(lines,1) if is_narration_heading(line)]
    starts=[n for n,line in enumerate(lines) if slide_heading_number(line) is not None]
    first=next((n+1 for n in starts if slide_heading_number(lines[n]) == 1),None)
    if first is None:
        raise Blocked('HEADINGS', '原稿需要明确的 Slide 1 标题。')
    allowed=set(heading_lines)|{n for n in range(1,first) if lines[n-1].strip()}
    # A prelude with spoken Hook must be explicitly paired, never treated as title.
    from .visual_assets import hook_body, inspect_hook
    hook_text=hook_body('\n'.join(lines))
    if hook_text:
        hook_heading=next(n for n,line in enumerate(lines,1) if 'HOOK' in line.upper() and is_narration_heading(line))
        allowed={n for n in allowed if n <= hook_heading or n in heading_lines}
    if set(excluded) != allowed:
        raise Blocked('HEADINGS', '只允许排除开头标题及全部 Slide/Scene/HOOK 标题，不得排除口播正文。')
    body='\n'.join(line for n,line in enumerate(lines,1) if n not in excluded)
    if data.get('source_body_text') != body:
        raise Blocked('SOURCE_BODY', 'source_body_text 与原稿去除标题后的正文不一致。')
    segs=data.get('segments')
    expected=[s['id'] for s in scenes for _ in range(4)]
    if hook_text: expected=['hook']+expected
    if not isinstance(segs,list) or [s.get('scene_id') if isinstance(s,dict) else None for s in segs] != expected:
        raise Blocked('FOUR_BEATS', '每个 Slide 必须恰有四段且顺序对应四张卡片。')
    for seg in segs:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(seg.get('id',''))) or any(not isinstance(seg.get(k),str) for k in ('display_text','tts_text')) or not isinstance(seg.get('tts_replacements'),list):
            raise Blocked('SEGMENT_SCHEMA', '每段需要唯一安全 ID、显示文本、完整 TTS 文本和替换列表。')
        if any(is_narration_heading(line) for line in (seg['display_text']+'\n'+seg['tts_text']).splitlines()):
            raise Blocked('HEADING_LEAK', 'Slide 标题不能进入配音或字幕。')
    from validate_manifest import normalize_for_integrity, remove_fish_tags
    if len(starts)!=len(scenes):raise Blocked('SCENE_SOURCE','原稿 Slide 数量与 Scene 数量不一致。')
    for i,start in enumerate(starts):
        number=slide_heading_number(lines[start])
        if number != i+1:
            raise Blocked('SCENE_SOURCE','原稿 Slide 编号必须从 1 连续递增。')
        end=starts[i+1] if i+1<len(starts) else len(lines)
        source='\n'.join(line for n,line in enumerate(lines[start+1:end],start+2) if n not in excluded)
        actual=''.join(s['display_text'] for s in segs if s['scene_id']==scenes[i]['id'])
        if normalize_for_integrity(remove_fish_tags(source))!=normalize_for_integrity(actual):
            raise Blocked('SCENE_SOURCE','Fish 分段不得跨页移动原稿内容。',scene_id=scenes[i]['id'])
    validation_dir=Path(validation_dir);validation_dir.mkdir(parents=True,exist_ok=True)
    import shutil,json
    target=validation_dir/'manifest.json';shutil.copyfile(manifest,target)
    try: result=json.loads(script(Path(root),'validate_manifest.py',target))
    except Blocked as exc:
        raise Blocked('MANIFEST_INVALID','原稿、情绪标签或读音替换验证失败。',detail=exc.data.get('stderr','')) from exc
    if result.get('ok') is not True: raise Blocked('MANIFEST_INVALID','Manifest 未通过验证。')
    result['manifest_sha256']=digest(target);write_json(validation_dir/'manifest-validation.json',result)
    identities={str(p):digest(p) for p in [narration,manifest,cards,thumb,meta_file,folder/'finance_input.json',*[Path(s['path']) for s in scenes]]}
    out={'narration':str(narration),'narration_sha256':digest(narration),'fish_manifest':{'path':str(manifest),'sha256':digest(manifest)},'scenes':scenes,'visual_cards':{'path':str(cards),'sha256':digest(cards)},'thumbnail':{'path':str(thumb),'sha256':digest(thumb)},'provided_metadata':meta,'identities':identities}
    if hook_text:
        h=file(descriptor.get('hook'));out['hook']=inspect_hook(h);identities[str(h)]=digest(h)
    out['input_fingerprint']=object_digest(out);out['job_id']=out['input_fingerprint'][:20]
    return out


def verify_snapshot(inputs):
    if object_digest({k:v for k,v in inputs.items() if k not in ('input_fingerprint','job_id')}) != inputs['input_fingerprint']:
        raise Blocked('INPUT_CHANGED','任务输入身份不一致。')
    for name,sha in inputs['identities'].items():
        if not Path(name).is_file() or digest(name) != sha:
            raise Blocked('INPUT_CHANGED','已冻结的输入缺失或改变：'+name)

```

## FILE: `scripts/pipeline/stages.py`

Blob SHA: cf67984fd8bd8bc09701b65f41ff50c95d9afec1

```python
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
        if ctx['input'].get('mode') != 'slideshow':
            raise ValueError('precomputed TTS currently supports slideshow inputs only')
        expected = read_json(job/'manifest.json')
        supplied_path = source/'manifest.json'
        supplied = read_json(supplied_path)
        validation = read_json(source/'manifest-validation.json')
        if validation.get('ok') is not True or validation.get('manifest_sha256') != digest(supplied_path):
            raise ValueError('exported manifest validation receipt does not match')
        if not _manifests_compatible(supplied, expected):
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

```

## FILE: `scripts/pipeline/io.py`

Blob SHA: adf29f1b6e961fd46e3175b373821a246a8c63e7

```python
"""Local discovery, file identities, bounded subprocesses and atomic JSON."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from contextlib import contextmanager

# YouTube Data API thumbnails.set upload limit (September 2026): decimal 50 MB.
THUMBNAIL_UPLOAD_LIMIT_BYTES = 50_000_000


class Blocked(Exception):
    def __init__(self, code, message, **details):
        self.data = {'code': code, 'message': message, **details}
        super().__init__(message)


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data
    except (ValueError, OSError) as exc:
        raise Blocked('INVALID_JSON', f'Cannot read JSON: {path}') from exc


def write_json(path, data, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(
        data, ensure_ascii=False,
        separators=(',', ':') if compact else None,
        indent=None if compact else 2,
    ) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def object_digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _bounded(value, limit=8000):
    if value is None:
        return ''
    if isinstance(value, bytes):
        value = value.decode('utf-8', errors='replace')
    value = str(value)
    if len(value) <= limit:
        return value
    head = value[:limit // 4]
    markers = [line for line in value.splitlines()
               if re.search(r'MATH_(?:BOARD|TITLE|SVG)_OVERFLOW|ParseError|Error:|uv_interface_addresses|networkInterfaces', line, re.I)]
    evidence = '\n'.join(dict.fromkeys(markers))[:limit // 3]
    tail = value[-(limit - len(head) - len(evidence) - 80):]
    return head + '\n[... diagnostic excerpts ...]\n' + evidence + '\n[... log tail ...]\n' + tail


@contextmanager
def child_process_job(process):
    """Windows kills the assigned controller tree even if the GUI crashes.

    The controller waits for stdin credentials; assign it before sending those
    credentials, so no production child can start outside this noninherited job.
    """
    if os.name != 'nt':
        yield
        return
    import ctypes
    from ctypes import wintypes
    class Basic(ctypes.Structure):
        _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                    ('flags', wintypes.DWORD), ('min_working', ctypes.c_size_t),
                    ('max_working', ctypes.c_size_t), ('active_limit', wintypes.DWORD),
                    ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD),
                    ('scheduling', wintypes.DWORD)]
    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in
                    ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
    class Extended(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', Counters), ('process_memory', ctypes.c_size_t),
                    ('job_memory', ctypes.c_size_t), ('peak_process', ctypes.c_size_t),
                    ('peak_job', ctypes.c_size_t)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        terminate_process_tree(process)
        raise Blocked('PROCESS_JOB_CREATE', 'Cannot create Windows child process job')
    try:
        limits = Extended()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                or not kernel.AssignProcessToJobObject(handle, int(process._handle))):
            error = ctypes.get_last_error()
            terminate_process_tree(process)
            raise Blocked('PROCESS_JOB_ASSIGN', 'Cannot protect Windows controller process tree', winerror=error)
        yield
    finally:
        kernel.CloseHandle(handle)


def terminate_process_tree(process):
    """Stop a still-owned child and its descendants before releasing its task."""
    if process.poll() is not None:
        return
    if os.name == 'nt':
        killer = Path(os.environ.get('SystemRoot', 'C:/Windows'))/'System32/taskkill.exe'
        try:
            subprocess.run([str(killer), '/PID', str(process.pid), '/T', '/F'],
                           capture_output=True, timeout=15,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        import psutil
        try:
            children = psutil.Process(process.pid).children(recursive=True)
            for child in reversed(children):
                try: child.kill()
                except psutil.NoSuchProcess: pass
        except psutil.NoSuchProcess:
            pass
    if process.poll() is None:
        process.kill()
    process.wait()


def run(cmd, root, timeout=120, env=None):
    rendered = [str(x) for x in cmd]
    if os.name == 'nt' and Path(rendered[0]).name.lower() in {'npm', 'npm.cmd', 'npx', 'npx.cmd'}:
        node = __import__('shutil').which('node')
        cli = 'npm-cli.js' if Path(rendered[0]).name.lower().startswith('npm') else 'npx-cli.js'
        rendered = [node, str(Path(node).parent / 'node_modules/npm/bin' / cli), *rendered[1:]]
    child_env = {
        **os.environ,
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
        'GIT_TERMINAL_PROMPT': '0',
        **(env or {}),
    }
    try:
        with subprocess.Popen(rendered, cwd=root, env=child_env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding='utf-8', errors='replace',
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0) as process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except BaseException:
                terminate_process_tree(process)
                raise
            result = subprocess.CompletedProcess(rendered, process.returncode, stdout, stderr)
    except subprocess.TimeoutExpired as exc:
        raise Blocked('COMMAND_TIMEOUT', f'Command exceeded {timeout}s',
                      executable=Path(cmd[0]).name, command=rendered,
                      stdout=_bounded(exc.stdout), stderr=_bounded(exc.stderr)) from exc
    except OSError as exc:
        raise Blocked('COMMAND_UNAVAILABLE', 'Cannot start command',
                      executable=Path(cmd[0]).name, command=rendered, detail=str(exc)) from exc
    if result.returncode:
        raise Blocked('COMMAND_FAILED', 'Command returned a nonzero status',
                      executable=Path(cmd[0]).name, command=rendered,
                      exit_code=result.returncode,
                      stdout=_bounded(result.stdout), stderr=_bounded(result.stderr))
    return result.stdout



def run_streamed(cmd, root, timeout=120, env=None, on_line=None):
    """Run a subprocess with live newline-delimited stdout (Remotion verbose progress).

    Other pipeline commands keep using run() unchanged. The child still has a
    timeout, process-tree termination and a bounded diagnostic log.
    """
    import threading
    rendered = [str(x) for x in cmd]
    child_env = {
        **os.environ,
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
        'GIT_TERMINAL_PROMPT': '0',
        **(env or {}),
    }
    lines = []
    errors = []
    try:
        process = subprocess.Popen(
            rendered, cwd=root, env=child_env, text=True, encoding='utf-8',
            errors='replace', stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            bufsize=1, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except OSError as exc:
        raise Blocked('COMMAND_UNAVAILABLE', 'Cannot start command',
                      executable=Path(rendered[0]).name, command=rendered,
                      detail=str(exc)) from exc

    def read_output():
        try:
            for line in process.stdout:
                lines.append(line)
                if on_line:
                    on_line(line)
        except Exception as exc:
            errors.append(exc)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    try:
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            terminate_process_tree(process)
            reader.join(timeout=5)
            raise Blocked('COMMAND_TIMEOUT', f'Command exceeded {timeout}s',
                          executable=Path(rendered[0]).name, command=rendered,
                          stdout=_bounded(''.join(lines)), stderr='') from exc
    except BaseException:
        terminate_process_tree(process)
        raise
    finally:
        reader.join(timeout=10)
        if process.stdout:
            process.stdout.close()
    output = ''.join(lines)
    if errors:
        raise Blocked('COMMAND_OUTPUT_READ_FAILED', 'Could not read render output',
                      detail=type(errors[0]).__name__, stdout=_bounded(output))
    if code:
        raise Blocked('COMMAND_FAILED', 'Command returned a nonzero status',
                      executable=Path(rendered[0]).name, command=rendered,
                      exit_code=code, stdout=_bounded(output), stderr=_bounded(output))
    return output


def script(root, name, *args, timeout=120, env=None):
    return run([sys.executable, '-B', root / 'scripts' / name, *args], root, timeout, env)


def image_info(path):
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as image:
            if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                raise ValueError('Unsupported image format')
            width, height = ImageOps.exif_transpose(image).size
        with Image.open(path) as check:
            check.verify()
        return width, height
    except (ImportError, OSError, ValueError) as exc:
        raise Blocked('IMAGE_UNREADABLE', 'Need a readable PNG/JPEG/WebP and Pillow', path=str(path)) from exc


def check_image(path, *, clean=False):
    width, height = image_info(path)
    target = 16 / 9
    aspect_error = abs(width / height / target - 1) if width > 0 and height > 0 else float('inf')
    if clean:
        # Keep official ZIP acceptance identical to V5 producer's 5% Clean gate.
        valid = (abs(width - 1920) * 100 <= 5 * 1920 and
                 abs(height - 1080) * 100 <= 5 * 1080 and
                 abs(width * 9 - height * 16) * 100 <= 5 * (height * 16))
    else:
        valid = width > 0 and height > 0 and aspect_error <= 0.04
    if not valid:
        raise Blocked('IMAGE_ASPECT_RATIO', 'Image does not match required size/aspect tolerance',
                      path=str(path), width=width, height=height,
                      expected='Clean within 5% of 1920x1080 and 16:9' if clean else '16:9')


def resolve_file(value, base):
    if not isinstance(value, str) or not value.strip():
        raise Blocked('INPUT_PATH_REQUIRED', 'Expected a nonempty file path')
    path = Path(value).expanduser()
    path = (base / path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_file():
        raise Blocked('INPUT_MISSING', 'Input file does not exist', path=str(path))
    return path


def is_narration_heading(line):
    """Standalone Slide/Scene/Hook headings and separators are metadata."""
    from .visual_assets import is_hook_heading
    if is_hook_heading(line):
        return True
    marker = r'(?:Slide\s*\d+|Scene\s*\d+|第\s*[^\s】\]｜|:：]{1,6}\s*页)'
    text = str(line).strip()
    return bool(re.fullmatch(
        r'(?:#{0,6}\s*' + marker + r'[\s｜|:：\-–—].*|'
        r'(?:#{0,6}\s*)?[【\[]\s*' + marker + r'\s*(?:[｜|:：\-–—]\s*)?[^】\]\r\n]*[】\]]|[-*_]{3,})',
        text, re.I,
    ))




# Shared numbered heading parser for card themes.
_SLIDE_NUMBER_HEADING = re.compile(
    r'^(?:#{0,6}\s*)?(?:[【\[]\s*)?(?:Slide|Scene)\s*(\d+)\b', re.I,
)


def slide_heading_number(line):
    """Return a validated numbered Slide/Scene heading; never count prose as a slide."""
    text = str(line).strip()
    match = _SLIDE_NUMBER_HEADING.match(text)
    return int(match.group(1)) if match and is_narration_heading(text) else None
```

## FILE: `scripts/run_pipeline.py`

Blob SHA: f7b7ccdc41644aa819abfdaca80ae217071f8dfc

```python
#!/usr/bin/env python3
"""V2 job-isolated controller; render handoff enables overlapping video jobs."""
import argparse,json,os,sys,time
from contextlib import nullcontext
from pathlib import Path
from pipeline.io import Blocked,digest,read_json,write_json
from pipeline.contract import load_input,verify_snapshot
from pipeline.concurrency import job_lock,exclusive_file_lock
from pipeline.runtime import hydrate_credentials
from pipeline.stages import execute_stage,upload_receipt,_upload_identity
from pipeline.processing_gate import require_processing_complete
ROOT=Path(__file__).resolve().parents[1]
OPERATIONS=[(4,'FISH_AUDIO'),(5,'PROCESS_VOICE'),(6,'BIND_CARDS'),(7,'PREPARE_REMOTION'),(8,'RENDER'),(9,'MEDIA_QA'),(10,'METADATA'),(11,'SAVE_AND_UPLOAD')]

SUPPORTED_VISUAL_THEMES = frozenset(('style3', 'style4'))
LEGACY_RESUME_THEMES = frozenset(('style1', 'style2'))

def checked_visual_theme(theme, *, resumed=False):
    """Use identical style checks for first runs and persisted checkpoints."""
    if theme not in SUPPORTED_VISUAL_THEMES and not (resumed and theme in LEGACY_RESUME_THEMES):
        detail = ('Saved job contains an unsupported visual style' if resumed
                  else 'Unknown visual style')
        raise Blocked('VISUAL_THEME', detail)
    return theme

def emit(marker,**data): print('[PIPELINE] '+marker+' '+json.dumps(data,ensure_ascii=False),flush=True)

def _incoming_root_for_job(job, state):
    """Locate the extracted work/incoming/<id> folder used by this job, if any."""
    narration = (state.get('inputs') or {}).get('narration')
    if not narration:
        return None
    incoming = (job.parent.parent / 'incoming').resolve()
    try:
        path = Path(narration).resolve()
        rel = path.relative_to(incoming)
    except (OSError, ValueError):
        return None
    return incoming / rel.parts[0] if rel.parts else None


def _prune_unused_incoming(job, state):
    import shutil
    candidate = _incoming_root_for_job(job, state)
    if candidate is None or not candidate.is_dir() or candidate.is_symlink():
        return
    jobs_dir = job.parent
    if jobs_dir.is_dir():
        for other_state in jobs_dir.glob('*/pipeline_state.json'):
            if other_state.parent.resolve() == job.resolve():
                continue
            try:
                other = read_json(other_state)
            except Blocked:
                return
            if not other.get('completed') and _incoming_root_for_job(other_state.parent, other) == candidate:
                return
    shutil.rmtree(candidate, ignore_errors=True)


def cleanup_completed(job,public,state_path,state):
    import shutil
    for p in (job/'tts',public):
        if p.exists():shutil.rmtree(p)
    (job/'final.mp4').unlink(missing_ok=True)
    _prune_unused_incoming(job, state)
    state['cleanup_complete']=True
    write_json(state_path,state)

def execute(args):
    if args.resume:
        state_path=Path(args.state).resolve()
        if state_path.parent.parent != (ROOT/'work/jobs').resolve() or state_path.name!='pipeline_state.json': raise Blocked('STATE_PATH','恢复路径不合法。')
        state=read_json(state_path);run_id=state['run_id']
        if state.get('version') != 2: raise Blocked('LEGACY_TASK','V1 任务请在原 V1 软件恢复；V2 不修改原任务。')
    else:
        import re
        run_id=args.desktop_run_id
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',run_id or ''): raise Blocked('RUN_ID','缺少安全任务编号。')
        state_path=ROOT/'work/jobs'/run_id/'pipeline_state.json';state=None
        if state_path.exists(): raise Blocked('RESUME_REQUIRED','任务已存在，必须恢复同一任务。')
    job=state_path.parent;job.mkdir(parents=True,exist_ok=True)
    public=ROOT/'public/jobs'/run_id;public.mkdir(parents=True,exist_ok=True)
    with job_lock(job):
        if args.resume: state=read_json(state_path)
        if state and state.get('completed'):
            cleanup_completed(job,public,state_path,state)
            emit('PIPELINE_FINAL_STATUS',**state['result']);return 0
        if not state:
            theme=checked_visual_theme(os.getenv('FINANCE_VISUAL_THEME','style3'))
            inputs=load_input(args.input_dir,ROOT,job,visual_theme=theme)
            from pipeline.publish_schedule import normalize_publish_at
            target=normalize_publish_at(args.publish_at) if args.publish_at else None
            state={'version':2,'run_id':run_id,'inputs':inputs,'publish_at':target,'render_concurrency':int(os.getenv('FINANCE_RENDER_CONCURRENCY','8')),'visual_theme':theme,'stages':{}}
            write_json(state_path,state)
        verify_snapshot(state['inputs'])
        from process_voice import resolve_voice_speed
        resolve_voice_speed(job/'final-timing.json')
        theme=checked_visual_theme(state.get('visual_theme','style3'),resumed=True)
        ctx={'root':ROOT,'job':job,'public':public,'input':state['inputs'],'run_id':run_id,'visual_theme':theme,'privacy':'private' if state['publish_at'] else 'unlisted','publish_at':state['publish_at'],'render_concurrency':state['render_concurrency']}
        emit('JOB_LOCK_ACQUIRED',run_id=run_id,state=str(state_path))
        for number,name in OPERATIONS:
            if number in (4, 8, 11):
                verify_snapshot(state['inputs'])
            previous=state['stages'].get(str(number),{})
            if previous.get('status')=='completed':
                for item in previous['outputs']:
                    if not Path(item['path']).is_file() or digest(item['path']) != item['sha256']: raise Blocked('OUTPUT_CHANGED','已完成步骤的输出改变，停止重做。')
                emit(f'STAGE_{number}_{name}_CACHED_OK');continue
            if number==11:
                # Reconcile durable server receipt before calling upload again.
                for candidate in (job/'long-upload.json',job/'long-upload.raw.json'):
                    if candidate.is_file():
                        meta=read_json(job/'long-metadata.json')
                        identity=_upload_identity(ctx,11,job/'final.mp4',meta)
                        receipt=upload_receipt(candidate.read_text(encoding='utf-8'),ctx['privacy'],identity)
                        if os.getenv('FINANCE_DESKTOP') == '1':
                            # A confirmed upload can outlive a failed E-drive copy.
                            # Recover the copy before Stage 11 or cleanup can succeed;
                            # this path makes no upload or Fish request.
                            from studio.output import retain_mp4
                            retain_mp4(ctx,identity['media_sha256'])
                        write_json(job/'long-upload.json',receipt)
                        state['stages']['11']={'status':'completed','outputs':[{'path':str(job/'long-upload.json'),'sha256':digest(job/'long-upload.json')}]};write_json(state_path,state);break
                if state['stages'].get('11',{}).get('status')=='completed':continue
            emit(f'STAGE_{number}_{name}_START');start=time.time()
            state['stages'][str(number)]={'status':'running','started_at':start};write_json(state_path,state)
            try: outputs=execute_stage(number,ctx)
            except Exception as exc:
                state['stages'][str(number)]['status']='failed'
                state['failure_reason']=exc.data if isinstance(exc,Blocked) else {'code':'STAGE_FAILED','message':type(exc).__name__}
                write_json(state_path,state);raise
            state['stages'][str(number)]={'status':'completed','outputs':[{'path':str(p),'sha256':digest(p)} for p in outputs],'elapsed_seconds':round(time.time()-start,3)};write_json(state_path,state)
            emit(f'STAGE_{number}_{name}_OK',elapsed_seconds=round(time.time()-start,3))
        uploaded=read_json(job/'long-upload.json')
        if os.getenv('FINANCE_DESKTOP') == '1':
            # Durable upload/thumbnail receipt exists. Only the read-only background
            # checker may mark this video completed and delete intermediate media.
            state['processing_pending']=True
            state['result']={'status':'uploaded_pending','run_id':run_id,'video_url':uploaded['url'],
                             'processing':'pending','publish_at':state['publish_at']}
            write_json(state_path,state)
            emit('PIPELINE_FINAL_STATUS',**state['result'])
            return 0
        emit('PROCESSING_WAIT',video_url=uploaded['url'])
        require_processing_complete(ROOT,run_id,uploaded['video_id'],wait_seconds=3600)
        state['completed']=True;state['result']={'status':'completed','run_id':run_id,'video_url':uploaded['url'],'processing':'completed','publish_at':state['publish_at']}
        write_json(state_path,state)
        # Keep checkpoint, QA, upload receipts and E-drive MP4; delete bulky intermediates only after confirmation.
        cleanup_completed(job,public,state_path,state)
        emit('PIPELINE_FINAL_STATUS',**state['result'])
        return 0

def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true',required=True);p.add_argument('--input-dir');p.add_argument('--desktop-run-id');p.add_argument('--resume',action='store_true');p.add_argument('--state');p.add_argument('--publish-at');p.add_argument('--runtime-credentials-stdin',action='store_true');a=p.parse_args()
    try:
        if a.runtime_credentials_stdin: hydrate_credentials(sys.stdin)
        locks=Path(os.environ['FINANCE_RESOURCE_LOCK_DIR'])
        from pipeline.power import keep_awake
        # The desktop queue owns the lifetime-wide production lock. Individual
        # desktop controllers use run_id locks so video B can start immediately
        # after A has durably completed the Remotion render (stage 8).
        production_lock = (nullcontext() if os.getenv('FINANCE_DESKTOP') == '1'
                           else exclusive_file_lock(locks/'v2-production.lock',wait=False))
        with production_lock, keep_awake():
            return execute(a)
    except Exception as exc:
        data=exc.data if isinstance(exc,Blocked) else {'code':'UNEXPECTED_ERROR','message':type(exc).__name__}
        emit('PIPELINE_FINAL_STATUS',status='blocked',reason=data['code'],detail=data);return 2
if __name__=='__main__':sys.exit(main())

```

## FILE: `scripts/validate_final.py`

Blob SHA: fbe48dcf109f8337d6d70127a623c1811207ff6c

```python
#!/usr/bin/env python3
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

try:
    import numpy as np
except ImportError:
    np = None

CHUNK_SECONDS = 0.25


def run(cmd: list[str], *, timeout: int = 1800) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, check=True, text=True, capture_output=True, timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def validate_video_stream(video: Path, wav_path: Path | None = None) -> dict:
    probe = json.loads(run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)
    ], timeout=120).stdout)
    streams = probe.get("streams", [])
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if len(videos) != 1 or not audios:
        raise RuntimeError("Final media requires one video stream and an audio stream")
    stream = videos[0]
    if (stream.get("width"), stream.get("height")) != (1920, 1080):
        raise RuntimeError("Final Finance video must be 1920x1080")
    duration = float(probe.get("format", {}).get("duration", 0))
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Final media duration must be finite and positive")
    # Decode every video frame (and optionally extract audio WAV in the same pass).
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-xerror", "-i", str(video),
           "-map", "0:v:0", "-an", "-f", "null", "-"]
    if wav_path is not None:
        cmd.extend(["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path)])
    run(cmd, timeout=1800)
    return {"width": stream["width"], "height": stream["height"],
            "video_decoded": True, "audio_present": True, "duration": duration}


def decode_audio(video: Path, wav_path: Path) -> None:
    run([
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(video),
        "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path)
    ], timeout=1800)


def rms_db(samples: bytes) -> float:
    if not samples:
        return -120.0
    if np is not None:
        data = np.frombuffer(samples, dtype=np.int16)
        if data.size == 0:
            return -120.0
        mean_sq = float(np.mean(data.astype(np.float64) ** 2))
        if mean_sq <= 0:
            return -120.0
        return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)
    import array
    data = array.array("h")
    data.frombytes(samples)
    if not data:
        return -120.0
    mean_sq = sum(float(x) * float(x) for x in data) / len(data)
    if mean_sq <= 0:
        return -120.0
    return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)


def chunk_db_levels(wav_path: Path, seconds: float = CHUNK_SECONDS) -> tuple[list[float], float]:
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        frames_per_chunk = max(1, int(rate * seconds))
        levels = []
        while True:
            raw = wf.readframes(frames_per_chunk)
            if not raw:
                break
            levels.append(rms_db(raw))
        duration = wf.getnframes() / float(rate)
    return levels, duration


def indices_for_window(start: float, end: float, total: int) -> range:
    if total <= 0 or end <= 0:
        return range(0, 0)
    first = max(0, int(math.floor(start / CHUNK_SECONDS)))
    if first >= total:
        return range(0, 0)
    last = min(total, int(math.ceil(end / CHUNK_SECONDS)))
    if last <= first:
        last = min(total, first + 1)
    return range(first, last)


def speech_hits(levels: list[float], start: float, end: float, threshold: float) -> int:
    return sum(levels[i] > threshold for i in indices_for_window(start, end, len(levels)))


def opening_buffer_speech_hits(wav_path: Path, end_seconds: float, threshold: float) -> int:
    """Inspect only samples in the required quiet interval, not overlapping 250ms bins.

    A narrated math intro starts at 0.12s. The old 0-0.25s analysis bin
    included its legitimate voice and incorrectly rejected the entire MP4.
    Keep a 100ms encoder-margin before the next voiced segment.
    """
    if end_seconds <= 0:
        return 0
    hits = 0
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError("Expected mono 16-bit decoded WAV")
        remaining = min(wf.getnframes(), int(end_seconds * rate))
        chunk_frames = max(1, int(0.02 * rate))
        while remaining > 0:
            count = min(chunk_frames, remaining)
            raw = wf.readframes(count)
            if not raw:
                break
            if rms_db(raw) > threshold:
                hits += 1
            remaining -= count
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Decode final.mp4 and verify the complete rendered narration, including every Fish segment"
    )
    parser.add_argument("video")
    parser.add_argument("--timing", required=True)
    parser.add_argument("--audio-offset-seconds", type=float, default=0.0)
    parser.add_argument("--speech-threshold-db", type=float, default=-42.0)
    args = parser.parse_args()

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("ffmpeg and ffprobe are required")

    video = Path(args.video)
    timing_path = Path(args.timing)
    if not video.is_file():
        raise FileNotFoundError(video)
    if not timing_path.is_file():
        raise FileNotFoundError(
            f"Timing manifest is required for full narration validation: {timing_path}"
        )

    timing = json.loads(timing_path.read_text(encoding="utf-8"))
    segments = timing.get("segments", [])
    if not isinstance(segments, list) or not segments:
        raise ValueError("timing manifest contains no semantic segments")

    with tempfile.TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / "decoded.wav"
        media = validate_video_stream(video, wav_path=wav_path)
        if not wav_path.is_file():
            decode_audio(video, wav_path)
        container_duration = media["duration"]
        levels, decoded_duration = chunk_db_levels(wav_path)
        # The decoded WAV is temporary: inspect exact opening samples before
        # TemporaryDirectory removes it.
        opening_seconds = float(timing.get("intro_silence_seconds", 1.0) or 1.0)
        intro_hits = opening_buffer_speech_hits(
            wav_path, max(0.0, opening_seconds + args.audio_offset_seconds - 0.1),
            args.speech_threshold_db)

    if not levels:
        raise RuntimeError("Decoded audio is empty")

    threshold = args.speech_threshold_db
    errors: list[str] = []
    offset = args.audio_offset_seconds
    if not math.isfinite(offset) or offset < 0 or offset > 3600:
        raise ValueError("audio offset must be finite and nonnegative")

    expected_duration = float(timing.get("final_duration", 0.0) or 0.0)
    intro_silence = float(timing.get("intro_silence_seconds", 1.0) or 1.0)
    if abs(container_duration - decoded_duration) > 1.0:
        errors.append("decoded audio duration differs from container duration by more than 1 second")
    if not math.isfinite(expected_duration) or expected_duration <= 0:
        errors.append("expected final voice duration must be finite and positive")
    if expected_duration and abs(decoded_duration - (expected_duration + offset)) > 1.0:
        errors.append("decoded audio duration differs from the final processed voice timing by more than 1 second")

    # The opening buffer should remain effectively silent.
    if intro_hits:
        errors.append("audible speech detected inside the required opening buffer")

    seen_ids: set[str] = set()
    previous_end = None
    per_segment = []

    for index, seg in enumerate(segments):
        seg_id = str(seg.get("id", f"segment-{index + 1}"))
        if seg_id in seen_ids:
            errors.append(f"duplicate semantic segment id in timing manifest: {seg_id}")
        seen_ids.add(seg_id)

        start = float(seg.get("final_start", -1.0))
        end = float(seg.get("final_end", -1.0))
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            errors.append(f"invalid final timing for semantic segment {seg_id}")
            continue
        if previous_end is not None and start < previous_end - 0.05:
            errors.append(f"semantic segment order/timing overlaps unexpectedly at {seg_id}")

        hits = speech_hits(levels, start + offset, end + offset, threshold)
        per_segment.append({"id": seg_id, "start": start + offset, "end": end + offset, "speech_windows": hits})
        if hits < 1:
            errors.append(f"no audible speech detected inside semantic segment {seg_id}")

        previous_end = end

    # Whole-track sanity checks catch the historical failure mode where the second half
    # of a muxed file exists by duration but contains no real voice.
    # Split only the actual narrated portion: a reading slate may occupy
    # more than half of a very short video, without losing any Fish audio.
    audible_start = min(len(levels), max(0, int(offset / CHUNK_SECONDS)))
    midpoint = audible_start + max(1, (len(levels) - audible_start) // 2)
    first_half_hits = sum(x > threshold for x in levels[audible_start:midpoint])
    second_half_hits = sum(x > threshold for x in levels[midpoint:])
    if first_half_hits < 1:
        errors.append("no audible speech detected in first half")
    if second_half_hits < 1:
        errors.append("no audible speech detected in second half")

    last_end = float(segments[-1].get("final_end", 0.0) or 0.0)
    if last_end > 0:
        last_hits = speech_hits(levels, float(segments[-1]["final_start"]) + offset, last_end + offset, threshold)
        if last_hits < 1:
            errors.append("final semantic segment contains no audible speech")
        if decoded_duration + 0.25 < last_end + offset:
            errors.append("rendered audio ends before the final semantic segment finishes")

    result = {
        "ok": not errors,
        "media": media,
        "container_duration": container_duration,
        "decoded_audio_duration": decoded_duration,
        "expected_final_voice_duration": expected_duration,
        "intro_silence_seconds": intro_silence + offset,
        "audio_offset_seconds": offset,
        "first_half_speech_windows": first_half_hits,
        "second_half_speech_windows": second_half_hits,
        "segments_checked": len(per_segment),
        "segment_checks": per_segment,
        "threshold_db": threshold,
        "errors": errors,
    }

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(exc.stderr or str(exc), file=sys.stderr)
        raise SystemExit(2)

```

## FILE: `scripts/process_voice.py`

Blob SHA: cbecee88b4748d29fa768a225833d56d722af363

```python
#!/usr/bin/env python3
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import random
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from validate_manifest import TAG_RE

RATE = 48000
INTRO_SILENCE_SECONDS = 1.0
SPEED_MIN = 1.10
SPEED_MAX = 1.12
SPEED_STATE_FILENAME = "voice-speed.json"
SPEED_MODE = "per-video-fixed"


import os

def run(cmd: list[str]) -> None:
    subprocess.run(
        cmd, check=True, timeout=1800,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def decode_segment(src: Path, dst: Path) -> None:
    # Fish audio is already digitally synthesized: microphone-style cleanup
    # can cause metallic/grainy artifacts. Decode only, preserving its timbre.
    run([
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src),
        "-ac", "1", "-ar", str(RATE),
        "-c:a", "pcm_s16le", str(dst),
    ])


def clean_segments(segments: list[dict], tmpdir: Path, workers: int = 4) -> list[Path]:
    """Independent identical ffmpeg filters, with results returned in Fish order."""
    if not 1 <= workers <= 4:
        raise ValueError("Voice cleanup workers must be between 1 and 4")

    def clean(item):
        index, segment = item
        target = tmpdir / f"{index:03d}.wav"
        decode_segment(Path(segment["file"]), target)
        return target

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(segments))),
                            thread_name_prefix="voice-clean") as pool:
        return list(pool.map(clean, enumerate(segments)))


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != RATE:
            raise ValueError(f"Unexpected WAV format: {path}")
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(pcm.tobytes())


def _validated_speed(value, source: Path, speed_range=None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"Invalid voice speed in {source}: {value!r}")
    try:
        speed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid voice speed in {source}: {value!r}") from exc
    low, high = speed_range or [SPEED_MIN, SPEED_MAX]
    if [low, high] not in ([1.08, 1.11], [1.10, 1.12]):
        raise ValueError("Unrecognized frozen speed range")
    rounded = round(speed, 3)
    if abs(speed - rounded) > 1e-9 or not low <= rounded <= high:
        raise ValueError(
            f"Voice speed in {source} must be a 3-decimal value between "
            f"{SPEED_MIN:.2f} and {SPEED_MAX:.2f}: {value!r}"
        )
    return rounded


def _write_speed_state(path: Path, speed: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "speed": speed,
        "speed_range": [SPEED_MIN, SPEED_MAX],
        "mode": SPEED_MODE,
    }
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            handle.flush()
            tmp_path = Path(handle.name)
        tmp_path.replace(path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()


def resolve_voice_speed(out_timing: Path) -> tuple[float, Path, str]:
    state_path = out_timing.with_name(SPEED_STATE_FILENAME)
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or "speed" not in state:
            raise ValueError(f"Invalid voice speed state: {state_path}")
        speed = _validated_speed(state["speed"], state_path, state.get("speed_range"))
        if state.get("mode") != SPEED_MODE:
            raise ValueError("Invalid frozen speed mode")
        return speed, state_path, "persisted"

    if out_timing.is_file():
        raise ValueError("Completed timing exists without voice-speed.json; reconcile saved speed before reprocessing")

    speed = round(random.SystemRandom().uniform(SPEED_MIN, SPEED_MAX), 3)
    _write_speed_state(state_path, speed)
    return speed, state_path, "random"


def reference_level_db(audio: np.ndarray) -> float:
    """Keep the timing metadata's reference level without altering the voice."""
    frame = int(RATE * 0.05)
    usable = (len(audio) // frame) * frame
    if not usable:
        return -90.0
    framed = audio[:usable].reshape(-1, frame)
    rms = np.sqrt(np.mean(np.square(framed), axis=1) + 1e-12)
    db = 20.0 * np.log10(rms + 1e-12)
    active = db > -48.0
    return float(np.median(db[active])) if np.any(active) else -90.0


def edge_silence(audio: np.ndarray) -> tuple[int, int]:
    """Count only contiguous very quiet 10ms edge windows, not internal pauses.

    Both RMS and peak must be low. Breaths/tails above either threshold stop
    removal. Uncertain/all-silent clips are left untouched and fail final QA.
    """
    frame = int(RATE * 0.01)
    count = len(audio) // frame
    if count < 2:
        return 0, 0
    def quiet(window):
        return (float(np.sqrt(np.mean(window * window))) < 10 ** (-65 / 20)
                and float(np.max(np.abs(window))) < 10 ** (-55 / 20))
    lead = 0
    while lead < count and quiet(audio[lead * frame:(lead + 1) * frame]):
        lead += 1
    if lead == count:
        return 0, 0
    trail = 0
    while trail < count - lead and quiet(audio[len(audio)-(trail+1)*frame:len(audio)-trail*frame]):
        trail += 1
    return lead * frame, trail * frame


def pause_range(left: dict, right: dict) -> tuple[str, float, float]:
    if left['scene_id'] != right['scene_id']:
        return 'scene', 0.30, 0.40
    text = TAG_RE.sub('', left['display_text']).rstrip()
    text = text.rstrip('”’」』）)]"\'').rstrip()
    if text.endswith(('。', '.', '？', '?', '！', '!')):
        return 'sentence', 0.20, 0.30
    if text.endswith(('，', ',', '、')):
        return 'comma', 0.12, 0.20
    # Semicolon / supplied natural semantic boundary: moderate sentence pause.
    return 'semantic', 0.20, 0.30


def join_with_natural_pauses(segments, audio_parts, speed):
    edges = [edge_silence(audio) for audio in audio_parts]
    starts = [0] * len(audio_parts)
    ends = [len(audio) for audio in audio_parts]
    padding = [0] * len(audio_parts)
    boundaries = []
    guard = int(RATE * 0.04)
    for i in range(len(audio_parts) - 1):
        kind, low, high = pause_range(segments[i], segments[i + 1])
        trail, lead = edges[i][1], edges[i + 1][0]
        existing = trail + lead
        lower, upper = round(low * speed * RATE), round(high * speed * RATE)
        left_cut = right_cut = 0
        if existing > upper:
            # Keep 40ms on both sides of detected activity. Never crossfade speech.
            left_room, right_room = max(0, trail - guard), max(0, lead - guard)
            remove = min(existing - upper, left_room + right_room)
            left_cut = min(left_room, remove // 2)
            right_cut = min(right_room, remove - left_cut)
            left_cut += min(left_room - left_cut, remove - left_cut - right_cut)
            ends[i] -= left_cut
            starts[i + 1] += right_cut
        elif existing < lower:
            padding[i] = lower - existing
        boundaries.append({'after_id': segments[i]['id'], 'kind': kind,
                           'original_pause_seconds': existing / RATE / speed,
                           'adjusted_pause_seconds': (existing-left_cut-right_cut+padding[i]) / RATE / speed,
                           'trimmed_samples': left_cut+right_cut, 'added_samples': padding[i]})
    pieces, offsets = [], []
    cursor_samples = 0
    for i, seg in enumerate(segments):
        audio = audio_parts[i][starts[i]:ends[i]].copy()
        # Only taper proven silence at a changed join; no fade over speech/breaths.
        fade = min(int(RATE * 0.003), max(0, edges[i][0] - starts[i]))
        if starts[i] and fade:
            audio[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        if padding[i]:
            audio = np.concatenate([audio, np.zeros(padding[i], dtype=np.float32)])
        start = cursor_samples
        cursor_samples += len(audio)
        pieces.append(audio)
        offsets.append({'id':seg['id'], 'scene_id':seg['scene_id'],
                        'display_text':seg['display_text'],
                        'clean_start':start / RATE, 'clean_end':cursor_samples / RATE})
    return pieces, offsets, cursor_samples / RATE, boundaries


def pad_opening_to_fixed_time(audio: np.ndarray, transition_seconds: float,
                              target_seconds: int, leading_silence: float) -> tuple[np.ndarray, float]:
    """Place lesson segment 2 at the precise intro endpoint, without cutting Fish."""
    transition = round(transition_seconds * RATE)
    target_samples = round((target_seconds - leading_silence) * RATE)
    if transition < 0 or transition > len(audio):
        raise ValueError("Invalid opening Fish segment boundary")
    gap_samples = target_samples - transition
    if gap_samples < 0:
        raise ValueError(
            f"The opening Fish narration is {abs(gap_samples) / RATE:.2f}s too long for "
            f"a {target_seconds}s reading page. Shorten only the opening speech."
        )
    return np.concatenate((audio[:transition], np.zeros(gap_samples, dtype=np.float32),
                           audio[transition:])), gap_samples / RATE


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean, concatenate, expand, and speed Fish Audio voice")
    parser.add_argument("rendered_manifest")
    parser.add_argument("--out-audio", required=True)
    parser.add_argument("--out-timing", required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--reading-seconds", type=int, default=0)
    parser.add_argument("--reading-segment-id", default="")
    args = parser.parse_args()

    data = json.loads(Path(args.rendered_manifest).read_text(encoding="utf-8"))
    segments = data.get("segments", [])
    if not segments:
        raise ValueError("No rendered segments")
    narrated_intro = bool(args.reading_segment_id)
    if narrated_intro:
        if not 5 <= args.reading_seconds <= 30 or len(segments) < 2:
            raise ValueError("Narrated math intro must have 5-30 seconds and a following lesson.")
        if segments[0]["id"] != args.reading_segment_id:
            raise ValueError("Narrated math intro must be the first Fish segment.")
    elif args.reading_seconds:
        raise ValueError("--reading-seconds requires --reading-segment-id")

    out_timing = Path(args.out_timing)
    speed, speed_state, speed_source = resolve_voice_speed(out_timing)
    pieces: list[np.ndarray] = []
    raw_offsets: list[dict] = []
    cursor = 0.0

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        cleaned_segments = clean_segments(segments, tmpdir, args.workers)
        pieces, raw_offsets, cursor, boundaries = join_with_natural_pauses(
            segments, [read_wav(path) for path in cleaned_segments], speed)

        joined = np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)
        # Preserve original Fish timbre: skip dynamic expansion/gain boosts.
        reference_db = reference_level_db(joined)
        joined_wav = tmpdir / "joined.wav"
        write_wav(joined_wav, joined)
        sped_wav = tmpdir / "sped.wav"
        run(["ffmpeg","-y","-v","error","-i",str(joined_wav),
             "-af",f"atempo={speed:.3f},alimiter=limit=0.89:level=0",
             "-ac","1","-ar",str(RATE),"-c:a","pcm_s16le",str(sped_wav)])
        sped = read_wav(sped_wav)
        # atempo output has sample rounding/windowing. Use its measured duration
        # for the common final clock, instead of assuming exact division by speed.
        playback_duration = len(sped) / RATE
        timing_scale = playback_duration / cursor
        for boundary in boundaries:
            boundary['adjusted_pause_seconds'] *= speed * timing_scale
        intro_silence = 0.12 if narrated_intro else INTRO_SILENCE_SECONDS
        extra_reading_pause = 0.0
        if narrated_intro:
            # The first segment is the two-line spoken reading invitation.
            # The next Fish segment must start at exactly 15s, even if
            # this introduction happens to last only 8-12 seconds.
            transition = raw_offsets[1]["clean_start"] * timing_scale
            sped, extra_reading_pause = pad_opening_to_fixed_time(
                sped, transition, args.reading_seconds, intro_silence)
            boundaries[0]["kind"] = "fixed_reading"
            boundaries[0]["adjusted_pause_seconds"] += extra_reading_pause
        intro = np.zeros(round(RATE * intro_silence), dtype=np.float32)
        final_pcm = np.concatenate([intro, sped])
        final_wav = tmpdir / "final.wav"
        write_wav(final_wav, final_pcm)
        out_audio = Path(args.out_audio)
        out_audio.parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg","-y","-v","error","-i",str(final_wav),"-c:a","aac","-b:a","192k",str(out_audio)])

    final_segments = []
    for index, seg in enumerate(raw_offsets):
        shift = extra_reading_pause if narrated_intro and index > 0 else 0.0
        final_segments.append({
            "id": seg["id"],
            "scene_id": seg["scene_id"],
            "display_text": seg["display_text"],
            "final_start": intro_silence + seg["clean_start"] * timing_scale + shift,
            "final_end": intro_silence + seg["clean_end"] * timing_scale + shift,
        })
    if narrated_intro:
        # Round to the exact frame-aligned reading boundary. The PCM insertion
        # above is sample-accurate (and any sub-sample difference is <0.021ms).
        final_segments[1]["final_start"] = float(args.reading_seconds)

    timing = {
        "segments": final_segments,
        "intro_silence_seconds": intro_silence,
        "narrated_reading_seconds": args.reading_seconds if narrated_intro else 0,
        "narrated_reading_segment_id": args.reading_segment_id if narrated_intro else "",
        "speed": speed,
        "speed_range": json.loads(speed_state.read_text(encoding="utf-8"))["speed_range"],
        "speed_mode": SPEED_MODE,
        "reference_db": reference_db,
        "final_duration": intro_silence + playback_duration + extra_reading_pause,
        "pause_processing_version": 1,
        "pause_boundaries": boundaries,
    }
    out_timing.parent.mkdir(parents=True, exist_ok=True)
    out_timing.write_text(json.dumps(timing, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({
        "audio": str(args.out_audio),
        "timing": str(out_timing),
        "duration": timing["final_duration"],
        "speed": speed,
        "speed_state": str(speed_state),
        "speed_source": speed_source,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

```

# Part 3 — Existing tests, CI and production standard

Baseline: 74fc6c13e64b0cf4014df3d857eb8e9def91f347

## FILE: `tests/test_style3_hybrid.py`

Blob SHA: 88dc648f3f2c62d6eb8c38790e2baba41930609e

```python
"""Offline regressions for Style 3 FFmpeg zoom and Remotion subtitle sampling."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.style3_hybrid import caption_change_frames, _input_image, _scene_zoom_filter
from pipeline.io import write_json
from pipeline.rendering import render


class Style3HybridTests(unittest.TestCase):
    def props(self):
        return {
            "visualTheme": "style3", "durationInFrames": 180,
            "scenes": [
                {"layoutFamily": "slideshow", "mediaType": "image",
                 "background": "jobs/example/slide1.png",
                 "startFrame": 0, "durationInFrames": 90},
                {"layoutFamily": "slideshow", "mediaType": "image",
                 "background": "jobs/example/slide2.png",
                 "startFrame": 90, "durationInFrames": 90},
            ],
            "captions": [
                {"text": "The Monkey King discovers a surprising new world.",
                 "startFrame": 12, "endFrame": 89},
                {"text": "He continues exploring the great mountain.",
                 "startFrame": 90, "endFrame": 175},
            ],
        }

    def test_samples_caption_changes_not_180_zoom_frames(self):
        selected = caption_change_frames(self.props())
        self.assertEqual(selected[:2], [0, 12])
        self.assertIn(89, selected)
        self.assertIn(90, selected)
        self.assertIn(175, selected)
        self.assertLess(len(selected), 12)
        self.assertTrue(all(a < b for a, b in zip(selected, selected[1:])))

    def test_multi_chunk_caption_keeps_precise_reveal(self):
        props = self.props()
        props["captions"][0]["text"] = (
            "The Monkey King discovers a surprising new world. "
            "Then the waterfall opens into a vast palace deep inside the mountain.")
        selected = caption_change_frames(props)
        self.assertTrue(any(12 < f < 89 for f in selected))

    def test_video_scene_and_bad_timelines_fall_back(self):
        props = self.props()
        props["scenes"][0]["mediaType"] = "video"
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["scenes"][1]["startFrame"] += 1
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["captions"][1]["startFrame"] = 88
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["visualTheme"] = "style4"
        with self.assertRaises(ValueError):
            caption_change_frames(props)

    def test_zoom_uses_fractional_coordinates_and_a_30fps_time_base(self):
        graph = _scene_zoom_filter(0, 60)
        self.assertIn("perspective=", graph)
        self.assertIn("eval=frame", graph)
        self.assertIn("settb=1/30,setpts=N,fps=30", graph)
        self.assertNotIn("zoompan=", graph)
        self.assertIn("loop=loop=59", graph)
        self.assertIn("loop=loop=0", _scene_zoom_filter(0, 1))
        with self.assertRaises(ValueError):
            _scene_zoom_filter(0, 0)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is not installed")
    def test_slow_zoom_moves_smoothly_on_every_frame(self):
        # A thin vertical stripe at x=90 moves about 0.23px per 30fps frame
        # on a 640px canvas. Integer crop snapping used to skip/jump frames.
        width, height, frames = 640, 360, 60
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "stripe.png"
            picture = Image.new("RGB", (width, height), (0, 0, 0))
            ImageDraw.Draw(picture).rectangle((90, 30, 96, 330),
                                               fill=(255, 255, 255))
            picture.save(source)
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-i", str(source),
                "-filter_complex", _scene_zoom_filter(
                    0, frames, width=width, height=height),
                "-map", "[s0]", "-r", "30", "-fps_mode", "cfr",
                "-frames:v", str(frames), "-pix_fmt", "rgb24",
                "-f", "rawvideo", "-",
            ]
            output = subprocess.run(cmd, check=True, capture_output=True,
                                    timeout=90).stdout

        self.assertEqual(len(output), frames * width * height * 3)
        positions = []
        for frame in range(frames):
            start = ((frame * height + height // 2) * width) * 3
            brightness = output[start:start + width * 3:3]
            total = sum(brightness)
            self.assertGreater(total, 0)
            positions.append(sum(x * value for x, value in
                                 enumerate(brightness)) / total)
        steps = [positions[i] - positions[i + 1]
                 for i in range(frames - 1)]
        self.assertGreater(positions[0] - positions[-1], 12)
        self.assertTrue(all(0.05 < step < 0.40 for step in steps),
                        "Zoom has stationary/jumping frames: " + repr(steps))


    def test_missing_and_unsafe_media_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                _input_image(tmp, "jobs/missing.png")
            with self.assertRaises(ValueError):
                _input_image(tmp, "../secret.png")

    def test_style3_hybrid_error_reverts_to_standard_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root / "job"
            job.mkdir()
            write_json(job / "remotion-job.json", self.props())
            ctx = {"root": root, "job": job,
                   "input": {"mode": "slideshow"}, "render_concurrency": 2}
            with (patch("pipeline.rendering._prepare_render_font"),
                  patch("pipeline.rendering._prepare_remotion_browser", return_value=[]),
                  patch("pipeline.style3_hybrid.render_hybrid_style3",
                        side_effect=RuntimeError("simulated failure")),
                  patch("pipeline.rendering._run_remotion") as remotion):
                render(ctx)
            self.assertEqual(remotion.call_count, 1)
            self.assertNotIn("--sequence", remotion.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
```

## FILE: `tests/test_style3_slideshow.py`

Blob SHA: b4a6eaece97c66a64d81882833998647d1e00ed1

```python
"""Regression tests for bilingual image/video slides and paired Fish profiles."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]

from pipeline.contract import load_input, verify_snapshot
from pipeline.io import Blocked, read_json, write_json
from pipeline.stages import bind_slideshow
from pipeline.rendering import prepare_remotion
from studio.store import Profiles
import fish_tts
from validate_manifest import TAG_RE, validate_fish_tag_positions
from pipeline.slideshow_fish import build_slide_segment


class MemoryVault:
    def __init__(self):
        self.secrets = {}
    def put(self, name, value):
        self.secrets[name] = value
    def get(self, name):
        return self.secrets[name]
    def delete(self, name):
        self.secrets.pop(name, None)


def fixture(folder: Path, first_video=False):
    folder.mkdir()
    (folder/'original_narration.txt').write_text(
        '# Amazing discoveries\n\n'
        '### 【Slide 1｜First discovery】\n'
        '[excited]In 2026, the discovery changed the field.\n\n'
        '### 【Slide 2｜Second discovery】\n'
        'Researchers found 3.5 billion examples.\n', encoding='utf-8',
    )
    if first_video:
        subprocess.run([
            'ffmpeg','-nostdin','-y','-v','error','-f','lavfi',
            '-i','color=c=blue:s=640x360:r=30:d=1.0',
            '-f','lavfi','-i','sine=frequency=450:duration=1.0',
            '-shortest','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',
            str(folder/'slide1.mp4'),
        ], check=True, capture_output=True, timeout=90)
    else:
        Image.new('RGB',(640,360),color='#556677').save(folder/'slide1.png')
    Image.new('RGB',(640,360),color='#334455').save(folder/'slide2.jpg')
    (folder/'metadata.json').write_text(
        json.dumps({'long': {'title': 'Amazing discoveries',
                             'description': 'An overview of two discoveries.'}}),
        encoding='utf-8',
    )
    return folder


class SlideshowContractTests(unittest.TestCase):
    def test_free_form_fish_tags_survive_zip_manifest_and_request_not_captions(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            cues = [
                '[soft tone]', '[speaking slowly, almost hesitant]',
                '[低声说]', '[停顿 2 秒]', '[像在二百年前讲故事]',
                '[B2B announcer, pitch up]', '[long pause]',
            ]
            body = ''.join(cues[:3]) + '2026年，这项历史发现改变了整个领域。' + ''.join(cues[3:]) + '研究人员继续工作。'
            caption = '2026年，这项历史发现改变了整个领域。研究人员继续工作。'
            source = folder/'original_narration.txt'
            source.write_text(
                '# 历史发现与研究\n\n### Slide 1｜发现\n' + body
                + '\n\n### Slide 2｜后续\n研究人员公布了更多历史资料。\n',
                encoding='utf-8',
            )
            frozen = source.read_bytes()
            load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            segment = manifest['segments'][0]
            self.assertEqual(manifest['language'], 'zh')
            self.assertEqual(segment['display_text'], caption)
            self.assertEqual(segment['tts_text'], body)
            self.assertEqual(source.read_bytes(), frozen)
            request = fish_tts.request_body(body, 'voice', display_text=caption, language='zh')['text']
            self.assertEqual(TAG_RE.findall(request), cues)
            self.assertIn('二零二六年', request)
            self.assertNotIn('BtoB announcer', request)
            self.assertEqual(fish_tts.request_body(body, 'voice', language='en')['text'], body)

    def test_free_form_tags_still_enforce_original_positions(self):
        body = '[soft tone]第一句话。[低声说，慢一点]第二句话。'
        segment = build_slide_segment(1, body)
        self.assertEqual(segment['display_text'], '第一句话。第二句话。')
        validate_fish_tag_positions(body, [segment])
        segment['tts_text'] = '第一句话。[soft tone][低声说，慢一点]第二句话。'
        with self.assertRaisesRegex(ValueError, 'original source positions'):
            validate_fish_tag_positions(body, [segment])

    def test_numeric_brackets_are_not_fish_tags(self):
        self.assertEqual(TAG_RE.findall('[1, 2] [42] [pause] [低声说]'), ['[pause]', '[低声说]'])

    def test_input_manifest_english_captions_and_unmodified_image_source(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            folder=fixture(base/'input')
            job=base/'job'
            result=load_input(folder,ROOT,job,visual_theme='style3')
            verify_snapshot(result)
            self.assertEqual(result['mode'],'slideshow')
            self.assertEqual(len(result['scenes']),2)
            self.assertTrue(Path(result['thumbnail']['path']).is_file())
            manifest=read_json(job/'manifest.json')
            self.assertEqual(manifest['language'],'en')
            self.assertEqual([s['scene_id'] for s in manifest['segments']],
                             ['scene-001','scene-002'])
            self.assertEqual(manifest['segments'][0]['display_text'],
                             'In 2026, the discovery changed the field.')
            self.assertEqual(manifest['segments'][0]['tts_text'],
                             '[excited]In 2026, the discovery changed the field.')
            self.assertEqual(read_json(job/'manifest-validation.json')['manifest_sha256'],
                             result['fish_manifest']['sha256'])
            self.assertEqual(result['provided_metadata']['long']['title'],'Amazing discoveries')
            (folder/'slide2.jpg').write_bytes(b'changed')
            with self.assertRaises(Blocked):
                verify_snapshot(result)

    def test_chinese_zip_uses_existing_fish_numeric_normalization(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            body1 = '[emphasis]2026年，RTX5090上市，性能提升0.25%，设备功率为3.59GW。'
            body2 = '研究团队公布了更多测试结果，第二季度将展示具体数据和新产品。'
            (folder/'original_narration.txt').write_text(
                '# 科技突破与芯片新闻\n\n'
                '### Slide 1｜数字与性能\n' + body1 + '\n\n'
                '### Slide 2｜后续进展\n' + body2 + '\n',
                encoding='utf-8',
            )
            result = load_input(folder, ROOT, base/'job', visual_theme='style3')
            verify_snapshot(result)
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['language'], 'zh')
            segment = manifest['segments'][0]
            self.assertEqual(segment['tts_text'], body1)
            self.assertEqual(segment['display_text'], body1.replace('[emphasis]', ''))
            spoken = fish_tts.request_body(
                segment['tts_text'], 'test-voice',
                display_text=segment['display_text'],
                language=manifest['language'],
            )['text']
            for expected in ('二零二六年', 'RTX 五零九零', '百分之零点二五',
                             '三点五九吉瓦'):
                self.assertIn(expected, spoken)
            self.assertIn('RTX5090', segment['display_text'])
            self.assertNotIn('二零二六年', segment['display_text'])

    def test_english_with_chinese_proper_noun_stays_english(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'original_narration.txt').write_text(
                '# Wukong and the legends\n\n'
                '### Slide 1｜An old story\n'
                'The legendary 孙悟空 traveled across the world in 2026 and met new friends.\n\n'
                '### Slide 2｜The next day\n'
                'He studied the world and discovered an astonishing 3.5GW of power.\n',
                encoding='utf-8',
            )
            load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['language'], 'en')
            body = manifest['segments'][0]['tts_text']
            self.assertEqual(fish_tts.request_body(body, 'voice', language='en')['text'], body)

    def test_metadata_is_required_before_paid_fish(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'metadata.json').unlink()
            with self.assertRaises(Blocked) as blocked:
                load_input(folder, ROOT, base/'job', visual_theme='style3')
            self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_METADATA')
            self.assertFalse((base/'job'/'manifest.json').exists())

    def test_explicit_language_override_and_invalid_override(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            meta = {'long': {'title': 'Example', 'description': 'Narration'}}
            (folder/'metadata.json').write_text(
                json.dumps({**meta, 'language': 'zh'}), encoding='utf-8')
            load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['language'], 'zh')
            self.assertEqual(manifest['segments'][0]['tts_text'],
                             '[excited]In 2026, the discovery changed the field.')
            (folder/'metadata.json').write_text(
                json.dumps({**meta, 'language': 'fr'}), encoding='utf-8')
            with self.assertRaises(Blocked):
                load_input(folder, ROOT, base/'invalid', visual_theme='style3')

    def test_no_hook_duplicate_or_missing_media(self):
        for kind in ('hook','missing','duplicate'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp)
                folder=fixture(base/'input')
                if kind=='hook':
                    text=(folder/'original_narration.txt').read_text()
                    (folder/'original_narration.txt').write_text(text.replace('### 【Slide 1',
                                                          '### 【HOOK】\nStart now.\n### 【Slide 1'))
                if kind=='missing':
                    (folder/'slide2.jpg').unlink()
                if kind=='duplicate':
                    Image.new('RGB',(640,360)).save(folder/'scene1.png')
                with self.assertRaises(Blocked):
                    load_input(folder,ROOT,base/'job',visual_theme='style3')

    def test_english_voice_never_converts_units_or_dates_to_chinese(self):
        spoken='[excited]In 2026, production hit 3.5GW.'
        self.assertEqual(fish_tts.final_fish_text(spoken, spoken, language='en'),spoken)
        self.assertEqual(fish_tts.request_body(spoken,'voice',language='en')['text'],spoken)
        self.assertNotEqual(fish_tts.request_body(spoken,'voice')['text'],spoken)
        self.assertNotEqual(fish_tts.identity_for(spoken,'voice',language='en'),
                            fish_tts.identity_for(spoken,'voice'))

    def test_media_video_and_freeze_and_remotion_props(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            folder=fixture(base/'input',first_video=True)
            job=base/'job'
            inputs=load_input(folder,ROOT,job,visual_theme='style3')
            public=base/'public'/'jobs'/'test'
            public.mkdir(parents=True)
            # The production renderer resolves media relative to ROOT/public.
            # A fixture context can use base/public with base as the root.
            ctx={'input':inputs,'root':base,'job':job,'public':public}
            write_json(job/'final-timing.json', {
                'final_duration':5.0,
                'segments':[
                    {'id':'seg-001','scene_id':'scene-001',
                     'display_text':'In 2026, the discovery changed the field.',
                     'final_start':0.0,'final_end':2.0},
                    {'id':'seg-002','scene_id':'scene-002',
                     'display_text':'Researchers found 3.5 billion examples.',
                     'final_start':2.0,'final_end':5.0},
                ],
            })
            outputs=bind_slideshow(ctx)
            self.assertTrue(all(Path(p).is_file() for p in outputs))
            plates=read_json(job/'backgrounds.json')
            self.assertEqual(plates[0]['media_type'],'video')
            self.assertTrue((base/'public'/plates[0]['freeze']).is_file())
            self.assertEqual(plates[1]['media_type'],'image')

            props_path=prepare_remotion(ctx)[0]
            props=read_json(props_path)
            self.assertEqual(props['visualTheme'],'style3')
            self.assertEqual(props['durationInFrames'],150)
            self.assertEqual(len(props['scenes']),2)
            self.assertEqual(props['scenes'][0]['durationInFrames'],60)
            self.assertLess(props['scenes'][0]['videoFrames'],60)
            self.assertGreater(props['scenes'][0]['videoFrames'],0)
            self.assertEqual(props['scenes'][1]['durationInFrames'],90)
            self.assertEqual(props['scenes'][1]['blocks'],[])
            self.assertNotIn('hook',props)
            self.assertEqual(len(props['captions']),2)



    def test_mp4_longer_than_narration_skips_unused_hold_frame(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input', first_video=True)
            job = base/'job'
            inputs = load_input(folder, ROOT, job, visual_theme='style3')
            public = base/'public'/'jobs'/'test'
            public.mkdir(parents=True)
            ctx = {'input': inputs, 'root': base, 'job': job, 'public': public}
            write_json(job/'final-timing.json', {
                'final_duration': 1.0,
                'segments': [
                    {'id': 'seg-001', 'scene_id': 'scene-001',
                     'display_text': 'First.', 'final_start': 0.0, 'final_end': 0.5},
                    {'id': 'seg-002', 'scene_id': 'scene-002',
                     'display_text': 'Second.', 'final_start': 0.5, 'final_end': 1.0},
                ],
            })
            outputs = bind_slideshow(ctx)
            plates = read_json(job/'backgrounds.json')
            self.assertEqual(len(outputs), 3)  # manifest + two assets, no freeze JPEG
            self.assertNotIn('freeze', plates[0])
            self.assertFalse((public/'scene-001-last.jpg').exists())
            props = read_json(prepare_remotion(ctx)[0])
            self.assertEqual(props['scenes'][0]['videoFrames'], 15)
            self.assertNotIn('freezeImage', props['scenes'][0])
            self.assertTrue(all(Path(path).is_file() for path in outputs))

    def test_auto_fish_pronunciation_and_strict_source_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            slide = '[emphasis]2026年，GLP-1与GPT-4引起关注，P2P平台使用RTX5090，增长0.25%。'
            (folder/'original_narration.txt').write_text(
                '# 财经技术新闻\n\n'
                '### Slide 1｜口播测试\n' + slide + '\n\n'
                '### Slide 2｜结论\n[confident]公司正在扩张。\n', encoding='utf-8')
            inputs = load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            receipt = read_json(base/'job'/'manifest-validation.json')
            self.assertTrue(receipt['body_integrity'])
            self.assertTrue(receipt['fish_tags_preserved'])
            self.assertTrue(receipt['tts_equivalence_valid'])
            self.assertEqual(manifest['source_sha256'], inputs['narration_sha256'])
            first = manifest['segments'][0]
            self.assertIn('GLP-1', first['display_text'])
            self.assertIn('GPT-4', first['display_text'])
            self.assertIn('P2P', first['display_text'])
            self.assertIn('GLP-one', first['tts_text'])
            self.assertIn('GPT-four', first['tts_text'])
            self.assertIn('PtoP', first['tts_text'])
            self.assertIn('[emphasis]', first['tts_text'])
            spoken = fish_tts.request_body(
                first['tts_text'], 'voice', display_text=first['display_text'],
                language='zh')['text']
            self.assertIn('二零二六年', spoken)
            self.assertIn('百分之零点二五', spoken)
            self.assertEqual(len(manifest['segments']), 2)

    def test_optional_pronunciation_override_is_frozen_and_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'original_narration.txt').write_text(
                '# 简单财经报道\n\n'
                '### Slide 1｜公司\n[confident]NVIDIA公布了业绩。\n\n'
                '### Slide 2｜结论\n下一季度继续增长。\n', encoding='utf-8')
            overrides = folder/'fish_pronunciation.json'
            overrides.write_text(json.dumps({
                'slides': {'1': [{'original': 'NVIDIA', 'spoken': '英伟达',
                                  'kind': 'pronunciation'}]}
            }, ensure_ascii=False), encoding='utf-8')
            inputs = load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            self.assertIn('NVIDIA', manifest['segments'][0]['display_text'])
            self.assertIn('英伟达', manifest['segments'][0]['tts_text'])
            self.assertTrue(read_json(base/'job'/'manifest-validation.json')['ok'])
            overrides.write_text('{"slides":{}}', encoding='utf-8')
            with self.assertRaises(Blocked):
                verify_snapshot(inputs)

    def test_numeric_mispronunciation_override_blocks_before_paid_fish(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'original_narration.txt').write_text(
                '# 财报\n\n'
                '### Slide 1｜年份\n2026年营收增长。\n\n'
                '### Slide 2｜结论\n没有进一步调整。\n', encoding='utf-8')
            (folder/'fish_pronunciation.json').write_text(json.dumps({
                'slides': {'1': [{'original': '2026', 'spoken': '2025'}]}
            }), encoding='utf-8')
            with self.assertRaises(Blocked) as blocked:
                load_input(folder, ROOT, base/'job', visual_theme='style3')
            self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_FISH_VALIDATION')

    def test_only_style3_and_style4_allowed_for_new_pipeline_runs(self):
        from run_pipeline import checked_visual_theme
        self.assertEqual(checked_visual_theme('style3'), 'style3')
        self.assertEqual(checked_visual_theme('style4'), 'style4')
        for theme in ('style1', 'style2'):
            with self.assertRaises(Blocked):
                checked_visual_theme(theme)
            self.assertEqual(checked_visual_theme(theme, resumed=True), theme)



class FishPairedConfigTests(unittest.TestCase):
    def test_legacy_account_voice_migration_keeps_credential_and_both_voices(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            data={'fish':[{'id':'api1','name':'Mofei API','secret':'fish-old'}],
                  'voices':[{'id':'voice1','name':'Finance','account':'api1','reference':'ref1'},
                            {'id':'voice2','name':'English','account':'api1','reference':'ref2'}],
                  'channels':[], 'last':{'fish':'api1','voice':'voice2'}}
            (root/'profiles.json').write_text(json.dumps(data),encoding='utf-8')
            vault=MemoryVault()
            vault.put('fish-old','test-old-key')
            profiles=Profiles(root,vault)
            self.assertEqual(len(profiles.data['fish']),2)
            original=next(x for x in profiles.data['fish'] if x['id']=='api1')
            self.assertEqual(original['reference'],'ref2')
            self.assertTrue(all(vault.get(pair['secret'])=='test-old-key'
                                for pair in profiles.data['fish']))
            again=Profiles(root,vault)
            self.assertEqual(len(again.data['fish']),2)
            changed=again.fish_pair('Finance English','ref-updated',profile='api1')
            self.assertEqual(changed['secret'],'fish-old')
            self.assertEqual(vault.get('fish-old'),'test-old-key')

    def test_new_pair_needs_key_and_preserves_existing_key_on_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            store=Profiles(temp,MemoryVault())
            with self.assertRaises(ValueError):
                store.fish_pair('English','ref-english')
            pair=store.fish_pair('English','ref-english','valid-key')
            edited=store.fish_pair('English Rev','ref-next',profile=pair['id'])
            self.assertEqual(store.vault.get(edited['secret']),'valid-key')
            self.assertEqual(edited['reference'],'ref-next')


if __name__ == '__main__':
    unittest.main()
```

## FILE: `tests/test_final_media.py`

Blob SHA: 05e69a85a523c3d033db230d6d7780b241d7157e

```python
"""Final media decoding and exact media/timing publication gates."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import validate_final
import publish_finance


class FinalMediaTests(unittest.TestCase):
    def probe(self):
        return {'streams':[{'codec_type':'video','width':1920,'height':1080},
                           {'codec_type':'audio'}],'format':{'duration':'6.0'}}

    def test_correct_streams_require_full_video_decode(self):
        with patch.object(validate_final,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(self.probe())),
                                                          subprocess.CompletedProcess([],0,'')]) as runner:
            result=validate_final.validate_video_stream(Path('video.mp4'))
        self.assertTrue(result['video_decoded'])
        self.assertEqual(runner.call_count,2)
        self.assertIn('-xerror',runner.call_args.args[0])
        self.assertIn('0:v:0',runner.call_args.args[0])

    def test_wrong_resolution_missing_audio_and_bad_duration_are_rejected(self):
        cases=[]
        for width,height in ((1280,720),(1080,1920)):
            data=self.probe();data['streams'][0].update(width=width,height=height);cases.append(data)
        data=self.probe();data['streams'].pop();cases.append(data)
        data=self.probe();data['streams']=data['streams'][1:];cases.append(data)
        for duration in ('0','nan','inf','-1'):
            data=self.probe();data['format']['duration']=duration;cases.append(data)
        for data in cases:
            with self.subTest(probe=data),patch.object(validate_final,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(data))),self.assertRaises(RuntimeError):
                validate_final.validate_video_stream(Path('video.mp4'))

    def test_decode_failure_is_not_certified_by_successful_ffprobe(self):
        with patch.object(validate_final,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(self.probe())),
                subprocess.CalledProcessError(1,['ffmpeg'])]),self.assertRaises(subprocess.CalledProcessError):
            validate_final.validate_video_stream(Path('video.mp4'))

    def test_narrated_math_intro_avoids_250ms_silence_false_positive(self):
        import array
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / 'intro.wav'
            samples = array.array('h', [0] * 1920 + [12000] * 6400)
            with wave.open(str(wav), 'wb') as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(samples.tobytes())
            levels, _ = validate_final.chunk_db_levels(wav)
            # Old check accidentally included voiced audio at 0.12s.
            self.assertGreater(validate_final.speech_hits(levels, 0.0, 0.02, -42), 0)
            self.assertEqual(validate_final.opening_buffer_speech_hits(wav, 0.02, -42), 0)
            # Real speech inside the required quiet interval must still fail.
            samples[0:320] = array.array('h', [12000] * 320)
            with wave.open(str(wav), 'wb') as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(samples.tobytes())
            self.assertGreater(validate_final.opening_buffer_speech_hits(wav, 0.02, -42), 0)

    def test_narrated_math_final_qa_passes_full_main_after_temp_wav_cleanup(self):
        import array
        import contextlib
        import io
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            movie = root / 'final.mp4'
            movie.write_bytes(b'stub')
            timings = root / 'timing.json'
            timings.write_text(json.dumps({
                'final_duration': 3.0,
                'intro_silence_seconds': 0.12,
                'narrated_reading_segment_id': 'b01',
                'segments': [
                    {'id': 'b01', 'final_start': 0.12, 'final_end': 1.5},
                    {'id': 'b02', 'final_start': 1.5, 'final_end': 3.0},
                ],
            }))
            def fake_decode(unused_video, target):
                samples = array.array('h', [0] * 1920 + [12000] * (48000 - 1920))
                with wave.open(str(target), 'wb') as writer:
                    writer.setnchannels(1)
                    writer.setsampwidth(2)
                    writer.setframerate(16000)
                    writer.writeframes(samples.tobytes())
            stdout = io.StringIO()
            media = {'width': 1920, 'height': 1080,
                     'video_decoded': True, 'audio_present': True, 'duration': 3.0}
            with (patch.object(validate_final, 'validate_video_stream', return_value=media),
                  patch.object(validate_final, 'decode_audio', side_effect=fake_decode),
                  patch.object(validate_final.shutil, 'which', return_value='ffmpeg'),
                  patch.object(sys, 'argv', ['validate_final.py', str(movie), '--timing', str(timings)]),
                  contextlib.redirect_stdout(stdout)):
                self.assertEqual(validate_final.main(), 0)
            receipt = json.loads(stdout.getvalue())
            self.assertEqual(receipt['segments_checked'], 2)
            self.assertEqual(receipt['errors'], [])

    def test_uploader_reuses_only_valid_same_media_and_timing_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);video=base/'final.mp4';video.write_bytes(b'validated')
            timing=base/'timing.json';timing.write_text('{}');receipt=base/'receipt.json'
            data={'ok':True,'errors':[],'sha256':publish_finance.sha256(video),
                  'timing_sha256':publish_finance.sha256(timing),
                  'media':{'video_decoded':True,'audio_present':True,'width':1920,'height':1080}}
            receipt.write_text(json.dumps(data))
            with patch.object(publish_finance.subprocess,'run',side_effect=AssertionError('unnecessary redecode')):
                publish_finance.validate_before_upload(video,timing,receipt)
            for field,value in [('ok',False),('media',{}),('sha256','wrong'),('timing_sha256','wrong'),('errors',['decode failure'])]:
                bad=copy.deepcopy(data);bad[field]=value;receipt.write_text(json.dumps(bad))
                with self.subTest(field=field),self.assertRaises(RuntimeError):publish_finance.validate_before_upload(video,timing,receipt)
            receipt.write_text(json.dumps(data));timing.write_text('{"changed":1}')
            with self.assertRaisesRegex(RuntimeError,'timing bytes'):publish_finance.validate_before_upload(video,timing,receipt)


if __name__=='__main__':unittest.main()
```

## FILE: `scripts/smoke_style3_hybrid.py`

Blob SHA: 0794d3dca04d01210a83ac84a6829f37b872b16f

```python
"""Native smoke for Style 3 hybrid, without Fish or YouTube."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.io import write_json
from pipeline.style3_hybrid import render_hybrid_style3


def main():
    with tempfile.TemporaryDirectory(prefix="style3-hybrid-smoke-") as tmp:
        job = Path(tmp)
        public = ROOT / "public" / "jobs" / ("style3-smoke-" + job.name)
        public.mkdir(parents=True, exist_ok=True)
        try:
            for i in (1, 2):
                pic = Image.new("RGB", (1920, 1080), (33*i, 49, 80))
                ImageDraw.Draw(pic).rectangle((300, 200, 900, 750),
                                              fill=(150, 90*i, 45))
                pic.save(public / f"slide{i}.png")
            with wave.open(str(public / "voice.wav"), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(b"\x00\x00" * (16000*4))
            rel = public.relative_to(ROOT / "public").as_posix()
            props = {
                "visualTheme": "style3", "audio": f"{rel}/voice.wav",
                "durationInFrames": 120,
                "scenes": [
                    {"background": f"{rel}/slide{i}.png", "startFrame": (i-1)*60,
                     "durationInFrames": 60, "blocks": [], "mediaType": "image",
                     "layoutFamily": "slideshow", "layoutVariant": "full_screen",
                     "motionFamily": "slow_zoom"} for i in (1, 2)
                ],
                "captions": [
                    {"text": "The Monkey King discovers a secret.",
                     "startFrame": 0, "endFrame": 60},
                    {"text": "Then the journey across the mountain begins.",
                     "startFrame": 60, "endFrame": 120},
                ],
            }
            spec = job / "props.json"
            write_json(spec, props)
            output = job / "hybrid.mp4"
            cli = ROOT / "node_modules/.bin/remotion"
            if os.name == "nt":
                cli = ROOT / "node_modules/.bin/remotion.cmd"
            render_hybrid_style3({"root": ROOT, "job": job}, cli, spec, output,
                                 [], 2)
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-count_frames", "-show_entries",
                "stream=width,height,nb_read_frames,r_frame_rate",
                "-of", "json", str(output)], text=True))
            video = probe["streams"][0]
            assert int(video["width"]) == 1920, video
            assert int(video["height"]) == 1080, video
            assert int(video["nb_read_frames"]) == 120, video
            assert video["r_frame_rate"] == "30/1", video
            print("STYLE3_HYBRID_SMOKE_OK", video, output.stat().st_size)
        finally:
            shutil.rmtree(public, ignore_errors=True)


if __name__ == "__main__":
    main()
```

## FILE: `scripts/test_offline.py`

Blob SHA: 226307738c8afa8e351c40be1b371a6419d34c44

```python
#!/usr/bin/env python3
"""Run the entire Finance contract suite with external network connections disabled."""
from contextlib import ExitStack
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch


def forbidden_network(*args, **kwargs):
    raise AssertionError('Offline test attempted an unmocked network connection')


def local_only(original, *, socket_method=False):
    """Permit literal loopback for in-process mock servers, never external hosts."""
    def guarded(*args, **kwargs):
        index = 1 if socket_method else 0
        address = args[index] if len(args) > index else kwargs.get('address')
        if isinstance(address, tuple) and address[0] in ('127.0.0.1', '::1'):
            return original(*args, **kwargs)
        return forbidden_network(*args, **kwargs)
    return guarded


def main():
    root = Path(__file__).resolve().parents[1]
    for entry in (str(root / 'scripts'), str(root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    with ExitStack() as stack:
        for target in ('connect', 'connect_ex'):
            stack.enter_context(patch.object(socket.socket, target, local_only(getattr(socket.socket, target), socket_method=True)))
        stack.enter_context(patch.object(socket, 'create_connection', local_only(socket.create_connection)))
        suite = unittest.defaultTestLoader.discover(str(root / 'tests'))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
```

## FILE: `.github/workflows/windows-studio.yml`

Blob SHA: 8eeeeabd415968661b4a08c3248928364f050c93

```yaml
name: Finance Video Studio Windows local-test build
on:
  push:
    branches: [main, 'feature/multichannel-science-themes-20261010', 'feature/math-board-style4-20261023']
    paths-ignore:
      - 'docs/**'
      - 'skills/**'
      - 'README.md'
  workflow_dispatch:
env:
  PYTHONUTF8: '1'
permissions:
  contents: write
# Keep the latest experimental build; avoid many expensive preview artifacts.
# The production main build is never cancelled by preview updates.
concurrency:
  group: windows-studio-${{ github.ref }}
  cancel-in-progress: ${{ github.ref_name != 'main' }}
jobs:
  windows:
    runs-on: windows-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - uses: actions/setup-node@v4
        with:
          node-version: '22'
      - name: Install Python dependencies
        run: python -m pip install -r requirements-desktop.txt
      - name: Check Python syntax
        run: python -m compileall -q studio scripts tests
      - name: Install pinned Remotion and fonts
        run: npm ci --no-audit --no-fund
      - name: Type-check Remotion
        run: npx tsc --noEmit
      - name: Install FFmpeg and FFprobe from direct Windows archive
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $ProgressPreference = 'SilentlyContinue'
          $archive = Join-Path $env:RUNNER_TEMP 'ffmpeg-release-essentials.zip'
          $destination = Join-Path $env:RUNNER_TEMP 'ffmpeg-portable'
          # Pinned GitHub-hosted Windows build; gyan.dev returned HTTP 503 in CI.
          $sources = @(
            'https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-04-30-13-44/ffmpeg-n8.1-11-g75d37c499d-win64-gpl-8.1.zip',
            'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
          )
          $downloaded = $false
          foreach ($source in $sources) {
            try {
              Invoke-WebRequest -Uri $source -OutFile $archive -TimeoutSec 300
              $downloaded = $true
              break
            } catch {
              Write-Warning "FFmpeg mirror failed: $source ($($_.Exception.Message))"
            }
          }
          if (-not $downloaded) { throw 'Both Windows FFmpeg mirrors failed' }
          Expand-Archive -Path $archive -DestinationPath $destination -Force
          $binary = Get-ChildItem -Path $destination -Recurse -Filter ffmpeg.exe | Select-Object -First 1
          if (-not $binary) { throw 'ffmpeg.exe missing from archive' }
          $ffprobe = Join-Path $binary.Directory.FullName 'ffprobe.exe'
          if (-not (Test-Path $ffprobe)) { throw 'ffprobe.exe missing from archive' }
          $binary.Directory.FullName | Out-File -FilePath $env:GITHUB_PATH -Encoding utf8 -Append
          "FISH_FFPROBE=$ffprobe" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
      - name: Run full offline contract, pipeline, and Fish ZIP test suite
        if: ${{ !contains(github.event.head_commit.message, '[build-only]') }}
        run: python scripts/test_offline.py
      - name: Bundle Chromium
        run: node node_modules/@remotion/cli/remotion-cli.js browser ensure
      - name: Smoke selected-frame Remotion CLI contract
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          python scripts/smoke_math_board_v2.py
          if ($LASTEXITCODE -ne 0) { throw 'Math smoke input creation failed' }
          node node_modules/@remotion/cli/remotion-cli.js render src/index.ts FinanceVideo math-hybrid-smoke-frames --props=math-v2-smoke-props.json --frames=0,300,345,450,468 --sequence --image-format=png --image-sequence-pattern=frame_[frame].[ext]
          if ($LASTEXITCODE -ne 0) { throw 'Remotion math frame render failed; inspect preceding MATH_* error rather than a later empty-files assertion' }
          python -c "from pathlib import Path; p=Path('math-hybrid-smoke-frames'); files=list(p.glob('frame_*.png')); assert len(files)==5, files; assert all(f.stat().st_size>1000 for f in files)"
          if ($LASTEXITCODE -ne 0) { throw 'Math frame smoke produced incomplete PNG output' }
      - name: Smoke Style3 hybrid with real Remotion transparency and FFmpeg
        run: python scripts/smoke_style3_hybrid.py
      - name: Build FinanceVideoStudio Windows x64 package
        run: python packaging/build_windows.py
      - name: Build FishAudioZIPStudio Windows x64 package
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $fishZip = Join-Path $env:GITHUB_WORKSPACE 'FishAudioZIPStudio-Windows-x64-MAIN.zip'
          ./packaging/build_fish_audio_only.ps1 -FFprobe $env:FISH_FFPROBE -OutputZip $fishZip -SkipInstall -SkipTests
      - name: Verify and archive main Windows portable packages
        if: ${{ github.ref_name == 'main' }}
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $out = 'dist/FinanceVideoStudio'
          if (-not (Test-Path "$out/FinanceVideoStudio.exe")) { throw 'FinanceVideoStudio.exe missing' }
          if (-not (Test-Path "$out/payload/studio-build.json")) { throw 'Runtime manifest missing' }
          if (-not (Test-Path 'dist/FishAudioZIPStudio/FishAudioZIPStudio.exe')) { throw 'FishAudioZIPStudio.exe missing' }
          if (-not (Test-Path 'dist/FishAudioZIPStudio/ffprobe.exe')) { throw 'FishAudioZIPStudio ffprobe.exe missing' }
          @'
          import json
          from pathlib import Path
          from studio.bundle import inspect_bundle
          root = Path('dist/FinanceVideoStudio/payload')
          manifest = json.loads((root / 'studio-build.json').read_text(encoding='utf-8'))
          assert manifest['branch'] == 'main', 'Package must be from main'
          assert inspect_bundle(root) == manifest['commit'], 'Packaged source integrity verification failed'
          print('Windows main build manifest verified')
          '@ | python -
          if ($LASTEXITCODE -ne 0) { throw 'Runtime integrity check failed' }
          $sevenZip = Join-Path $env:ProgramFiles '7-Zip/7z.exe'
          if (-not (Test-Path $sevenZip)) { throw '7-Zip missing from runner' }
          $studioArchive = Join-Path $env:GITHUB_WORKSPACE 'FinanceVideoStudio-Windows-x64-MAIN.zip'
          $fishArchive = Join-Path $env:GITHUB_WORKSPACE 'FishAudioZIPStudio-Windows-x64-MAIN.zip'
          Push-Location dist
          try {
            & $sevenZip a -tzip -mx=3 $studioArchive 'FinanceVideoStudio'
            if ($LASTEXITCODE -ne 0) { throw 'FinanceVideoStudio ZIP creation failed' }
          } finally { Pop-Location }
          foreach ($archive in @($studioArchive, $fishArchive)) {
            if (-not (Test-Path $archive)) { throw "ZIP was not created: $archive" }
            if ((Get-Item $archive).Length -ge 2147483648) { throw "ZIP too large for GitHub Release asset: $archive" }
            & $sevenZip t $archive
            if ($LASTEXITCODE -ne 0) { throw "ZIP integrity test failed: $archive" }
            Get-FileHash $archive -Algorithm SHA256 | Format-List
          }
      - name: Publish both main Windows ZIPs to GitHub Releases
        if: ${{ github.ref_name == 'main' }}
        shell: pwsh
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          $ErrorActionPreference = 'Stop'
          $studioArchive = Join-Path $env:GITHUB_WORKSPACE 'FinanceVideoStudio-Windows-x64-MAIN.zip'
          $fishArchive = Join-Path $env:GITHUB_WORKSPACE 'FishAudioZIPStudio-Windows-x64-MAIN.zip'
          $tag = "v2-main-windows-${{ github.run_number }}"
          $subject = (git log -1 --pretty=%s).Trim()
          $notes = @"
          Portable Windows x64 builds from main at commit $env:GITHUB_SHA ($subject).

          Included packages:
          - FinanceVideoStudio-Windows-x64-MAIN.zip — Main video production & YouTube publishing studio (supports both fresh ZIPs and pre-voiced FishAudioZIPStudio ZIPs).
          - FishAudioZIPStudio-Windows-x64-MAIN.zip — Standalone Fish Audio batch voicing tool (shares Fish credentials with FinanceVideoStudio).

          Extract each ZIP completely and run the EXE inside the extracted folder.
          Full offline tests, Remotion smokes, and Windows package checks ran in CI; live Fish Audio and YouTube upload were NOT tested.
          "@
          gh release create $tag $studioArchive $fishArchive --target $env:GITHUB_SHA --title "Finance Video Studio + Fish Audio ZIP Studio - Windows Main Build" --notes $notes --latest
          if ($LASTEXITCODE -ne 0) { throw 'GitHub Release publishing failed' }
          gh release view $tag --json url,assets --jq '.url'
          if ($LASTEXITCODE -ne 0) { throw 'GitHub Release verification failed' }
      - uses: actions/upload-artifact@v4
        if: ${{ github.ref_name != 'main' }}
        with:
          name: FinanceVideoStudio-Windows-x64-PREVIEW
          path: dist/FinanceVideoStudio
          retention-days: 14
          include-hidden-files: true
          if-no-files-found: error
      - uses: actions/upload-artifact@v4
        if: ${{ github.ref_name != 'main' }}
        with:
          name: FishAudioZIPStudio-Windows-x64-PREVIEW
          path: dist/FishAudioZIPStudio
          retention-days: 14
          include-hidden-files: true
          if-no-files-found: error
```

## FILE: `package.json`

Blob SHA: 976a9fb57cb86f3483de1481b1073c7f4b39119c

```json
{
  "name": "finance-remotion-pipeline",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "test:offline": "python scripts/test_offline.py"
  },
  "dependencies": {
    "@fontsource/noto-sans-sc": "5.3.0",
    "@remotion/cli": "4.0.534",
    "react": "19.3.0",
    "react-dom": "19.3.0",
    "remotion": "4.0.534",
    "katex": "0.19.0"
  },
  "devDependencies": {
    "@types/react": "19.3.0",
    "@types/react-dom": "19.3.0",
    "typescript": "5.9.3"
  }
}
```

## FILE: `docs/WORK_AUTO_V6.md`

Blob SHA: 6d428afdf417a57d92578eab3d7b6fd318ab854c

````markdown
# WORK AUTO V6 · 非数学长视频的视觉生产与 Style 3 交付

本文件管理输入、冻结和导入契约。[V6 制作入口](../skills/style3-input-zip-v6/SKILL.md)管理执行顺序，[高清搜图](../skills/hd-image-search-style3/SKILL.md)管理合格非 AI 网络搜图配额和交接。批次以 main 同一提交为准。常规生产按需读取对应章节；首次接入、换 EXE 版本或与规范不一致时，对照[使用说明](使用说明.md)、[分镜解析](../scripts/pipeline/slideshow.py)、[分段与读音](../scripts/pipeline/slideshow_fish.py)、[音频导入](../scripts/pipeline/stages.py)和[官方校验器](../studio/validate_zip.py)。实际导入行为以源码为准。

## 0. 范围与定稿

用户只提供完整口播即可开工，搜图项目先走真实图交接。每页恰好一份媒体；GPT 负责验收、必要补搜、生成缺图、独立封面、发布资料及内包验证。EXE 按每页一段建立 Manifest，复用已有配音或对普通稿配音，依据实测时长处理音频、字幕与渲染。V6 素材制作不调用付费 Fish、Remotion、YouTube 或 Short。数学 Style 4、历史 V5 四卡和冻结任务仍走各自入口。

收到完整分镜做图片或打包时默认定稿。保留所有正文、标题、页序和 Fish 标签，文件保留原字节。普通粘贴稿按原文保存 UTF-8；明确属于制作备注的内容可写进发布资料，归属不确定的文字不静默删改。只有明确请求编辑的中文草稿适用 §1 的旧有编辑字数规范；定稿不做字数返工、不另加开场或结语。

## 0A. 已配音 ZIP

- 按内包识别。由用户说明或音频、Manifest、回执、时长文件等发现已配音时，在输入端记录必须复用 TTS。先检查原 ZIP 安全性与 CRC，记录冻结成员的相对路径及 SHA-256。原稿（含 BOM 和换行）、音频、发音配置、原 Manifest、时长、回执和依赖逐字节保留。只更新视觉和未被校验绑定的发布字段，保留音频语言设置。源包完整保留，生产用副本。
- 当前 EXE 递归寻找唯一的 `original_narration.txt` 或 `narration.txt`。FishAudioZIPStudio 也接收其他 TXT、MD 及嵌套原稿。若只是文件名不被识别，可在原稿同级增加逐字节相同的 `original_narration.txt`，保留原文件；已有唯一可识别文件就直接用。当前主 EXE 解析时兼容加粗 Slide 标题和独立 Markdown 横线，仍要求有连续分镜。解析失败保留原件并报告，不能编辑已配音文本来过关。
- 保留原稿同级的 `tts/`，其中恰含 `manifest.json`、`manifest-validation.json`、`rendered_segments.json` 和每段原 MP3 与匹配的 `.receipt.json`。例如 `001-seg-001.mp3` 及 `001-seg-001.receipt.json`。渲染清单内的音频相对路径为 `tts/<原 MP3 文件名>`。不往此目录加文件，不转码、重新配音、猜测时长或补造回执。
- Stage 3 根据原稿、语言及分段验证 Manifest；Stage 4 调用 `import_precomputed_tts` 核对 Manifest、回执哈希、模型和规范化文本、分段映射、音频 SHA-256、成员集合及 ffprobe 正时长（声明与实测误差不超过 0.02 秒）。以当前导入器对旧版读音的兼容规则为准，不为旧包重新签名。导入成功后 Stage 5 处理已有音频。存在但不合格的 TTS 阻断；整个目录缺失时，普通执行可走付费分支，所以 §3 显式校验最初的复用要求。
- 输出前从最终内包读回所有冻结成员，按原路径比对源包字节／SHA-256。冻结依赖是根目录白名单的特例。若目标版本无法验证或依赖缺失，保留源包及已完成素材，注明阻断或「素材保留包，TTS 复用未验证」；不可作为已验证成品或交给普通配音回退。

## 1. 普通 Style 3 ZIP 契约（冻结 TTS 见 0A）

普通未配音 ZIP **根目录直接**包含这些文件（不要外包一层文件夹）：

```text
视频标题.zip
├── original_narration.txt       [必须，UTF-8]
├── metadata.json               [必须]
├── slide1.png                  [Slide 1：已有媒体或独立补图]
├── slide2.jpg                  [Slide 2：可为已验收实拍]
├── slide3.mp4                  [Slide 3：仅示例；用户提供视频时可使用]
├── ...
├── thumbnail.jpg               [V6 成品包含独立封面；EXE 支持缺省回退]
└── fish_pronunciation.json     [可选，仅确有自定义发音时]
```

- Slide 媒体允许 `png` / `jpg` / `jpeg` / `webp` / `mp4`；命名优先使用 `slide1.png`、`slide2.mp4` 等。源码也识别 `slide_01.png`、`scene-002.mp4`，但应避免同一页同时出现两份媒体。
- 图片建议 16:9、尽量达到 1920×1080 或更高可用清晰度；最终 EXE 以 1920×1080 `cover` 方式裁切。**不沿用旧 Clean ±5% 尺寸硬门禁**。缩略图建议严格 16:9，源码允许有限宽高比误差，文件最大 50 MB。
- MP4 作为本页画面素材：EXE 会静音播放，不循环；短于该页 Fish 实际配音时才冻结末帧，长于配音则截断。不要尝试在 ZIP 中指定时长。
- 不支持**独立 HOOK**。开场内容应作为 `Slide 1` 的口播及媒体，不写独立 `【HOOK】` 标题，也不添加独立 `hook.mp4`。不要擅自改动已经冻结的开场文本来适配。
- ZIP 的成员名须 Windows 安全、不能绝对路径/`..`/反斜杠、不能重复；EXE 的 ZIP 解压限额为 500 文件、未压缩合计 2 GiB。

`original_narration.txt`：

```text
# 本期完整中文或英文主标题

### Slide 1｜本页标题
[analytical, confident, measured]本页完整原始口播，不删改数字与 Fish tags。

### Slide 2｜第二页标题
[clear, explanatory, measured pace]第二页完整原始口播。
```

新写或明确要求编辑的中文稿使用 `s3-pro-free` 英文方括号语气指令。交稿前逐页核对至少一条，通常 1–3 条，段首或段中按语意放置；复合指令整条保留。收到定稿按 §0A 核对原字节与位置，不按新稿检查补标或换标。

第一非空行是视频主标题（最多 100 字符）。Slide 标题必须从 1 连续编号，正文必须非空。**进入改稿环节的中文草稿，每个 Slide 的朗读正文须独立符合 80–120 汉字（含上下限）**：只统计正文里的汉字，排除主标题、Slide 标题、编号、Fish Audio 标签、标点、阿拉伯数字、英文字母和空白；不能用某页超长补另页过短。本 V6 限制取代旧 200–400 字标准。Slide 标题不会进入配音；所有应当被朗读的内容必须在对应 Slide 正文内。总标题与 Slide 1 之间不得夹有无归属的口播正文；整理前先分辨日期/制作标记与真正口播内容。

`metadata.json`：

**由 V6 制作方主动编写，不依赖用户提供。** 根据原稿撰写准确且适合发布的视频标题、简介及可核实的必要信息；不得编造来源或暗示未证实的新闻事实。


```json
{
  "long": {
    "title": "正式 YouTube 标题",
    "description": "内容相关的完整视频简介、真实来源说明与合适标签"
  },
  "language": "zh"
}
```

`long.title` 必须是 1–100 字符；`long.description` 必须是字符串且不超过 5000 字符。`language` 可省略，让 EXE 根据**口播正文**自动识别 `zh` / `en`；中英混杂或自动识别可能含糊时，应显式设置。Metadata 必须提前制作。搜图项目的简介末尾必须有相关 Hashtags；可列已核实的新闻来源，逐图来源留在输入 ZIP 外。

可选 `fish_pronunciation.json` 格式：

```json
{"slides":{"1":[{"original":"NVIDIA","spoken":"英伟达","kind":"pronunciation"}]}}
```

仅用于确需修改 Fish 发音的词；保留原文与字幕中的原写法。`spoken_link`、`english_number` 等常见规则 EXE 已自动处理，不要重复或添加会改变数字含义的替换。所有自定义替换必须通过官方免费验证。

## 2. 视觉规范按任务读取

| 当前决定 | 权威入口 |
| --- | --- |
| 搜图、60% 计算、来源与上游移交 | [高清搜图](../skills/hd-image-search-style3/SKILL.md) |
| 题材、系列和跨题材页面，包括财经编辑标准 | [频道选材与封面切入点](../skills/style3-input-zip-v6/references/channels.md) |
| 全篇节奏、逐页表达、参考图、语言与图像验收 | [画面选择与验收](../skills/style3-input-zip-v6/references/art-direction.md) |
| 独立封面的概念、财经肖像与手机测试 | [封面设计](../skills/style3-input-zip-v6/references/thumbnail.md) |

## 3. 打包、验证与交付

每篇在独立工作目录完成。普通内包按 §1 根目录契约；已配音包按 §0A 保留嵌套路径。普通包不手工生成 Fish Manifest，不带 V5 的四卡、Clean、HOOK、规划回执或临时图。最终发布资料、封面、连续逐页媒体要齐全；简短相关 hashtags 放在搜图项目简介末尾。来源、署名交接、证据和视觉预览留包外。校验最终 ZIP 成员、安全路径和 CRC。

每个内包执行官方免费校验：

```bash
python studio/validate_zip.py VIDEO.zip --root . --visual-theme style3
```

退出码须为 0 且 JSON 为 `ok: true`。目前官方校验也在原稿同级存在 `tts/` 时实际调用导入器，输出 `precomputed_tts`。普通输入允许为 false；已配音输入必须为 true。按输入模式另运行以下[制作端校验](../scripts/check_style3_delivery.py)；只选本篇对应的一条：

| 输入模式 | 附加命令 |
| --- | --- |
| 搜图，普通稿 | `python scripts/check_style3_delivery.py VIDEO.zip --approved-photos APPROVED_DIR` |
| 搜图，已配音 | `python scripts/check_style3_delivery.py VIDEO.zip --approved-photos APPROVED_DIR --require-precomputed-tts` |
| 独立 V6，已配音 | `python scripts/check_style3_delivery.py VIDEO.zip --require-precomputed-tts` |
| 独立 V6，普通稿 | 只运行官方校验，并人工确认独立封面和逐页视觉 QA |

制作端成功也须退出 0 且 `ok: true`。`--approved-photos` 为兼容保留的参数名；该目录只含最终采用的编号合格非 AI 网络图（按搜图 Skill 可包括摄影、历史档案、科学图、专业非 AI 复原图），工具核对配额、尺寸和打包字节；带复用标记时还须得到 `precomputed_tts_imported: true`。结构校验不能验证画面含义、授权或冻结成员与输入包的逐字节一致性，这些分别在搜图、视觉 QA 与 §0A 核对。

一篇交付一个已验证内包，多篇把通过验证的内包原样放入分发用外层 ZIP。Studio 逐个导入内包。未完成或未获校验的篇另列页码和原因；不把阻断包混入可导入合集。只做单张试图时仅交该图。
````
