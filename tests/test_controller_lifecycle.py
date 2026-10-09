"""ZIP-to-cleanup offline lifecycle through the real controller and stage functions.

Only external/media engines are replaced: Fish HTTP, FFmpeg/Remotion and YouTube
HTTP. Handoffs, manifests, hashes, stage state, cache selection, resumable upload,
thumbnail, independent processing gates and cleanup are production code.
"""
import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from current_fixtures import card_data

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import extract_input_zip
import fish_tts
import publish_finance as upload
import run_pipeline
import validate_manifest
from pipeline import stages, rendering, processing_gate
from pipeline.io import Blocked, discover, read_json, write_json

LONG = 'Abc12345678'
SHORT = 'Def12345678'
CHANNEL = upload.EXPECTED_FINANCE_CHANNEL_ID
DUAL = len(stages.STAGES) == 16


def response(code=200, payload=None, headers=None):
    r = upload.requests.Response(); r.status_code = code
    r._content = json.dumps(payload or {}).encode(); r.headers.update(headers or {})
    return r


class YouTubeHTTP:
    """Stateful same-session HTTP fixture, including status probes and thumbnails."""
    def __init__(self):
        self.calls = Counter(); self.sessions = {}; self.completed = {}
        self.fail_chunk = False; self.pending = set(); self.failed = set()

    def post(self, url, **kwargs):
        if url.endswith('/videos'):
            self.calls['insert'] += 1
            video_id = LONG if self.calls['insert'] == 1 else SHORT
            location = 'https://www.googleapis.com/upload/' + video_id
            self.sessions[location] = video_id
            return response(headers={'Location':location})
        if url.endswith('/thumbnails/set'):
            self.calls['thumbnail'] += 1
            assert kwargs['data'].read()
            return response()
        raise AssertionError('Unexpected live POST: ' + url)

    def put(self, url, **kwargs):
        self.calls['put'] += 1
        video_id = self.sessions[url]
        content_range = kwargs['headers']['Content-Range']
        if content_range.startswith('bytes */'):
            self.calls['query'] += 1
            return response(payload={'id':video_id}) if video_id in self.completed else response(308)
        if self.fail_chunk:
            raise upload.requests.ReadTimeout('offline interruption')
        self.completed[video_id] = True
        return response(payload={'id':video_id, 'snippet':{'channelId':CHANNEL}})

    def get(self, url, **kwargs):
        self.calls['processing'] += 1
        video_id = kwargs['params']['id']
        duration = 'PT13S' if video_id == LONG else 'PT10.5S'
        state = 'failed' if video_id in self.failed else 'processing' if video_id in self.pending else 'succeeded'
        return response(payload={'items':[{'id':video_id,'snippet':{'channelId':CHANNEL},
            'status':{'uploadStatus':'uploaded' if state=='processing' else 'processed'},
            'processingDetails':{'processingStatus':state}, 'contentDetails':{'duration':duration}}]})

    def close(self):
        pass


class ControllerLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = self.root / 'source'; source.mkdir()
        self.narration = 'Slide 1｜财经分析\n[confident] 第一段。第二段。第三段。第四段。'
        (source/'narration.txt').write_text(self.narration)
        for name, size in [('scene1_clean.png',(192,108)),('thumbnail.png',(192,108))]:
            Image.new('RGB',size).save(source/name)
        if DUAL:
            for n in range(1,4): Image.new('RGB',(108,192)).save(source/f'short{n}.png')
        write_json(source/'visual_cards.json',card_data(['scene-001']))
        metadata={'long':{'title':'财经分析','description':'完整分析 #finance'}}
        if DUAL: metadata['short']={'title':'要点','description':'要点 #Shorts'}
        write_json(source/'metadata.json',metadata)
        archive=self.root/'package.zip'
        with zipfile.ZipFile(archive,'w') as z:
            for f in source.iterdir(): z.write(f,f.name)
        incoming=extract_input_zip.extract(archive,self.root)
        self.inputs=discover(self.root,input_dir=incoming)
        self.args=argparse.Namespace(state=None,resume=False,invalidate_from=None,
            reconcile_stage=None,receipt=None,input_manifest=None,input_dir=None,
            publish_at=None,publish_after=None,publish_requested_at=None)
        self.http=YouTubeHTTP(); self.engines=Counter(); self.fail_stage=None
        self.failure_used=False; self.fish_fail=False; self.fish_calls=0
        self.output=io.StringIO()
        stack=contextlib.ExitStack(); self.addCleanup(stack.close)
        stack.enter_context(contextlib.redirect_stdout(self.output))
        for p in [patch.object(run_pipeline,'ROOT',self.root), patch.object(run_pipeline,'guard_stage'),
            patch.object(stages,'script',side_effect=self.script),
            patch.object(rendering,'_prepare_render_font'),
            patch.object(rendering,'_prepare_remotion_browser',return_value=[]),
            patch.object(rendering,'_run_remotion',side_effect=self.render),
            patch.object(fish_tts.requests,'post',side_effect=self.fish_post),
            patch.object(fish_tts,'ffprobe_duration',return_value=3.0),
            patch.object(upload,'_http_session',return_value=self.http),
            patch.object(upload,'_access_token',return_value='offline-token'),
            patch.object(upload,'_verify_finance_channel',return_value=CHANNEL),
            patch.object(upload.time,'sleep'),
            patch.dict(os.environ,{'FISH_AUDIO_API_KEY':'offline','FISH_AUDIO_REFERENCE_ID':'voice',
                'FISH_TTS_CONCURRENCY':'1','FINANCE_RESOURCE_LOCK_DIR':str(self.root/'locks')})]:
            stack.enter_context(p)
        if DUAL:
            stack.enter_context(patch.object(stages.short,'build',side_effect=self.short_build))
            stack.enter_context(patch.object(stages,'run',return_value=json.dumps({
                'streams':[{'codec_type':'video','width':1080,'height':1920,'codec_name':'h264',
                    'pix_fmt':'yuv420p','r_frame_rate':'30/1'}, {'codec_type':'audio','codec_name':'aac'}],
                'format':{'duration':'10.5'}})))
        self.real_stage=stages.execute_stage
        stack.enter_context(patch.object(run_pipeline,'execute_stage',side_effect=self.stage))

    def stage(self, number, ctx):
        self.engines['stage-'+str(number)] += 1
        if number == self.fail_stage and not self.failure_used:
            self.failure_used=True
            raise Blocked('OFFLINE_STAGE_FAILURE','injected failure',stage=number)
        return self.real_stage(number,ctx)

    def fish_post(self, url, **kwargs):
        self.assertEqual(url,fish_tts.API_URL); self.fish_calls += 1
        if self.fish_fail and self.fish_calls==2:
            raise upload.requests.ConnectTimeout('before connect')
        r=response(); r._content=b'offline-audio'; return r

    def script(self, root, name, *args, **kwargs):
        self.engines[name] += 1
        if name=='validate_manifest.py':
            out=io.StringIO()
            with patch.object(sys,'argv',[name,str(args[0])]), contextlib.redirect_stdout(out):
                self.assertEqual(validate_manifest.main(),0)
            return out.getvalue()
        if name=='fish_tts.py':
            with patch.object(sys,'argv',[name,*map(str,args)]): self.assertEqual(fish_tts.main(),0)
            return ''
        if name=='process_voice.py':
            segments=read_json(Path(args[0]))['segments']
            audio=Path(args[args.index('--out-audio')+1]); audio.write_bytes(b'processed-voice')
            timing=Path(args[args.index('--out-timing')+1])
            write_json(timing,{'speed':1.095,'final_duration':13.0,'segments':[
                {**s,'final_start':1.0+3*i,'final_end':4.0+3*i} for i,s in enumerate(segments)]})
            write_json(timing.parent/'voice-speed.json',{'speed':1.095})
            return ''
        if name=='validate_final.py':
            return json.dumps({'ok':True,'errors':[],'media':{'duration':13.0,'width':1920,
                'height':1080,'video_decoded':True,'audio_present':True}})
        if name=='publish_finance.py':
            with patch.object(sys,'argv',[name,*map(str,args)]):
                code=upload.main()
            if code: raise Blocked('UPLOAD_OFFLINE_INTERRUPTED','upload interrupted')
            return ''
        raise AssertionError(name)

    def render(self, command, root, timeout):
        self.engines['render'] += 1
        self.assertIn('--concurrency=2',command)
        Path(command[4]).write_bytes(b'rendered-video')
        return ''

    def short_build(self, root, images, output):
        self.engines['short-build'] += 1
        Path(output).write_bytes(b'short-video')
        return json.dumps({'ok':True,'bgm_filename':'pinned.mp3'})

    def execute(self):
        report=run_pipeline.resume_assess(self.args) if self.args.resume else {
            'inputs':self.inputs,'runtime':{'commit':'offline'}}
        return run_pipeline.execute(self.args,report)

    def prepare_handoff(self):
        self.assertEqual(self.execute(),3)
        state=next((self.root/'work/jobs').glob('*/pipeline_state.json'))
        self.args.state=str(state); self.args.resume=True; self.job=state.parent
        request=read_json(self.job/'handoffs/stage_2_plan.request.json')
        data={'excluded_heading_lines':[1],'closing_in_source':False,'segments':[
            {'id':f's{i+1}','scene_id':'scene-001','display_text':text,
             'tts_text':('[confident] ' if i==0 else '')+text,'tts_replacements':[]}
            for i,text in enumerate(['第一段。','第二段。','第三段。','第四段。'])],
            'card_numeric_reviews':[{'scene_id':'scene-001','card':i,'supported':True,'reason':''}
                for i in range(1,5)]}
        write_json(self.job/'handoffs/stage_2_plan.response.json',{
            'request_sha256':request['request_sha256'],'data':data})

    def test_complete_zip_to_receipt_and_terminal_cli_resume(self):
        self.prepare_handoff(); self.assertEqual(self.execute(),0)
        self.assertFalse(self.job.exists())
        self.assertEqual(Path(self.inputs['narration']).read_text(),self.narration)
        self.assertEqual(self.fish_calls,4)
        self.assertEqual(self.http.calls['insert'],2 if DUAL else 1)
        self.assertEqual(self.http.calls['thumbnail'],1)
        terminal=read_json(self.root/'work/receipts'/f'{self.job.name}.json')
        self.assertEqual([x['kind'] for x in terminal['uploads']], ['long','short'] if DUAL else ['long'])
        old=(self.engines.copy(),self.http.calls.copy(),self.fish_calls)
        self.assertEqual(run_pipeline.main(['--execute','--resume','--state',self.args.state]),0)
        self.assertEqual(old,(self.engines,self.http.calls,self.fish_calls))
        self.assertIn('PIPELINE_FINAL_STATUS',self.output.getvalue())

    def test_partial_fish_connect_failure_reuses_completed_segments(self):
        self.prepare_handoff(); self.fish_fail=True
        with patch.object(fish_tts,'CONNECT_MAX_ATTEMPTS',1), self.assertRaises(Blocked): self.execute()
        self.assertTrue((self.job/'tts/001-s1.receipt.json').is_file())
        self.fish_fail=False; self.assertEqual(self.execute(),0)
        self.assertEqual(self.fish_calls,5)  # Four successes and one failed connect, no replay of s1.

    def test_interrupted_media_upload_resumes_same_session_without_insert(self):
        self.prepare_handoff(); self.http.fail_chunk=True
        with self.assertRaises(Blocked): self.execute()
        before=self.engines.copy(); self.http.fail_chunk=False
        self.assertTrue((self.job/'final.mp4').is_file())
        self.assertEqual(self.http.calls['insert'],1)
        self.assertEqual(self.execute(),0)
        for name in ('fish_tts.py','process_voice.py','render','validate_final.py'):
            self.assertEqual(self.engines[name],before[name])
        self.assertEqual(self.http.calls['insert'],2 if DUAL else 1)
        self.assertGreater(self.http.calls['query'],0)

    def test_processing_pending_then_cleanup_only_resume(self):
        self.prepare_handoff(); self.http.pending.add(LONG)
        # Fake zero wait without bypassing the actual processing gate.
        actual=processing_gate.require_processing_complete
        import cleanup_completed_job
        with patch.object(cleanup_completed_job,'require_processing_complete',
            side_effect=lambda *a,**kw: actual(*a,**{**kw,'wait_seconds':0})):
            with self.assertRaises(Blocked) as raised: self.execute()
        self.assertEqual(raised.exception.data['code'],'PROCESSING_PENDING')
        self.assertTrue((self.job/'final.mp4').is_file())
        self.assertFalse((self.root/'work/receipts'/f'{self.job.name}.json').exists())
        before=(self.engines.copy(),self.http.calls['insert'],self.http.calls['thumbnail'])
        self.http.pending.clear(); self.assertEqual(self.execute(),0)
        self.assertEqual(before,(self.engines,self.http.calls['insert'],self.http.calls['thumbnail']))


    def test_work_exit_after_render_keeps_expensive_completed_stages(self):
        self.prepare_handoff()
        actual=self.stage
        def interrupted(number,ctx):
            if number==9: raise SystemExit('Work stopped before QA')
            return actual(number,ctx)
        with patch.object(run_pipeline,'execute_stage',side_effect=interrupted), self.assertRaises(SystemExit):
            self.execute()
        state=read_json(self.job/'pipeline_state.json')
        self.assertEqual(state['stages']['8']['status'],'completed')
        self.assertEqual(state['stages']['9']['status'],'running')
        before=self.engines.copy(); self.assertEqual(self.execute(),0)
        for name in ('fish_tts.py','process_voice.py','render'):
            self.assertEqual(self.engines[name],before[name])

    def test_ambiguous_insert_blocks_same_run_without_duplicate(self):
        self.prepare_handoff()
        actual=self.http.post
        def ambiguous(url,**kw):
            if url.endswith('/videos'):
                self.http.calls['insert']+=1
                raise upload.requests.ReadTimeout('session response lost')
            return actual(url,**kw)
        with patch.object(self.http,'post',side_effect=ambiguous), self.assertRaises(Blocked): self.execute()
        before=self.engines.copy()
        with self.assertRaises(Blocked) as raised: self.execute()
        self.assertEqual(raised.exception.data['code'],'UPLOAD_OUTCOME_UNCERTAIN')
        self.assertEqual(self.http.calls['insert'],1)
        self.assertEqual(self.engines['fish_tts.py'],before['fish_tts.py'])
        self.assertTrue((self.job/'final.mp4').is_file())

    def test_processing_failure_keeps_every_required_video_and_receipt(self):
        self.prepare_handoff(); self.http.failed.add(SHORT if DUAL else LONG)
        with self.assertRaises(Blocked) as raised: self.execute()
        self.assertEqual(raised.exception.data['code'],'PROCESSING_FAILED')
        self.assertTrue((self.job/'final.mp4').is_file())
        if DUAL: self.assertTrue((self.job/'short.mp4').is_file())
        before=(self.engines.copy(),self.http.calls['insert'])
        with self.assertRaises(Blocked): self.execute()
        self.assertEqual(before,(self.engines,self.http.calls['insert']))
        self.assertFalse((self.root/'work/receipts'/f'{self.job.name}.json').exists())

    def test_frozen_schedule_is_shared_and_unchanged_after_work_exit(self):
        self.args.publish_at='2030-01-01T12:00:00-05:00'
        self.prepare_handoff(); self.args.publish_at=None
        saved=read_json(self.job/'pipeline_state.json')['publish_at']
        self.assertEqual(saved,'2030-01-01T17:00:00Z')
        actual=self.http.post; times=[]
        def post(url,**kw):
            if url.endswith('/videos'): times.append(kw['json']['status'])
            return actual(url,**kw)
        with patch.object(self.http,'post',side_effect=post): self.assertEqual(self.execute(),0)
        self.assertEqual(times,[{'privacyStatus':'private','publishAt':saved}]*(2 if DUAL else 1))
        self.assertEqual(read_json(self.root/'work/receipts'/f'{self.job.name}.json')['publish_at'],saved)


def failure_case(number):
    def test(self):
        if number==2:
            self.fail_stage=2
            with self.assertRaises(Blocked): self.execute()
            self.fail_stage=None
            self.args.state=str(next((self.root/'work/jobs').glob('*/pipeline_state.json')))
            self.args.resume=True
            self.prepare_handoff()
        elif number<2:
            self.fail_stage=number
            with self.assertRaises(Blocked): self.execute()
            self.args.state=str(next((self.root/'work/jobs').glob('*/pipeline_state.json')))
            self.args.resume=True; self.fail_stage=None; self.prepare_handoff()
        else:
            self.prepare_handoff(); self.fail_stage=number
            with self.assertRaises(Blocked): self.execute()
        before=self.engines.copy()
        self.assertEqual(self.execute(),0)
        for stage in range(number):
            if stage not in (0,1,2):
                self.assertEqual(self.engines[f'stage-{stage}'],before[f'stage-{stage}'])
        self.assertFalse(self.job.exists())
        self.assertEqual(self.http.calls['insert'],2 if DUAL else 1)
    return test


for index in range(len(stages.STAGES)):
    setattr(ControllerLifecycleTests,f'test_stage_{index:02d}_failure_resume',failure_case(index))

if __name__=='__main__': unittest.main()
