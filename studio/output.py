import os
from pathlib import Path
import re
import shutil
from pipeline.io import digest, read_json, write_json, Blocked


def safe_title(title):
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip().rstrip('. ')
    if title.upper().split('.')[0] in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:
        title = '_'+title
    return title or 'Finance Video'


def retain_mp4(ctx, expected_media_sha256=None):
    """Save a verified local copy, optionally alongside immutable-source upload.

    The input was SHA256-verified before the two readers started. Hash the
    destination while streaming bytes instead of rereading a large MP4.
    """
    import hashlib
    import time

    started = time.monotonic()
    video = ctx['job']/'final.mp4'
    qa = read_json(ctx['job']/'audio-validation.json')
    expected = qa.get('sha256')
    if qa.get('ok') is not True or not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
        raise Blocked('MP4_IDENTITY', '最终 MP4 QA 回执无效')
    if expected_media_sha256 is None:
        # Direct standalone use still verifies the authoritative source.
        if digest(video) != expected:
            raise Blocked('MP4_IDENTITY', '本地 MP4 必须对应最终 QA')
    elif expected_media_sha256 != expected:
        raise Blocked('MP4_IDENTITY', '上传前校验的 MP4 与最终 QA 不一致')
    source = Path(ctx['input']['narration']).read_text(encoding='utf-8')
    title = next((re.sub(r'^#+\\s*','',line.strip()) for line in source.splitlines() if line.strip()), 'Finance Video')
    base = check_output_root(video.stat().st_size)
    destination = base/safe_title(title)/ctx['run_id']
    destination.mkdir(parents=True,exist_ok=True)
    output = destination/(safe_title(title)+'.mp4')
    if not output.exists() or digest(output) != expected:
        temp = output.with_suffix('.mp4.tmp')
        hasher = hashlib.sha256()
        try:
            with video.open('rb') as src, temp.open('wb') as dst:
                while chunk := src.read(4*1024*1024):
                    dst.write(chunk)
                    hasher.update(chunk)
            if hasher.hexdigest() != expected:
                raise Blocked('MP4_COPY', '本地 MP4 复制校验失败')
            os.replace(temp,output)
        finally:
            temp.unlink(missing_ok=True)
    write_json(ctx['root']/'work'/'retained'/(ctx['run_id']+'.json'), {'run_id':ctx['run_id'],'path':str(output),'sha256':expected})
    print('LOCAL_MP4_SAVED '+str(output),flush=True)
    print('LOCAL_SAVE_SECONDS '+str(round(time.monotonic()-started,3)),flush=True)
    return output


def check_output_root(required_bytes=0):
    base = Path(r'E:\FinanceVideo')
    if os.name != 'nt' or not Path('E:/').is_dir():
        raise Blocked('OUTPUT_DRIVE_UNAVAILABLE', 'E 盘不可用；请连接 E 盘后恢复同一任务。')
    try:
        base.mkdir(parents=True, exist_ok=True)
        import tempfile
        with tempfile.TemporaryFile(dir=base): pass
        if shutil.disk_usage(base).free < required_bytes + 512*1024*1024:
            raise Blocked('OUTPUT_DISK_FULL', 'E 盘空间不足；请释放空间后恢复任务。')
    except OSError as exc:
        raise Blocked('OUTPUT_NOT_WRITABLE', 'E:\\FinanceVideo 无法写入。') from exc
    return base


def purge_local_mp4(directory, queue, progress=None):
    """Remove only finished local .mp4 copies under E:\\FinanceVideo, when idle.

    Never remove source ZIPs, narration, credentials, uploaded videos, other file
    formats or directories containing other user files. Refuse reparse points so
    a linked directory cannot redirect deletion outside this output folder.
    """
    from pipeline.concurrency import exclusive_file_lock

    directory = Path(directory)
    base = Path(r'E:\FinanceVideo')
    def redirected(path):
        return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())

    try:
        with exclusive_file_lock(directory / 'locks' / 'v2-production.lock', wait=False):
            with queue.lock:
                if any(task['status'] in ('running','processing') for task in queue.tasks):
                    raise ValueError('有任务正在制作或上传，禁止删除本地 MP4。')
                if not base.exists():
                    return {'deleted': 0, 'bytes': 0}
                if redirected(base) or not base.is_dir():
                    raise ValueError('E:\\FinanceVideo 不是安全的普通目录，操作取消。')
                # Scan before deleting anything. os.walk must never follow links.
                matches = []
                visited = []
                for parent, folders, files in os.walk(base, topdown=True, followlinks=False):
                    here = Path(parent)
                    visited.append(here)
                    for name in folders:
                        if redirected(here / name):
                            raise ValueError('输出目录含有链接或联接点，取消删除：' + name)
                    for name in files:
                        file = here / name
                        if redirected(file):
                            raise ValueError('输出目录含有链接文件，取消删除：' + name)
                        if file.suffix.lower() == '.mp4':
                            matches.append(file)
                count = total = 0
                for file in matches:
                    size = file.stat().st_size
                    file.unlink()
                    count += 1
                    total += size
                    if progress and count % 10 == 0:
                        progress(f'已删除 {count} 个本地 MP4…')
                # Remove empty title/run folders only; never delete other files.
                for folder in reversed(visited):
                    if folder == base:
                        continue
                    try:
                        folder.rmdir()
                    except OSError:
                        pass
                return {'deleted': count, 'bytes': total}
    except BlockingIOError as exc:
        raise ValueError('仍有其他制作进程，必须完全停止后才能删除本地 MP4。') from exc
