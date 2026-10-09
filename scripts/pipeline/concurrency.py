"""Process-level concurrency controls for Finance production.

Different run_ids may execute concurrently. Only explicitly scarce resources are
coordinated: Fish across jobs, four shared Remotion CPU credits, and dependency
repair. Each render permanently owns two credits, so at most two renders run at once.
"""
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    from . import windows_lock as fcntl
import os
import subprocess
import tempfile
from pathlib import Path
import time

RENDER_CPU_CREDITS = 4
RENDER_CREDITS_PER_JOB = 2
RENDER_CONCURRENCY = 2
_LOCK_POLL_SECONDS = 0.25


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



def _try_acquire_render_credits(lock_dir: Path, count: int):
    acquired = []
    for index in range(RENDER_CPU_CREDITS):
        path = lock_dir / f'render-{index}.lock'
        handle = path.open('a+')
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            continue
        acquired.append((index, path, handle))
        if len(acquired) == count:
            return acquired
    for _, _, handle in acquired:
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            handle.close()
    return None


@contextmanager
def render_slot(root: Path, *, on_wait=None, poll_seconds: float = _LOCK_POLL_SECONDS):
    """Acquire exactly two of four shared Remotion CPU credits atomically.

    Two renders may run concurrently at --concurrency=2. A third or later render
    waits until any running render releases its two credits.
    """
    lock_dir = _lock_dir(root)
    notified = False
    waited = False
    while True:
        with exclusive_file_lock(lock_dir / 'render-scheduler.lock', wait=True):
            acquired = _try_acquire_render_credits(lock_dir, RENDER_CREDITS_PER_JOB)
        if acquired is not None:
            indices = [index for index, _, _ in acquired]
            try:
                yield {
                    'path': acquired[0][1],
                    'slot': indices[0],
                    'slots': indices,
                    'credits': RENDER_CREDITS_PER_JOB,
                    'concurrency': RENDER_CONCURRENCY,
                    'waited': waited,
                }
            finally:
                for _, _, handle in acquired:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_UN)
                    finally:
                        handle.close()
            return
        waited = True
        if not notified and on_wait is not None:
            notified = True
            on_wait()
        time.sleep(poll_seconds)

@contextmanager
def dependency_install_lock(root: Path, *, on_wait=None):
    """Serialize only the rare shared node_modules repair path."""
    with exclusive_file_lock(_lock_dir(root) / 'dependency-install.lock', wait=True, on_wait=on_wait) as lease:
        yield lease

