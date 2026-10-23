"""Windows-only portable build. Bundle interpreter, Node, fonts, Chromium and FFmpeg."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

root=Path(__file__).resolve().parents[1]
if os.name != 'nt': raise SystemExit('Build requires native Windows x64')
commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
branch=subprocess.check_output(['git','branch','--show-current'],text=True).strip()
# Permit the isolated audit and science-theme preview builds; keep other non-main builds blocked.
if branch not in ('main','feature/multichannel-science-themes-20261010','audit-v2-ui-offline-20261011', 'feature/math-board-style4-20261023'):
    raise SystemExit('Build branch is not permitted')
subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onedir','--windowed','--paths',str(root/'scripts'),'--name','FinanceVideoStudio','--collect-all','tkinterdnd2','--collect-all','keyring','--hidden-import','keyring.backends.Windows','FinanceVideoStudio.py'],cwd=root,check=True)
output=root/'dist/FinanceVideoStudio';payload=output/'payload';payload.mkdir()
for name in ('scripts','studio','src','node_modules'):
    shutil.copytree(root/name,payload/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
for name in ('package.json','package-lock.json','requirements.txt','tsconfig.json'):
    shutil.copy2(root/name,payload/name)
# Include Python's full native runtime + installed runtime dependencies. No user setup.
shutil.copytree(Path(sys.executable).parent,payload/'python',ignore=shutil.ignore_patterns('__pycache__','*.pyc','pip_cache'))
shutil.copytree(Path(shutil.which('node')).parent,payload/'node')
ffmpeg=Path(shutil.which('ffmpeg'));ffprobe=Path(shutil.which('ffprobe'))
choco=Path(os.environ.get('ChocolateyInstall','C:/ProgramData/chocolatey'))
actual=list((choco/'lib/ffmpeg').rglob('ffmpeg.exe'))
if actual:
    ffmpeg=actual[0];ffprobe=ffmpeg.with_name('ffprobe.exe')
(payload/'ffmpeg').mkdir()
for executable in (ffmpeg,ffprobe):shutil.copy2(executable,payload/'ffmpeg'/executable.name)
files={}
for folder in ('scripts','studio','src'):
    for file in (payload/folder).rglob('*'):
        if file.is_file():files[file.relative_to(payload).as_posix()]=hashlib.sha256(file.read_bytes()).hexdigest()
for name in ('package.json','requirements.txt','tsconfig.json'):
    files[name]=hashlib.sha256((payload/name).read_bytes()).hexdigest()
(payload/'studio-build.json').write_text(json.dumps({'branch':branch,'commit':commit,'files':files},indent=2),encoding='utf-8')
shutil.copy2(root/'docs/使用说明.md',output/'使用说明.txt')
print('Portable Windows EXE:',output/'FinanceVideoStudio.exe')

