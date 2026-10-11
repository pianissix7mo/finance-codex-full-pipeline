#!/usr/bin/env python3
"""Safely materialize one user ZIP into a task-local input directory.

This is intentionally tiny: the existing discovery code remains the source of truth
for narration/background/thumbnail role detection after extraction.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import re
from pathlib import PureWindowsPath
import zipfile

from pipeline.concurrency import exclusive_file_lock

MAX_FILES = 500
MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def safe_member(info: zipfile.ZipInfo) -> bool:
    name = info.orig_filename
    windows = PureWindowsPath(name)
    parts = (name[:-1] if name.endswith('/') else name).split('/')
    if (name.startswith('/') or '\\' in name or windows.drive
            or re.search(r'[\x00-\x1f<>:"|?*]',name)
            or any(part in ('','.','..') or part != part.rstrip(' .') for part in parts)
            or name.casefold() == '.extracted-ok'
            or any(part.upper().split('.')[0] in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for part in parts)):
        return False
    path = Path(name)
    if path.is_absolute() or '..' in path.parts:
        return False
    mode = (info.external_attr >> 16) & 0o170000
    return mode not in {stat.S_IFLNK, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK}


def validated_members(archive):
    """Preflight all entries, including directories, on both cold and warm reads."""
    entries = archive.infolist()
    files = [item for item in entries if not item.is_dir()]
    if not files or len(files) > MAX_FILES or len(entries) > 2 * MAX_FILES:
        raise ValueError(f'ZIP must contain 1-{MAX_FILES} files and at most {2 * MAX_FILES} total entries')
    if sum(max(0,item.file_size) for item in files) > MAX_UNCOMPRESSED_BYTES:
        raise ValueError('ZIP uncompressed size exceeds 2 GiB safety limit')
    for item in entries:
        if not safe_member(item):
            raise ValueError(f'unsafe ZIP member: {item.filename}')
    names = [item.filename.rstrip('/').casefold() for item in entries]
    if len(names) != len(set(names)):
        raise ValueError('ZIP contains duplicate Windows filenames')
    return files


def extract(source: Path, root: Path) -> Path:
    if source.suffix.lower() != '.zip' or not source.is_file():
        raise ValueError('input must be an existing .zip file')
    source_sha256 = sha256(source)
    identity = source_sha256[:20]
    target = root / 'work' / 'incoming' / identity
    with exclusive_file_lock(target.parent / f'{identity}.lock', wait=True):
        if target.is_symlink() or (hasattr(target,'is_junction') and target.is_junction()):
            raise ValueError('ZIP extraction root cannot be a link or junction')
        marker = target / '.extracted-ok'
        if marker.is_file() and marker.read_text(encoding='utf-8').strip() == source_sha256:
            with zipfile.ZipFile(source) as archive:
                for item in validated_members(archive):
                    path=target/item.filename
                    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(target.resolve()):
                        raise ValueError('Cached ZIP extraction is incomplete; preserve existing tasks and inspect inputs')
                    with archive.open(item) as stream:
                        h=hashlib.sha256()
                        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
                    if sha256(path)!=h.hexdigest():
                        raise ValueError('Cached ZIP source bytes changed; refusing silent replacement')
            return target

        with zipfile.ZipFile(source) as archive:
            validated_members(archive)
            if target.exists():
                shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)
            archive.extractall(target)

        marker.write_text(source_sha256, encoding='utf-8')
        return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip_path')
    parser.add_argument('--root', default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    target = extract(Path(args.zip_path).expanduser().resolve(), Path(args.root).resolve())
    print(target)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

