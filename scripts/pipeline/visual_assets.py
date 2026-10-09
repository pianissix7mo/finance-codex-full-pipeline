"""Task-local Finance Hook validation."""
import json
import math
import re
import subprocess

HOOK = re.compile(r'^\s*[【\[]\s*HOOK\s*(?:[｜|:：\-–—]\s*[^】\]\r\n]+)?[】\]]\s*$', re.I)
SEPARATOR = re.compile(r'^\s*[-*_]{3,}\s*$')


def is_hook_heading(line):
    return bool(HOOK.fullmatch(str(line).strip()))


def hook_body(narration):
    """Extract the untouched Hook speech between its label and Slide 1."""
    from .io import Blocked, is_narration_heading
    lines = narration.splitlines()
    markers = [i for i, line in enumerate(lines) if is_hook_heading(line)]
    if not markers:
        return None
    if len(markers) != 1:
        raise Blocked('HOOK_DUPLICATE', 'Only one standalone HOOK label is permitted')
    first = next((i for i, line in enumerate(lines) if line.strip() and not SEPARATOR.fullmatch(line)), None)
    if any(is_narration_heading(line) and not SEPARATOR.fullmatch(line) for line in lines[:markers[0]]):
        raise Blocked('HOOK_ORDER', 'HOOK must precede all normal Slide narration')
    first = markers[0]
    end = next((i for i in range(first + 1, len(lines))
                if is_narration_heading(lines[i]) and not is_hook_heading(lines[i])
                and not SEPARATOR.fullmatch(lines[i])), None)
    if end is None:
        raise Blocked('HOOK_SLIDE', 'Hook requires a following numbered Slide')
    body = lines[first + 1:end]
    if any(is_narration_heading(line) and not SEPARATOR.fullmatch(line) for line in body):
        raise Blocked('HOOK_BODY', 'Hook body may contain only original narration')
    spoken = '\n'.join(line for line in body if not SEPARATOR.fullmatch(line)).strip()
    if not spoken:
        raise Blocked('HOOK_EMPTY', 'Hook has no narration')
    return spoken


def inspect_hook(path):
    """Probe and decode every video frame; do not create synthetic extensions."""
    from .io import Blocked, digest
    if not path.is_file() or path.is_symlink() or path.suffix.lower() != '.mp4':
        raise Blocked('HOOK_FORMAT', 'Hook video must be a task-local MP4')
    try:
        output = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
            check=True, capture_output=True, text=True, timeout=120)
        probe = json.loads(output.stdout)
        streams = [stream for stream in probe.get('streams', []) if stream.get('codec_type') == 'video']
        if len(streams) != 1 or (streams[0].get('width'), streams[0].get('height')) != (1920, 1080):
            raise Blocked('HOOK_FORMAT', 'Hook requires exactly one 1920x1080 video stream')
        lengths = [float(x) for x in (streams[0].get('duration'),
                   probe.get('format', {}).get('duration')) if x is not None]
        if not lengths or any(not math.isfinite(x) or x <= 0 for x in lengths):
            raise Blocked('HOOK_DURATION', 'Hook duration must be finite and positive')
        subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', str(path), '-map',
                        '0:v:0', '-an', '-f', 'null', '-'],
                       check=True, capture_output=True, text=True, timeout=600)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Blocked('HOOK_DECODE', 'Hook file is not fully decodable', detail=str(exc)) from exc
    return {'path':str(path.resolve()), 'sha256':digest(path), 'duration':min(lengths)}
