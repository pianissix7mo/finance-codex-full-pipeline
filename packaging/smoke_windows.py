"""Launch built EXE and verify visible homepage via native UI automation, no API calls."""
import json
from pathlib import Path
import subprocess
import time
from pywinauto import Desktop

root=Path(__file__).resolve().parents[1]
exe=root/'dist/FinanceVideoStudio/FinanceVideoStudio.exe'
process=subprocess.Popen([str(exe)])
try:
    window=Desktop(backend='uia').window(title_re='Finance Video Studio.*')
    window.wait('visible',timeout=60)
    names=[x.window_text() for x in window.descendants()]
    for required in ('Fish Audio Account','Fish Voice','YouTube Channel','Publish Mode','GPU Acceleration','ZIP File','开始制作','恢复上次任务'):
        assert any(required in name for name in names), (required,names)
    (root/'dist/windows-smoke.json').write_text(json.dumps({'exe':str(exe),'visible_homepage':True,'controls':names,'no_service_calls':True},ensure_ascii=False,indent=2),encoding='utf-8')
finally:
    process.terminate();process.wait(timeout=15)

# Exercise the distributed interpreter, native Node/FFmpeg, Chromium, fonts and QA.
payload=exe.parent/'payload'
env=__import__('os').environ.copy()
env.update(PYTHONPATH=str(payload),PYTHONUTF8='1')
subprocess.run([str(payload/'python/python.exe'),'-B',str(payload/'studio/smoke_render.py')],env=env,cwd=payload,check=True,timeout=600)
__import__('shutil').copy2(payload/'render-smoke.json',root/'dist/render-smoke.json')
