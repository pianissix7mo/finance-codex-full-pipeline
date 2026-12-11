"""Responsive Tkinter homepage; all service/pipeline work is off the UI thread."""
import copy
import sys
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import uuid
from .store import Profiles, Vault
from .schedule import evenly_spaced_publish_times
from .engine import Engine, data_directory

# One source of truth for new-job theme labels and stable persisted IDs.
VISUAL_STYLE_LABEL_TO_ID = {
    '图片+视频（中英）': 'style3',
    '数学板书': 'style4',
}


class App:
    def __init__(self, root, directory=None, vault=None):
        from .theme import configure, COLORS
        self.px,self.ui_font=configure(root)
        px=self.px
        self.root=root;root.title('Finance Video Studio V2')
        screen_w,screen_h=root.winfo_screenwidth()-px(32),root.winfo_screenheight()-px(64)
        root.geometry(f'{min(px(1120),screen_w)}x{min(px(850),screen_h)}')
        root.minsize(min(px(850),screen_w),min(px(600),screen_h))
        self.closing=False
        self.latest_mp4='';self.latest_url=''
        self.events=queue.Queue();self.busy=False;self.started=None;self.emergency_cleanup_pending=False
        self.directory=directory or data_directory();self.profiles=Profiles(self.directory,vault or Vault())
        self.engine=Engine(self.directory,self.profiles,self.emit)
        from .task_queue import TaskQueue
        from pipeline.concurrency import exclusive_file_lock
        self.instance_lock=exclusive_file_lock(Path(self.directory)/'locks/v2-gui.lock',wait=False)
        try:self.instance_lock.__enter__()
        except BlockingIOError:raise ValueError('V2 软件已经打开，请使用原窗口。')
        self.task_queue=TaskQueue(self.directory);self.stop_event=threading.Event()
        self.processing_stop=threading.Event()
        self.processing_thread=None

        frame=ttk.Frame(root,padding=px(16));frame.pack(fill='both',expand=True)
        frame.columnconfigure(0,weight=1)
        frame.rowconfigure(6,weight=2,minsize=px(90))
        frame.rowconfigure(11,weight=1,minsize=px(40))
        header=ttk.Frame(frame);header.grid(row=0,column=0,sticky='ew',pady=(0,px(8)))
        ttk.Label(header,text='Finance Video Studio',style='Title.TLabel').pack(side='left')
        ttk.Label(header,text='V2  /  LONG',style='Muted.TLabel').pack(side='right')
        self.status=tk.StringVar(value='选择账号、声音和频道，导入 ZIP 后即可开始。')
        status_label=ttk.Label(frame,textvariable=self.status,style='Muted.TLabel',wraplength=px(1020))
        status_label.grid(row=1,column=0,sticky='ew',pady=(0,px(16)))
        settings=ttk.Frame(frame,padding=px(16),style='Panel.TFrame')
        settings.grid(row=2,column=0,sticky='ew',pady=(0,px(16)))
        slots=[]
        for column in range(3):
            settings.columnconfigure(column,weight=1,uniform='settings')
            slot=ttk.Frame(settings,style='Panel.TFrame')
            slot.grid(row=0,column=column,sticky='ew',padx=(0,px(16) if column<2 else 0))
            slot.columnconfigure(0,weight=1);slots.append(slot)
        self.account=self.selector(slots[0],0,'Fish Audio 配音配置（API + 声音）',self.manage_fish)
        self.channel=self.selector(slots[1],0,'YouTube 频道',self.manage_youtube)
        # Keep the user's CURRENT channel selection, not the last uploaded channel.
        self.channel.bind('<<ComboboxSelected>>',lambda e:self.remember_channel())
        self.visual_theme=self.selector(slots[2],0,'视频视觉风格')
        self.visual_theme['values']=list(VISUAL_STYLE_LABEL_TO_ID)
        saved_theme=self.profiles.data['last'].get('visual_theme')
        # Retired styles are never selected for new jobs. Frozen jobs retain their own theme.
        self.visual_theme.set('数学板书' if saved_theme == 'style4' else '图片+视频（中英）')
        self.gpu_mode=self.selector(slots[0],3,'GPU 加速')
        self.gpu_mode['values']=['Auto','GPU Preferred','CPU Only'];self.gpu_mode.set('Auto')
        self.concurrency=self.selector(slots[1],3,'渲染并发')
        self.concurrency['values']=['Auto','2','4','6','8'];self.concurrency.set('Auto')
        saved_output_dir=str(self.profiles.data['last'].get('output_dir') or '').strip() or r'E:\FinanceVideo'
        self.output_dir=tk.StringVar(value=saved_output_dir)
        ttk.Label(slots[2],text='本地 MP4 输出目录',style='Panel.TLabel').grid(row=3,column=0,columnspan=2,sticky='w',pady=(px(8),px(4)))
        ttk.Entry(slots[2],textvariable=self.output_dir,width=14).grid(row=4,column=0,sticky='ew')
        ttk.Button(slots[2],text='浏览',command=self.choose_output_dir).grid(row=4,column=1,padx=(px(8),0))
        today=datetime.now(ZoneInfo('America/Toronto')).date()
        self.bulk_start=tk.StringVar(value=(today+timedelta(days=1)).isoformat())
        self.bulk_end=tk.StringVar(value=(today+timedelta(days=30)).isoformat())
        self.bulk_count=tk.StringVar(value='0')
        self.bulk_time=tk.StringVar(value='20:00')
        bulk=ttk.Frame(settings,style='Panel.TFrame')
        bulk.grid(row=1,column=0,columnspan=3,sticky='ew',pady=(px(12),0))
        for caption,var,readonly in [('从（YYYY-MM-DD）',self.bulk_start,False),('到（YYYY-MM-DD）',self.bulk_end,False),('ZIP 数量',self.bulk_count,True)]:
            ttk.Label(bulk,text=caption,style='Panel.TLabel').pack(side='left',padx=(0,px(8)))
            ttk.Entry(bulk,textvariable=var,width=5 if readonly else 12,state='readonly' if readonly else 'normal').pack(side='left',padx=(0,px(12)))
        ttk.Button(bulk,text='预览并应用批量排期',command=self.bulk_schedule).pack(side='left')
        time_row=ttk.Frame(settings,style='Panel.TFrame')
        time_row.grid(row=2,column=0,columnspan=3,sticky='w',pady=(px(8),0))
        ttk.Label(time_row,text='发布时间（多伦多 HH:MM）',style='Panel.TLabel').pack(side='left',padx=(0,px(8)))
        ttk.Entry(time_row,textvariable=self.bulk_time,width=7).pack(side='left',padx=(0,px(12)))
        ttk.Label(time_row,text='日期够用时，每条均按此时间发布；日期不足时会安排同一天的多个时间点。',style='Panel.TLabel').pack(side='left')
        actions=ttk.Frame(frame);actions.grid(row=3,column=0,sticky='w',pady=(0,px(16)))
        self.start_button=ttk.Button(actions,text='开始全部制作',style='Primary.TButton',command=self.start)
        self.start_button.pack(side='left',padx=(0,px(16)))
        self.emergency_button=ttk.Button(actions,text='紧急停止并清空全部',style='Danger.TButton',command=self.emergency_stop_and_clear)
        self.emergency_button.pack(side='left',padx=(0,px(16)))
        self.validate_button=ttk.Button(actions,text='验证全部 ZIP（免费）',command=self.validate_zip)
        self.validate_button.pack(side='left')
        queue_header=ttk.Frame(frame);queue_header.grid(row=4,column=0,sticky='ew',pady=(0,px(8)))
        ttk.Label(queue_header,text='视频队列',style='Section.TLabel').pack(side='left')
        ttk.Label(queue_header,text='1–100 个 ZIP · 渲染完成后启动下一条',style='Muted.TLabel').pack(side='right')
        bar=ttk.Frame(frame);bar.grid(row=5,column=0,sticky='w',pady=(0,px(8)))
        for label,command in [('导入 ZIP',self.choose_zip),('删除未开始',lambda:self.queue_action('remove')),('删除选中任务',self.delete_selected_task),('上移',lambda:self.queue_action('move',-1)),('下移',lambda:self.queue_action('move',1)),('清除已结束',lambda:self.queue_action('clear_finished'))]:
            button=ttk.Button(bar,text=label,command=command)
            button.pack(side='left',padx=(0,px(8)))
            if label=='删除选中任务':self.delete_task_button=button
        table=ttk.Frame(frame);table.grid(row=6,column=0,sticky='nsew')
        table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        self.task_view=ttk.Treeview(table,columns=('order','title','status','stage','elapsed','url'),show='headings',height=5)
        for name,label,width,minwidth,stretch in [('order','序号',48,40,False),('title','视频标题',230,140,True),('status','状态',80,70,False),('stage','当前阶段 / 结果',270,160,True),('elapsed','耗时',80,60,False),('url','YouTube URL',260,180,True)]:
            self.task_view.heading(name,text=label)
            self.task_view.column(name,width=px(width),minwidth=px(minwidth),stretch=stretch,anchor='w' if stretch else 'center')
        for tag,color in [('completed',COLORS['success']),('failed',COLORS['danger']),('blocked',COLORS['warning']),('processing',COLORS['secondary'])]:
            self.task_view.tag_configure(tag,foreground=color)
        self.task_view.grid(row=0,column=0,sticky='nsew')
        vertical=ttk.Scrollbar(table,orient='vertical',command=self.task_view.yview)
        horizontal=ttk.Scrollbar(table,orient='horizontal',command=self.task_view.xview)
        self.task_view.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
        vertical.grid(row=0,column=1,sticky='ns');horizontal.grid(row=1,column=0,sticky='ew')
        try:
            from tkinterdnd2 import DND_FILES
            self.task_view.drop_target_register(DND_FILES);self.task_view.dnd_bind('<<Drop>>',self.drop_zips)
        except (ImportError,AttributeError,tk.TclError):pass
        controls=ttk.Frame(frame);controls.grid(row=7,column=0,sticky='ew',pady=(px(8),px(12)))
        ttk.Button(controls,text='停止队列（已启动任务完成后）',command=self.stop_event.set).pack(side='left',padx=(0,px(8)))
        self.purge_mp4_button=ttk.Button(controls,text='清空本地 MP4',command=self.clear_local_mp4)
        self.purge_mp4_button.pack(side='left')
        self.elapsed=tk.StringVar(value='运行时间：0 秒')
        ttk.Label(controls,textvariable=self.elapsed,style='Muted.TLabel').pack(side='right')
        self.render_percentage=tk.IntVar(value=0)
        self.render_progress_label=tk.StringVar(value='渲染进度：—')
        progress_row=ttk.Frame(frame);progress_row.grid(row=8,column=0,sticky='ew',pady=(0,px(8)))
        self.progress=ttk.Progressbar(progress_row,mode='determinate',maximum=100,variable=self.render_percentage)
        self.progress.pack(side='left',fill='x',expand=True)
        ttk.Label(progress_row,textvariable=self.render_progress_label,style='Muted.TLabel',width=31,anchor='e').pack(side='left',padx=(px(8),0))
        self.path_label=tk.StringVar()
        paths=ttk.Label(frame,textvariable=self.path_label,style='Muted.TLabel')
        paths.grid(row=9,column=0,sticky='ew',pady=(0,px(8)))
        log_header=ttk.Frame(frame);log_header.grid(row=10,column=0,sticky='ew',pady=(0,px(8)))
        ttk.Label(log_header,text='运行日志',style='Section.TLabel').pack(side='left')
        self.gpu_status=tk.StringVar(value='GPU 检测中…')
        ttk.Label(log_header,textvariable=self.gpu_status,style='Muted.TLabel').pack(side='right')
        log_panel=ttk.Frame(frame);log_panel.grid(row=11,column=0,sticky='nsew')
        log_panel.columnconfigure(0,weight=1);log_panel.rowconfigure(0,weight=1)
        self.logs=tk.Text(log_panel,height=5,wrap='word',state='disabled',font=(self.ui_font,10),
                          background=COLORS['panel'],foreground=COLORS['text'],relief='flat',borderwidth=0,
                          highlightthickness=1,highlightbackground=COLORS['line'],highlightcolor='#777777',
                          padx=px(12),pady=px(8),selectbackground='#EAEAE7',selectforeground=COLORS['text'])
        self.logs.grid(row=0,column=0,sticky='nsew')
        log_scroll=ttk.Scrollbar(log_panel,orient='vertical',command=self.logs.yview)
        log_scroll.grid(row=0,column=1,sticky='ns');self.logs.configure(yscrollcommand=log_scroll.set)
        status_label.bind('<Configure>',lambda event:status_label.configure(wraplength=max(px(200),event.width)))
        self.refresh();self.refresh_queue();self.tick();root.protocol('WM_DELETE_WINDOW',self.close)
        self.worker(self.detect_gpu,quiet=True)
        # Startup reconciliation also runs after a crash/restart; never repeats upload.
        if not os.environ.get('FINANCE_GUI_SMOKE_REPORT'):
            self.start_processing_monitor()
    def _processing_loop(self):
        while not self.processing_stop.is_set():
            with self.task_queue.lock:
                pending=[task['id'] for task in self.task_queue.tasks
                         if task['status']=='processing']
            for task_id in pending:
                if self.processing_stop.is_set():return
                try:
                    # Only an active YouTube reconciliation request prevents sleep;
                    # the 30-second idle polling interval must not keep the PC awake.
                    from pipeline.power import keep_awake
                    with keep_awake():
                        result=self.engine.finalize_processing(task_id)
                except Exception as exc:
                    result={'status':'pending','reason':type(exc).__name__}
                if self.processing_stop.is_set():return
                with self.task_queue.lock:
                    task=next((t for t in self.task_queue.tasks if t['id']==task_id),None)
                    if task is None or task['status']!='processing':continue
                    if result['status']=='completed':
                        task['status']='completed'
                        task['stage']='Processing 完成；本地缓存已清理'
                    elif result['status']=='blocked':
                        task['status']='blocked'
                        task['stage']='Processing 待对账：'+str(result.get('reason','UNKNOWN'))
                    elif not task.get('stage','').startswith('YouTube Processing 等待'):
                        task['stage']='YouTube Processing 等待确认'
                    self.task_queue.save()
                self.emit('queue',None)
                if result['status'] in ('completed','blocked'):
                    self.emit('log','后台 Processing：'+task_id+' '+result['status'])
            self.processing_stop.wait(30)
    def selector(self,frame,row,label,manage=None):
        px=self.px
        ttk.Label(frame,text=label,style='Panel.TLabel').grid(row=row,column=0,columnspan=2,sticky='w',pady=(px(8) if row else 0,px(4)))
        box=ttk.Combobox(frame,state='readonly',width=12)
        box.grid(row=row+1,column=0,sticky='ew')
        if manage:
            ttk.Button(frame,text='管理',command=manage).grid(row=row+1,column=1,padx=(px(8),0))
        return box
    def emit(self,kind,value): self.events.put((kind,value))
    def detect_gpu(self):
        from .gpu import detect
        data=detect();self.emit('gpu',data.get('adapter') or data.get('reason'))
    def start_processing_monitor(self):
        if self.closing or self.processing_thread and self.processing_thread.is_alive():
            return
        self.engine.clear_processing_stop()
        self.processing_stop.clear()
        self.processing_thread=threading.Thread(target=self._processing_loop,daemon=True)
        self.processing_thread.start()

    def action_states(self):
        state='disabled' if self.busy or self.closing else 'normal'
        self.start_button.configure(state=state)
        self.validate_button.configure(state=state)
        self.delete_task_button.configure(state=state)
        self.purge_mp4_button.configure(state=state)
        self.emergency_button.configure(state='disabled' if self.emergency_cleanup_pending or self.closing else 'normal')

    def tick(self):
        queue_dirty=False
        log_lines=[]
        deadline=time.monotonic()+0.012
        # Bound each UI turn, coalesce queue notices and insert logs once.
        for _ in range(200):
            if time.monotonic()>=deadline:break
            try: kind,value=self.events.get_nowait()
            except queue.Empty: break
            if kind == 'log':log_lines.append(value)
            elif kind == 'status':self.status.set(value)
            elif kind == 'gpu':self.gpu_status.set(value)
            elif kind == 'render_progress':
                if value.get('active') is False:
                    self.render_percentage.set(0)
                    self.render_progress_label.set('渲染进度：—')
                else:
                    pct=max(0,min(100,int(value.get('percent',0))))
                    frames=int(value.get('frames',0));total=int(value.get('total',0))
                    self.render_percentage.set(pct)
                    detail=f' · {frames}/{total} 帧' if total > 0 else ''
                    self.render_progress_label.set(f'渲染进度：{pct}%{detail}')
            elif kind in ('mp4','url'):
                if kind=='mp4':self.latest_mp4=value
                else:self.latest_url=value
                self.path_label.set('\n'.join(v for v in (
                    '本地 MP4：'+self.latest_mp4 if self.latest_mp4 else '',
                    'YouTube：'+self.latest_url if self.latest_url else '') if v))
            elif kind == 'done':
                self.busy=False;self.refresh()
                self.render_percentage.set(0);self.render_progress_label.set('渲染进度：—')
                if self.emergency_cleanup_pending:
                    self.emergency_cleanup_pending=False
                    self.begin_emergency_cleanup()
                    continue
                self.action_states()
                if getattr(self,'close_pending',False):self.begin_close()
            elif kind == 'close_ready':
                self.instance_lock.__exit__(None,None,None)
                self.root.destroy()
                return
            elif kind == 'close_failed':
                self.closing=False;self.close_pending=False;self.busy=False
                self.action_states();self.status.set(value)
                messagebox.showerror('退出未完成',value,parent=self.root)
            elif kind == 'processing_restart':self.start_processing_monitor()
            elif kind == 'paths_reset':
                self.latest_mp4=self.latest_url='';self.path_label.set('')
            elif kind == 'error':
                if not self.emergency_cleanup_pending:
                    self.status.set(value);messagebox.showerror('任务未完成',value,parent=self.root)
            elif kind == 'refresh':self.refresh()
            elif kind == 'queue':queue_dirty=True
        if log_lines:
            self.logs.configure(state='normal')
            self.logs.insert('end','\n'.join(log_lines)+'\n')
            count=int(self.logs.index('end-1c').split('.')[0])
            if count>2000:self.logs.delete('1.0',f'{count-2000}.0')
            self.logs.see('end');self.logs.configure(state='disabled')
        if self.busy and self.started:self.elapsed.set('运行时间：'+str(int(time.monotonic()-self.started))+' 秒')
        if self.busy and int(time.time())!=getattr(self,'last_queue_tick',0):
            self.last_queue_tick=int(time.time());queue_dirty=True
        if queue_dirty:self.refresh_queue()
        self.root.after(150,self.tick)
    def worker(self,fn,quiet=False):
        if self.closing or self.busy and not quiet: return
        if not quiet:
            self.busy=True;self.started=time.monotonic()
            self.render_percentage.set(0)
            self.render_progress_label.set('渲染进度：—')
            self.action_states()
        def run():
            try:
                if quiet:
                    fn()
                else:
                    # Hold a power request only for work (queue jobs, ZIP validation,
                    # account operations), never while the idle GUI is open.
                    from pipeline.power import keep_awake
                    with keep_awake():
                        fn()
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
    def remember_channel(self):
        # ComboboxSelected fires on the GUI thread immediately after a user switch.
        try:
            self._selected_channel_id=self.selection('channels',self.channel)['id']
        except ValueError:
            self._selected_channel_id=None
    def refresh(self):
        last=self.profiles.data['last']
        for kind,box in [('fish',self.account),('channels',self.channel)]:
            old=box.current();items=self.profiles.data[kind]
            box['values']=[(x['name'] + (' — ' + x.get('voice_name','') if x.get('voice_name') and x['name'] != x['voice_name'] else '')) if kind=='fish' else x['name']+' | '+x['channel_id']+' | '+x['status'] for x in items]
            if items:
                preferred=getattr(self,'_selected_channel_id',None) if kind=='channels' else None
                index=next((i for i,x in enumerate(items) if x['id']==preferred),None)
                if index is None:
                    index=next((i for i,x in enumerate(items) if x['id']==last.get(kind)),min(max(old,0),len(items)-1))
                box.current(index)
                if kind=='channels':self._selected_channel_id=items[index]['id']
            else:
                if kind=='channels':self._selected_channel_id=None
                box.set('')

        if not self.busy:
            self.gpu_mode.set(last.get('gpu',self.gpu_mode.get()))
    def choose_output_dir(self):
        if self.busy:return
        chosen=filedialog.askdirectory(title='选择本地 MP4 输出目录',parent=self.root)
        if chosen:
            self.output_dir.set(chosen)
    def refresh_queue(self):
        # Workers mutate dictionaries under the same lock; paint a stable snapshot.
        with self.task_queue.lock:tasks=[dict(t) for t in self.task_queue.tasks]
        wanted={t['id'] for t in tasks}
        for iid in self.task_view.get_children():
            if iid not in wanted:self.task_view.delete(iid)
        labels={'queued':'排队','running':'制作中','processing':'转码中','blocked':'待对账','failed':'失败','completed':'成功'}
        for i,t in enumerate(tasks,1):
            live=max(0,int(time.time()-t['started_at'])) if t.get('started_at') and t['status']=='running' else 0
            status='重做中' if t['status']=='running' and t.get('retry_count',0) else labels.get(t['status'],t['status'])
            values=tuple(map(str,(i,t['title'],status,t['stage'],str(t['elapsed']+live)+' 秒',t['url'])))
            tags=(t['status'],)
            if not self.task_view.exists(t['id']):
                self.task_view.insert('', 'end',iid=t['id'],values=values,tags=tags)
            elif (tuple(map(str,self.task_view.item(t['id'],'values'))) != values
                  or tuple(self.task_view.item(t['id'],'tags')) != tags):
                self.task_view.item(t['id'],values=values,tags=tags)
        if tuple(self.task_view.get_children()) != tuple(t['id'] for t in tasks):
            for i,t in enumerate(tasks):self.task_view.move(t['id'],'',i)
        count=str(sum(t['status']=='queued' for t in tasks))
        if self.bulk_count.get()!=count:self.bulk_count.set(count)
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
    def delete_selected_task(self):
        """Delete exactly one selected queue entry; never cancel a live operation."""
        if self.busy:
            return
        selected=self.task_view.selection()
        if not selected:
            messagebox.showinfo('删除任务','请先在视频队列中选中一条任务。',parent=self.root)
            return
        task_id=selected[0]
        with self.task_queue.lock:
            task=next((dict(t) for t in self.task_queue.tasks if t['id']==task_id),None)
        if task is None:
            messagebox.showerror('删除任务','所选任务已不存在，请刷新队列。',parent=self.root)
            return
        if task['status'] not in ('queued','completed','failed','blocked'):
            messagebox.showerror('删除任务','正在制作或 YouTube Processing 中的任务不能删除。',parent=self.root)
            return
        caution=('\n这条任务处于待对账状态，请先确认 Fish Audio 和 YouTube 是否已经执行。'
                 if task['status']=='blocked' else '')
        if not messagebox.askyesno(
                '确认删除选中任务',
                '只从列表中删除这条任务吗？\n\n'
                +task['title']+'\n\n'
                +'不会删除原始 ZIP、本地视频、缓存文件或 YouTube 已上传视频。'
                +caution+'\n删除后不能通过原队列记录恢复。',
                parent=self.root):
            return
        try:
            self.task_queue.delete_task(task_id)
        except ValueError as exc:
            messagebox.showerror('删除任务',str(exc),parent=self.root)
            return
        self.refresh_queue()

    def emergency_stop_and_clear(self):
        if self.emergency_cleanup_pending:
            return
        if not messagebox.askyesno(
                '确认紧急停止并清空全部',
                '立即强制中止当前制作／上传，并停止后续所有任务。\n'
                '待进程完全退出后，删除 Fish 配音缓存、渲染中间文件、恢复检查点和上传会话。\n'
                '清空整个任务队列（包括已完成记录和列表里的 YouTube 链接）。\n'
                '下次需要重新导入 ZIP；重新制作会再次调用收费 Fish Audio，未确认上传可能重复。\n'
                '原始 ZIP、账号授权、YouTube 上的视频和本地保存的 MP4 不会删除。\n'
                '此操作不可撤销，确定继续吗？',
                parent=self.root):
            return
        self.emergency_cleanup_pending=True
        self.processing_stop.set()
        self.stop_event.set()
        self.engine.request_processing_stop()
        self.engine.request_abort()
        self.action_states()
        self.status.set('正在紧急停止全部任务；进程退出后将清空缓存和整个队列…')
        if self.busy:
            def terminate():
                try:
                    self.engine.terminate_processing_process()
                    self.engine.terminate_running_process()
                except Exception as exc:
                    self.emit('log','终止任务进程时发生错误：'+type(exc).__name__)
            threading.Thread(target=terminate,daemon=True).start()
        else:
            self.emergency_cleanup_pending=False
            self.begin_emergency_cleanup()

    def begin_emergency_cleanup(self):
        def do_cleanup():
            self.engine.terminate_running_process()
            self.engine.terminate_processing_process()
            if self.processing_thread and self.processing_thread.is_alive():
                self.processing_thread.join(timeout=125)
                if self.processing_thread.is_alive():
                    raise ValueError('后台 Processing 核对尚未停止，缓存清理已取消。')
            from .cache import clean_all_cache
            result=clean_all_cache(self.directory,self.task_queue,lambda msg:self.emit('status',msg))
            self.engine.clear_abort()
            self.emit('queue',None)
            self.emit('paths_reset',None)
            self.emit('status',f'紧急停止完成：缓存已清空，队列已清除 {result["cleared"]} 条记录。重新制作请导入 ZIP。')
            self.emit('processing_restart',None)
        self.worker(do_cleanup)
        self.emergency_button.configure(state='disabled')

    def clear_local_mp4(self):
        if self.busy or self.emergency_cleanup_pending:
            return
        output_var=getattr(self,'output_dir',None)
        target_dir=(output_var.get().strip() if output_var is not None else '') or r'E:\FinanceVideo'
        base_override=target_dir if target_dir != r'E:\FinanceVideo' else None
        if not messagebox.askyesno(
                '确认清空本地 MP4',
                f'将永久删除 {target_dir} 及其子文件夹下所有本地 .mp4 文件。\n'
                '只删除 MP4 文件并清理空文件夹，保留原始 ZIP、稿件、账号授权与 YouTube 视频。\n'
                '无法从软件中恢复这些本地 MP4。确定继续吗？',
                parent=self.root):
            return
        def do_delete():
            from .output import purge_local_mp4
            result=purge_local_mp4(self.directory,self.task_queue,
                                   lambda msg:self.emit('status',msg),
                                   base_override=base_override)
            self.emit('status',f'本地 MP4 清理完成：删除 {result["deleted"]} 个，释放 {result["bytes"] / (1024**3):.2f} GB。')
        self.worker(do_delete)

    def bulk_schedule(self):
        if self.busy:
            messagebox.showerror('批量排期','任务运行时不能调整排期。',parent=self.root)
            return
        start_text=self.bulk_start.get().strip()
        end_text=self.bulk_end.get().strip()
        with self.task_queue.lock:
            pending=[dict(task) for task in self.task_queue.tasks if task['status']=='queued']
        if not pending:
            messagebox.showerror('批量排期','请先导入待制作的 ZIP；数量会自动填写。',parent=self.root)
            return
        try:
            slots=evenly_spaced_publish_times(start_text,end_text,len(pending),publish_time=self.bulk_time.get().strip())
        except ValueError as exc:
            messagebox.showerror('批量排期',str(exc),parent=self.root)
            return
        clock=self.bulk_time.get().strip()
        enough_days=(datetime.fromisoformat(end_text)-datetime.fromisoformat(start_text)).days+1 >= len(pending)
        timing_note=(f'每条均安排在多伦多时间 {clock}。' if enough_days else f'日期数量少于视频数量，以 {clock} 为首尾时间，在区间内均匀分布其他时间点。')
        window=tk.Toplevel(self.root)
        window.title('预览批量公开时间（多伦多）')
        window.geometry('930x610')
        window.transient(self.root)
        ttk.Label(window,text=f'日期范围：{start_text} 至 {end_text}，共 {len(pending)} 条；按当前 ZIP 顺序均匀排期。{timing_note}最远可排至本次操作时间的两年后。',wraplength=885).pack(padx=12,pady=(12,5),anchor='w')
        ttk.Label(window,text='注意：渲染完成即启动下一条，上传保持单槽；如果制作赶不上预约公开时间，YouTube 可能拒绝排期。请给第一条预留足够的制作和上传时间。',wraplength=885).pack(padx=12,pady=5,anchor='w')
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
            self.refresh_queue()
            self.status.set(f'已应用 Scheduled 排期：{len(pending)} 个 ZIP；未排期的任务保持 Unlisted。')
            window.destroy()
        ttk.Button(actions,text='取消',command=window.destroy).pack(side='left',padx=12)
        ttk.Button(actions,text='确认并应用所有预约时间',command=apply).pack(side='left',padx=12)
        window.grab_set()
    def config(self):
        profiles_data=getattr(getattr(self,'profiles',None),'data',None)
        has_fish=bool(profiles_data and profiles_data.get('fish'))
        if profiles_data is None or has_fish:
            fish=self.selection('fish',self.account)
            if not fish.get('reference'):raise ValueError('此 Fish 配置缺少声音 Reference ID，请在管理中补齐。')
            voice={'reference':fish.get('reference','')}
        else:
            # Pre-voiced Style 3 ZIPs do not require Fish credentials; Engine.run()
            # enforces credentials for any job without verified precomputed TTS.
            fish=None
            voice={'reference':''}
        channel=self.selection('channels',self.channel)
        # Auto is a bounded starting point, not a benchmark result for the user's machine.
        count=min(4,max(1,(os.cpu_count() or 4)//2)) if self.concurrency.get()=='Auto' else int(self.concurrency.get())
        visual_theme=VISUAL_STYLE_LABEL_TO_ID.get(self.visual_theme.get())
        if visual_theme is None:raise ValueError('请选择有效的视频视觉风格。')
        result={'fish':fish,'voice':voice,'channel':channel,'gpu':self.gpu_mode.get(),'visual_theme':visual_theme,'concurrency':count}
        output_var=getattr(self,'output_dir',None)
        output_dir=output_var.get().strip() if output_var is not None else ''
        if output_dir and output_dir != r'E:\FinanceVideo':
            result['output_dir']=output_dir
        return copy.deepcopy(result)
    def start(self):
        if self.busy:return
        with self.task_queue.lock:has_tasks=bool(self.task_queue.tasks)
        if not has_tasks:messagebox.showerror('队列','请导入 1–100 个 ZIP。');return
        try:config=self.config()
        except ValueError as exc:messagebox.showerror('配置未完成',str(exc));return
        last={'channels':config['channel']['id'],'gpu':config['gpu'],'visual_theme':config['visual_theme'],'visual_theme_label':self.visual_theme.get()}
        if config.get('fish'):last['fish']=config['fish']['id']
        output_var=getattr(self,'output_dir',None)
        if output_var is not None and output_var.get().strip():
            last['output_dir']=output_var.get().strip()
        self.profiles.data['last']=last;self.profiles.save()
        self.stop_event.clear();self.worker(lambda:self.task_queue.run_all(self.engine,config,self.emit,self.stop_event))
    def validate_zip(self):
        with self.task_queue.lock:
            paths=[t['zip'] for t in self.task_queue.tasks if t['status']=='queued']
        if not paths:
            messagebox.showinfo('验证 ZIP','队列中没有待验证的 ZIP。',parent=self.root)
            return
        # Read Tk widgets only on the GUI thread, never from the validation worker.
        theme=VISUAL_STYLE_LABEL_TO_ID.get(self.visual_theme.get())
        if theme is None:
            messagebox.showerror('风格','请选择有效的视频视觉风格。',parent=self.root)
            return
        def run():
            from .engine import prepare_runtime
            root=prepare_runtime(self.directory)
            for path in paths:
                self.engine.require_active()
                self.engine.validate(root,{'zip':path,'visual_theme':theme},os.environ.copy())
                precomputed=bool(getattr(self.engine,'last_validation',{}).get('precomputed_tts'))
                note='（已验证预生成 Fish 配音，无需调用 Fish API）' if precomputed else ''
                self.emit('log',Path(path).stem+'：完整输入验证通过'+note)
            self.emit('status','全部 ZIP 已验证；未调用 Fish 或 YouTube。')
        self.worker(run)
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
        win,bar,chosen,refill=self.manager('Fish Audio 配音配置（一个 API 对应一个声音）','fish')
        def edit(existing=None):
            name=simpledialog.askstring('配置名称','配置名称（例如 Finance EN）',
                initialvalue=existing['name'] if existing else '',parent=win)
            if name is None or not name.strip():return
            reference=simpledialog.askstring('声音 Reference ID','Fish Audio Voice Reference ID',
                initialvalue=existing.get('reference','') if existing else '',parent=win)
            if reference is None or not reference.strip():return
            key=simpledialog.askstring('Fish API Key',
                'Fish API Key（修改配置时留空即沿用原 Key）' if existing else 'Fish API Key',
                show='*',parent=win)
            if key is None:return
            try:
                record=self.profiles.fish_pair(name,reference,key or None,
                                               existing['id'] if existing else None)
                self.profiles.data['last']['fish']=record['id']
                self.profiles.save()
                refill()
            except ValueError as exc:
                messagebox.showerror('Fish 配置',str(exc),parent=win)
        def test():
            record=chosen()
            if record:
                from .accounts import test_fish
                self.worker(lambda:self.emit('status',test_fish(self.profiles.vault.get(record['secret']))))
        ttk.Button(bar,text='添加 API + 声音',command=edit).pack(side='left',padx=4)
        ttk.Button(bar,text='修改配置',command=lambda:edit(chosen()) if chosen() else None).pack(side='left',padx=4)
        ttk.Button(bar,text='测试连接（不合成）',command=test).pack(side='left',padx=4)
        ttk.Button(bar,text='删除',command=lambda:self.remove('fish',chosen(),refill)).pack(side='left',padx=4)
        ttk.Label(win,text='每条配置同时保存 API Key 和 Voice Reference ID；修改时留空 Key 可保留旧凭据。').pack(pady=6)
        refill()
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
    def begin_close(self):
        if self.closing:return
        self.closing=True;self.busy=True
        self.processing_stop.set();self.engine.request_processing_stop()
        self.action_states();self.status.set('正在停止后台核对，等待进程退出…')
        def finish():
            try:
                self.engine.terminate_processing_process()
                self.engine.terminate_running_process()
                if self.processing_thread and self.processing_thread.is_alive():
                    self.processing_thread.join(timeout=125)
                    if self.processing_thread.is_alive():
                        raise ValueError('后台核对尚未退出；窗口和安全锁仍保留，请稍后重试退出。')
                self.emit('close_ready',None)
            except Exception as exc:
                self.emit('close_failed',str(exc) if isinstance(exc,ValueError) else '进程未安全退出：'+type(exc).__name__)
        threading.Thread(target=finish,daemon=True).start()

    def close(self):
        if self.closing:return
        if self.busy:
            if getattr(self,'close_pending',False):return
            if not messagebox.askokcancel('退出','停止后续队列，等待已启动操作结束后退出？',parent=self.root):return
            self.close_pending=True;self.stop_event.set()
            self.status.set('等待已启动操作结束后退出；后续任务不会启动。')
            return
        self.stop_event.set();self.begin_close()

def _run_app():
    from tkinterdnd2 import TkinterDnD
    from .theme import enable_windows_dpi
    enable_windows_dpi()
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
                for i in range(100):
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
                for n in (1,5,100):
                    app.task_queue.data['tasks']=[];app.task_queue.add(paths[:n]);app.refresh_queue()
                    batch[str(n)]=len(app.task_view.get_children())
                rejected=False
                try:app.task_queue.add([paths[0]])
                except ValueError:rejected=True
                app.task_queue.data['tasks']=[];app.task_queue.save();app.refresh_queue()
                Path(smoke_path).write_text(json.dumps({'controls':controls,'primary_actions':[button.cget('text') for button in (app.start_button,app.emergency_button,app.validate_button)],'visible':bool(root.winfo_viewable()),'batch_rows':batch,'reject_101':rejected,'picker_rows':picker_rows,'drop_rows':drop_rows},ensure_ascii=False),encoding='utf-8')
            root.after(500,snapshot)
        root.mainloop()



def main():
    # An open/idle GUI must not inhibit Windows sleep. Active workers, the
    # production queue, and direct CLI runs own their power requests instead.
    return _run_app()
