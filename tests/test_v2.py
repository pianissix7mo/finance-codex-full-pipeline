import argparse,copy,json,os,sys,tempfile,threading,unittest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch,Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from PIL import Image
from pipeline.io import digest,write_json,Blocked,read_json
from pipeline.contract import load_input,verify_snapshot
from studio.task_queue import TaskQueue
from studio.schedule import evenly_spaced_publish_times
import process_voice
import run_pipeline

def fixture(folder):
    folder.mkdir(exist_ok=True)
    narration=folder/'original_narration.txt'
    body='[emphasis]第一段上涨10%。\n第二段解释原因。\n第三段说明风险。\n第四段感谢观看。'
    narration.write_text('中文测试标题\n\nSlide 1｜测试主题\n'+body,encoding='utf-8')
    segs=[{'id':f's{i}','scene_id':'scene-001','tts_text':line,'display_text':line.replace('[emphasis]',''),'tts_replacements':[]} for i,line in enumerate(body.splitlines(),1)]
    write_json(folder/'fish_manifest.json',{'schema_version':2,'source_sha256':digest(narration),'excluded_heading_lines':[1,3],'source_body_text':'\n'+body,'closing_appended':False,'segments':segs})
    Image.new('RGB',(1920,1080),(30,50,70)).save(folder/'clean1.png');Image.new('RGB',(1920,1080)).save(folder/'thumbnail.png')
    write_json(folder/'visual_cards.json',{'schema_version':1,'scenes':[{'id':'scene-001','cards':[{'text':text,'fontSize':38,'emphasis_terms':[],'count_up':False} for text in ('上涨10%','上涨原因','注意风险','感谢观看')]}]})
    write_json(folder/'metadata.json',{'long':{'title':'中文测试标题','description':'离线测试说明'}})
    write_json(folder/'finance_input.json',{'schema_version':2,'narration':'original_narration.txt','fish_manifest':'fish_manifest.json','visual_cards':'visual_cards.json','thumbnail':'thumbnail.png','metadata':'metadata.json','scenes':[{'id':'scene-001','clean_background':'clean1.png'}]})
    return folder

class ContractTests(unittest.TestCase):
    def test_final_manifest_without_planning_and_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            f=fixture(Path(temp)/'输入中文');out=Path(temp)/'job'
            result=load_input(f,ROOT,out);verify_snapshot(result)
            self.assertEqual((out/'manifest.json').read_bytes(),(f/'fish_manifest.json').read_bytes())
            (f/'metadata.json').write_text('{}')
            with self.assertRaises(Blocked):verify_snapshot(result)
    def test_invalid_manifest_or_missing_assets_before_fish(self):
        with tempfile.TemporaryDirectory() as temp:
            f=fixture(Path(temp)/'input');path=f/'fish_manifest.json';original=read_json(path)
            for mutation in ('tags','number','count','heading','hash'):
                data=copy.deepcopy(original)
                if mutation=='tags':data['segments'][0]['tts_text']=data['segments'][0]['display_text']
                if mutation=='number':data['segments'][0]['tts_text']='[emphasis]第一段上涨11%。'
                if mutation=='count':data['segments'].pop()
                if mutation=='heading':data['segments'][0]['tts_text']='Slide 1｜测试主题'
                if mutation=='hash':data['source_sha256']='0'*64
                write_json(path,data)
                with self.assertRaises(Blocked,msg=mutation):load_input(f,ROOT,Path(temp)/'job')
            write_json(path,original);(f/'thumbnail.png').unlink()
            with self.assertRaises(Blocked):load_input(f,ROOT,Path(temp)/'job')
    def test_no_model_or_cpu_credit_mechanism(self):
        text='\n'.join((ROOT/p).read_text() for p in ['scripts/run_pipeline.py','scripts/pipeline/stages.py','scripts/pipeline/contract.py','scripts/pipeline/concurrency.py'])
        for forbidden in ('stage2_plan','def handoff','RENDER_CPU_CREDITS','card_numeric_reviews'):self.assertNotIn(forbidden,text)

class QueueTests(unittest.TestCase):
    def test_1_5_100_sequential_persistent_no_replay(self):
        for count in (1,5,100):
            with tempfile.TemporaryDirectory() as temp:
                root=Path(temp);paths=[]
                for i in range(count):p=root/f'{i}.zip';p.write_bytes(b'test');paths.append(p)
                q=TaskQueue(root);q.add(paths);engine=Mock();engine.jobs=root/'tasks';engine.jobs.mkdir();engine.emit=lambda *a:None
                def save(path,config):write_json(path,config)
                engine.save.side_effect=save;seen=[]
                engine.run.side_effect=lambda **kwargs:seen.append(kwargs['resume'].stem)
                q.run_all(engine,{'gpu':'Auto'},lambda *a:None,threading.Event())
                self.assertEqual(seen,[t['id'] for t in q.tasks]);self.assertTrue(all(t['status']=='completed' for t in TaskQueue(root).tasks))
                q.run_all(engine,{},lambda *a:None,threading.Event());self.assertEqual(len(seen),count)
    def test_limit_move_remove_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);p=root/'中文.zip';p.write_bytes(b'x');q=TaskQueue(root);q.add([p]*100)
            with self.assertRaises(ValueError):q.add([p])
            ident=q.tasks[1]['id'];q.move(ident,-1);self.assertEqual(q.tasks[0]['id'],ident);q.remove(ident)
            q.tasks[0]['status']='running';q.save();self.assertEqual(TaskQueue(root).tasks[0]['status'],'blocked');self.assertFalse(hasattr(q,'retry'))
    def test_every_failure_stops_before_next_paid_job(self):
        for uncertain in (False,True):
            with tempfile.TemporaryDirectory() as temp:
                root=Path(temp);p=root/'input.zip';p.write_bytes(b'x');q=TaskQueue(root);q.add([p,p]);engine=Mock();engine.jobs=root/'tasks';engine.jobs.mkdir();engine.emit=lambda *a:None;engine.save.side_effect=lambda p,c:write_json(p,c)
                calls=[]
                def run(resume):
                    calls.append(resume);config=read_json(resume);config['runtime']=str(root);write_json(resume,config)
                    if len(calls)==1:
                        if uncertain:
                            job=root/'work/jobs'/config['run_id']/'tts';job.mkdir(parents=True);(job/'seg.pending').write_text('')
                        raise ValueError('test failure')
                engine.run.side_effect=run;q.run_all(engine,{},lambda *a:None,threading.Event())
                self.assertEqual(len(calls),1)
                self.assertEqual([t['status'] for t in q.tasks],['blocked' if uncertain else 'failed','queued'])
    def test_only_applied_queue_slots_schedule_uploads(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);p=root/'x.zip';p.write_bytes(b'x');q=TaskQueue(root);q.add([p,p])
            ids=[task['id'] for task in q.tasks]
            slots=['2027-01-02T13:00:00Z','2027-01-02T14:00:00Z']
            q.set_bulk_schedule(ids,slots)
            engine=Mock();engine.jobs=root/'tasks';engine.jobs.mkdir();engine.emit=lambda *a:None
            saved=[]
            def save(path,config):
                saved.append(copy.deepcopy(config));write_json(path,config)
            engine.save.side_effect=save
            q.run_all(engine,{'visual_theme':'style1'},lambda *a:None,threading.Event())
            self.assertEqual([config.get('publish_at') for config in saved],slots)
            q.add([p])
            q.run_all(engine,{'visual_theme':'style1'},lambda *a:None,threading.Event())
            self.assertNotIn('publish_at',saved[-1])

class SpeedScheduleTests(unittest.TestCase):
    def test_speed_current_and_frozen_legacy(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'final-timing.json';speed,state,_=process_voice.resolve_voice_speed(path)
            self.assertTrue(1.100<=speed<=1.120);self.assertEqual(speed,round(speed,3));self.assertEqual(process_voice.resolve_voice_speed(path)[0],speed)
            write_json(state,{'version':1,'speed':1.085,'speed_range':[1.08,1.11],'mode':'per-video-fixed'});old=state.read_bytes()
            self.assertEqual(process_voice.resolve_voice_speed(path)[0],1.085);self.assertEqual(old,state.read_bytes())
    def test_bulk_schedule_uses_toronto_evening_across_dst(self):
        now=datetime(2027,3,1,12,0,tzinfo=timezone.utc)
        slots=evenly_spaced_publish_times('2027-03-13','2027-03-15',3,now=now)
        self.assertEqual([s['utc'] for s in slots],[
            '2027-03-14T01:00:00Z','2027-03-15T00:00:00Z','2027-03-16T00:00:00Z'])
        self.assertIn('EST',slots[0]['local'])
        self.assertIn('EDT',slots[1]['local'])
        self.assertEqual(slots[-1]['local'],'2027-03-15 20:00:00 EDT')
        self.assertTrue(all(s['local'].split(' ')[1]=='20:00:00' for s in slots))
    def test_bulk_schedule_75_and_100_items_and_reject_101(self):
        now=datetime(2027,1,1,12,0,tzinfo=timezone.utc)
        for count in (75,100):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as temp:
                slots=evenly_spaced_publish_times('2027-01-02','2027-01-31',count,now=now)
                self.assertEqual(len(slots),count)
                self.assertEqual(slots[0]['utc'],'2027-01-03T01:00:00Z')
                self.assertEqual(slots[-1]['utc'],'2027-02-01T01:00:00Z')
                self.assertEqual(len({slot['utc'] for slot in slots}),count)
                root=Path(temp)
                paths=[]
                for i in range(count):
                    path=root/f'{i}.zip'
                    path.write_bytes(b'test')
                    paths.append(path)
                queue=TaskQueue(root)
                queue.add(paths)
                queue.set_bulk_schedule(
                    [task['id'] for task in queue.tasks],
                    [slot['utc'] for slot in slots],
                )
                self.assertEqual(
                    [task['publish_at'] for task in TaskQueue(root).tasks],
                    [slot['utc'] for slot in slots],
                )
        for count in (0,101):
            with self.subTest(rejected_count=count),self.assertRaisesRegex(ValueError,'1 到 100'):
                evenly_spaced_publish_times('2027-01-02','2027-01-31',count,now=now)
    def test_bulk_schedule_two_calendar_year_limit_and_past_dates(self):
        now=datetime(2027,1,1,12,0,tzinfo=timezone.utc)
        slots=evenly_spaced_publish_times('2027-01-02','2028-12-31',2,now=now)
        self.assertEqual(slots[-1]['local'],'2028-12-31 20:00:00 EST')
        with self.assertRaisesRegex(ValueError,'两年后'):
            evenly_spaced_publish_times('2027-01-02','2029-01-01',2,now=now)
        late_use=datetime(2027,1,2,2,0,tzinfo=timezone.utc)
        self.assertEqual(evenly_spaced_publish_times('2027-01-02','2029-01-01',2,now=late_use)[-1]['local'],'2029-01-01 20:00:00 EST')
        for start,end in [
            ('2026-12-31','2027-01-02'),
            ('2027-01-02','2029-01-02'),
            ('2029-01-02','2029-01-02'),
            ('2027-02-01','2027-01-02'),
            ('2027/01/02','2027-01-31'),
            ('2027-02-30','2027-03-01'),
        ]:
            with self.subTest(start=start,end=end),self.assertRaises(ValueError):
                evenly_spaced_publish_times(start,end,2,now=now)
        late_today=datetime(2027,1,2,2,0,tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError,'20:00 已过'):
            evenly_spaced_publish_times('2027-01-01','2027-01-02',2,now=late_today)
    def test_bulk_schedule_single_video_and_leap_day_limit(self):
        now=datetime(2028,3,1,3,0,tzinfo=timezone.utc)
        slots=evenly_spaced_publish_times('2028-03-01','2028-03-01',1,now=now)
        self.assertEqual(slots[0]['utc'],'2028-03-02T01:00:00Z')
        self.assertEqual(evenly_spaced_publish_times('2028-03-01','2030-02-28',2,now=now)[-1]['local'],'2030-02-28 20:00:00 EST')
        with self.assertRaisesRegex(ValueError,'两年后'):
            evenly_spaced_publish_times('2028-03-01','2030-03-01',2,now=now)
        with self.assertRaisesRegex(ValueError,'必须不同'):
            evenly_spaced_publish_times('2028-03-01','2028-03-01',2,now=now)
    def test_completed_controller_no_external_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'work/jobs/test/pipeline_state.json'
            write_json(path,{'version':2,'run_id':'test','completed':True,'result':{'status':'completed','video_url':'test'}})
            args=argparse.Namespace(resume=True,state=str(path))
            with patch.object(run_pipeline,'ROOT',root),patch.object(run_pipeline,'execute_stage') as execute:
                self.assertEqual(run_pipeline.execute(args),0);execute.assert_not_called()
if __name__=='__main__':unittest.main()

class RecoveryAndGpuTests(unittest.TestCase):
    def test_render_prefers_nvenc_and_fallback_preserves_fish(self):
        from pipeline import rendering
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);out=root/'final.mp4';calls=[]
            monitor=Mock();monitor.report.return_value={}
            def render_command(cmd,*a,**kw):
                calls.append(cmd)
                if len(calls)==1:raise Blocked('COMMAND_FAILED','nvenc encoder unavailable')
                out.write_bytes(b'media');return 'cpu encoding'
            with patch.dict(os.environ,{'FINANCE_GPU_MODE':'Auto'}),patch('studio.gpu.detect',return_value={'available':True}),patch('studio.gpu.Monitor',return_value=nullcontext(monitor)),patch.object(rendering,'_run_remotion',side_effect=render_command):
                rendering._desktop_render(['remotion','render'],{'root':root,'job':root,'render_concurrency':8},out)
            self.assertIn('--hardware-acceleration=required',calls[0]);self.assertIn('--hardware-acceleration=disable',calls[1]);self.assertEqual(read_json(root/'render-diagnostics.json')['render_concurrency'],8)
    def test_desktop_graphics_defaults_and_cpu_only(self):
        from studio.gpu import graphics_backend
        with patch.dict(os.environ, {'FINANCE_DESKTOP':'1','FINANCE_GPU_MODE':'Auto','FINANCE_GPU_GL':''}):
            self.assertEqual(graphics_backend(True),'angle')
            self.assertEqual(graphics_backend(False),'swangle')
        with patch.dict(os.environ, {'FINANCE_DESKTOP':'1','FINANCE_GPU_MODE':'GPU Preferred','FINANCE_GPU_GL':'default'}):
            self.assertEqual(graphics_backend(True),'default')
        with patch.dict(os.environ, {'FINANCE_DESKTOP':'1','FINANCE_GPU_MODE':'CPU Only','FINANCE_GPU_GL':'angle'}):
            self.assertEqual(graphics_backend(True),'swangle')

    def test_sampled_frame_graphics_retry_keeps_hybrid(self):
        from pipeline.rendering import _render_graphics_batch
        from unittest.mock import Mock
        run=Mock(side_effect=[Blocked('COMMAND_FAILED','GPU process is not usable'), 'ok'])
        cleanup=Mock()
        result, backend = _render_graphics_batch(run, ['remotion','render'], 'angle', cleanup=cleanup, timeout=60)
        self.assertEqual((result,backend),('ok','swangle'))
        self.assertIn('--gl=angle',run.call_args_list[0].args[0])
        self.assertIn('--gl=swangle',run.call_args_list[1].args[0])
        cleanup.assert_called_once()
        run=Mock(side_effect=Blocked('COMMAND_FAILED','missing input asset'))
        with self.assertRaises(Blocked):
            _render_graphics_batch(run,['remotion','render'],'angle')
        run.assert_called_once()

    def test_full_graphics_retry_retains_nvenc(self):
        from pipeline import rendering
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);out=root/'final.mp4';calls=[]
            monitor=Mock();monitor.report.return_value={}
            def render_command(cmd,*args,**kw):
                calls.append(cmd)
                if len(calls)==1:raise Blocked('COMMAND_FAILED','GPU process is not usable')
                out.write_bytes(b'media');return 'h264_nvenc'
            with patch.dict(os.environ,{'FINANCE_DESKTOP':'1','FINANCE_GPU_MODE':'Auto','FINANCE_GPU_GL':''}),patch('studio.gpu.detect',return_value={'available':True}),patch('studio.gpu.Monitor',return_value=nullcontext(monitor)),patch.object(rendering,'_run_remotion',side_effect=render_command):
                rendering._desktop_render(['remotion','render'],{'root':root,'job':root,'render_concurrency':4},out)
            self.assertIn('--gl=angle',calls[0])
            self.assertIn('--gl=swangle',calls[1])
            self.assertIn('--hardware-acceleration=required',calls[1])
            diag=read_json(root/'render-diagnostics.json')
            self.assertEqual(diag['chromium_gl_requested'],'angle')
            self.assertEqual(diag['chromium_gl'],'swangle')
            self.assertTrue(diag['encoder_confirmed'])

    def test_pending_processing_keeps_media_and_then_confirms_without_reupload(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'input';source.mkdir();job=root/'work/jobs/test';calls=[]
            (source/'original_narration.txt').write_text('中文测试标题\n\nSlide 1｜测试主题\n第一段测试正文。',encoding='utf-8')
            Image.new('RGB',(1920,1080),(30,50,70)).save(source/'slide1.png')
            Image.new('RGB',(1920,1080)).save(source/'thumbnail.png')
            write_json(source/'metadata.json',{'long':{'title':'中文测试标题','description':'离线测试说明'}})
            args=argparse.Namespace(resume=False,state=None,desktop_run_id='test',input_dir=str(source),publish_at=None)
            def step(number,ctx):
                calls.append(number)
                target=ctx['job']/f'op-{number}.json';write_json(target,{'ok':True})
                if number==8:(ctx['job']/'final.mp4').write_bytes(b'fake-media')
                if number==10:write_json(ctx['job']/'long-metadata.json',{'title':'测试','description':'说明'})
                if number==11:write_json(ctx['job']/'long-upload.json',{'video_id':'abcdefghi12','url':'https://www.youtube.com/watch?v=abcdefghi12'})
                return [target]
            with patch.object(run_pipeline,'ROOT',root),patch.object(run_pipeline,'execute_stage',side_effect=step),patch.object(run_pipeline,'require_processing_complete',side_effect=[Blocked('PROCESSING_PENDING','waiting'),{'ok':True}]):
                # Validator script lives in the actual source checkout.
                from pipeline import contract, slideshow
                real_contract=contract.script
                real_slideshow=slideshow.script
                with (patch.object(contract,'script',side_effect=lambda _root,*a,**k:real_contract(ROOT,*a,**k)),
                      patch.object(slideshow,'script',side_effect=lambda _root,*a,**k:real_slideshow(ROOT,*a,**k))):
                    with self.assertRaises(Blocked):run_pipeline.execute(args)
                self.assertTrue((job/'pipeline_state.json').exists());self.assertFalse(read_json(job/'pipeline_state.json').get('completed',False))
                args.resume=True;args.state=str(job/'pipeline_state.json');self.assertEqual(run_pipeline.execute(args),0)
            self.assertEqual(calls,[n for n,_ in run_pipeline.OPERATIONS])
    def test_output_root_never_falls_back_and_title_not_truncated(self):
        from studio.output import safe_title,check_output_root
        with patch('studio.output.os.name','posix'):
            with self.assertRaises(Blocked):check_output_root()
        title='完整中文标题'*25
        self.assertEqual(safe_title(title),title);self.assertEqual(safe_title('CON'),'_CON');self.assertEqual(safe_title('标题:一/二'),'标题_一_二')

class ZipBytesTests(unittest.TestCase):
    def test_cached_extraction_must_match_original_zip_bytes(self):
        from extract_input_zip import extract
        import zipfile
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'中文.zip'
            with zipfile.ZipFile(source,'w') as z:z.writestr('原稿.txt','unchanged source')
            folder=extract(source,root);self.assertEqual(extract(source,root),folder)
            (folder/'原稿.txt').write_text('changed')
            with self.assertRaises(ValueError):extract(source,root)
