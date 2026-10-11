"""Responsive Tkinter homepage; all service/pipeline work is off the UI thread."""
import copy
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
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
from .store import Profiles, Vault
from .schedule import resolve_local, evenly_spaced_publish_times
from .engine import Engine, data_directory

class App:
    def __init__(self, root, directory=None, vault=None):
        self.root=root;root.title('Finance Video Studio V2');root.geometry(f'{min(1120,root.winfo_screenwidth()-40)}x{min(950,root.winfo_screenheight()-80)}');root.minsize(900,650)
        self.events=queue.Queue();self.busy=False;self.started=None;self.emergency_cleanup_pending=False
        self.directory=directory or data_directory();self.profiles=Profiles(self.directory,vault or Vault())
        self.engine=Engine(self.directory,self.profiles,self.emit)
        from .task_queue import TaskQueue
        from pipeline.concurrency import exclusive_file_lock
        self.instance_lock=exclusive_file_lock(Path(self.directory)/'locks/v2-gui.lock',wait=False)
        try:self.instance_lock.__enter__()
        except BlockingIOError:raise ValueError('V2 软件已经打开，请使用原窗口。')
        self.task_queue=TaskQueue(self.directory);self.stop_event=threading.Event()
        frame=ttk.Frame(root,padding=12);frame.pack(fill='both',expand=True);frame.columnconfigure(1,weight=1)
        ttk.Label(frame,text='Finance Video Studio',font=('Segoe UI',22,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,15))
        self.account=self.selector(frame,1,'Fish Audio Account',self.manage_fish)
        self.voice=self.selector(frame,2,'Fish Voice',self.manage_voice)
        self.channel=self.selector(frame,3,'YouTube Channel',self.manage_youtube)
        self.account.bind('<<ComboboxSelected>>',lambda e:self.refresh_voices())
        self.mode=self.selector(frame,4,'Publish Mode');self.mode['values']=['Unlisted','Schedule Public'];self.mode.set('Unlisted')
        self.mode.bind('<<ComboboxSelected>>',lambda e:self.schedule_state())
        # Named card skins: keep stable internal style IDs for saved jobs and future expansion.
        style_row=ttk.Frame(frame);style_row.grid(row=4,column=2,sticky='e',padx=6)
        ttk.Label(style_row,text='视觉风格').pack(side='left',padx=(0,4))
        self.visual_theme=ttk.Combobox(style_row,state='readonly',width=9,values=['科技感','写实感'])
        self.visual_theme.pack(side='left')
        self.visual_theme.set('写实感' if self.profiles.data['last'].get('visual_theme')=='style2' else '科技感')
        self.date=tk.StringVar(value=(datetime.now()+timedelta(days=1)).strftime('%Y-%m-%d'))
        self.clock=tk.StringVar(value='09:00');self.zone=tk.StringVar(value='America/Toronto');self.fold=tk.StringVar(value='自动检查')
        panel=ttk.Frame(frame);panel.grid(row=5,column=0,columnspan=3,sticky='ew',pady=8)
        self.schedule_widgets=[]
        for label,var,width in [('公开日期 YYYY-MM-DD',self.date,13),('时间 HH:MM',self.clock,8),('时区',self.zone,22)]:
            ttk.Label(panel,text=label).pack(side='left',padx=3)
            entry=ttk.Entry(panel,textvariable=var,width=width);entry.pack(side='left',padx=3);self.schedule_widgets.append(entry)
        self.fold_box=ttk.Combobox(panel,textvariable=self.fold,values=['自动检查','重复时间：第一次','重复时间：第二次'],state='readonly',width=18);self.fold_box.pack(side='left');self.schedule_widgets.append(self.fold_box)
        self.bulk_start=tk.StringVar(value='1')
        self.bulk_end=tk.StringVar(value='30')
        self.bulk_count=tk.StringVar(value='0')
        bulk=ttk.Frame(frame);bulk.grid(row=6,column=0,columnspan=3,sticky='w',pady=(0,8))
        for caption,var,readonly in [('从几小时后',self.bulk_start,False),('到几小时后',self.bulk_end,False),('ZIP 数量（自动）',self.bulk_count,True)]:
            ttk.Label(bulk,text=caption).pack(side='left',padx=(0,4))
            ttk.Entry(bulk,textvariable=var,width=7,state='readonly' if readonly else 'normal').pack(side='left',padx=(0,12))
        ttk.Button(bulk,text='预览并应用批量排期',command=self.bulk_schedule).pack(side='left')
        self.gpu_mode=self.selector(frame,7,'GPU Acceleration');self.gpu_mode['values']=['Auto','GPU Preferred','CPU Only'];self.gpu_mode.set('Auto')
        self.gpu_status=tk.StringVar(value='GPU 检测中…');ttk.Label(frame,textvariable=self.gpu_status).grid(row=8,column=0,columnspan=3,sticky='w')
        self.concurrency=self.selector(frame,9,'Render Concurrency');self.concurrency['values']=['Auto','4','6','8'];self.concurrency.set('Auto')
        ttk.Label(frame,text='ZIP File — 顺序队列（1–30 条）').grid(row=10,column=0,columnspan=3,sticky='w')
        self.zip_var=tk.StringVar()
        self.task_view=ttk.Treeview(frame,columns=('order','title','status','stage','elapsed','url'),show='headings',height=6)
        for name,label,width in [('order','序号',45),('title','视频标题',210),('status','状态',85),('stage','当前阶段 / 结果',270),('elapsed','耗时',65),('url','YouTube URL',230)]:
            self.task_view.heading(name,text=label);self.task_view.column(name,width=width)
        self.task_view.grid(row=11,column=0,columnspan=3,sticky='ew')
        try:
            from tkinterdnd2 import DND_FILES
            self.task_view.drop_target_register(DND_FILES);self.task_view.dnd_bind('<<Drop>>',self.drop_zips)
        except (ImportError,AttributeError,tk.TclError):pass
        bar=ttk.Frame(frame);bar.grid(row=12,column=0,columnspan=3,sticky='w',pady=10)
        for label,command in [('导入 ZIP',self.choose_zip),('删除未开始',lambda:self.queue_action('remove')),('上移',lambda:self.queue_action('move',-1)),('下移',lambda:self.queue_action('move',1)),('清除已结束',lambda:self.queue_action('clear_finished')),('开始全部制作',self.start),('恢复所选任务',self.resume),('验证全部 ZIP（免费）',self.validate_zip)]:
            ttk.Button(bar,text=label,command=command).pack(side='left',padx=2)
        links=ttk.Frame(frame);links.grid(row=13,column=0,columnspan=3,sticky='w')
        ttk.Button(links,text='停止队列（当前视频完成后）',command=self.stop_event.set).pack(side='left',padx=4)
        maintenance=ttk.Frame(frame);maintenance.grid(row=14,column=0,columnspan=3,sticky='w',pady=(4,0))
        ttk.Button(maintenance,text='紧急停止并清空缓存',command=self.emergency_stop_and_clear).pack(side='left',padx=4)
        ttk.Button(maintenance,text='清空整个队列',command=self.clear_all_queue).pack(side='left',padx=4)
        self.purge_mp4_button=ttk.Button(maintenance,text='清空本地 MP4',command=self.clear_local_mp4)
        self.purge_mp4_button.pack(side='left',padx=4)
        ttk.Label(maintenance,text='保留原 ZIP 和账号；MP4 清理仅限空闲时').pack(side='left',padx=10)
        self.status=tk.StringVar(value='请选择账号、声音、频道和 ZIP。开始制作将调用 Fish 配音并上传 YouTube。')
        ttk.Label(frame,textvariable=self.status,wraplength=930).grid(row=15,column=0,columnspan=3,sticky='w',pady=8)
        self.elapsed=tk.StringVar(value='运行时间：0 秒');ttk.Label(frame,textvariable=self.elapsed).grid(row=16,column=0,columnspan=3,sticky='w')
        self.render_percentage=tk.IntVar(value=0)
        self.render_progress_label=tk.StringVar(value='渲染进度：—')
        progress_row=ttk.Frame(frame);progress_row.grid(row=17,column=0,columnspan=3,sticky='ew',pady=8)
        self.progress=ttk.Progressbar(progress_row,mode='determinate',maximum=100,
                                      variable=self.render_percentage)
        self.progress.pack(side='left',fill='x',expand=True)
        ttk.Label(progress_row,textvariable=self.render_progress_label,width=31,
                  anchor='e').pack(side='left',padx=(8,0))
        self.path_label=tk.StringVar();ttk.Label(frame,textvariable=self.path_label,wraplength=930).grid(row=18,column=0,columnspan=3,sticky='w')
        self.logs=tk.Text(frame,height=10,wrap='word',state='disabled');self.logs.grid(row=19,column=0,columnspan=3,sticky='nsew');frame.rowconfigure(19,weight=1)
        self.refresh();self.refresh_queue();self.schedule_state();self.tick();root.protocol('WM_DELETE_WINDOW',self.close)
        self.worker(self.detect_gpu,quiet=True)
    def selector(self,frame,row,label,manage=None):
        ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w',pady=5)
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
            elif kind == 'render_progress':
                if value.get('active') is False:
                    self.render_percentage.set(0)
                    self.render_progress_label.set('渲染进度：—')
                else:
                    pct=max(0,min(100,int(value.get('percent',0))))
                    frames=int(value.get('frames',0))
                    total=int(value.get('total',0))
                    self.render_percentage.set(pct)
                    detail=f' · {frames}/{total} 帧' if total > 0 else ''
                    self.render_progress_label.set(f'渲染进度：{pct}%{detail}')
            elif kind == 'mp4': self.path_label.set('本地 MP4：'+value)
            elif kind == 'url': self.path_label.set(self.path_label.get()+'\nYouTube：'+value)
            elif kind == 'done':
                self.busy=False;self.refresh()
                self.render_percentage.set(0)
                self.render_progress_label.set('渲染进度：—')
                if self.emergency_cleanup_pending:
                    self.emergency_cleanup_pending=False
                    self.begin_emergency_cleanup()
                    continue
                self.purge_mp4_button.configure(state='normal')
                if getattr(self,'close_pending',False):
                    self.instance_lock.__exit__(None,None,None)
                    self.root.destroy()
                    return
            elif kind == 'error':
                if not self.emergency_cleanup_pending:
                    self.status.set(value);messagebox.showerror('任务未完成',value,parent=self.root)
            elif kind == 'refresh': self.refresh()
            elif kind == 'queue':self.refresh_queue()
        if self.busy and self.started: self.elapsed.set('运行时间：'+str(int(time.monotonic()-self.started))+' 秒')
        if self.busy and int(time.time())!=getattr(self,'last_queue_tick',0):
            self.last_queue_tick=int(time.time());self.refresh_queue()
        self.root.after(150,self.tick)
    def worker(self,fn,quiet=False):
        if self.busy and not quiet: return
        if not quiet:
            self.busy=True;self.started=time.monotonic()
            self.render_percentage.set(0)
            self.render_progress_label.set('渲染进度：—')
            self.purge_mp4_button.configure(state='disabled')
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
    def refresh_queue(self):
        selected=self.task_view.selection()
        for iid in self.task_view.get_children():self.task_view.delete(iid)
        labels={'queued':'排队','running':'制作中','paused':'待恢复','blocked':'待对账','failed':'失败','completed':'成功'}
        for i,t in enumerate(list(self.task_queue.tasks),1):
            self.task_view.insert('', 'end', iid=t['id'], values=(i,t['title'],labels[t['status']],t['stage'],str(t['elapsed']+(int(time.time()-t['started_at']) if t.get('started_at') and t['status']=='running' else 0))+' 秒',t['url']))
        for iid in selected:
            if self.task_view.exists(iid):self.task_view.selection_add(iid)
        self.bulk_count.set(str(sum(t['status']=='queued' for t in self.task_queue.tasks)))
    def add_zips(self,paths):
        try:self.task_queue.add(list(paths));self.refresh_queue()
        except ValueError as exc:messagebox.showerror('导入失败',str(exc),parent=self.root)
    def drop_zips(self,event):self.add_zips(self.root.tk.splitlist(event.data))
    def choose_zip(self):
        paths=filedialog.askopenfilenames(filetypes=[('Finance V2 ZIP','*.zip')])
        if paths:self.add_zips(paths)
    def queue_action(self,method,*args):
        if self.busy:return
        try:
            if method=='clear_finished':self.task_queue.clear_finished()
            else:
                selected=self.task_view.selection()
                if not selected:return
                getattr(self.task_queue,method)(selected[0],*args)
            self.refresh_queue()
        except ValueError as exc:messagebox.showerror('队列',str(exc),parent=self.root)
    def clear_all_queue(self):
        if self.busy:
            messagebox.showerror('清空队列','当前正在制作或验证，不能清空队列。',parent=self.root)
            return
        if not messagebox.askyesno(
                '确认清空队列',
                '删除整个队列的任务记录？\n'
                '原始 ZIP、Fish 缓存、MP4 和账号授权都不会删除。\n'
                '清空队列不会删除任何磁盘缓存或本地 MP4。',
                parent=self.root):
            return
        try:
            self.task_queue.clear_queue()
            self.refresh_queue()
            self.status.set('队列已清空；磁盘缓存尚未删除。')
        except ValueError as exc:
            messagebox.showerror('清空队列',str(exc),parent=self.root)

    def emergency_stop_and_clear(self):
        if self.emergency_cleanup_pending:
            return
        if not messagebox.askyesno(
                '确认紧急停止并全部重做',
                '立即强制中止当前制作／上传，不等待本条视频完成，并停止后续全部任务。\n'
                '退出后删除旧运行缓存、Fish 配音、渲染中间文件、恢复检查点和上传会话。\n'
                '队列中所有任务（包括已完成的）都用新 ID 重置为待制作，预约公开时间清空。\n'
                '下次制作将重新调用收费 Fish Audio；中断上传可能导致 YouTube 重复视频。\n'
                '原始 ZIP、账号授权、已上传视频和 E 盘成品 MP4 不会删除。\n'
                '此操作不可撤销。确认执行吗？',
                parent=self.root):
            return
        self.emergency_cleanup_pending=True
        self.stop_event.set()
        self.engine.request_abort()
        self.purge_mp4_button.configure(state='disabled')
        self.status.set('正在紧急停止全部任务；待进程完全退出后自动清空缓存…')
        if self.busy:
            def terminate():
                try:
                    self.engine.terminate_running_process()
                except Exception as exc:
                    self.emit('log','终止任务进程时发生错误：'+type(exc).__name__)
            threading.Thread(target=terminate,daemon=True).start()
        else:
            self.emergency_cleanup_pending=False
            self.begin_emergency_cleanup()

    def begin_emergency_cleanup(self):
        def do_cleanup():
            try:
                from .cache import clean_all_cache
                result=clean_all_cache(self.directory,self.task_queue,
                                       lambda msg:self.emit('status',msg),
                                       reset_completed=True)
                self.emit('queue',None)
                self.emit('status',f'已紧急停止并清空缓存：{result["reset"]} 条任务重置为待制作；请重新排期。')
            finally:
                self.engine.clear_abort()
        self.worker(do_cleanup)

    def clear_local_mp4(self):
        if self.busy or self.emergency_cleanup_pending:
            return
        if not messagebox.askyesno(
                '确认清空本地 MP4',
                '将永久删除 E:\\FinanceVideo 及其子文件夹下所有本地 .mp4 文件。\n'
                '只删除 MP4 文件并清理空文件夹，保留原始 ZIP、稿件、账号授权与 YouTube 视频。\n'
                '无法从软件中恢复这些本地 MP4。确定继续吗？',
                parent=self.root):
            return
        def do_delete():
            from .output import purge_local_mp4
            result=purge_local_mp4(self.directory,self.task_queue,
                                   lambda msg:self.emit('status',msg))
            self.emit('status',f'本地 MP4 清理完成：删除 {result["deleted"]} 个，释放 {result["bytes"] / (1024**3):.2f} GB。')
        self.worker(do_delete)

    def bulk_schedule(self):
        if self.busy:
            messagebox.showerror('批量排期','任务运行时不能调整排期。',parent=self.root)
            return
        start_text=self.bulk_start.get().strip()
        end_text=self.bulk_end.get().strip()
        if not start_text.isdecimal() or not end_text.isdecimal():
            messagebox.showerror('批量排期','前两个输入框必须填写正整数小时。',parent=self.root)
            return
        pending=[task for task in self.task_queue.tasks if task['status']=='queued']
        if not pending:
            messagebox.showerror('批量排期','请先导入待制作的 ZIP；数量会自动填写。',parent=self.root)
            return
        try:
            slots=evenly_spaced_publish_times(int(start_text),int(end_text),len(pending))
        except ValueError as exc:
            messagebox.showerror('批量排期',str(exc),parent=self.root)
            return
        window=tk.Toplevel(self.root)
        window.title('预览批量公开时间（多伦多）')
        window.geometry('930x610')
        window.transient(self.root)
        ttk.Label(window,text=f'即刻起算：第 {start_text} 小时至第 {end_text} 小时，共 {len(pending)} 条；按当前 ZIP 顺序均匀排期，含首尾。',wraplength=885).pack(padx=12,pady=(12,5),anchor='w')
        ttk.Label(window,text='注意：视频逐条制作、逐条上传；如果制作赶不上预约公开时间，YouTube 可能拒绝排期。请给第一条预留足够的制作和上传时间。',wraplength=885).pack(padx=12,pady=5,anchor='w')
        table_frame=ttk.Frame(window);table_frame.pack(fill='both',expand=True,padx=12,pady=6)
        preview=ttk.Treeview(table_frame,columns=('index','name','local'),show='headings')
        for key,title,width in [('index','序号',55),('name','ZIP 视频',430),('local','预约公开时间（多伦多）',365)]:
            preview.heading(key,text=title)
            preview.column(key,width=width)
        scroll=ttk.Scrollbar(table_frame,orient='vertical',command=preview.yview)
        preview.configure(yscrollcommand=scroll.set)
        preview.pack(side='left',fill='both',expand=True)
        scroll.pack(side='right',fill='y')
        for index,(task,slot) in enumerate(zip(pending,slots),1):
            preview.insert('','end',values=(index,task['title'],slot['local']))
        ttk.Label(window,text='点击应用后会覆盖这些待制作任务原有的预约时间；已经开始或完成的任务不会修改。调整 ZIP 顺序后请重新应用排期。',wraplength=885).pack(padx=12,pady=6,anchor='w')
        actions=ttk.Frame(window);actions.pack(pady=8)
        def apply():
            try:
                self.task_queue.set_bulk_schedule([task['id'] for task in pending],[slot['utc'] for slot in slots])
            except ValueError as exc:
                messagebox.showerror('批量排期',str(exc),parent=window)
                return
            self.mode.set('Schedule Public')
            self.schedule_state()
            self.refresh_queue()
            self.status.set(f'已为 {len(pending)} 个 ZIP 设置批量预约公开时间。')
            window.destroy()
        ttk.Button(actions,text='取消',command=window.destroy).pack(side='left',padx=12)
        ttk.Button(actions,text='确认并应用所有预约时间',command=apply).pack(side='left',padx=12)
        window.grab_set()
    def config(self):
        fish=self.selection('fish',self.account);channel=self.selection('channels',self.channel)
        if self.voice.current()<0:raise ValueError('请选择声音。')
        voice=self.voices[self.voice.current()]
        fold={'自动检查':None,'重复时间：第一次':0,'重复时间：第二次':1}[self.fold.get()]
        pending=[task for task in self.task_queue.tasks if task['status']=='queued']
        needs_shared_time=any('publish_at' not in task for task in pending)
        # Fully assigned batches use their saved per-task UTC slots, not an obsolete date field.
        target=resolve_local(self.date.get(),self.clock.get(),'America/Toronto',fold=fold) if self.mode.get()=='Schedule Public' and needs_shared_time else None
        # Auto is a bounded starting point, not a benchmark result for the user's machine.
        count=min(8,max(1,(os.cpu_count() or 4)//2)) if self.concurrency.get()=='Auto' else int(self.concurrency.get())
        visual_theme={'科技感':'style1','写实感':'style2'}.get(self.visual_theme.get())
        if visual_theme is None:raise ValueError('请选择有效的 Visual Style。')
        return copy.deepcopy({'fish':fish,'voice':voice,'channel':channel,'gpu':self.gpu_mode.get(),'visual_theme':visual_theme,'concurrency':count,'publish_at':target,'timezone':'America/Toronto','local_time':self.date.get()+' '+self.clock.get()})
    def start(self):
        if self.busy:return
        if not self.task_queue.tasks:messagebox.showerror('队列','请导入 1–30 个 ZIP。');return
        if self.mode.get()=='Unlisted' and any(t.get('publish_at') for t in self.task_queue.tasks if t['status']=='queued'):
            if not messagebox.askyesno('清除批量排期','队列中有先前设置的预约时间。是否清除所有未开始任务的预约，改为 Unlisted 上传？',parent=self.root):
                return
            for task in self.task_queue.tasks:
                if task['status']=='queued':
                    task.pop('publish_at',None)
                    task['stage']='等待验证'
            self.task_queue.save()
            self.refresh_queue()
        try:config=self.config()
        except ValueError as exc:messagebox.showerror('配置未完成',str(exc));return
        self.profiles.data['last']={'fish':config['fish']['id'],'channels':config['channel']['id'],'voice':config['voice']['id'],'gpu':config['gpu'],'visual_theme':config['visual_theme']};self.profiles.save()
        self.stop_event.clear();self.worker(lambda:self.task_queue.run_all(self.engine,config,self.emit,self.stop_event))
    def validate_zip(self):
        paths=[t['zip'] for t in self.task_queue.tasks if t['status']=='queued']
        def run():
            from .engine import prepare_runtime
            root=prepare_runtime(self.directory)
            for path in paths:
                self.engine.require_active()
                self.engine.validate(root,{'zip':path},os.environ.copy())
                self.emit('log',Path(path).stem+'：完整输入验证通过')
            self.emit('status','全部 ZIP 已验证；未调用 Fish 或 YouTube。')
        self.worker(run)
    def resume(self):
        if self.busy:return
        selected=self.task_view.selection()
        if not selected:return
        try:self.task_queue.retry(selected[0]);self.refresh_queue();self.start()
        except ValueError as exc:messagebox.showerror('恢复',str(exc))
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
        if self.busy:
            if getattr(self,'close_pending',False):return
            if not messagebox.askokcancel('退出','停止后续队列，等待当前操作结束后退出？',parent=self.root):return
            self.close_pending=True
            self.stop_event.set()
            self.status.set('等待当前操作结束后退出；后续任务不会启动。')
            return
        self.stop_event.set()
        self.instance_lock.__exit__(None,None,None)
        self.root.destroy()

def main():
    from tkinterdnd2 import TkinterDnD
    root=TkinterDnD.Tk()
    try:app=App(root)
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
                # Drive the same multi-file entry point used by file picker and drop.
                import tempfile
                temp=Path(tempfile.mkdtemp(prefix='v2-gui-batch-'));paths=[]
                for i in range(30):
                    path=temp/f'中文素材{i}.zip';path.write_bytes(b'GUI-only fixture');paths.append(str(path))
                from unittest.mock import patch
                # Exercise picker dispatch and the exact registered drop handler.
                app.task_queue.data['tasks']=[]
                with patch('studio.app.filedialog.askopenfilenames',return_value=tuple(paths[:5])):app.choose_zip()
                picker_rows=len(app.task_view.get_children())
                app.task_queue.data['tasks']=[]
                from types import SimpleNamespace
                app.drop_zips(SimpleNamespace(data=root.tk.call('list',*paths[:5])))
                drop_rows=len(app.task_view.get_children())
                batch={}
                for n in (1,5,30):
                    app.task_queue.data['tasks']=[];app.task_queue.add(paths[:n]);app.refresh_queue()
                    batch[str(n)]=len(app.task_view.get_children())
                rejected=False
                try:app.task_queue.add([paths[0]])
                except ValueError:rejected=True
                app.task_queue.data['tasks']=[];app.task_queue.save();app.refresh_queue()
                Path(smoke_path).write_text(json.dumps({'controls':controls,'visible':bool(root.winfo_viewable()),'batch_rows':batch,'reject_31':rejected,'picker_rows':picker_rows,'drop_rows':drop_rows},ensure_ascii=False),encoding='utf-8')
            root.after(500,snapshot)
        root.mainloop()

