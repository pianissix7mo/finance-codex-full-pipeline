#!/usr/bin/env python3
"""V2 job-isolated controller; render handoff enables overlapping video jobs."""
import argparse,json,os,sys,time
from contextlib import nullcontext
from pathlib import Path
from pipeline.io import Blocked,digest,read_json,write_json
from pipeline.contract import load_input,verify_snapshot
from pipeline.concurrency import job_lock,exclusive_file_lock
from pipeline.runtime import hydrate_credentials
from pipeline.stages import execute_stage,upload_receipt,_upload_identity
from pipeline.processing_gate import require_processing_complete
ROOT=Path(__file__).resolve().parents[1]
OPERATIONS=[(4,'FISH_AUDIO'),(5,'PROCESS_VOICE'),(6,'BIND_CARDS'),(7,'PREPARE_REMOTION'),(8,'RENDER'),(9,'MEDIA_QA'),(10,'METADATA'),(11,'SAVE_AND_UPLOAD')]

SUPPORTED_VISUAL_THEMES = frozenset(('style3', 'style4'))
LEGACY_RESUME_THEMES = frozenset(('style1', 'style2'))

def checked_visual_theme(theme, *, resumed=False):
    """Use identical style checks for first runs and persisted checkpoints."""
    if theme not in SUPPORTED_VISUAL_THEMES and not (resumed and theme in LEGACY_RESUME_THEMES):
        detail = ('Saved job contains an unsupported visual style' if resumed
                  else 'Unknown visual style')
        raise Blocked('VISUAL_THEME', detail)
    return theme

def emit(marker,**data): print('[PIPELINE] '+marker+' '+json.dumps(data,ensure_ascii=False),flush=True)

def _incoming_root_for_job(job, state):
    """Locate the extracted work/incoming/<id> folder used by this job, if any."""
    narration = (state.get('inputs') or {}).get('narration')
    if not narration:
        return None
    incoming = (job.parent.parent / 'incoming').resolve()
    try:
        path = Path(narration).resolve()
        rel = path.relative_to(incoming)
    except (OSError, ValueError):
        return None
    return incoming / rel.parts[0] if rel.parts else None


def _prune_unused_incoming(job, state):
    import shutil
    candidate = _incoming_root_for_job(job, state)
    if candidate is None or not candidate.is_dir() or candidate.is_symlink():
        return
    jobs_dir = job.parent
    if jobs_dir.is_dir():
        for other_state in jobs_dir.glob('*/pipeline_state.json'):
            if other_state.parent.resolve() == job.resolve():
                continue
            try:
                other = read_json(other_state)
            except Blocked:
                return
            if not other.get('completed') and _incoming_root_for_job(other_state.parent, other) == candidate:
                return
    shutil.rmtree(candidate, ignore_errors=True)


def cleanup_completed(job,public,state_path,state):
    import shutil
    for p in (job/'tts',public):
        if p.exists():shutil.rmtree(p)
    (job/'final.mp4').unlink(missing_ok=True)
    _prune_unused_incoming(job, state)
    state['cleanup_complete']=True
    write_json(state_path,state)

def execute(args):
    if args.resume:
        state_path=Path(args.state).resolve()
        if state_path.parent.parent != (ROOT/'work/jobs').resolve() or state_path.name!='pipeline_state.json': raise Blocked('STATE_PATH','恢复路径不合法。')
        state=read_json(state_path);run_id=state['run_id']
        if state.get('version') != 2: raise Blocked('LEGACY_TASK','V1 任务请在原 V1 软件恢复；V2 不修改原任务。')
    else:
        import re
        run_id=args.desktop_run_id
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',run_id or ''): raise Blocked('RUN_ID','缺少安全任务编号。')
        state_path=ROOT/'work/jobs'/run_id/'pipeline_state.json';state=None
        if state_path.exists(): raise Blocked('RESUME_REQUIRED','任务已存在，必须恢复同一任务。')
    job=state_path.parent;job.mkdir(parents=True,exist_ok=True)
    public=ROOT/'public/jobs'/run_id;public.mkdir(parents=True,exist_ok=True)
    with job_lock(job):
        if args.resume: state=read_json(state_path)
        if state and state.get('completed'):
            cleanup_completed(job,public,state_path,state)
            emit('PIPELINE_FINAL_STATUS',**state['result']);return 0
        if not state:
            theme=checked_visual_theme(os.getenv('FINANCE_VISUAL_THEME','style3'))
            inputs=load_input(args.input_dir,ROOT,job,visual_theme=theme)
            from pipeline.publish_schedule import normalize_publish_at
            target=normalize_publish_at(args.publish_at) if args.publish_at else None
            state={'version':2,'run_id':run_id,'inputs':inputs,'publish_at':target,'render_concurrency':int(os.getenv('FINANCE_RENDER_CONCURRENCY','8')),'visual_theme':theme,'stages':{}}
            write_json(state_path,state)
        verify_snapshot(state['inputs'])
        from process_voice import resolve_voice_speed
        resolve_voice_speed(job/'final-timing.json')
        theme=checked_visual_theme(state.get('visual_theme','style3'),resumed=True)
        ctx={'root':ROOT,'job':job,'public':public,'input':state['inputs'],'run_id':run_id,'visual_theme':theme,'privacy':'private' if state['publish_at'] else 'unlisted','publish_at':state['publish_at'],'render_concurrency':state['render_concurrency']}
        emit('JOB_LOCK_ACQUIRED',run_id=run_id,state=str(state_path))
        for number,name in OPERATIONS:
            if number in (4, 8, 11):
                verify_snapshot(state['inputs'])
            previous=state['stages'].get(str(number),{})
            if previous.get('status')=='completed':
                for item in previous['outputs']:
                    if not Path(item['path']).is_file() or digest(item['path']) != item['sha256']: raise Blocked('OUTPUT_CHANGED','已完成步骤的输出改变，停止重做。')
                emit(f'STAGE_{number}_{name}_CACHED_OK');continue
            if number==11:
                # Reconcile durable server receipt before calling upload again.
                for candidate in (job/'long-upload.json',job/'long-upload.raw.json'):
                    if candidate.is_file():
                        meta=read_json(job/'long-metadata.json')
                        identity=_upload_identity(ctx,11,job/'final.mp4',meta)
                        receipt=upload_receipt(candidate.read_text(encoding='utf-8'),ctx['privacy'],identity)
                        if os.getenv('FINANCE_DESKTOP') == '1':
                            # A confirmed upload can outlive a failed E-drive copy.
                            # Recover the copy before Stage 11 or cleanup can succeed;
                            # this path makes no upload or Fish request.
                            from studio.output import retain_mp4
                            retain_mp4(ctx,identity['media_sha256'])
                        write_json(job/'long-upload.json',receipt)
                        state['stages']['11']={'status':'completed','outputs':[{'path':str(job/'long-upload.json'),'sha256':digest(job/'long-upload.json')}]};write_json(state_path,state);break
                if state['stages'].get('11',{}).get('status')=='completed':continue
            emit(f'STAGE_{number}_{name}_START');start=time.time()
            state['stages'][str(number)]={'status':'running','started_at':start};write_json(state_path,state)
            try: outputs=execute_stage(number,ctx)
            except Exception as exc:
                state['stages'][str(number)]['status']='failed'
                state['failure_reason']=exc.data if isinstance(exc,Blocked) else {'code':'STAGE_FAILED','message':type(exc).__name__}
                write_json(state_path,state);raise
            state['stages'][str(number)]={'status':'completed','outputs':[{'path':str(p),'sha256':digest(p)} for p in outputs],'elapsed_seconds':round(time.time()-start,3)};write_json(state_path,state)
            emit(f'STAGE_{number}_{name}_OK',elapsed_seconds=round(time.time()-start,3))
        uploaded=read_json(job/'long-upload.json')
        if os.getenv('FINANCE_DESKTOP') == '1':
            # Durable upload/thumbnail receipt exists. Only the read-only background
            # checker may mark this video completed and delete intermediate media.
            state['processing_pending']=True
            state['result']={'status':'uploaded_pending','run_id':run_id,'video_url':uploaded['url'],
                             'processing':'pending','publish_at':state['publish_at']}
            write_json(state_path,state)
            emit('PIPELINE_FINAL_STATUS',**state['result'])
            return 0
        emit('PROCESSING_WAIT',video_url=uploaded['url'])
        require_processing_complete(ROOT,run_id,uploaded['video_id'],wait_seconds=3600)
        state['completed']=True;state['result']={'status':'completed','run_id':run_id,'video_url':uploaded['url'],'processing':'completed','publish_at':state['publish_at']}
        write_json(state_path,state)
        # Keep checkpoint, QA, upload receipts and E-drive MP4; delete bulky intermediates only after confirmation.
        cleanup_completed(job,public,state_path,state)
        emit('PIPELINE_FINAL_STATUS',**state['result'])
        return 0

def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true',required=True);p.add_argument('--input-dir');p.add_argument('--desktop-run-id');p.add_argument('--resume',action='store_true');p.add_argument('--state');p.add_argument('--publish-at');p.add_argument('--runtime-credentials-stdin',action='store_true');a=p.parse_args()
    try:
        if a.runtime_credentials_stdin: hydrate_credentials(sys.stdin)
        locks=Path(os.environ['FINANCE_RESOURCE_LOCK_DIR'])
        from pipeline.power import keep_awake
        # The desktop queue owns the lifetime-wide production lock. Individual
        # desktop controllers use run_id locks so video B can start immediately
        # after A has durably completed the Remotion render (stage 8).
        production_lock = (nullcontext() if os.getenv('FINANCE_DESKTOP') == '1'
                           else exclusive_file_lock(locks/'v2-production.lock',wait=False))
        with production_lock, keep_awake():
            return execute(a)
    except Exception as exc:
        data=exc.data if isinstance(exc,Blocked) else {'code':'UNEXPECTED_ERROR','message':type(exc).__name__}
        emit('PIPELINE_FINAL_STATUS',status='blocked',reason=data['code'],detail=data);return 2
if __name__=='__main__':sys.exit(main())

