"""Actual NVIDIA sampling; requested options never count as GPU usage evidence."""
import os
import shutil
import subprocess
import threading
import time
import psutil


def command(args, timeout=10):
    return subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

def detect():
    cli = shutil.which('nvidia-smi')
    if not cli and os.name == 'nt':
        from pathlib import Path
        path = Path(os.environ.get('WINDIR','C:/Windows'))/'System32'/'nvidia-smi.exe'
        if path.exists(): cli = str(path)
    if not cli: return {'available':False,'reason':'未找到 NVIDIA 驱动 nvidia-smi'}
    try:
        r = command([cli,'--query-gpu=name,driver_version','--format=csv,noheader'])
        return {'available':r.returncode == 0,'adapter':r.stdout.strip(),'cli':cli}
    except (OSError,subprocess.SubprocessError): return {'available':False,'reason':'NVIDIA 驱动检测失败'}

class Monitor:
    def __init__(self):
        self.samples=[]; self.stop_event=threading.Event(); self.gpu=detect()
    def __enter__(self):
        self.start=time.perf_counter(); self.thread=threading.Thread(target=self.collect,daemon=True);self.thread.start();return self
    def collect(self):
        while not self.stop_event.is_set():
            sample={'cpu_percent':psutil.cpu_percent(),'ram_used_bytes':psutil.virtual_memory().used}
            if self.gpu.get('available'):
                try:
                    r=command([self.gpu['cli'],'--query-gpu=utilization.gpu,utilization.encoder,memory.used','--format=csv,noheader,nounits'])
                    if r.returncode == 0:
                        row=r.stdout.splitlines()[0].split(','); sample.update(gpu_percent=float(row[0]),encoder_percent=float(row[1]),vram_mib=float(row[2]))
                except (ValueError,IndexError,OSError,subprocess.SubprocessError): pass
            self.samples.append(sample);self.stop_event.wait(1)
    def __exit__(self,*args):
        self.stop_event.set();self.thread.join(timeout=12)
    def report(self):
        return {'elapsed_seconds':time.perf_counter()-self.start,'gpu':self.gpu,'samples':self.samples,
                'encoder_activity_observed':any(x.get('encoder_percent',0)>0 for x in self.samples),
                'note':'系统级采样；编码器确认仍需要 Remotion 编码日志。'}
