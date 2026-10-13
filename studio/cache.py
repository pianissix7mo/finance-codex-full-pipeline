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


def reset_task_cache_for_retry(directory, task_id, config):
    """Reset ONE failed V2 video's generated work before its only full retry.

    Call only after the child controller has exited. Never delete shared ZIP
    extraction, another run's cache, saved E-drive MP4s or remote videos.
    Refuse to discard evidence of any potentially paid/ambiguous external call.
    """
    import json
    import re

    directory = Path(directory)
    run_id = 'desktop-' + task_id
    if not re.fullmatch(r'[0-9a-f]{32}', task_id) or config.get('run_id') != run_id:
        raise ValueError('任务身份不匹配，禁止清理重做。')
    if not config.get('runtime'):
        raise ValueError('没有冻结运行环境，禁止自动清理。')
    root = Path(config['runtime'])
    runtime_base = directory / 'runtime'
    if root.resolve().parent != runtime_base.resolve():
        raise ValueError('任务运行环境不在软件管理目录内。')

    job = root / 'work' / 'jobs' / run_id
    public = root / 'public' / 'jobs' / run_id
    upload_events = root / 'work' / 'upload_events' / run_id
    retained = root / 'work' / 'retained' / (run_id + '.json')
    state_path = job / 'pipeline_state.json'
    if config.get('state') and Path(config['state']).resolve() != state_path.resolve():
        raise ValueError('任务检查点路径不匹配，禁止清理重做。')

    def redirected(path):
        return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())

    # Validate every ancestor before removing anything; never follow junctions.
    for path in (directory, runtime_base, root, root/'work', root/'work'/'jobs',
                 root/'public', root/'public'/'jobs', root/'work'/'upload_events',
                 root/'work'/'retained', job, public, upload_events, retained):
        if redirected(path):
            raise ValueError('发现重定向缓存路径，禁止自动清理。')
    if any(path.exists() and not path.is_dir() for path in (job, public, upload_events)):
        raise ValueError('任务缓存路径类型异常，禁止清理。')

    # Once Stage 11 might have started, a remote video could already exist.
    # The user must reconcile it rather than allowing a second videos.insert.
    if any(path.exists() for path in (
        job/'stage_11.external-attempt.json', job/'long-upload.json',
        job/'long-upload.raw.json', upload_events, retained,
    )):
        raise ValueError('YouTube 上传可能已开始，须先对账，不能自动从头重传。')
    if job.exists():
        if any((job/'tts').rglob('*.pending')):
            raise ValueError('Fish Audio 请求结果不确定，须保留缓存对账。')
        if state_path.is_file():
            try:
                state = json.loads(state_path.read_text(encoding='utf-8'))
                if state.get('run_id') != run_id or not isinstance(state.get('stages'), dict):
                    raise ValueError('任务检查点身份异常。')
                if '11' in state['stages'] or state.get('completed') or state.get('processing_pending'):
                    raise ValueError('任务可能已上传，禁止自动从头重做。')
                if state['stages'].get('4', {}).get('status') == 'running':
                    raise ValueError('Fish Audio 是否完成无法确认，须保留缓存对账。')
            except (OSError, json.JSONDecodeError, TypeError) as exc:
                raise ValueError('任务检查点损坏，禁止删除待对账资料。') from exc
        elif any(job.iterdir()):
            raise ValueError('已有任务缓存却缺少检查点，禁止自动删除。')

    # Delete only the generated directories of this exact run ID.
    for target in (job, public):
        if target.exists():
            shutil.rmtree(target)
    return True
