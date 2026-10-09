"""Desktop acceptance contracts. No paid synthesis or videos.insert calls."""
import copy
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch,Mock
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from studio.schedule import resolve_local
from studio.store import Profiles
from studio.output import safe_title,retain_mp4
from pipeline.io import Blocked,digest,discover,read_json,write_json
from pipeline.precomputed import load_plan
from pipeline.stages import manifest,_ensure_manifest_validation
from pipeline.concurrency import exclusive_file_lock
from extract_input_zip import extract,safe_member
from current_fixtures import card_data
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]

class MemoryVault:
    def __init__(self):self.data={}
    def put(self,k,v):self.data[k]=v
    def get(self,k):return self.data[k]
    def delete(self,k):del self.data[k]

class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.input=self.base/'input';self.input.mkdir()
        self.texts=['[emphasis]第一句。','第二句。','第三句。','第四句。']
        (self.input/'narration.txt').write_text(''.join(self.texts),encoding='utf-8')
        for name in ('scene1_clean.png','thumbnail.png'):Image.new('RGB',(160,90)).save(self.input/name)
        write_json(self.input/'visual_cards.json',card_data(['scene-001']))
        write_json(self.input/'metadata.json',{'long':{'title':'测试视频','description':'测试说明'}})
        self.plan={'schema_version':1,'input_identity':{'narration_sha256':digest(self.input/'narration.txt'),'visual_cards_sha256':digest(self.input/'visual_cards.json')},'planning':{
            'excluded_heading_lines':[],'closing_in_source':False,
            'segments':[{'id':f'seg-{i}','scene_id':'scene-001','display_text':text.replace('[emphasis]',''),'tts_text':text,'tts_replacements':[]} for i,text in enumerate(self.texts,1)],
            'card_numeric_reviews':[{'scene_id':'scene-001','card':i,'supported':True,'reason':''} for i in range(1,5)]}}
        self.write_plan();self.inputs=discover(ROOT,input_dir=self.input)
    def write_plan(self):write_json(self.input/'stage2_plan.json',self.plan)
    def test_valid_precomputed_plan_uses_current_hash_and_production_validator(self):
        job=self.base/'job';job.mkdir();ctx={'root':ROOT,'job':job,'input':self.inputs}
        with patch.dict(os.environ,{'FINANCE_DESKTOP':'1'}):
            result=manifest(ctx);_ensure_manifest_validation(ctx,result[0])
        request=read_json(job/'handoffs/stage_2_plan.request.json');response=read_json(job/'handoffs/stage_2_plan.response.json')
        self.assertEqual(request['request_sha256'],response['request_sha256']);self.assertEqual(response['data'],self.plan['planning'])
        self.assertTrue(read_json(job/'manifest-validation.json')['ok']);self.assertFalse((job/'tts').exists())
    def test_missing_plan_blocks(self):
        (self.input/'stage2_plan.json').unlink()
        with self.assertRaises(Blocked):load_plan(self.inputs)
    def test_digests_beats_reviews_and_metadata_fail_closed(self):
        variants=[]
        for field in ('narration_sha256','visual_cards_sha256'):
            value=copy.deepcopy(self.plan);value['input_identity'][field]='0'*64;variants.append(value)
        value=copy.deepcopy(self.plan);value['planning']['segments'].pop();variants.append(value)
        value=copy.deepcopy(self.plan);value['planning']['card_numeric_reviews'][0]['supported']=False;variants.append(value)
        value=copy.deepcopy(self.plan);value['planning']['card_numeric_reviews'].reverse();variants.append(value)
        value=copy.deepcopy(self.plan);value['planning']['segments'][0]['tts_text']='';variants.append(value)
        for value in variants:
            with self.subTest(value=value):
                write_json(self.input/'stage2_plan.json',value)
                with self.assertRaises(Blocked):load_plan(self.inputs)
    def test_changed_body_and_lost_emotion_block_before_fish(self):
        for key,value in [('display_text','删除原句。'),('tts_text','第一句。')]:
            self.plan['planning']['segments'][0][key]=value;self.write_plan()
            job=self.base/key;job.mkdir()
            with patch.dict(os.environ,{'FINANCE_DESKTOP':'1'}):
                outputs=manifest({'root':ROOT,'job':job,'input':self.inputs})
                with self.assertRaises(Blocked):_ensure_manifest_validation({'root':ROOT,'job':job},outputs[0])
    def test_stage2_is_fingerprinted_on_desktop_discovery(self):
        with patch.dict(os.environ,{'FINANCE_DESKTOP':'1'}):inputs=discover(ROOT,input_dir=self.input)
        self.assertEqual(inputs['stage2_plan']['sha256'],digest(self.input/'stage2_plan.json'))
    def test_zip_roundtrip_and_windows_paths_rejected(self):
        archive=self.base/'中文标题.zip'
        with zipfile.ZipFile(archive,'w') as z:
            for p in self.input.iterdir():z.write(p,p.name)
        extracted=extract(archive,self.base);self.assertEqual(digest(extracted/'narration.txt'),digest(self.input/'narration.txt'))
        for name in ('../evil','C:/evil','a\\..\\evil','CON.txt','a:stream','/evil'):
            self.assertFalse(safe_member(zipfile.ZipInfo(name)),name)
    def test_zip_duplicate_names_block(self):
        archive=self.base/'duplicate.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('A.txt','a');z.writestr('a.txt','b')
        with self.assertRaises(ValueError):extract(archive,self.base)
    def test_secret_rotation_preserves_frozen_job_without_plaintext_config(self):
        vault=MemoryVault();profiles=Profiles(self.base/'profiles',vault)
        first=profiles.fish('A','TOPSECRET');frozen=copy.deepcopy(first)
        second=profiles.fish('B','NEWSECRET',first['id'])
        self.assertNotEqual(first['secret'],second['secret']);self.assertEqual(vault.get(frozen['secret']),'TOPSECRET')
        self.assertNotIn('TOPSECRET',profiles.path.read_text());self.assertNotIn('NEWSECRET',profiles.path.read_text())
    def test_toronto_summer_winter(self):
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.assertEqual(resolve_local('2026-10-15','09:00',now=now),'2026-10-15T13:00:00Z')
        self.assertEqual(resolve_local('2026-12-15','09:00',now=now),'2026-12-15T14:00:00Z')
    def test_dst_gap_and_overlap(self):
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        with self.assertRaises(ValueError):resolve_local('2026-03-08','02:30',now=now)
        with self.assertRaises(ValueError):resolve_local('2026-11-01','01:30',now=now)
        self.assertEqual(resolve_local('2026-11-01','01:30',fold=0,now=now),'2026-11-01T05:30:00Z')
        self.assertEqual(resolve_local('2026-11-01','01:30',fold=1,now=now),'2026-11-01T06:30:00Z')
    def test_past_schedule_blocked(self):
        with self.assertRaises(ValueError):resolve_local('2026-01-01','09:00',now=datetime(2026,2,1,tzinfo=timezone.utc))
    def test_cross_process_lock(self):
        lock=self.base/'lock'
        code="from pathlib import Path;from pipeline.concurrency import exclusive_file_lock;\nwith exclusive_file_lock(Path(__import__('sys').argv[1]),wait=False): pass"
        env={**os.environ,'PYTHONPATH':str(ROOT/'scripts')}
        with exclusive_file_lock(lock,wait=False):
            child=subprocess.run([sys.executable,'-c',code,str(lock)],env=env,capture_output=True)
            self.assertNotEqual(child.returncode,0);self.assertIn(b'BlockingIOError',child.stderr)
        child=subprocess.run([sys.executable,'-c',code,str(lock)],env=env,capture_output=True)
        self.assertEqual(child.returncode,0,child.stderr)
    def test_local_mp4_retained_and_verified(self):
        job=self.base/'job';job.mkdir();(job/'final.mp4').write_bytes(b'validated-media-fixture')
        write_json(job/'audio-validation.json',{'sha256':digest(job/'final.mp4')})
        with patch.dict(os.environ,{'FINANCE_OUTPUT_DIR':str(self.base/'videos')}):
            out=retain_mp4({'root':self.base,'job':job,'input':self.inputs,'run_id':'one'})
            self.assertEqual(out.read_bytes(),(job/'final.mp4').read_bytes())
        self.assertEqual(safe_title('中文/标题:*'),'中文_标题__')
    def test_wrong_channel_and_missing_read_scope_block(self):
        import publish_finance
        session=Mock();response=Mock();response.status_code=200;response.ok=True;response.json.return_value={'items':[{'id':'WRONG'}]};session.request.return_value=response
        with patch.dict(os.environ,{'FINANCE_DESKTOP':'1'}),patch.object(publish_finance,'_preflight_request',return_value=response):
            with self.assertRaises(publish_finance.YouTubePreflightError):publish_finance._verify_finance_channel(session,'mock-access')
            response.status_code=403;response.text='insufficientPermissions';response.ok=False
            with self.assertRaises(publish_finance.YouTubePreflightError):publish_finance._verify_finance_channel(session,'mock-access')
    def test_schedule_upload_status_uses_private(self):
        import publish_finance
        self.assertEqual(publish_finance._youtube_status({'privacy':'unlisted'}),{'privacyStatus':'unlisted'})
        self.assertEqual(publish_finance._youtube_status({'privacy':'private','publish_at':'2027-01-01T14:00:00Z'}),{'privacyStatus':'private','publishAt':'2027-01-01T14:00:00Z'})
    def test_gpu_fallback_reuses_same_render_and_reports_cpu(self):
        from pipeline.rendering import _desktop_render
        job=self.base/'render';job.mkdir();output=job/'final.mp4'
        def fake(cmd,*args,**kwargs):
            if '--hardware-acceleration=required' in cmd:raise Blocked('COMMAND_FAILED','NVENC driver failed',stderr='nvenc GPU unavailable')
            output.write_bytes(b'mock-video');return 'libx264'
        with patch.dict(os.environ,{'FINANCE_GPU_MODE':'GPU Preferred'}),patch('studio.gpu.detect',return_value={'available':True}),patch('studio.gpu.Monitor') as monitor,patch('pipeline.rendering._run_remotion',side_effect=fake) as render:
            monitor.return_value.__enter__.return_value.report.return_value={}
            _desktop_render(['remotion','render'],{'root':ROOT,'job':job},output)
            self.assertEqual(render.call_count,2)
        report=read_json(job/'render-diagnostics.json');self.assertFalse(report['encoder_confirmed']);self.assertIn('CPU',report['fallback'])
    @unittest.skipUnless(os.name == 'nt', 'Native Windows DPAPI')
    def test_upload_session_dpapi_roundtrip_and_no_plaintext(self):
        from studio.protected import protect,reveal
        session='https://www.googleapis.com/upload/youtube/v3/videos?upload_id=TEST_SECRET'
        encrypted=protect(session)
        self.assertNotIn('TEST_SECRET',encrypted);self.assertEqual(reveal(encrypted),session)
        with self.assertRaises(RuntimeError):reveal(session)

    @unittest.skipUnless(os.name == 'nt', 'Native Windows credential store')
    def test_windows_vault_roundtrip(self):
        from studio.store import Vault
        import uuid
        vault=Vault();name='test-'+uuid.uuid4().hex
        try:
            vault.put(name,'OFFLINE-TEST-CREDENTIAL');self.assertEqual(vault.get(name),'OFFLINE-TEST-CREDENTIAL')
        finally:vault.delete(name)

    @unittest.skipUnless(os.name == 'nt', 'Native Tk GUI controls')
    def test_homepage_profiles_and_schedule_controls(self):
        import tkinter as tk
        from studio.app import App
        vault=MemoryVault();directory=self.base/'gui';profiles=Profiles(directory,vault)
        fish=profiles.fish('Mock Fish A','MOCK-A');profiles.fish('Mock Fish B','MOCK-B')
        profiles.data['voices']=[{'id':'voice1','name':'Mock Voice','reference':'mock-ref','account':fish['id']}]
        profiles.channel('Mock Finance','UC-MOCK',{'refresh_token':'MOCK'})
        profiles.save();root=tk.Tk()
        try:
            with patch.object(App,'worker'):
                app=App(root,directory,vault)
            root.update()
            self.assertEqual(app.account.get(),'Mock Fish A');self.assertEqual(app.voice.get(),'Mock Voice')
            self.assertIn('UC-MOCK',app.channel.get());self.assertEqual(app.mode.get(),'Unlisted')
            self.assertEqual(str(app.schedule_widgets[0].cget('state')),'disabled')
            app.mode.set('Schedule Public');app.schedule_state()
            self.assertEqual(str(app.schedule_widgets[0].cget('state')),'normal')
            app.account.current(1);app.refresh_voices();self.assertEqual(app.voice.get(),'')
        finally:root.destroy()

    def test_no_model_clients_in_desktop_modules(self):
        for file in (ROOT/'studio').glob('*.py'):
            source=file.read_text()
            for forbidden in ('api.openai.com','api.anthropic.com','generativelanguage.googleapis.com','import openai','import anthropic'):
                self.assertNotIn(forbidden,source)

if __name__=='__main__':unittest.main()
