"""Atomic local queue, one worker, immutable job configs and safe failure stops."""
import copy,json,os,time,uuid,threading
from pathlib import Path

class TaskQueue:
    def __init__(self,directory):
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.path=self.directory/'queue-v2.json';self.lock=threading.RLock()
        self.data=json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'version':2,'tasks':[]}
        for task in self.tasks:
            if task['status'] in ('running','paused'):
                # An already-confirmed upload gets read-only status checks only.
                path=self.directory/'tasks'/(task['id']+'.json')
                try:
                    config=json.loads(path.read_text(encoding='utf-8'))
                    state_path=Path(config['state'])
                    state=json.loads(state_path.read_text(encoding='utf-8'))
                    confirmed=(config.get('result',{}).get('status')=='uploaded_pending'
                               and state.get('stages',{}).get('11',{}).get('status')=='completed'
                               and state.get('run_id')==config.get('run_id'))
                except (KeyError,TypeError,ValueError,OSError):
                    confirmed=False
                if confirmed:
                    task['status']='processing';task['stage']='上传已确认；重启后只核对 Processing'
                else:
                    task['status']='blocked';task['stage']='软件中断；需核对外部请求，禁止自动重传'
        self.save()
    @property
    def tasks(self):return self.data['tasks']
    def save(self):
        with self.lock:
            temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(self.data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(temp,self.path)
    def add(self,paths):
        with self.lock:
            if len(self.tasks)+len(paths)>30:raise ValueError('一次队列最多 30 个 ZIP。请先清除已结束的任务。')
            for path in paths:
                p=Path(path).resolve()
                if not p.is_file() or p.suffix.lower()!='.zip':raise ValueError('只能导入已有的 ZIP 文件。')
            for path in paths:self.tasks.append({'id':uuid.uuid4().hex,'zip':str(Path(path).resolve()),'title':Path(path).stem,'status':'queued','stage':'等待验证','elapsed':0,'url':''})
            self.save()
    def remove(self,ident):
        with self.lock:
            task=next(x for x in self.tasks if x['id']==ident)
            if task['status']!='queued':raise ValueError('只能删除尚未开始的任务。')
            self.tasks.remove(task);self.save()
    def clear_finished(self):
        with self.lock:self.data['tasks']=[x for x in self.tasks if x['status'] not in ('completed','failed')];self.save()
    def move(self,ident,offset):
        with self.lock:
            i=next(i for i,x in enumerate(self.tasks) if x['id']==ident);j=i+offset
            if not 0<=j<len(self.tasks):return
            if self.tasks[i]['status']!='queued' or self.tasks[j]['status']!='queued':raise ValueError('只能调整未开始任务的顺序。')
            self.tasks[i],self.tasks[j]=self.tasks[j],self.tasks[i];self.save()
    def set_bulk_schedule(self, ordered_ids, publish_times):
        """Atomically assign frozen publication timestamps to exactly the queued items."""
        with self.lock:
            pending = [task for task in self.tasks if task['status'] == 'queued']
            if not pending or [task['id'] for task in pending] != list(ordered_ids):
                raise ValueError('待制作队列已变化，请重新预览批量排期。')
            if len(publish_times) != len(pending):
                raise ValueError('批量排期数量与待制作 ZIP 数量不匹配。')
            for task, value in zip(pending, publish_times):
                task['publish_at'] = value
                task['stage'] = '预约公开：' + value
            self.save()
    def run_all(self,engine,defaults,emit,stop_event):
        from pipeline.power import keep_awake
        with keep_awake():
            return self._run_all(engine,defaults,emit,stop_event)
    def _run_all(self,engine,defaults,emit,stop_event):
        for task in list(self.tasks):
            if stop_event.is_set():return
            if any(item['status']=='blocked' for item in self.tasks):
                emit('status','后台 Processing 存在待对账任务；后续制作暂停以保护上传。')
                return
            if task['status'] in ('completed','processing'):continue
            if task['status'] in ('blocked','failed'):
                emit('status','队列有未处理的失败／待对账任务。请先核对日志，必要时清理后重新导入 ZIP。')
                return
            if task['status']!='queued':continue
            path=engine.jobs/(task['id']+'.json')
            if not path.exists():
                config=copy.deepcopy(defaults);config['zip']=task['zip'];config['run_id']='desktop-'+task['id']
                if 'publish_at' in task:config['publish_at']=task['publish_at']
                engine.save(path,config)
            start=time.monotonic();task.update(status='running',stage='验证与制作',started_at=time.time());self.save();emit('queue',None)
            original=engine.emit
            def update(kind,value):
                if kind=='status':task['stage']=value
                if kind=='url':task['url']=value
                if kind=='title':task['title']=value
                task['elapsed_live']=int(time.monotonic()-start)
                self.save();emit('queue',None);original(kind,value)
            engine.emit=update
            try:
                result=engine.run(resume=path)
                if isinstance(result,dict) and result.get('status')=='uploaded_pending':
                    task.update(status='processing',stage='已上传；后台核对 Processing',url=result['video_url'])
                else:
                    task.update(status='completed',stage='Processing 完成')
            except Exception as exc:
                config=json.loads(path.read_text(encoding='utf-8'))
                result=config.get('result',{});task['stage']=str(result.get('reason',str(exc) if isinstance(exc,ValueError) else '操作失败：'+type(exc).__name__))
                root=Path(config['runtime']) if config.get('runtime') else None
                job=root/'work/jobs'/config['run_id'] if root else None
                uncertain=False
                if job:
                    # Pending Fish files indicate a request might have been charged.
                    uncertain=any((job/'tts').glob('*.pending'))
                    attempt=job/'stage_11.external-attempt.json'
                    if attempt.exists():
                        record=json.loads(attempt.read_text(encoding='utf-8'))
                        uncertain=uncertain or record.get('status') not in ('transport_not_sent','request_rejected')
                    uncertain=uncertain or (job/'long-upload.json').exists()
                    uncertain=uncertain or result.get('reason')=='UNEXPECTED_ERROR'
                    state=job/'pipeline_state.json'
                    if state.exists():
                        checkpoint=json.loads(state.read_text(encoding='utf-8'))
                        # A killed Fish process without a receipt must be inspected, even with no pending file yet.
                        uncertain=uncertain or checkpoint.get('stages',{}).get('4',{}).get('status')=='running'
                task['status']='blocked' if uncertain else 'failed'
                emit('log','任务 '+task['title']+'：'+task['stage'])
                if uncertain:emit('status','队列已停止：保留外部请求结果与检查点；请先核对 Fish／YouTube，避免重复收费或上传。')
            finally:
                engine.emit=original;task['elapsed']+=int(time.monotonic()-start);task.pop('elapsed_live',None);task.pop('started_at',None);self.save();emit('queue',None)
            if task['status'] in ('blocked','failed'):
                emit('status','队列已停止：上一条视频失败，后续 ZIP 不再启动 Fish Audio。请核对日志，重做需清理后重新导入 ZIP。')
                return



