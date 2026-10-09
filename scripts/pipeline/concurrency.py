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
import time

RENDER_CONCURRENCY = 8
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



@contextmanager
def dependency_install_lock(root: Path, *, on_wait=None):
    """Serialize only the rare shared node_modules repair path."""
    with exclusive_file_lock(_lock_dir(root) / 'dependency-install.lock', wait=True, on_wait=on_wait) as lease:
        yield lease

