"""Safe one-click emergency cleanup: delete cached work and empty the task queue."""

import shutil
from pathlib import Path

from pipeline.concurrency import exclusive_file_lock


def clean_all_cache(directory, queue, progress=None):
    """Clear local runtimes, checkpoints and all queue records only after work stops.

    Source ZIPs, credentials, previously uploaded YouTube videos and E-drive
    MP4s are never touched. Require the production lock so no active controller
    is using the directories when they are removed.
    """
    directory = Path(directory)
    def redirected(path):
        return path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction())
    if redirected(directory):
        raise ValueError('软件数据根目录不能是符号链接或联接点。')
    try:
        with exclusive_file_lock(directory / 'locks' / 'v2-production.lock', wait=False), \
             exclusive_file_lock(directory / 'locks' / 'v2-processing.lock', wait=False):
            with queue.lock:
                if any(task['status'] == 'running' for task in queue.tasks):
                    raise ValueError('有正在执行的任务，请先完全停止制作再清理。')
                targets=[directory/name for name in ('runtime','tasks')]
                # Check BOTH roots before deleting either one.
                for target in targets:
                    if redirected(target):
                        raise ValueError('缓存目录不能是符号链接或联接点：' + target.name)
                    if target.exists() and not target.is_dir():
                        raise ValueError('缓存路径不是目录：' + target.name)
                for target in targets:
                    if target.exists():
                        if progress:
                            progress('正在删除 ' + target.name + ' 目录中的缓存…')
                        shutil.rmtree(target)
                cleared = len(queue.tasks)
                queue.tasks.clear()
                queue.save()
                return {'cleared': cleared}
    except BlockingIOError as exc:
        raise ValueError('检测到仍在运行的制作进程，清理已取消。') from exc
