"""Build-file integrity manifest replaces live production Git checks in desktop mode."""
import hashlib
import json
from pathlib import Path


def inspect_bundle(root):
    root = Path(root)
    path = root/'studio-build.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    if data['branch'] not in (
        'main',
        'feature/multichannel-science-themes-20261010',
        'audit-v2-ui-offline-20261011',
        'feature/math-board-style4-20261023',
    ):
        raise ValueError('Wrong build branch')
    for name, expected in data['files'].items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest() != expected:
            raise ValueError('程序文件完整性检查失败：'+name)
    return data['commit']

