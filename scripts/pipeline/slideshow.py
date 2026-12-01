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
