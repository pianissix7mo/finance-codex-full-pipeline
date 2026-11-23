"""Launch built EXE and verify visible homepage via native UI automation, no API calls."""
import json
from pathlib import Path
import subprocess
import time
from pywinauto import Desktop

root=Path(__file__).resolve().parents[1]
exe=root/'dist/FinanceVideoStudio/FinanceVideoStudio.exe'
report=root/'dist/tk-controls.json'
env=__import__('os').environ.copy()
env['FINANCE_GUI_SMOKE_REPORT']=str(report)
process=subprocess.Popen([str(exe)],env=env)
try:
    window=Desktop(backend='uia').window(title_re='Finance Video Studio.*')
    window.wait('visible',timeout=60)
    deadline=time.monotonic()+30
    while not report.exists() and time.monotonic()<deadline:time.sleep(.2)
    tree=json.loads(report.read_text(encoding='utf-8'))
    assert tree['visible']
    assert tree['batch_rows']=={'1':1,'5':5,'100':100}
    assert tree['reject_101']
    assert tree['picker_rows']==5 and tree['drop_rows']==5
    names=tree['controls']
    for required in ('Fish Audio 账号','配音声音','YouTube 频道','视频视觉风格','GPU 加速','视频队列','开始全部制作','紧急停止并清空全部','验证全部 ZIP（免费）','渲染并发'):
        assert any(required in name for name in names), (required,names)
    assert tree['primary_actions']==['开始全部制作','紧急停止并清空全部','验证全部 ZIP（免费）']
    assert not any(name in names for name in ('恢复所选任务','Publish Mode'))
    (root/'dist/windows-smoke.json').write_text(json.dumps({'exe':str(exe),'visible_homepage':True,'controls':names,'batch_rows':tree['batch_rows'],'reject_101':tree['reject_101'],'no_service_calls':True},ensure_ascii=False,indent=2),encoding='utf-8')
    from PIL import ImageGrab
    ImageGrab.grab().save(root/'dist/windows-homepage.png')
finally:
    process.terminate();process.wait(timeout=15)

# Exercise the distributed interpreter, native Node/FFmpeg, Chromium, fonts and QA.
payload=exe.parent/'payload'
env=__import__('os').environ.copy()
env.update(PYTHONPATH=str(payload),PYTHONUTF8='1')
subprocess.run([str(payload/'python/python.exe'),'-B',str(payload/'studio/smoke_render.py')],env=env,cwd=payload,check=True,timeout=1200)
__import__('shutil').copy2(payload/'render-smoke.json',root/'dist/render-smoke.json')
