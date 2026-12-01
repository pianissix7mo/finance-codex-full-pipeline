"""Task-isolated V2 controllers and read-only background processing probes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
import threading
from .bundle import inspect_bundle


def data_directory():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'.local/share')))/'FinanceVideoStudio'


def app_payload():
    return Path(sys.executable).parent/'payload' if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]


def _prune_stale_runtimes(directory, keep_root):
    """Remove unused older runtime snapshots without touching any active or resumable task."""
    runtime_dir = Path(directory) / 'runtime'
    if not runtime_dir.is_dir() or runtime_dir.is_symlink():
        return
    in_use = {Path(keep_root).resolve()}
    tasks_dir = Path(directory) / 'tasks'
    if tasks_dir.is_dir():
        for task_file in tasks_dir.glob('*.json'):
            try:
                cfg = json.loads(task_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                return
            runtime = cfg.get('runtime')
            if runtime:
                in_use.add(Path(runtime).resolve())
    for child in runtime_dir.iterdir():
        if child.is_symlink() or (hasattr(child, 'is_junction') and child.is_junction()):
            continue
        if child.is_dir() and child.resolve() not in in_use:
            shutil.rmtree(child, ignore_errors=True)


def prepare_runtime(directory):
    source = app_payload()
    identity = inspect_bundle(source)
    root = Path(directory)/'runtime'/identity
    if source.resolve() == root.resolve(): return root
    if not (root/'studio-build.json').exists():
        temp = root.with_name(root.name+'.install')
        if temp.exists(): shutil.rmtree(temp)
        temp.mkdir(parents=True)
        for name in ('scripts','studio','src','node_modules','package.json','package-lock.json','requirements.txt','tsconfig.json','studio-build.json'):
            path=source/name
            if path.is_dir(): shutil.copytree(path,temp/name)
            elif path.is_file(): shutil.copy2(path,temp/name)
        root.parent.mkdir(parents=True,exist_ok=True);os.replace(temp,root)
    inspect_bundle(root)
    _prune_stale_runtimes(directory, root)
    return root


def environment(root, directory, config):
    env=os.environ.copy()
    # Drop historical credentials and all model credentials before controller launch.
    for name in list(env):
        if name.startswith(('FISH_','YOUTUBE_','OPENAI_','ANTHROPIC_','GEMINI_')): env.pop(name)
    # Explicit per-task style; stale inherited variables cannot silently change a batch.
    theme=config.get('visual_theme','style3')
    # Allow retired styles only for existing frozen jobs, never fresh inputs.
    legacy_checkpoint=(theme in ('style1','style2') and config.get('state')
                       and Path(config['state']).is_file())
    if theme not in ('style3','style4') and not legacy_checkpoint:
        raise ValueError('Unsupported visual style for new jobs: '+str(theme))
    payload=app_payload()
    bins=[payload/'python',payload/'node',payload/'ffmpeg']
    env.update(FINANCE_DESKTOP='1',FINANCE_GPU_MODE=config['gpu'],
               FINANCE_RENDER_CONCURRENCY=str(config.get('concurrency',8)),
               FINANCE_VISUAL_THEME=theme,
               FINANCE_RESOURCE_LOCK_DIR=str(Path(directory)/'locks'),
               EXPECTED_FINANCE_CHANNEL_ID=config['channel']['channel_id'],
               PYTHONPATH=str(root),PYTHONUTF8='1',PYTHONUNBUFFERED='1',
               PATH=os.pathsep.join(map(str,bins))+os.pathsep+env.get('PATH',''))
    output_dir = str(config.get('output_dir') or '').strip()
    if output_dir:
        env['FINANCE_OUTPUT_DIR'] = output_dir
    else:
        env.pop('FINANCE_OUTPUT_DIR', None)
    return env


def python_executable():
    path=app_payload()/'python'/'python.exe'
    return str(path) if path.exists() else sys.executable

class Engine:
    def __init__(self,directory,profiles,emit):
        self.directory=Path(directory);self.profiles=profiles;self.emit=emit;self.process=None
        self._process_guard=threading.RLock()
        self._abort=threading.Event()
        self._processing_guard=threading.RLock()
        self._processing_abort=threading.Event()
        self.processing_process=None
        self.jobs=self.directory/'tasks';self.jobs.mkdir(parents=True,exist_ok=True)
        self._worker_lock=threading.RLock()
        self._workers={id(self):self}
        self._render_lock=threading.RLock()
        self._render_owner={'worker':None}
    def spawn(self, emitter):
        """Task-isolated controller with shared abort, process registry and render UI."""
        worker=Engine(self.directory,self.profiles,emitter)
        worker._abort=self._abort
        worker._worker_lock=self._worker_lock
        worker._workers=self._workers
        worker._render_lock=self._render_lock
        worker._render_owner=self._render_owner
        with self._worker_lock:
            self._workers[id(worker)]=worker
        return worker
    def release_worker(self, worker):
        with self._worker_lock:
            # Keep a failed-to-stop child reachable for a later emergency retry.
            if worker.process is None or worker.process.poll() is not None:
                self._workers.pop(id(worker),None)
    def _render_update(self, data):
        # Earlier video's QA/upload must not blank newer video's live render bar.
        with self._render_lock:
            if self._render_owner['worker'] is self:
                self.emit('render_progress',data)
    def _render_begin(self):
        with self._render_lock:
            self._render_owner['worker']=self
            self.emit('render_progress',{'percent':0,'frames':0,'total':0})
    def _render_end(self):
        with self._render_lock:
            if self._render_owner['worker'] is self:
                self.emit('render_progress',{'percent':0,'frames':0,'total':0,'active':False})
                self._render_owner['worker']=None
    def request_abort(self):
        self._abort.set()
    def clear_abort(self):
        self._abort.clear()
    def require_active(self):
        if self._abort.is_set():
            raise ValueError('任务已由紧急停止按钮中止。')
    def terminate_running_process(self):
        # Called off the Tk UI thread; never kill unrelated Python or FFmpeg processes.
        from pipeline.io import terminate_process_tree
        # Emergency stop must terminate ALL concurrent video controllers.
        with self._worker_lock:
            workers=list(self._workers.values())
        for worker in workers:
            with worker._process_guard:
                process=worker.process
            if process and process.poll() is None:
                terminate_process_tree(process)
    def terminate_processing_process(self):
        self.request_processing_stop()
        from pipeline.io import terminate_process_tree
        with self._processing_guard:
            process=self.processing_process
        if process and process.poll() is None:
            terminate_process_tree(process)

    def request_processing_stop(self):
        # Latch before taking the launch guard: a late probe must not start
        # after shutdown has already inspected the process registry.
        self._processing_abort.set()

    def clear_processing_stop(self):
        with self._processing_guard:
            if self.processing_process and self.processing_process.poll() is None:
                raise ValueError('后台 Processing 进程尚未退出。')
            self._processing_abort.clear()

    def finalize_processing(self, task_id):
        """One credential-protected read-only probe for a confirmed upload."""
        config_path=self.jobs/(task_id+'.json')
        config=json.loads(config_path.read_text(encoding='utf-8'))
        root=Path(config['runtime'])
        inspect_bundle(root)
        token=self.profiles.vault.get(config['channel']['secret'])
        env=environment(root,self.directory,config)
        command=[python_executable(),'-B',str(root/'scripts/finalize_processing.py'),
                 '--run-id',config['run_id'],'--runtime-credentials-stdin']
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        with self._processing_guard:
            if self._processing_abort.is_set() or self._abort.is_set():
                raise ValueError('后台 Processing 核对已停止。')
            process=subprocess.Popen(command,cwd=root,env=env,stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                     text=True,encoding='utf-8',errors='replace',
                                     creationflags=creationflags)
            self.processing_process=process
        try:
            from pipeline.io import child_process_job
            with child_process_job(process):
                try:
                    stdout,_=process.communicate(
                        json.dumps({'YOUTUBE_FINANCE_TOKEN_JSON':token})+'\n',timeout=120)
                except subprocess.TimeoutExpired:
                    return {'status':'pending','reason':'PROCESSING_QUERY_TIMEOUT'}
            result_lines=[line.split('PROCESSING_RESULT ',1)[1] for line in stdout.splitlines()
                          if line.startswith('PROCESSING_RESULT ')]
            if not result_lines:
                return {'status':'pending','reason':'PROCESSING_QUERY_UNAVAILABLE'}
            result=json.loads(result_lines[-1])
            if result.get('status') not in ('pending','blocked','completed'):
                return {'status':'pending','reason':'PROCESSING_QUERY_UNAVAILABLE'}
            return result
        finally:
            from pipeline.io import terminate_process_tree
            terminate_process_tree(process)
            for stream in (process.stdin,process.stdout,process.stderr):
                if stream and not stream.closed:stream.close()
            with self._processing_guard:
                if self.processing_process is process:self.processing_process=None

    def save(self,path,config):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(tmp,path)
    def validate(self,root,config,env):
        command=[python_executable(),'-B',str(root/'studio/validate_zip.py'),config['zip'],'--root',str(root),'--visual-theme',config.get('visual_theme','style3')]
        # Offline batch validation does not call environment(), so it must expose
        # the portable FFmpeg tools here as well (HOOK validation uses ffprobe/ffmpeg).
        validation_env=env.copy()
        ffmpeg_dir=app_payload()/'ffmpeg'
        if ffmpeg_dir.is_dir():
            validation_env['PATH']=str(ffmpeg_dir)+os.pathsep+validation_env.get('PATH','')
        with self._process_guard:
            self.require_active()
            process=subprocess.Popen(command,cwd=root,env=validation_env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                     text=True,encoding='utf-8',errors='replace',
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            self.process=process
        try:
            from pipeline.io import child_process_job
            with child_process_job(process):
                stdout,_=process.communicate()
        finally:
            from pipeline.io import terminate_process_tree
            terminate_process_tree(process)
            for stream in (process.stdout,process.stderr):
                if stream and not stream.closed:stream.close()
            with self._process_guard:
                if self.process is process:self.process=None
        self.require_active()
        if process.returncode:raise ValueError(stdout.strip() or 'ZIP 验证失败')
        data=json.loads(stdout.splitlines()[-1]);self.last_validation=data;self.emit('title',data['title']);return data['input_dir']
    def run(self,config=None,resume=None,on_render_confirmed=None):
        self.require_active()
        path=Path(resume) if resume else self.jobs/(uuid.uuid4().hex+'.json')
        if resume: config=json.loads(path.read_text(encoding='utf-8'))
        config.pop('result',None)
        self.emit('status','检查环境和冻结任务配置…')
        root=Path(config['runtime']) if config.get('runtime') else prepare_runtime(self.directory)
        inspect_bundle(root)
        if config.get('state') and Path(config['state']).is_file():
            completed=json.loads(Path(config['state']).read_text(encoding='utf-8'))
            if completed.get('completed') and completed.get('cleanup_complete') is True:
                config['result']=completed['result'];self.save(path,config);self.emit('url',completed['result']['video_url']);return config['result']
        config['runtime']=str(root)
        self.save(path,config)
        env=environment(root,self.directory,config)
        input_dir = None
        self.last_validation = {}
        if not (resume and config.get('state')):
            input_dir = self.validate(root,config,env)
        if not 1 <= int(config.get('concurrency',8)) <= min(8,os.cpu_count() or 1):
            raise ValueError('渲染并发超过本机可用 CPU 数量；请为新任务选择 Auto 或较低并发。')
        from .output import check_output_root
        check_output_root(base_override=config.get('output_dir'))
        # Validate channel before any paid Fish request, using exactly frozen credentials.
        token=json.loads(self.profiles.vault.get(config['channel']['secret']))
        from .accounts import verify_channel
        verify_channel(token,config['channel']['channel_id'])
        self.require_active()
        saved_state = Path(config['state']) if config.get('state') else None
        resuming_state = bool(resume and saved_state and saved_state.is_file())
        if not resuming_state and input_dir is None:
            input_dir = self.validate(root,config,env)
        credentials={'YOUTUBE_FINANCE_TOKEN_JSON':json.dumps(token)}
        fish_cfg = config.get('fish')
        voice_ref = (config.get('voice') or {}).get('reference')
        if fish_cfg and fish_cfg.get('secret') and voice_ref:
            credentials['FISH_AUDIO_API_KEY'] = self.profiles.vault.get(fish_cfg['secret'])
            credentials['FISH_AUDIO_REFERENCE_ID'] = voice_ref
        else:
            stage4_done = False
            if resuming_state:
                try:
                    stage4_done = json.loads(saved_state.read_text(encoding='utf-8')).get('stages', {}).get('4', {}).get('status') == 'completed'
                except (OSError, ValueError):
                    stage4_done = False
            if not self.last_validation.get('precomputed_tts') and not stage4_done:
                raise ValueError('此 ZIP 不含预生成 Fish 配音，请先配置并选择 Fish 配音配置（API + 声音）。')
        command=[python_executable(),'-B',str(root/'scripts/run_pipeline.py'),'--execute','--runtime-credentials-stdin']
        if resuming_state:
            command += ['--resume','--state',config['state']]
        else:
            config.setdefault('run_id', 'desktop-'+path.stem)
            config['state'] = str(root/'work/jobs'/config['run_id']/'pipeline_state.json')
            command += ['--input-dir',input_dir,'--desktop-run-id',config['run_id']]
            if config.get('publish_at'): command += ['--publish-at',config['publish_at']]
        self.save(path,config)
        with self._process_guard:
            self.require_active()
            self.process=subprocess.Popen(command,cwd=root,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            process=self.process
        from pipeline.io import child_process_job
        try:
            with child_process_job(process):
                self.process.stdin.write(json.dumps(credentials)+'\n');self.process.stdin.close()
                secrets=[credentials.get('FISH_AUDIO_API_KEY',''),* [str(token.get(k,'')) for k in ('token','refresh_token','client_secret')]]
                render_confirmed=False
                for line in process.stdout:
                    for secret in secrets:
                        if secret: line=line.replace(secret,'[REDACTED]')
                    # Frame updates are emitted live by Remotion, not estimated from time.
                    # Avoid filling the GUI log with an entry for every 1% increment.
                    if 'REMOTION_RENDER_RESET' in line:
                        self._render_update({'percent':0,'frames':0,'total':0})
                        continue
                    if 'REMOTION_RENDER_PROGRESS ' in line:
                        detail=json.loads(line.split('REMOTION_RENDER_PROGRESS ',1)[1])
                        self._render_update(detail)
                        continue
                    if '[PIPELINE] STAGE_8_RENDER_START ' in line:
                        self._render_begin()
                    if '[PIPELINE] STAGE_8_RENDER_OK ' in line or '[PIPELINE] STAGE_8_RENDER_CACHED_OK ' in line:
                        # Render output and SHA are committed in pipeline_state.json.
                        # No new Fish request starts until this durable marker is seen.
                        if on_render_confirmed is not None and not render_confirmed:
                            render_confirmed=True
                            on_render_confirmed()
                    if '[PIPELINE] STAGE_9_MEDIA_QA_START ' in line or 'PIPELINE_FINAL_STATUS ' in line:
                        self._render_end()
                    self.emit('log',line.rstrip())
                    if 'JOB_LOCK_ACQUIRED ' in line:
                        detail=json.loads(line.split('JOB_LOCK_ACQUIRED ',1)[1]);config['state']=detail['state'];config['run_id']=detail['run_id'];self.save(path,config)
                    if line.startswith('LOCAL_MP4_SAVED '):
                        config['mp4']=line.split(' ',1)[1].strip();self.save(path,config);self.emit('mp4',config['mp4'])
                    if 'GPU_RENDER_STATUS ' in line: self.emit('gpu',line.split('GPU_RENDER_STATUS ',1)[1].strip())
                    if 'STAGE_' in line: self.emit('status',line.strip())
                    if 'PROCESSING_WAIT ' in line:
                        detail=json.loads(line.split('PROCESSING_WAIT ',1)[1]);self.emit('url',detail['video_url']);self.emit('status','YouTube Processing 等待确认…')
                    if 'YOUTUBE_PROCESSING_CHECK ' in line:
                        detail=json.loads(line.split('YOUTUBE_PROCESSING_CHECK ',1)[1]);self.emit('status','YouTube Processing：'+detail['processing_status'])
                    if 'PIPELINE_FINAL_STATUS ' in line:
                        detail=json.loads(line.split('PIPELINE_FINAL_STATUS ',1)[1]);config['result']=detail;self.save(path,config)
                code=process.wait()
        finally:
            from pipeline.io import terminate_process_tree
            terminate_process_tree(process)
            for stream in (process.stdin,process.stdout):
                if stream and not stream.closed:stream.close()
            with self._process_guard:
                if self.process is process:self.process=None
            self._render_end()
        self.require_active()
        retained=root/'work/retained'/((config.get('run_id') or '')+'.json')
        if retained.is_file(): config['mp4']=json.loads(retained.read_text(encoding='utf-8'))['path'];self.save(path,config)
        if config.get('mp4'): self.emit('mp4',config['mp4'])
        result=config.get('result',{})
        if code == 0 and result.get('status') == 'uploaded_pending':
            self.emit('url',result['video_url'])
            self.emit('status','上传与本地保存成功；YouTube Processing 后台确认中')
            return result
        if code == 0 and result.get('status') == 'completed':
            self.emit('url',result.get('video_url',''))
            snapshot=root/'work/upload_events'/config['run_id']/'processing.json'
            publication=json.loads(snapshot.read_text(encoding='utf-8')).get('publication_state') if snapshot.exists() else None
            label='已确认公开' if publication == 'public_confirmed' else ('已预约公开 '+str(config['publish_at']) if publication == 'scheduled_confirmed' else 'Unlisted 已确认' if publication == 'unlisted_confirmed' else '公开状态尚未确认')
            self.emit('status','上传完成；Processing 完成；'+label)
            return result
        else:
            raise ValueError('任务未完成；请核对日志与外部请求状态，避免重复收费或上传。'+str(result.get('reason','请查看下方日志。')))

