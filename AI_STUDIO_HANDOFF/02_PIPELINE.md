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
