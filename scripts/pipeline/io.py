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
