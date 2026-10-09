"""Responsive Tkinter homepage; all service/pipeline work is off the UI thread."""
import copy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import uuid
import webbrowser
from .store import Profiles, Vault
from .schedule import resolve_local
from .engine import Engine, data_directory

class App:
    def __init__(self, root, directory=None, vault=None):
        self.root=root;root.title('Finance Video Studio — 测试版');root.geometry('990x820');root.minsize(800,650)
        self.events=queue.Queue();self.busy=False;self.started=None;self.url='';self.mp4=''
        self.directory=directory or data_directory();self.profiles=Profiles(self.directory,vault or Vault())
        self.engine=Engine(self.directory,self.profiles,self.emit)
        frame=ttk.Frame(root,padding=20);frame.pack(fill='both',expand=True);frame.columnconfigure(1,weight=1)
        ttk.Label(frame,text='Finance Video Studio',font=('Segoe UI',22,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,15))
        self.account=self.selector(frame,1,'Fish Audio Account',self.manage_fish)
        self.voice=self.selector(frame,2,'Fish Voice',self.manage_voice)
        self.channel=self.selector(frame,3,'YouTube Channel',self.manage_youtube)
        self.account.bind('<<ComboboxSelected>>',lambda e:self.refresh_voices())
        self.mode=self.selector(frame,4,'Publish Mode');self.mode['values']=['Unlisted','Schedule Public'];self.mode.set('Unlisted')
        self.mode.bind('<<ComboboxSelected>>',lambda e:self.schedule_state())
        self.date=tk.StringVar(value=(datetime.now()+timedelta(days=1)).strftime('%Y-%m-%d'))
        self.clock=tk.StringVar(value='09:00');self.zone=tk.StringVar(value='America/Toronto');self.fold=tk.StringVar(value='自动检查')
        panel=ttk.Frame(frame);panel.grid(row=5,column=0,columnspan=3,sticky='ew',pady=8)
        self.schedule_widgets=[]
        for label,var,width in [('公开日期 YYYY-MM-DD',self.date,13),('时间 HH:MM',self.clock,8),('时区',self.zone,22)]:
            ttk.Label(panel,text=label).pack(side='left',padx=3)
            entry=ttk.Entry(panel,textvariable=var,width=width);entry.pack(side='left',padx=3);self.schedule_widgets.append(entry)
        self.fold_box=ttk.Combobox(panel,textvariable=self.fold,values=['自动检查','重复时间：第一次','重复时间：第二次'],state='readonly',width=18);self.fold_box.pack(side='left');self.schedule_widgets.append(self.fold_box)
        self.gpu_mode=self.selector(frame,6,'GPU Acceleration');self.gpu_mode['values']=['Auto','GPU Preferred','CPU Only'];self.gpu_mode.set('Auto')
        self.gpu_status=tk.StringVar(value='GPU 检测中…');ttk.Label(frame,textvariable=self.gpu_status).grid(row=7,column=0,columnspan=3,sticky='w')
        ttk.Label(frame,text='ZIP File').grid(row=8,column=0,sticky='w',pady=10)
        self.zip_var=tk.StringVar();self.zip_entry=ttk.Entry(frame,textvariable=self.zip_var);self.zip_entry.grid(row=8,column=1,sticky='ew')
        ttk.Button(frame,text='选择 ZIP',command=self.choose_zip).grid(row=8,column=2,padx=8)
        try:
            from tkinterdnd2 import DND_FILES
            self.zip_entry.drop_target_register(DND_FILES);self.zip_entry.dnd_bind('<<Drop>>',lambda e:self.zip_var.set(root.tk.splitlist(e.data)[0]))
        except (ImportError,AttributeError,tk.TclError): pass
        bar=ttk.Frame(frame);bar.grid(row=9,column=0,columnspan=3,sticky='w',pady=10)
        ttk.Button(bar,text='开始制作',command=self.start).pack(side='left',padx=4)
        ttk.Button(bar,text='仅验证 ZIP（免费）',command=self.validate_zip).pack(side='left',padx=4)
        ttk.Button(bar,text='恢复上次任务',command=self.resume).pack(side='left',padx=4)
        ttk.Button(bar,text='打开本地 MP4',command=self.open_mp4).pack(side='left',padx=4)
        ttk.Button(bar,text='打开 YouTube',command=lambda:webbrowser.open(self.url) if self.url else None).pack(side='left',padx=4)
        self.status=tk.StringVar(value='请选择账号、声音、频道和 ZIP。开始制作将调用 Fish 配音并上传 YouTube。')
        ttk.Label(frame,textvariable=self.status,wraplength=930).grid(row=10,column=0,columnspan=3,sticky='w',pady=8)
        self.elapsed=tk.StringVar(value='运行时间：0 秒');ttk.Label(frame,textvariable=self.elapsed).grid(row=11,column=0,columnspan=3,sticky='w')
        self.progress=ttk.Progressbar(frame,mode='indeterminate');self.progress.grid(row=12,column=0,columnspan=3,sticky='ew',pady=8)
        self.path_label=tk.StringVar();ttk.Label(frame,textvariable=self.path_label,wraplength=930).grid(row=13,column=0,columnspan=3,sticky='w')
        self.logs=tk.Text(frame,height=18,wrap='word',state='disabled');self.logs.grid(row=14,column=0,columnspan=3,sticky='nsew');frame.rowconfigure(14,weight=1)
        self.refresh();self.schedule_state();self.tick();root.protocol('WM_DELETE_WINDOW',self.close)
        self.worker(self.detect_gpu,quiet=True)
    def selector(self,frame,row,label,manage=None):
        ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w',pady=7)
        box=ttk.Combobox(frame,state='readonly');box.grid(row=row,column=1,sticky='ew',padx=8)
        if manage: ttk.Button(frame,text='添加 / 管理',command=manage).grid(row=row,column=2)
        return box
    def emit(self,kind,value): self.events.put((kind,value))
    def detect_gpu(self):
        from .gpu import detect
        data=detect();self.emit('gpu',data.get('adapter') or data.get('reason'))
    def tick(self):
        while True:
            try: kind,value=self.events.get_nowait()
            except queue.Empty: break
            if kind == 'log':
                self.logs.configure(state='normal');self.logs.insert('end',value+'\n');self.logs.see('end');self.logs.configure(state='disabled')
            elif kind == 'status': self.status.set(value)
            elif kind == 'gpu': self.gpu_status.set(value)
            elif kind == 'mp4': self.mp4=value;self.path_label.set('本地 MP4：'+value)
            elif kind == 'url': self.url=value;self.path_label.set(self.path_label.get()+'\nYouTube：'+value)
            elif kind == 'done': self.busy=False;self.progress.stop();self.refresh()
            elif kind == 'error': self.status.set(value);messagebox.showerror('任务未完成',value,parent=self.root)
            elif kind == 'refresh': self.refresh()
        if self.busy and self.started: self.elapsed.set('运行时间：'+str(int(time.monotonic()-self.started))+' 秒')
        self.root.after(150,self.tick)
    def worker(self,fn,quiet=False):
        if self.busy and not quiet: return
        if not quiet: self.busy=True;self.started=time.monotonic();self.progress.start()
        def run():
            try: fn()
            except Exception as exc:
                # Credentials are never echoed; network errors use operation type only.
                self.emit('error',str(exc) if isinstance(exc,ValueError) else '操作失败：'+type(exc).__name__+'；请检查配置或网络。')
            finally:
                if not quiet: self.emit('done',None)
        threading.Thread(target=run,daemon=True).start()
    def selection(self,kind,box):
        items=self.profiles.data[kind];index=box.current()
        if index < 0 or index >= len(items): raise ValueError('请先配置并选择 '+kind)
        return items[index]
    def refresh(self):
        last=self.profiles.data['last']
        for kind,box in [('fish',self.account),('channels',self.channel)]:
            old=box.current();items=self.profiles.data[kind]
            box['values']=[x['name'] if kind=='fish' else x['name']+' | '+x['channel_id']+' | '+x['status'] for x in items]
            if items:
                index=next((i for i,x in enumerate(items) if x['id']==last.get(kind)),min(max(old,0),len(items)-1));box.current(index)
        self.refresh_voices()
        if not self.busy:
            self.gpu_mode.set(last.get('gpu',self.gpu_mode.get()))
    def refresh_voices(self):
        try: account=self.selection('fish',self.account)
        except ValueError: self.voices=[];self.voice['values']=[];self.voice.set('');return
        self.voices=[x for x in self.profiles.data['voices'] if x['account']==account['id']]
        self.voice['values']=[x['name'] for x in self.voices];self.voice.set('')
        if self.voices: self.voice.current(next((i for i,x in enumerate(self.voices) if x['id']==self.profiles.data['last'].get('voice')),0))
    def schedule_state(self):
        state='normal' if self.mode.get()=='Schedule Public' else 'disabled'
        for widget in self.schedule_widgets: widget.configure(state='readonly' if widget==self.fold_box and state=='normal' else state)
    def choose_zip(self):
        path=filedialog.askopenfilename(filetypes=[('Finance ZIP','*.zip')]);
        if path: self.zip_var.set(path)
    def config(self):
        fish=self.selection('fish',self.account);channel=self.selection('channels',self.channel)
        if self.voice.current()<0: raise ValueError('请选择声音。')
        voice=self.voices[self.voice.current()]
        path=Path(self.zip_var.get()).expanduser()
        if not path.is_file() or path.suffix.lower()!='.zip': raise ValueError('请选择完整 Finance ZIP。')
        fold={'自动检查':None,'重复时间：第一次':0,'重复时间：第二次':1}[self.fold.get()]
        target=resolve_local(self.date.get(),self.clock.get(),self.zone.get(),fold=fold) if self.mode.get()=='Schedule Public' else None
        return copy.deepcopy({'fish':fish,'voice':voice,'channel':channel,'zip':str(path.resolve()),'gpu':self.gpu_mode.get(),'publish_at':target,'timezone':self.zone.get(),'local_time':self.date.get()+' '+self.clock.get()})
    def start(self):
        if self.busy:return
        try: config=self.config()
        except ValueError as exc:messagebox.showerror('配置未完成',str(exc));return
        text='现在开始制作并上传到：'+config['channel']['name']+'\nChannel ID：'+config['channel']['channel_id']+'\n声音：'+config['voice']['name']
        text += ('\n上传后保持 Private，将在 '+config['local_time']+'（'+config['timezone']+'）自动公开。' if config['publish_at'] else '\n上传后保持 Unlisted。')
        text+='\n本次制作将使用所选 Fish API 账号产生配音费用。'
        if not messagebox.askokcancel('确认本次制作',text):return
        self.profiles.data['last']={'fish':config['fish']['id'],'channels':config['channel']['id'],'voice':config['voice']['id'],'gpu':config['gpu']};self.profiles.save()
        self.worker(lambda:self.engine.run(config))
    def validate_zip(self):
        path=self.zip_var.get()
        if not Path(path).is_file():messagebox.showerror('缺少 ZIP','请选择 ZIP。');return
        def run():
            from .engine import prepare_runtime,python_executable
            import subprocess
            root=prepare_runtime(self.directory);env=os.environ.copy();env.update(FINANCE_DESKTOP='1',PYTHONPATH=str(root),PYTHONUTF8='1')
            result=subprocess.run([python_executable(),'-B',str(root/'studio/validate_zip.py'),path,'--root',str(root)],env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            if result.returncode:raise ValueError(result.stdout)
            self.emit('status','ZIP、Stage 2、原稿及 Manifest 验证通过；未调用 Fish 或 YouTube。')
        self.worker(run)
    def resume(self):
        if self.busy:return
        path=self.engine.newest()
        if not path:messagebox.showinfo('恢复','没有已保存任务。');return
        self.worker(lambda:self.engine.run(resume=path))
    def open_mp4(self):
        if self.mp4 and Path(self.mp4).exists():os.startfile(self.mp4)
        else:os.startfile(str(Path.home()/'Videos'))
    def manager(self,title,kind):
        win=tk.Toplevel(self.root);win.title(title);win.geometry('760x450')
        box=tk.Listbox(win);box.pack(fill='both',expand=True,padx=12,pady=12)
        def refill():
            box.delete(0,'end')
            for x in self.profiles.data[kind]:box.insert('end',x['name'])
            self.refresh()
        def chosen():
            indexes=box.curselection()
            return self.profiles.data[kind][indexes[0]] if indexes else None
        bar=ttk.Frame(win);bar.pack(pady=8)
        return win,bar,chosen,refill
    def manage_fish(self):
        win,bar,chosen,refill=self.manager('Fish API 账号管理','fish')
        def edit(existing=None):
            name=simpledialog.askstring('账号名称','自定义账号名称',initialvalue=existing['name'] if existing else '',parent=win)
            if not name:return
            key=simpledialog.askstring('API Key','输入 API Key（掩码显示）',show='*',parent=win)
            if not key:return
            self.profiles.fish(name,key,existing['id'] if existing else None);refill()
        def test():
            record=chosen()
            if record:
                from .accounts import test_fish
                self.worker(lambda:self.emit('status',test_fish(self.profiles.vault.get(record['secret']))))
        ttk.Button(bar,text='添加',command=edit).pack(side='left',padx=4)
        ttk.Button(bar,text='修改名称 / Key',command=lambda:edit(chosen()) if chosen() else None).pack(side='left',padx=4)
        ttk.Button(bar,text='测试连接（不合成）',command=test).pack(side='left',padx=4)
        ttk.Button(bar,text='删除',command=lambda:self.remove('fish',chosen(),refill)).pack(side='left',padx=4)
        refill()
    def manage_voice(self):
        win,bar,chosen,refill=self.manager('声音管理','voices')
        def edit(existing=None):
            try:account=self.selection('fish',self.account)
            except ValueError as exc:messagebox.showerror('账号',str(exc));return
            name=simpledialog.askstring('声音名称','声音名称',initialvalue=existing['name'] if existing else '',parent=win)
            if not name:return
            ref=simpledialog.askstring('Reference ID','Fish Audio Reference ID',initialvalue=existing['reference'] if existing else '',parent=win)
            if not ref:return
            record={'id':existing['id'] if existing else uuid.uuid4().hex,'name':name,'reference':ref.strip(),'account':existing['account'] if existing else account['id']}
            self.profiles.data['voices']=[x for x in self.profiles.data['voices'] if x['id']!=record['id']]+[record];self.profiles.save();refill()
        ttk.Button(bar,text='添加到首页所选账号',command=edit).pack(side='left',padx=4)
        ttk.Button(bar,text='修改',command=lambda:edit(chosen()) if chosen() else None).pack(side='left',padx=4)
        ttk.Button(bar,text='删除',command=lambda:self.remove('voices',chosen(),refill)).pack(side='left',padx=4);refill()
    def remove(self,kind,record,refill):
        if record and messagebox.askokcancel('删除配置','删除此配置？已开始任务仍使用冻结配置。'):
            self.profiles.delete(kind,record['id']);refill()
    def manage_youtube(self):
        win,bar,chosen,refill=self.manager('YouTube OAuth 频道管理','channels')
        def import_token(replace=False):
            record=chosen() if replace else None
            path=filedialog.askopenfilename(title='选择 authorized-user OAuth JSON',filetypes=[('OAuth JSON','*.json')],parent=win)
            if not path:return
            def run():
                from .accounts import verify_channel
                token=json.loads(Path(path).read_text(encoding='utf-8-sig'))
                cid,name,token=verify_channel(token,record['channel_id'] if record else None)
                self.profiles.channel(name,cid,token,record['id'] if record else None);self.emit('refresh',None);self.emit('status','已连接真实频道：'+name+' / '+cid)
            self.worker(run)
        def connect_google():
            path=filedialog.askopenfilename(title='选择 Google Desktop OAuth Client JSON',filetypes=[('OAuth Client JSON','*.json')],parent=win)
            if not path:return
            def run():
                from .accounts import connect
                cid,name,token=connect(path);self.profiles.channel(name,cid,token);self.emit('refresh',None);self.emit('status','已授权频道：'+name+' / '+cid)
            self.worker(run)
        def check():
            record=chosen()
            if not record:return
            def run():
                from .accounts import verify_channel
                cid,name,_=verify_channel(json.loads(self.profiles.vault.get(record['secret'])),record['channel_id']);self.emit('status','授权有效：'+name+' / '+cid)
            self.worker(run)
        for label,cmd in [('导入已有 OAuth',import_token),('连接 Google',connect_google),('检查授权',check),('更换凭据',lambda:import_token(True)),('断开连接',lambda:self.remove('channels',chosen(),refill))]:
            ttk.Button(bar,text=label,command=cmd).pack(side='left',padx=3)
        ttk.Label(win,text='Google 连接需要 Desktop OAuth Client JSON。导入凭据需 upload + readonly 权限。\n频道由 channels.list(mine=true) 验证；不会根据邮箱猜测。').pack(pady=10);refill()
    def close(self):
        if self.busy and not messagebox.askokcancel('退出','后台任务可能继续运行。重新打开后可恢复同一任务。是否退出界面？'):return
        self.root.destroy()

def main():
    from tkinterdnd2 import TkinterDnD
    root=TkinterDnD.Tk()
    try:App(root)
    except Exception as exc:messagebox.showerror('启动失败','启动失败：'+type(exc).__name__+'。请重新解压完整程序文件夹。');root.destroy();raise
    else:
        # Tk's themed widgets do not expose label text through Windows UIA.
        # CI inspects the real initialized Tk tree, while independently checking
        # the EXE's visible native window and recording a screenshot.
        smoke_path=__import__('os').environ.get('FINANCE_GUI_SMOKE_REPORT')
        if smoke_path:
            def snapshot():
                controls=[]
                def visit(widget):
                    if 'text' in widget.keys():controls.append(str(widget.cget('text')))
                    for child in widget.winfo_children():visit(child)
                visit(root)
                Path(smoke_path).write_text(json.dumps({'controls':controls,'visible':bool(root.winfo_viewable())},ensure_ascii=False),encoding='utf-8')
            root.after(500,snapshot)
        root.mainloop()
