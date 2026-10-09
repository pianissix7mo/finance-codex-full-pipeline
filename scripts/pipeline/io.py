"""Local discovery, file identities, bounded subprocesses and atomic JSON."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


class Blocked(Exception):
    def __init__(self, code, message, **details):
        self.data = {'code': code, 'message': message, **details}
        super().__init__(message)


class Handoff(Blocked):
    pass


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
    return value if len(value) <= limit else value[-limit:]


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
        result = subprocess.run(rendered, cwd=root, env=child_env, text=True,
                                capture_output=True, timeout=timeout, encoding='utf-8', errors='replace',
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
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


def script(root, name, *args, timeout=120, env=None):
    return run([sys.executable, '-B', root / 'scripts' / name, *args], root, timeout, env)


def image_info(path):
    try:
        from PIL import Image
        with Image.open(path) as image:
            width, height = image.size
            if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                raise ValueError('Unsupported image format')
            image.verify()
        return width, height
    except (ImportError, OSError, ValueError) as exc:
        raise Blocked('IMAGE_UNREADABLE', 'Need a readable PNG/JPEG/WebP and Pillow', path=str(path)) from exc


def check_image(path):
    width, height = image_info(path)
    target = 16 / 9
    if width <= 0 or height <= 0 or abs(width / height / target - 1) > 0.04:
        raise Blocked('IMAGE_ASPECT_RATIO', 'Image does not match required aspect ratio',
                      path=str(path), width=width, height=height,
                      expected='16:9')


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
        r'[【\[]\s*' + marker + r'\s*(?:[｜|:：\-–—]\s*)?[^】\]\r\n]*[】\]]|[-*_]{3,})',
        text, re.I,
    ))


ROLE_TOKEN = re.compile(r'[^a-z0-9\u3400-\u9fff]+', re.I)


def _tokens(path):
    return [token for token in ROLE_TOKEN.split(Path(path).stem.casefold()) if token]


def _has(tokens, aliases):
    return any(token in aliases for token in tokens)


def _scene_key(path):
    remove = {
        'clean','full','background','bg','image','img','scene','slide',
        'cleanimage','fullimage','底板','背景','干净版','完整版','完整图',
    }
    numbers = re.findall(r'\d+', Path(path).stem)
    if numbers:
        return f'{int(numbers[0]):06d}'
    kept = [token for token in _tokens(path) if token not in remove]
    return '-'.join(kept) or Path(path).stem.casefold()


def _classify_named_assets(paths):
    landscape = []
    for path in paths:
        # Optional existing Short assets are irrelevant to this Long-only product.
        if re.search(r'(?:^|[_ -])short(?:[_ -]|\d|$)', Path(path).stem, re.I):
            continue
        width, height = image_info(path)
        if width < height:
            return None
        landscape.append(Path(path).resolve())

    aliases = {
        'thumb': {'thumbnail','thumb','cover','封面','缩略图'},
        'clean': {'clean','background','bg','cleanimage','底板','背景','干净版'},
        'full': {'full','fullimage','完整版','完整图'},
    }

    thumbnails, clean_scenes, unknown = [], [], []
    for path in landscape:
        tokens = _tokens(path)
        if _has(tokens, aliases['thumb']):
            thumbnails.append(path)
        elif _has(tokens, aliases['clean']):
            clean_scenes.append(path)
        elif _has(tokens, aliases['full']):
            continue
        else:
            unknown.append(path)
    if len(thumbnails) != 1 or not clean_scenes or unknown:
        return None

    clean_by_key = {}
    for path in clean_scenes:
        key = _scene_key(path)
        if key in clean_by_key:
            return None
        clean_by_key[key] = path

    # Finance ZIP inputs require Clean scenes; never substitute a Full plate.
    keyed_scenes = sorted(clean_by_key.items())

    return {
        'images': [str(path) for _, path in keyed_scenes],
        'thumbnail': str(thumbnails[0]),
        'order_source': 'role-filenames',
    }


_META_NAMES = {
    'title_description', 'title-description', 'titles_descriptions',
    'youtube_metadata', 'metadata', '标题描述', '标题说明', '标题简介',
}
_META_HEADINGS = {
    'longtitle': ('long','title'), 'longvideotitle': ('long','title'),
    'videotitle': ('long','title'), '长视频标题': ('long','title'),
    'longdescription': ('long','description'), 'longvideodescription': ('long','description'),
    'videodescription': ('long','description'), '长视频描述': ('long','description'),
}


def _looks_like_metadata_file(path):
    stem = Path(path).stem.casefold()
    return stem in _META_NAMES or ('title' in stem and 'description' in stem)


def _metadata_heading(line):
    cleaned = re.sub(r'^[\s#>*_-]+', '', line).strip()
    match = re.match(r'^(.*?)(?:\s*[:：]\s*(.*))?$', cleaned)
    if not match:
        return None, ''
    key = re.sub(r'[^a-z0-9\u3400-\u9fff]+', '', (match.group(1) or '').casefold())
    # Recognize Short headings only as ignored section boundaries, so their
    # metadata cannot be appended to the supplied Long description.
    if key in {'shorttitle', 'shortvideotitle', 'shortdescription', 'shortvideodescription', '短视频标题', '短视频描述'}:
        return ('ignored', 'metadata'), (match.group(2) or '')
    return _META_HEADINGS.get(key), (match.group(2) or '')


def parse_metadata_text(text):
    result = {'long': {}}
    current, buffer = None, []

    def flush():
        nonlocal buffer
        if current is not None:
            kind, field = current
            value = '\n'.join(buffer).strip()
            if value and kind == 'long':
                result[kind][field] = value
        buffer = []

    for line in text.splitlines():
        heading, inline = _metadata_heading(line)
        if heading is not None:
            flush()
            current = heading
            buffer = [inline] if inline else []
        elif current is not None:
            buffer.append(line)
    flush()
    return {kind: value for kind, value in result.items() if value}


def _metadata_from_raw(raw, base):
    provided = {}
    for kind, key in (('long','long_metadata'),):
        value = raw.get(key)
        if isinstance(value, dict):
            clean = {field: value[field] for field in ('title','description')
                     if isinstance(value.get(field), str)}
            if clean:
                provided[kind] = clean
    metadata_file = raw.get('metadata_file')
    if isinstance(metadata_file, str) and metadata_file.strip():
        parsed = parse_metadata_text(resolve_file(metadata_file, base).read_text(encoding='utf-8'))
        for kind, value in parsed.items():
            target = provided.setdefault(kind, {})
            for field, content in value.items():
                target.setdefault(field, content)
    return provided


def _scan_inputs(root, input_dir):
    if input_dir:
        folders = [Path(input_dir).expanduser().resolve()]
    elif os.getenv('PIPELINE_INPUT_DIR'):
        folders = [Path(os.environ['PIPELINE_INPUT_DIR']).expanduser().resolve()]
    else:
        folders = [root / name for name in ('inputs','inbox','uploads','attachments')]
    available = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for current, subdirs, files in os.walk(folder):
            depth = len(Path(current).relative_to(folder).parts)
            subdirs[:] = [] if depth >= 2 else sorted(name for name in subdirs if not name.startswith('.'))
            available.extend(Path(current) / name for name in sorted(files) if not name.startswith('.'))
            if len(available) > 500:
                raise Blocked('TOO_MANY_INPUT_FILES', 'Provide a task-specific input directory', searched=[str(x) for x in folders])
    if not input_dir and not os.getenv('PIPELINE_INPUT_DIR'):
        available.extend(path for path in root.iterdir() if path.is_file() and
                         path.suffix.lower() in {'.png','.jpg','.jpeg','.webp','.txt','.md','.json'} and
                         path.name != 'requirements.txt')
    return folders, available


def discover(root, descriptor=None, input_dir=None):
    explicit_descriptor = descriptor is not None
    explicit_input_dir = input_dir is not None
    if explicit_descriptor and explicit_input_dir:
        raise Blocked(
            'INPUT_SOURCE_CONFLICT',
            'Specify either --input-manifest or --input-dir, not both',
        )
    descriptor = (
        Path(descriptor).resolve()
        if explicit_descriptor
        else None if explicit_input_dir
        else root / 'work/input.json'
    )
    if explicit_descriptor and not descriptor.is_file():
        raise Blocked('INPUT_DESCRIPTOR_MISSING', 'Explicit input descriptor does not exist', path=str(descriptor))

    provided_metadata = {}
    cards_path = None
    if descriptor is not None and descriptor.is_file():
        raw = read_json(descriptor)
        if not isinstance(raw, dict):
            raise Blocked('INVALID_INPUT', 'Input descriptor must be a JSON object')
        base = descriptor.parent
        narration = resolve_file(raw.get('narration'), base)
        card_value = raw.get('visual_cards', 'visual_cards.json')
        if not isinstance(card_value, str) or not card_value.strip() or not (base / card_value).is_file():
            raise Blocked('VISUAL_CARDS_REQUIRED', 'Finance input requires visual_cards.json; no visual design fallback')
        cards_path = resolve_file(card_value, base)
        images = raw.get('images', [])
        provided_metadata = _metadata_from_raw(raw, base)
        order, dirs = 'descriptor', [str(base)]
    else:
        folders, available = _scan_inputs(root, input_dir)
        dirs = [str(path) for path in folders]
        candidates = [p for p in available if p.name.casefold() == 'visual_cards.json']
        if len(candidates) != 1:
            raise Blocked('VISUAL_CARDS_REQUIRED', 'Finance input requires exactly one visual_cards.json; no visual design fallback',
                          candidates=[str(p) for p in candidates])
        cards_path = candidates[0].resolve()
        texts = [path for path in available if path.suffix.lower() in {'.txt','.md'}
                 and path.name.lower() != 'readme.md'
                 and not path.stem.casefold().startswith(('short', '短视频'))]
        field_files = {}
        for path in texts:
            key = re.sub(r'[^a-z]', '', path.stem.casefold())
            for field in ('title', 'description'):
                if key in {field, 'long'+field, 'longvideo'+field}:
                    if field in field_files:
                        raise Blocked('METADATA_DISCOVERY', 'Duplicate Long metadata field', field=field)
                    field_files[field] = path
        metadata_files = [path for path in texts if _looks_like_metadata_file(path) or path in field_files.values()]
        narration_files = [path for path in texts if path not in metadata_files]
        if len(narration_files) != 1:
            raise Blocked('NARRATION_DISCOVERY', 'Need exactly one narration file after excluding recognized metadata sidecars',
                          candidates=[str(path) for path in narration_files],
                          metadata=[str(path) for path in metadata_files], searched=dirs)
        combined_files = [p for p in metadata_files if p not in field_files.values()]
        if len(combined_files) > 1 or (combined_files and field_files):
            raise Blocked('METADATA_DISCOVERY', 'Need at most one recognized metadata sidecar',
                          candidates=[str(path) for path in metadata_files])
        narration = narration_files[0].resolve()
        if combined_files:
            provided_metadata = parse_metadata_text(combined_files[0].read_text(encoding='utf-8'))
        elif field_files:
            provided_metadata = {'long': {field: p.read_text(encoding='utf-8').strip() for field, p in field_files.items()}}
        json_meta = [p for p in available if p.name.casefold() in {'metadata.json', 'long_metadata.json'}]
        if json_meta:
            if provided_metadata or len(json_meta) != 1:
                raise Blocked('METADATA_DISCOVERY', 'Ambiguous supplied metadata')
            meta = read_json(json_meta[0])
            if not isinstance(meta, dict):
                raise Blocked('METADATA_DISCOVERY', 'metadata.json must contain an object')
            provided_metadata = {'long': meta['long']} if 'long' in meta else {'long': meta}
        named = _classify_named_assets([path for path in available if path.suffix.lower() in {'.png','.jpg','.jpeg','.webp'}])
        if named is None:
            raise Blocked('INPUT_ROLE_AMBIGUOUS',
                          'Image filenames do not uniquely identify Clean scene backgrounds and thumbnail; use explicit image role filenames or an input descriptor',
                          searched=dirs)
        raw, base = named, root
        images = named['images']
        order = named['order_source']

    if not isinstance(images, list) or not images:
        raise Blocked('SCENE_IMAGES_MISSING', 'No scene images found', searched=dirs)
    scenes = []
    for index, entry in enumerate(images):
        if isinstance(entry, str):
            source_value = entry
        elif isinstance(entry, dict):
            source_value = entry.get('clean_background') or entry.get('path')
        else:
            source_value = None
        if not isinstance(source_value, str) or not source_value.strip():
            raise Blocked('INVALID_INPUT', 'Each image entry must identify one Clean scene background')
        source = resolve_file(source_value, base)
        check_image(source)
        source_sha256 = digest(source)
        scenes.append({
            'id': f'scene-{index+1:03d}',
            'path': str(source), 'sha256': source_sha256,
            'clean_background': str(source), 'clean_sha256': source_sha256,
        })

    thumbnail_value = raw.get('thumbnail')
    if not isinstance(thumbnail_value, str) or not thumbnail_value.strip():
        raise Blocked('THUMBNAIL_REQUIRED', 'One supplied 16:9 YouTube thumbnail is required')
    thumbnail = resolve_file(thumbnail_value, base)
    check_image(thumbnail)

    physical = [scene['path'] for scene in scenes] + [str(thumbnail)]
    if len(physical) != len(set(physical)):
        raise Blocked('DUPLICATE_INPUT', 'Distinct supplied files must not be reused across roles')
    from .visual_cards import load_visual_cards
    load_visual_cards(cards_path, [s['id'] for s in scenes])
    from .visual_assets import hook_body, inspect_hook, is_hook_heading
    narration_text = narration.read_text(encoding='utf-8')
    hook_narration = hook_body(narration_text)
    hook_path = cards_path.parent / 'hook.mp4'
    if descriptor is not None and descriptor.is_file() and raw.get('hook'):
        hook_path = resolve_file(raw['hook'], base)
    if hook_path.is_file() and hook_path.resolve().parent != cards_path.parent.resolve():
        raise Blocked('HOOK_PATH', 'hook.mp4 must be in the same task as visual_cards.json')
    if bool(hook_narration) != hook_path.is_file():
        raise Blocked('HOOK_PAIR', 'HOОK narration and hook.mp4 must both exist or both be absent')
    hook = inspect_hook(hook_path) if hook_narration else None
    headings = [line for line in narration_text.splitlines()
                if is_narration_heading(line) and not re.fullmatch(r'[-*_]{3,}', line.strip())]
    headings = [heading for heading in headings if not is_hook_heading(heading)]
    if headings and len(headings) != len(scenes):
        raise Blocked('NARRATION_SCENE_COUNT', 'Narration headings must match Clean/Visual Scene count')
    if not narration_text.strip():
        raise Blocked('EMPTY_NARRATION', 'Narration is empty')

    result = {
        'narration': str(narration), 'narration_sha256': digest(narration),
        'scenes': scenes,
        'visual_cards': {'path': str(cards_path), 'sha256': digest(cards_path)},
        'thumbnail': {'path': str(thumbnail), 'sha256': digest(thumbnail)},
        'provided_metadata': provided_metadata,
        'order_source': order,
        'discovery_directories': dirs,
    }
    if hook:
        result['hook'] = hook
    if os.getenv('FINANCE_DESKTOP') == '1':
        from .precomputed import load_plan
        stage2, _ = load_plan(result)
        result['stage2_plan'] = {'path':str(stage2),'sha256':digest(stage2)}
    fingerprint = object_digest({key:value for key,value in result.items() if key != 'discovery_directories'})[:20]
    # job_id is the content identity used by current handoffs.
    # run_pipeline.py persists a separate run_id for execution/artifact isolation.
    result['input_fingerprint'] = fingerprint
    result['job_id'] = fingerprint
    return result


