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


