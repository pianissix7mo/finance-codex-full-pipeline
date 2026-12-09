"""Atomic local queue, bounded render handoff and immutable per-video configs."""
import copy,json,os,time,uuid,threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
from studio.input_order import filename_sort_key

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
            if len(self.tasks)+len(paths)>100:raise ValueError('一次队列最多 100 个 ZIP。请先清除已结束的任务。')
            for path in paths:
                p=Path(path).resolve()
                if not p.is_file() or p.suffix.lower()!='.zip':raise ValueError('只能导入已有的 ZIP 文件。')
            # Sort only the new import; preserve existing manual order and schedules.
            for path in sorted(paths, key=filename_sort_key):self.tasks.append({'id':uuid.uuid4().hex,'zip':str(Path(path).resolve()),'title':Path(path).stem,'status':'queued','stage':'等待验证','elapsed':0,'url':''})
            self.save()
    def remove(self,ident):
        with self.lock:
            task=next(x for x in self.tasks if x['id']==ident)
            if task['status']!='queued':raise ValueError('只能删除尚未开始的任务。')
            self.tasks.remove(task);self.save()
    def delete_task(self, ident):
        """Remove only a selected queue record; never delete its ZIP, cache or upload."""
        with self.lock:
            task = next((t for t in self.tasks if t['id'] == ident), None)
            if task is None:
                raise ValueError('所选任务已不存在，请刷新队列。')
            if task['status'] not in ('queued', 'completed', 'failed', 'blocked'):
                raise ValueError('正在制作或 YouTube Processing 中的任务不能删除，请等待完成或先核对结果。')
            self.tasks.remove(task)
            self.save()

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
        from pipeline.concurrency import exclusive_file_lock
        # Hold one production lifetime lock while any render/QA/upload worker
        # is alive. Emergency cleanup must never remove an active job.
        with exclusive_file_lock(self.directory/'locks/v2-production.lock',wait=False), keep_awake():
            if callable(getattr(type(engine),'spawn',None)):
                return self._run_pipelined(engine,defaults,emit,stop_event)
            # Lightweight mock engines in legacy tests remain sequential.
            return self._run_all(engine,defaults,emit,stop_event)

    def _run_pipelined(self, engine, defaults, emit, stop_event):
        """Start B on A's durable Stage 8 receipt, NOT after upload or Processing.

        Up to three independent per-video controllers may coexist (one rendering,
        older videos doing QA/upload). Upload requests remain single-slot. All
        workers finish before this queue releases the production lock.
        """
        failed=threading.Event()
        futures=[]
        max_active=3
        previous_render=None

        def process_task(task, path, render_done, started):
            def forward(kind, value):
                field={'status':'stage','url':'url','title':'title'}.get(kind)
                if field:
                    with self.lock:
                        changed=task.get(field)!=value
                        if changed:
                            task[field]=value
                            self.save()
                    if changed:emit('queue',None)
                emit(kind,value)

            worker=None
            try:
                worker=engine.spawn(forward)
                while True:
                    try:
                        result=worker.run(resume=path,on_render_confirmed=render_done.set)
                        break
                    except Exception:
                        # One FULL restart, not a stage-only resume. Never erase
                        # Fish pending requests or evidence of a possible upload.
                        if (task.get('retry_count',0) or stop_event.is_set()
                                or (getattr(engine,'_abort',None) is not None
                                    and engine._abort.is_set())):
                            raise
                        try:
                            config=json.loads(path.read_text(encoding='utf-8'))
                            reason = config.get('result', {}).get('reason', '')
                            if (
                                reason in (
                                    'MATH_BOARD_OVERFLOW', 'MATH_TITLE_OVERFLOW',
                                    'MATH_SVG_OVERFLOW', 'MATH_PREFLIGHT_FAILED',
                                    'PRECOMPUTED_TTS_INVALID', 'MANIFEST_INVALID',
                                    'OUTPUT_DRIVE_UNAVAILABLE', 'OUTPUT_DISK_FULL',
                                    'OUTPUT_NOT_WRITABLE',
                                )
                                or reason.startswith(('SLIDESHOW_', 'MATH_'))
                            ):
                                raise ValueError('确定性输入/配置错误；保留检查点，禁止自动重做：' + reason)
                            checkpoint = Path(config['state']) if config.get('state') else None
                            stages = json.loads(checkpoint.read_text(encoding='utf-8')).get('stages', {}) if checkpoint and checkpoint.is_file() else {}
                            resume_only = stages.get('4', {}).get('status') == 'completed'
                            if resume_only:
                                if stages.get('11'):
                                    raise ValueError('上传阶段已启动；保留检查点，需人工核对。')
                                config.pop('result', None)
                            else:
                                from .cache import reset_task_cache_for_retry
                                reset_task_cache_for_retry(self.directory,task['id'],config)
                                config.pop('state',None)
                                config.pop('result',None)
                                config.pop('mp4',None)
                            engine.save(path,config)
                        except (OSError,ValueError,TypeError) as safe_error:
                            emit('log','无法安全自动重做：'+str(safe_error))
                            raise
                        with self.lock:
                            task['retry_count']=1
                            task['stage']='首次制作失败；复用已完成的配音和中间产物（2/2）' if resume_only else '首次制作失败；已清理本条生成缓存，重新从头制作（2/2）'
                            self.save()
                        emit('queue',None)
                        emit('log','任务 '+task['title']+('：从未完成阶段恢复，不重新配音。' if resume_only else '：开始唯一一次整条重做（包括 Fish Audio / Render / QA）。'))
                        emit('status','仅重做失败视频一次；原始 ZIP、频道和预约时间不变。')
                with self.lock:
                    if isinstance(result,dict) and result.get('status')=='uploaded_pending' and result.get('video_url'):
                        task.update(status='processing',stage='已上传；后台核对 Processing',
                                    url=result['video_url'])
                    elif isinstance(result,dict) and result.get('status')=='completed':
                        task.update(status='completed',stage='Processing 完成')
                    else:
                        raise ValueError('视频控制器没有返回已确认的上传回执')
            except Exception as exc:
                # Never blindly retry Fish or YouTube after ambiguous paid calls.
                try:
                    config=json.loads(path.read_text(encoding='utf-8'))
                    status=str(config.get('result',{}).get('reason') or
                               (str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
                    root=Path(config['runtime']) if config.get('runtime') else None
                    job=root/'work/jobs'/config['run_id'] if root else None
                    uncertain=False
                    if job:
                        uncertain=any((job/'tts').glob('*.pending'))
                        attempt=job/'stage_11.external-attempt.json'
                        if attempt.exists():
                            record=json.loads(attempt.read_text(encoding='utf-8'))
                            uncertain=uncertain or record.get('status') not in ('transport_not_sent','request_rejected')
                        uncertain=uncertain or (job/'long-upload.json').exists()
                        uncertain=uncertain or config.get('result',{}).get('reason')=='UNEXPECTED_ERROR'
                        state=job/'pipeline_state.json'
                        if state.exists():
                            checkpoint=json.loads(state.read_text(encoding='utf-8'))
                            uncertain=uncertain or checkpoint.get('stages',{}).get('4',{}).get('status')=='running'
                except (OSError,KeyError,ValueError,TypeError):
                    status='任务状态无法确认；保留所有回执，需人工核对'
                    uncertain=True
                with self.lock:
                    task['status']='blocked' if uncertain else 'failed'
                    task['stage']=('重做一次仍失败：' if task.get('retry_count') else '')+status
                failed.set()
                emit('log','任务 '+task['title']+'：'+status)
                emit('status','有视频失败或待对账；不再启动新的 Fish 请求。已启动的其它视频会先安全结束。')
            finally:
                render_done.set()
                if worker is not None:
                    engine.release_worker(worker)
                with self.lock:
                    task['elapsed']+=int(time.monotonic()-started)
                    task.pop('elapsed_live',None)
                    task.pop('started_at',None)
                    self.save()
                emit('queue',None)

        with ThreadPoolExecutor(max_workers=max_active,thread_name_prefix='v2-video') as pool:
            for task in list(self.tasks):
                if previous_render is not None:
                    # Not time-based: wait for stage-8 completion or failure.
                    while not previous_render.wait(0.1):
                        if stop_event.is_set() or failed.is_set():break
                if stop_event.is_set() or failed.is_set():break
                with self.lock:
                    if any(t['status'] in ('blocked','failed') for t in self.tasks):
                        break
                    if task['status'] in ('completed','processing'):continue
                    if task['status']!='queued':break
                # Bound unfinished post-render jobs to avoid disk/network buildup.
                while sum(not future.done() for future in futures)>=max_active:
                    if stop_event.is_set() or failed.is_set():break
                    wait(futures,timeout=0.15,return_when=FIRST_COMPLETED)
                if stop_event.is_set() or failed.is_set():break
                with self.lock:
                    if any(t['status'] in ('blocked','failed') for t in self.tasks):
                        break
                    path=engine.jobs/(task['id']+'.json')
                    if not path.exists():
                        config=copy.deepcopy(defaults)
                        config.update(zip=task['zip'],run_id='desktop-'+task['id'])
                        if 'publish_at' in task:config['publish_at']=task['publish_at']
                        engine.save(path,config)
                    started=time.monotonic()
                    task.update(status='running',stage='验证与制作',
                                started_at=time.time())
                    self.save()
                emit('queue',None)
                render_done=threading.Event()
                futures.append(pool.submit(process_task,task,path,render_done,started))
                previous_render=render_done
            # Pool lifetime joins ALL active uploads before releasing safety lock.
            for future in futures:
                future.result()
        if failed.is_set():
            emit('status','队列停止：请核对失败视频的日志和上传回执。')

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
                field={'status':'stage','url':'url','title':'title'}.get(kind)
                if field:
                    with self.lock:
                        changed=task.get(field)!=value
                        if changed:
                            task[field]=value;self.save()
                    if changed:emit('queue',None)
                original(kind,value)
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



