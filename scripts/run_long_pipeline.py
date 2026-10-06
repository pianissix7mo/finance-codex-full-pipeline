#!/usr/bin/env python3
"""Long-only Finance orchestrator: checkpointed AUTO_CONTINUE through safe unlisted upload."""
from __future__ import annotations
import argparse, json, re, subprocess, sys, time, uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from scripts.publish_finance import UploadBlocked,UploadUncertain,canonical_sha256,publish_long,sha256,write_json_atomic

STAGES=['PREFLIGHT','FREEZE_NARRATION','GENERATE_CLEAN_IMAGES','GENERATE_THUMBNAIL','SEMANTIC_PACKAGE','PREZIP_QA','PREZIP_VALIDATE','PREZIP_PACKAGE','VALIDATE_FISH_MANIFEST','FISH_AUDIO','PROCESS_VOICE','BIND_CARDS','PREPARE_REMOTION','RENDER','VALIDATE_FINAL_MEDIA','FINAL_VISUAL_QA','MATERIALIZE_METADATA','UPLOAD_LONG','COMPLETE']
IMAGE_EXTS={'.png','.jpg','.jpeg','.webp'}

class PipelineBlocked(RuntimeError):
    def __init__(self,code,message,stage=None): super().__init__(f'{code}: {message}'); self.code=code; self.message=message; self.stage=stage

def emit(marker,**data): print('[LONG] '+marker+(' '+json.dumps(data,ensure_ascii=False,separators=(',',':')) if data else ''),flush=True)
def ref(root,p):
    p=Path(p).resolve()
    try:return p.relative_to(root.resolve()).as_posix()
    except ValueError:return str(p)
def resolve(root,v):
    p=Path(v); return p if p.is_absolute() else root/p
def narration(prezip): return prezip/'original_narration.txt'
def run(cmd,root): subprocess.run(cmd,cwd=root,check=True)
def save(path,state): state['updated_at']=time.time(); write_json_atomic(path,state)
def fingerprint(root,prezip,nsha): return canonical_sha256({'prezip':ref(root,prezip),'narration_sha256':nsha})

def create_initial_state(root,prezip,run_id=None):
    n=narration(prezip)
    if not n.is_file(): raise PipelineBlocked('NARRATION_MISSING',str(n),0)
    nsha=sha256(n); rid=run_id or time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+nsha[:8]+'-'+uuid.uuid4().hex[:6]
    job=root/'work/jobs'/rid; sp=job/'pipeline_state.json'
    if sp.exists(): raise PipelineBlocked('RUN_ID_EXISTS',str(sp),0)
    state={'schema_version':1,'run_id':rid,'input_fingerprint':fingerprint(root,prezip,nsha),'prezip_dir':ref(root,prezip),'narration_sha256':nsha,'stages':{},'fish_state':{},'persisted_voice_speed':None,'final_video_sha256':None,'metadata_sha256':None,'upload_attempt_state':None,'upload_receipt':None,'terminal_status':'running','created_at':time.time()}
    job.mkdir(parents=True,exist_ok=True); save(sp,state); return state,sp

def load_resume_state(root,sp,prezip_override=None):
    if not sp.is_file(): raise PipelineBlocked('STATE_MISSING',str(sp))
    s=json.loads(sp.read_text(encoding='utf-8'))
    if s.get('schema_version')!=1 or not s.get('run_id'): raise PipelineBlocked('STATE_INVALID','malformed checkpoint')
    if sp.resolve()!=(root/'work/jobs'/str(s['run_id'])/'pipeline_state.json').resolve(): raise PipelineBlocked('STATE_PATH_MISMATCH','state must be job-local')
    p=resolve(root,s.get('prezip_dir','work/prezip')).resolve()
    if prezip_override is not None and prezip_override.resolve()!=p: raise PipelineBlocked('RESUME_PREZIP_MISMATCH','prezip differs from checkpoint')
    n=narration(p)
    if not n.is_file() or sha256(n)!=s.get('narration_sha256') or fingerprint(root,p,sha256(n))!=s.get('input_fingerprint'): raise PipelineBlocked('INPUT_CHANGED','narration/input fingerprint changed')
    return s,p

def out_records(root,paths):
    rows=[]
    for p in paths:
        if not p.is_file(): raise PipelineBlocked('STAGE_OUTPUT_MISSING',str(p))
        rows.append({'path':ref(root,p),'sha256':sha256(p),'size':p.stat().st_size})
    return rows
def record_stage(root,s,sp,n,paths): s['stages'][str(n)]={'name':STAGES[n],'status':'completed','outputs':out_records(root,paths),'completed_at':time.time()}; save(sp,s)
def mark(s,sp,n,status,**extra): s['stages'][str(n)]={**s['stages'].get(str(n),{}),'name':STAGES[n],'status':status,**extra}; save(sp,s)
def cached_stage_ok(root,s,n):
    r=s.get('stages',{}).get(str(n))
    if not isinstance(r,dict) or r.get('status')!='completed': return False
    for x in r.get('outputs',[]):
        p=resolve(root,x['path'])
        if not p.is_file() or sha256(p)!=x['sha256']: raise PipelineBlocked('CHECKPOINT_OUTPUT_CHANGED',f'{STAGES[n]}: {p}',n)
    return True

def source_lock(prezip):
    p=prezip/'source_lock.json'
    if not p.is_file(): raise PipelineBlocked('SOURCE_LOCK_MISSING',str(p))
    return json.loads(p.read_text(encoding='utf-8'))
def clean_images(prezip):
    count=int(source_lock(prezip).get('slide_count',0)); out=[]
    if count<1: raise PipelineBlocked('SOURCE_LOCK_INVALID','slide_count')
    for i in range(1,count+1):
        m=[prezip/f'clean_scene_{i:03d}{e}' for e in ('.png','.jpg','.jpeg','.webp')]; m=[p for p in m if p.is_file()]
        if len(m)!=1: raise PipelineBlocked('MODEL_ARTIFACT_REQUIRED',f'clean_scene_{i:03d}',2)
        out+=m
    return out
def thumbnail(prezip):
    m=[p for p in prezip.iterdir() if p.is_file() and p.stem.casefold()=='thumbnail' and p.suffix.casefold() in IMAGE_EXTS]
    if len(m)!=1: raise PipelineBlocked('MODEL_ARTIFACT_REQUIRED','exactly one thumbnail required',3)
    return m[0]
def semantic_files(prezip):
    ps=[prezip/x for x in ('visual_cards.json','long_title.txt','long_description.txt','fish_manifest.json')]; missing=[p.name for p in ps if not p.is_file()]
    if missing: raise PipelineBlocked('MODEL_ARTIFACT_REQUIRED',','.join(missing),4)
    return ps
def prezip_snapshot(prezip):
    ps=[narration(prezip),prezip/'source_lock.json',*clean_images(prezip),thumbnail(prezip),prezip/'visual_cards.json',prezip/'long_title.txt',prezip/'long_description.txt',prezip/'qa_report.json']
    return {p.name:sha256(p) for p in ps}

def stage(root,prezip,job,s,sp,n):
    py=sys.executable
    if n==0:
        req=['scripts/prezip/freeze_narration.py','scripts/prezip/validate_prezip.py','scripts/prezip/package_prezip.py','scripts/validate_manifest.py','scripts/fish_tts.py','scripts/process_voice.py','scripts/validate_final.py']
        missing=[x for x in req if not (root/x).is_file()]
        if missing: raise PipelineBlocked('CORE_FILE_MISSING',','.join(missing),0)
        return []
    if n==1: run([py,str(root/'scripts/prezip/freeze_narration.py'),str(narration(prezip))],root); return [prezip/'source_lock.json']
    if n==2:return clean_images(prezip)
    if n==3:return [thumbnail(prezip)]
    if n==4:return semantic_files(prezip)
    if n==5:
        q=prezip/'qa_report.json'
        if not q.is_file(): raise PipelineBlocked('MODEL_ARTIFACT_REQUIRED','qa_report.json',5)
        d=json.loads(q.read_text(encoding='utf-8'))
        if d.get('schema_version')!=1 or any(v!='passed' for k,v in d.items() if k!='schema_version'): raise PipelineBlocked('PREZIP_QA_FAILED','qa_report not fully passed',5)
        return [q]
    if n==6:
        run([py,str(root/'scripts/prezip/validate_prezip.py'),str(prezip)],root); r=job/'prezip-validation.json'; snap=prezip_snapshot(prezip)
        write_json_atomic(r,{'ok':True,'narration_sha256':sha256(narration(prezip)),'thumbnail_sha256':sha256(thumbnail(prezip)),'snapshot':snap,'snapshot_sha256':canonical_sha256(snap)}); return [r]
    if n==7:
        z=root/'dist/final_package.zip'; run([py,str(root/'scripts/prezip/package_prezip.py'),str(prezip),str(z)],root); r=job/'prezip-package.json'
        write_json_atomic(r,{'ok':True,'zip_path':ref(root,z),'zip_sha256':sha256(z),'prezip_validation_sha256':sha256(job/'prezip-validation.json'),'consumption_source':ref(root,prezip),'zip_reextracted':False}); return [z,r]
    if n==8:
        from scripts.validate_manifest import validate_manifest_file
        m=prezip/'fish_manifest.json'; d=validate_manifest_file(m,narration(prezip)); r=job/'fish-manifest-validation.json'; write_json_atomic(r,{**d,'manifest_sha256':sha256(m),'narration_sha256':sha256(narration(prezip))}); return [r]
    if n==9:
        out=job/'fish'
        try: run([py,str(root/'scripts/fish_tts.py'),str(prezip/'fish_manifest.json'),'--narration',str(narration(prezip)),'--out',str(out),'--resume'],root)
        finally:
            s['fish_state']={'manifest_sha256':sha256(prezip/'fish_manifest.json'),'directory':ref(root,out),'pending':sorted(p.name for p in out.glob('*.pending')) if out.is_dir() else []}; save(sp,s)
        rend=out/'rendered_segments.json'; s['fish_state'].update(rendered_segments_sha256=sha256(rend),pending=[]); save(sp,s); return [rend]
    if n==10:
        a=job/'final-voice.m4a'; t=job/'final-timing.json'; run([py,str(root/'scripts/process_voice.py'),str(job/'fish/rendered_segments.json'),'--out-audio',str(a),'--out-timing',str(t),'--workers','4'],root); v=job/'voice-speed.json'; s['persisted_voice_speed']=json.loads(v.read_text())['speed']; save(sp,s); return [a,t,v]
    if n==11:
        from scripts.pipeline.io import read_json,write_json
        from scripts.pipeline.visual_cards import bind_cards,load_visual_cards
        mp=prezip/'fish_manifest.json'; tp=job/'final-timing.json'; cp=prezip/'visual_cards.json'; m=read_json(mp); ids=[]
        for x in m.get('segments',[]):
            if x.get('scene_id') not in ids: ids.append(x.get('scene_id'))
        o=job/'bound-cards.json'; write_json(o,{'visual_cards_sha256':sha256(cp),'manifest_sha256':sha256(mp),'timing_sha256':sha256(tp),'layouts':bind_cards(load_visual_cards(cp,ids),m,read_json(tp))},compact=True); return [o]
    if n==12:
        from scripts.pipeline.rendering import prepare_remotion_job
        o=job/'remotion-job.json'; public=root/'public/jobs/current'; prepare_remotion_job(prezip/'fish_manifest.json',job/'final-timing.json',prezip/'visual_cards.json',prezip,job/'final-voice.m4a',public,o); props=json.loads(o.read_text()); return [o,public/'final-voice.m4a',*[root/'public'/x['background'] for x in props['scenes']]]
    if n==13:
        cli=root/'node_modules/.bin/remotion'
        if not cli.is_file(): raise PipelineBlocked('REMOTION_NOT_INSTALLED',str(cli),13)
        o=job/'final.mp4'; run([str(cli),'render','src/index.ts','FinanceVideo',str(o),'--props',str(job/'remotion-job.json'),'--codec=h264','--pixel-format=yuv420p'],root); s['final_video_sha256']=sha256(o); save(sp,s); return [o]
    if n==14:
        r=job/'final.validation.json'; run([py,str(root/'scripts/validate_final.py'),str(job/'final.mp4'),'--timing',str(job/'final-timing.json'),'--receipt',str(r)],root); s['final_video_sha256']=sha256(job/'final.mp4'); save(sp,s); return [r]
    if n==15:
        pp=job/'remotion-job.json'; fp=job/'final.validation.json'; props=json.loads(pp.read_text()); valid=json.loads(fp.read_text()); expected=[(20,224,684,148),(20,392,684,148),(20,560,684,148),(20,728,684,148)]
        if valid.get('ok') is not True or valid.get('final_mp4_sha256')!=sha256(job/'final.mp4'): raise PipelineBlocked('FINAL_VISUAL_QA_INPUT','validation mismatch',15)
        scenes=props.get('scenes',[])
        if not scenes or any(len(x.get('blocks',[]))!=4 or [(b.get('x'),b.get('y'),b.get('width'),b.get('height')) for b in x['blocks']]!=expected for x in scenes): raise PipelineBlocked('FINAL_VISUAL_QA_FAILED','card structure',15)
        r=job/'final-visual-qa.json'; write_json_atomic(r,{'ok':True,'scope':'deterministic_render_structure','final_mp4_sha256':sha256(job/'final.mp4'),'remotion_job_sha256':sha256(pp),'scenes_checked':len(scenes),'exactly_four_cards_per_scene':True,'fixed_geometry':True}); return [r]
    if n==16:
        tp=prezip/'long_title.txt'; dp=prezip/'long_description.txt'; th=thumbnail(prezip); payload={'title':tp.read_text(encoding='utf-8').strip(),'description':dp.read_text(encoding='utf-8').strip(),'privacy':'unlisted','category_id':'22','channel':'finance'}
        if not payload['title']: raise PipelineBlocked('METADATA_INVALID','empty title',16)
        o=job/'long-metadata.json'; write_json_atomic(o,{'schema_version':1,'frozen':True,**payload,'source_sha256':{'long_title.txt':sha256(tp),'long_description.txt':sha256(dp),'thumbnail':sha256(th)}}); s['metadata_sha256']=canonical_sha256(payload); save(sp,s); return [o]
    if n==17:
        attempt=job/'upload-attempt.json'; result=job/'long-upload.json'
        try:r=publish_long(video=job/'final.mp4',timing=job/'final-timing.json',validation_receipt=job/'final.validation.json',metadata_path=job/'long-metadata.json',thumbnail=thumbnail(prezip),prezip_validation_receipt=job/'prezip-validation.json',run_id=str(s['run_id']),result_path=result,attempt_path=attempt,dry_run=False)
        finally:
            if attempt.is_file():
                a=json.loads(attempt.read_text()); s['upload_attempt_state']={'path':ref(root,attempt),'status':a.get('status'),'attempt_count':a.get('attempt_count'),'request_identity':a.get('request_identity')}; save(sp,s)
        s['upload_receipt']={'path':ref(root,result),'video_id':r['video_id'],'media_sha256':r['media_sha256'],'metadata_sha256':r['metadata_sha256'],'request_identity':r['request_identity']}; save(sp,s); return [result,attempt]
    if n==18:
        if not isinstance(s.get('upload_receipt'),dict) or not s['upload_receipt'].get('video_id'): raise PipelineBlocked('UPLOAD_NOT_CONFIRMED','missing video_id',18)
        s['terminal_status']='completed'; save(sp,s); return []
    raise AssertionError(n)

def execute(root,s,sp,prezip):
    job=sp.parent; emit('AUTO_CONTINUE',run_id=s['run_id'],state=ref(root,sp))
    for n,name in enumerate(STAGES):
        try:
            if cached_stage_ok(root,s,n): emit(f'STAGE_{n}_{name}_CACHED_OK'); continue
            emit(f'STAGE_{n}_{name}_START'); mark(s,sp,n,'running',started_at=time.time()); paths=stage(root,prezip,job,s,sp,n); record_stage(root,s,sp,n,paths); emit(f'STAGE_{n}_{name}_OK')
        except (PipelineBlocked,UploadBlocked,UploadUncertain) as e:
            mark(s,sp,n,'blocked',code=type(e).__name__,message=str(e)); s['terminal_status']='blocked'; save(sp,s); emit(f'STAGE_{n}_{name}_BLOCKED',error=str(e)); return 2
        except Exception as e:
            mark(s,sp,n,'failed',code=type(e).__name__,message=str(e)); s['terminal_status']='failed'; save(sp,s); emit(f'STAGE_{n}_{name}_FAILED',error=type(e).__name__); return 2
    emit('PIPELINE_COMPLETE',run_id=s['run_id'],video_id=s.get('upload_receipt',{}).get('video_id')); return 0

def dry_run_assess(root,prezip):
    n=narration(prezip)
    if not n.is_file(): return {'ok':False,'blocker':'NARRATION_MISSING','fish_called':False,'publisher_posted':False}
    pending=None; rows=[]
    for i,name in enumerate(STAGES):
        status='WOULD_RUN'
        try:
            if i==1 and not (prezip/'source_lock.json').is_file(): raise RuntimeError()
            if i==2: clean_images(prezip)
            if i==3: thumbnail(prezip)
            if i==4: semantic_files(prezip)
            if i==5 and not (prezip/'qa_report.json').is_file(): raise RuntimeError()
        except Exception: status='ARTIFACT_PENDING'; pending=i if pending is None else pending
        if i==9: status='NO_FISH_IN_DRY_RUN'
        if i==17: status='NO_POST_IN_DRY_RUN'
        rows.append({'stage':i,'name':name,'status':status})
    return {'ok':True,'input_fingerprint':fingerprint(root,prezip,sha256(n)),'first_artifact_pending_stage':pending,'stages':rows,'fish_called':False,'publisher_posted':False}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__); mode=p.add_mutually_exclusive_group(required=True); mode.add_argument('--execute',action='store_true'); mode.add_argument('--dry-run',action='store_true'); p.add_argument('--resume',action='store_true'); p.add_argument('--state'); p.add_argument('--prezip'); p.add_argument('--run-id'); a=p.parse_args(argv)
    pre=Path(a.prezip) if a.prezip else None
    if pre is not None: pre=(pre if pre.is_absolute() else ROOT/pre).resolve()
    try:
        if a.dry_run:
            if a.resume or a.state or a.run_id: raise PipelineBlocked('MODE_ERROR','dry-run does not create/resume checkpoints')
            d=dry_run_assess(ROOT,pre or (ROOT/'work/prezip').resolve()); print(json.dumps(d,ensure_ascii=False,indent=2)); return 0 if d['ok'] else 2
        if a.resume:
            if not a.state: raise PipelineBlocked('STATE_REQUIRED','--resume requires --state')
            sp=Path(a.state); sp=(sp if sp.is_absolute() else ROOT/sp).resolve(); s,prezip=load_resume_state(ROOT,sp,pre); s['terminal_status']='running'; save(sp,s)
        else:
            if a.state: raise PipelineBlocked('MODE_ERROR','new run creates its own checkpoint')
            prezip=pre or (ROOT/'work/prezip').resolve(); s,sp=create_initial_state(ROOT,prezip,a.run_id)
        return execute(ROOT,s,sp,prezip)
    except PipelineBlocked as e: emit('PIPELINE_BLOCKED',code=e.code,stage=e.stage,message=e.message); return 2
if __name__=='__main__': raise SystemExit(main())
