"""Explicit cleanup for V2's temporary build and task data, never source ZIP or MP4."""
import shutil
import uuid
from pathlib import Path

from pipeline.concurrency import exclusive_file_lock


def clean_all_cache(directory, queue, progress=None, *, reset_completed=False):
    """Discard all cached runtimes/unfinished job checkpoints, reset unfinished queue items.

    Normal cleanup preserves completed records and YouTube links. Emergency cleanup
    may reset completed records too (reset_completed=True), ensuring every ZIP is
    rerun from a fresh task ID without stale checkpoints or publish schedules.
    Source ZIPs, account credentials, uploaded videos and E-drive MP4s are untouched.
    """
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError('软件数据根目录不能是符号链接。')
    try:
        with exclusive_file_lock(directory / 'locks' / 'v2-production.lock', wait=False):
            with queue.lock:
                if any(t['status'] == 'running' for t in queue.tasks):
                    raise ValueError('有正在执行的任务，请先完全停止制作再清理。')
                for name in ('runtime', 'tasks'):
                    target = directory / name
                    if target.is_symlink():
                        raise ValueError('缓存目录不能是符号链接：' + name)
                    if target.exists():
                        if not target.is_dir():
                            raise ValueError('缓存路径不是目录：' + name)
                        if progress:
                            progress('正在删除 ' + name + ' 目录中的缓存…')
                        shutil.rmtree(target)
                preserved = reset = 0
                for task in queue.tasks:
                    if task['status'] == 'completed' and not reset_completed:
                        preserved += 1
                    else:
                        old_zip, old_title = task['zip'], task['title']
                        task.clear()
                        task.update({
                            'id': uuid.uuid4().hex,
                            'zip': old_zip,
                            'title': old_title,
                            'status': 'queued',
                            'stage': '等待验证（缓存清理后请重新预约公开）',
                            'elapsed': 0,
                            'url': '',
                        })
                        reset += 1
                queue.save()
                return {'reset': reset, 'completed': preserved}
    except BlockingIOError as exc:
        raise ValueError('检测到仍在运行的制作进程，清理已取消。') from exc
