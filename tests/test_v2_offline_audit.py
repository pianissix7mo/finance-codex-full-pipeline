"""Focused regressions for the V2 audit. All service calls and native APIs are mocked."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import requests
import fish_tts
import publish_finance as upload
import run_pipeline
from extract_input_zip import extract
from pipeline.concurrency import exclusive_file_lock
from pipeline.io import Blocked, digest, object_digest, write_json
from studio.app import App
from studio.cache import clean_all_cache
from studio.engine import Engine
from studio.task_queue import TaskQueue


def response(code=308, range_value=None):
    r=requests.Response();r.status_code=code;r._content=b'{}'
    if range_value is not None:r.headers['Range']=range_value
    return r


class DisplayYearNormalizationRegression(unittest.TestCase):
    def test_stage_7_age_phrase_does_not_raise_value_error(self):
        from pipeline.display import _normalize_display_text
        narration = (
            "普通家长可以先从具体表扬、观察孩子的兴趣、给一点年龄适合的选择开始。"
            "若攻击、情绪失控或冲突持续严重，影响日常生活，就请专业人员评估。"
        )
        self.assertEqual(_normalize_display_text(narration), narration)

    def test_valid_year_and_decimal_year_still_convert(self):
        from pipeline.display import _normalize_display_text
        self.assertEqual(
            _normalize_display_text("二零二六年、三点五年、一点五个"),
            "2026年、3.5年、1.5个",
        )


class SingleTaskDeletionRegression(unittest.TestCase):
    def test_delete_one_terminal_or_queued_record_preserves_other_tasks_and_files(self):
        from studio.task_queue import TaskQueue
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'input.zip'
            source.write_bytes(b'original')
            queue = TaskQueue(root)
            queue.add([source] * 6)
            ids = [task['id'] for task in queue.tasks]
            states = ['queued', 'failed', 'completed', 'blocked', 'running', 'processing']
            for task, state in zip(queue.tasks, states):
                task['status'] = state
            queue.save()
            for ident in ids[:4]:
                queue.delete_task(ident)
            self.assertEqual([t['id'] for t in queue.tasks], ids[4:])
            self.assertEqual([t['id'] for t in TaskQueue(root).tasks], ids[4:])
            self.assertEqual(source.read_bytes(), b'original')
            for ident in ids[4:]:
                with self.assertRaisesRegex(ValueError, '不能删除'):
                    queue.delete_task(ident)
            self.assertEqual([t['id'] for t in queue.tasks], ids[4:])
            with self.assertRaisesRegex(ValueError, '不存在'):
                queue.delete_task(ids[0])

    def test_ui_deletes_only_confirmed_selected_task(self):
        from studio.task_queue import TaskQueue
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'input.zip'
            source.write_bytes(b'zip')
            queue = TaskQueue(root)
            queue.add([source, source])
            first, second = [task['id'] for task in queue.tasks]
            app = App.__new__(App)
            app.busy = False
            app.root = Mock()
            app.task_queue = queue
            app.task_view = Mock()
            app.task_view.selection.return_value = (first,)
            app.refresh_queue = Mock()
            with patch('studio.app.messagebox.askyesno', return_value=False):
                app.delete_selected_task()
            self.assertEqual([t['id'] for t in queue.tasks], [first, second])
            with patch('studio.app.messagebox.askyesno', return_value=True):
                app.delete_selected_task()
            self.assertEqual([t['id'] for t in queue.tasks], [second])
            app.refresh_queue.assert_called_once_with()


class BundleManifestSafety(unittest.TestCase):
    def test_audit_release_branch_is_accepted_without_disabling_hash_validation(self):
        import hashlib
        from studio.bundle import inspect_bundle
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            sample=root/'sample.txt'
            sample.write_text('original',encoding='utf-8')
            sha=hashlib.sha256(sample.read_bytes()).hexdigest()
            manifest={'branch':'audit-v2-ui-offline-20261011',
                      'commit':'audit-sha','files':{'sample.txt':sha}}
            path=root/'studio-build.json'
            path.write_text(json.dumps(manifest),encoding='utf-8')
            self.assertEqual(inspect_bundle(root),'audit-sha')
            manifest['branch']='untrusted-branch'
            path.write_text(json.dumps(manifest),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Wrong build branch'):
                inspect_bundle(root)
            manifest['branch']='audit-v2-ui-offline-20261011'
            path.write_text(json.dumps(manifest),encoding='utf-8')
            sample.write_text('modified',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'完整性检查失败'):
                inspect_bundle(root)


class InputAndCacheSafety(unittest.TestCase):
    def test_unsafe_windows_aliases_and_directories_fail_before_extraction(self):
        import zipfile
        for name in ('../bad','C:/bad','a\\b','a//b','./a','a.','a ','a?/b',
                     'CON.txt','.extracted-ok','../bad/'):
            with self.subTest(name=name),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);source=root/'中文.zip'
                with zipfile.ZipFile(source,'w') as z:
                    z.writestr('original.txt','original');z.writestr(name,'bad')
                if name == 'a\\b':
                    # Windows ZipInfo normalizes backslashes when creating ZIPs; Linux keeps them raw.
                    # Ensure both ZIP headers contain a raw backslash to test real hostile input.
                    raw=source.read_bytes()
                    if b'a/b' in raw:
                        self.assertEqual(raw.count(b'a/b'),2)
                        source.write_bytes(raw.replace(b'a/b',b'a\\b'))
                    else:
                        self.assertEqual(raw.count(b'a\\b'),2)
                with self.assertRaises(ValueError):extract(source,root)
                self.assertFalse(any((root/'work/incoming').glob('*/original.txt')))
                self.assertTrue(source.is_file())

    def test_cache_preflights_late_bad_root_before_deleting_early_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);q=TaskQueue(root)
            runtime=root/'runtime';runtime.mkdir();(runtime/'receipt').write_text('keep')
            (root/'tasks').write_text('not a directory')
            with self.assertRaises(ValueError):clean_all_cache(root,q)
            self.assertEqual((runtime/'receipt').read_text(),'keep')
            (root/'tasks').unlink();(root/'tasks').mkdir()
            with patch.object(Path,'is_junction',lambda p:p==runtime,create=True):
                with self.assertRaises(ValueError):clean_all_cache(root,q)
            self.assertTrue(runtime.is_dir())

    def test_cache_refuses_both_live_resource_leases(self):
        for lock_name in ('v2-production.lock','v2-processing.lock'):
            with self.subTest(lock=lock_name),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);q=TaskQueue(root);(root/'runtime').mkdir()
                with exclusive_file_lock(root/'locks'/lock_name,wait=False):
                    with self.assertRaises(ValueError):clean_all_cache(root,q)
                self.assertTrue((root/'runtime').is_dir())

    def test_descriptor_cannot_use_absolute_or_parent_paths(self):
        from test_v2 import fixture
        from pipeline.contract import load_input
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);folder=fixture(root/'input');p=folder/'finance_input.json'
            data=json.loads(p.read_text())
            for name in (str(folder/'original_narration.txt'),'../input/original_narration.txt'):
                data['narration']=name;write_json(p,data)
                with self.assertRaises(Blocked) as raised:load_input(folder,ROOT,root/'job')
                self.assertEqual(raised.exception.data['code'],'ZIP_PATH')

    def test_source_slide_numbers_cannot_skip_or_repeat(self):
        from test_v2 import fixture
        from pipeline.contract import load_input
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);folder=fixture(root/'input')
            narration=folder/'original_narration.txt';text=narration.read_text()
            for number in (1,3):
                narration.write_text(text+'\nSlide '+str(number)+'｜第二页\n甲。\n乙。\n丙。\n丁。',encoding='utf-8')
                manifest=json.loads((folder/'fish_manifest.json').read_text())
                manifest['source_sha256']=digest(narration)
                manifest['excluded_heading_lines']=[1,3,8]
                manifest['source_body_text']='\n'.join(line for i,line in enumerate(narration.read_text().splitlines(),1) if i not in (1,3,8))
                manifest['segments']=[s for s in manifest['segments'] if s['scene_id']=='scene-001']+[
                    {'id':f'p2-{i}','scene_id':'scene-002','display_text':s,'tts_text':s,'tts_replacements':[]}
                    for i,s in enumerate(('甲。','乙。','丙。','丁。'))]
                write_json(folder/'fish_manifest.json',manifest)
                desc=json.loads((folder/'finance_input.json').read_text())
                desc['scenes']=[desc['scenes'][0],{'id':'scene-002','clean_background':'clean1.png'}]
                write_json(folder/'finance_input.json',desc)
                cards=json.loads((folder/'visual_cards.json').read_text());cards['scenes']=[cards['scenes'][0],dict(cards['scenes'][0],id='scene-002')]
                write_json(folder/'visual_cards.json',cards)
                with self.subTest(number=number),self.assertRaises(Blocked) as raised:
                    load_input(folder,ROOT,root/'job')
                self.assertEqual(raised.exception.data['code'],'SCENE_SOURCE')


class FishAndUploadSafety(unittest.TestCase):
    def test_fish_uncertain_errors_retain_pending_and_never_retry(self):
        rejected=response(402);server=response(503)
        for error,kept in ((requests.exceptions.ProxyError('uncertain'),True),
                (requests.ReadTimeout('uncertain'),True),(RuntimeError('after response'),True),
                (requests.HTTPError('503',response=server),True),
                (requests.HTTPError('unknown response'),True),
                (requests.HTTPError('402',response=rejected),False)):
            with self.subTest(error=type(error).__name__,kept=kept),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);target=root/'segment.mp3'
                item={'pending':target.with_suffix('.pending'),'identity':'fixed',
                      'tts_text':'正文','display_text':'正文','target':target,
                      'receipt':target.with_suffix('.receipt.json')}
                with patch.object(fish_tts,'synthesize',side_effect=error) as synth:
                    with self.assertRaises(type(error)):fish_tts.generate_segment(item,'mock','voice')
                synth.assert_called_once();self.assertEqual(item['pending'].exists(),kept)

    def test_fish_preconnect_is_bounded_and_bad_duration_keeps_pending(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);target=root/'s.mp3'
            item={'pending':root/'s.pending','identity':'fixed','tts_text':'正文',
                  'display_text':'正文','target':target,'receipt':root/'s.receipt.json'}
            with patch.object(fish_tts,'synthesize',side_effect=requests.ConnectTimeout()) as synth,patch.object(fish_tts.time,'sleep'):
                with self.assertRaises(requests.ConnectTimeout):fish_tts.generate_segment(item,'mock','voice')
            self.assertEqual(synth.call_count,3);self.assertFalse(item['pending'].exists())
            with patch.object(fish_tts,'synthesize',return_value=b'mock audio'),patch.object(fish_tts,'ffprobe_duration',return_value=float('nan')):
                with self.assertRaises(RuntimeError):fish_tts.generate_segment(item,'mock','voice')
            self.assertTrue(item['pending'].exists());self.assertFalse(item['receipt'].exists())

    def test_resumable_offsets_cannot_reset_regress_or_skip_unsent_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            video=Path(temp)/'v.mp4';video.write_bytes(b'0123456789')
            for headers in (['invalid'],['bytes=0-4'],['bytes=0-1','bytes=0-0']):
                with self.subTest(headers=headers):
                    session=Mock();session.put.side_effect=[response(range_value=h) for h in headers]
                    with patch.object(upload,'DIRECT_UPLOAD_CHUNK_BYTES',2):
                        with self.assertRaises(RuntimeError):upload._put_resumable_video(session,'https://mock',video,'mock')
                    self.assertEqual(session.put.call_count,len(headers));session.post.assert_not_called()
            state=Path(temp)/'attempt.json'
            write_json(state,{'status':'uploading','bytes_confirmed':4,'total_bytes':10})
            session=Mock();session.put.return_value=response(range_value='bytes=0-1')
            with self.assertRaises(RuntimeError):
                upload._put_resumable_video(session,'https://mock',video,'mock',resume=True,attempt_state=state)
            session.put.assert_called_once();self.assertEqual(session.put.call_args.kwargs['data'],b'')
            self.assertEqual(json.loads(state.read_text())['bytes_confirmed'],4)

    def test_proxy_failure_during_insert_is_ambiguous_and_unreplayable(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);video=root/'v.mp4';video.write_bytes(b'media')
            state=root/'attempt.json';session=Mock();session.post.side_effect=requests.exceptions.ProxyError('unknown')
            data={'title':'test','privacy':'unlisted','channel':'finance'}
            identity=upload.upload_identity(video,data,'audit',11)
            with patch.object(upload,'_access_token',return_value='mock'),patch.object(upload,'_verify_finance_channel',return_value='UCmock'):
                for _ in range(2):
                    with self.assertRaises(RuntimeError):
                        upload.upload_direct_to_youtube(session,video,data,None,attempt_state=state,identity=identity)
            session.post.assert_called_once();session.put.assert_not_called()
            self.assertEqual(json.loads(state.read_text())['status'],'uncertain')


class RecoverySafety(unittest.TestCase):
    def test_confirmed_upload_recovery_requires_saved_mp4_without_reupload(self):
        for save_failure in (False,True):
            with self.subTest(save_failure=save_failure),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);job=root/'work/jobs/audit';job.mkdir(parents=True)
                narration=root/'original.txt';narration.write_text('完整中文标题',encoding='utf-8')
                (job/'final.mp4').write_bytes(b'verified media');sha=digest(job/'final.mp4')
                write_json(job/'audio-validation.json',{'ok':True,'sha256':sha})
                write_json(job/'long-metadata.json',{'title':'test','description':'summary'})
                payload={'title':'test','description':'summary','privacy':'unlisted','category_id':'22',
                         'channel':'finance','target_channel_id':'UCmock'}
                write_json(job/'long-upload.raw.json',{'ok':True,'video_uploaded':True,
                    'video_id':'Abc12345678','channel':'finance','channel_id':'UCmock','privacy':'unlisted',
                    'thumbnail_uploaded':True,'run_id':'audit','stage':11,'media_sha256':sha,
                    'metadata':payload,'metadata_sha256':object_digest(payload)})
                state={'version':2,'run_id':'audit','publish_at':None,'visual_theme':'style1',
                       'render_concurrency':4,'inputs':{'narration':str(narration)},
                       'stages':{str(n):{'status':'completed','outputs':[]} for n in range(4,11)}}
                write_json(job/'pipeline_state.json',state)
                args=argparse.Namespace(resume=True,state=str(job/'pipeline_state.json'))
                with patch.dict(os.environ,{'FINANCE_DESKTOP':'1','EXPECTED_FINANCE_CHANNEL_ID':'UCmock'}),patch.object(run_pipeline,'ROOT',root),patch.object(run_pipeline,'verify_snapshot'),patch.object(run_pipeline,'execute_stage') as external,patch('studio.output.retain_mp4',side_effect=Blocked('MP4_COPY','disk failed') if save_failure else None) as retain:
                    if save_failure:
                        with self.assertRaises(Blocked):run_pipeline.execute(args)
                    else:self.assertEqual(run_pipeline.execute(args),0)
                external.assert_not_called();retain.assert_called_once()
                self.assertEqual(retain.call_args.args[1],sha)
                saved=json.loads((job/'pipeline_state.json').read_text())
                self.assertEqual(saved['stages'].get('11',{}).get('status')=='completed',not save_failure)
                self.assertTrue((job/'final.mp4').exists());self.assertTrue((job/'long-upload.raw.json').exists())

    def engine_fixture(self,root):
        profiles=SimpleNamespace(vault=Mock());profiles.vault.get.return_value='{"mock":"token"}'
        engine=Engine(root,profiles,lambda *args:None)
        write_json(engine.jobs/'task.json',{'runtime':str(root),'run_id':'audit','gpu':'CPU Only',
                    'channel':{'secret':'mock','channel_id':'UCmock'}})
        return engine

    def test_processing_launch_latch_and_exception_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);engine=self.engine_fixture(root)
            engine.request_processing_stop()
            with patch('studio.engine.inspect_bundle'),patch('studio.engine.subprocess.Popen') as launch:
                with self.assertRaises(ValueError):engine.finalize_processing('task')
            launch.assert_not_called();engine.clear_processing_stop()
            child=Mock();child.stdin=child.stdout=child.stderr=None
            child.communicate.side_effect=OSError('broken pipe')
            with patch('studio.engine.inspect_bundle'),patch('studio.engine.subprocess.Popen',return_value=child),patch('pipeline.io.child_process_job',side_effect=lambda p:contextlib.nullcontext()),patch('pipeline.io.terminate_process_tree') as terminate:
                with self.assertRaises(OSError):engine.finalize_processing('task')
            terminate.assert_called_once_with(child);self.assertIsNone(engine.processing_process)
            child.poll.return_value=None
            with patch('studio.engine.inspect_bundle'),patch('studio.engine.subprocess.Popen',return_value=child),patch('pipeline.io.child_process_job',side_effect=lambda p:contextlib.nullcontext()),patch('pipeline.io.terminate_process_tree',side_effect=OSError('access denied')):
                with self.assertRaises(OSError):engine.finalize_processing('task')
            self.assertIs(engine.processing_process,child)
            with self.assertRaises(ValueError):engine.clear_processing_stop()
            worker=engine.spawn(Mock());worker.process=child;engine.release_worker(worker)
            self.assertIn(id(worker),engine._workers)

    def test_completed_engine_returns_receipt_without_any_production(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);engine=self.engine_fixture(root)
            state=root/'pipeline_state.json';result={'status':'completed','video_url':'verified'}
            write_json(state,{'completed':True,'cleanup_complete':True,'result':result})
            config=json.loads((engine.jobs/'task.json').read_text());config['state']=str(state)
            write_json(engine.jobs/'task.json',config)
            with patch('studio.engine.inspect_bundle'),patch('studio.engine.subprocess.Popen') as launch:
                self.assertEqual(engine.run(resume=engine.jobs/'task.json'),result)
            launch.assert_not_called()

    def test_emergency_cleanup_rearms_read_only_monitor(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);app=App.__new__(App);app.directory=root
            app.task_queue=TaskQueue(root);app.engine=Engine(root,None,lambda *args:None)
            app.events=queue.Queue();app.processing_stop=threading.Event();app.processing_stop.set()
            app.processing_thread=None;app.closing=False;app.emergency_button=Mock()
            app.engine.request_abort();app.engine.request_processing_stop()
            app.worker=lambda fn:fn();app.begin_emergency_cleanup()
            self.assertIn('processing_restart',[item[0] for item in list(app.events.queue)])
            observed=[];app._processing_loop=lambda:observed.append(app.processing_stop.is_set())
            app.start_processing_monitor();app.processing_thread.join(2)
            self.assertEqual(observed,[False]);app.engine.require_active()
            self.assertFalse(app.engine._processing_abort.is_set())

    def test_close_releases_gui_lock_only_after_background_thread_exits(self):
        app=App.__new__(App);app.closing=False;app.busy=False;app.events=queue.Queue()
        app.processing_stop=threading.Event();app.engine=Mock();app.action_states=Mock()
        app.status=Mock();app.root=Mock();app.instance_lock=MagicMock()
        app.processing_thread=Mock();app.processing_thread.is_alive.side_effect=[True,False]
        app.begin_close()
        kind,value=app.events.get(timeout=2)
        self.assertEqual(kind,'close_ready');app.processing_thread.join.assert_called_once()
        app.instance_lock.__exit__.assert_not_called();app.root.destroy.assert_not_called()
        app.events.put((kind,value));app.tick()
        app.instance_lock.__exit__.assert_called_once();app.root.destroy.assert_called_once()


class QueueAndGuiEfficiency(unittest.TestCase):
    def test_plain_logs_and_frame_updates_do_not_write_queue(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'v.zip';source.write_bytes(b'ZIP')
            q=TaskQueue(root);q.add([source]);q.save=Mock(wraps=q.save)
            class Controller:
                jobs=root/'tasks'
                def save(self,p,c):write_json(p,c)
                def spawn(self,emit):
                    class Worker:
                        def run(self,resume,on_render_confirmed):
                            for i in range(1000):
                                emit('log','line');emit('render_progress',{'percent':i%100})
                            emit('status','rendered');on_render_confirmed()
                            return {'status':'uploaded_pending','video_url':'verified'}
                    return Worker()
                def release_worker(self,worker):pass
            emitted=Mock();q.run_all(Controller(),{},emitted,threading.Event())
            self.assertEqual(q.save.call_count,3)
            self.assertEqual(sum(c.args[0]=='log' for c in emitted.call_args_list),1000)
            self.assertEqual(TaskQueue(root).tasks[0]['status'],'processing')

    def test_queue_refresh_updates_one_row_without_rebuilding_table(self):
        app=App.__new__(App);app.task_queue=SimpleNamespace(lock=threading.RLock(),tasks=[{
            'id':'task','title':'中文视频','status':'queued','stage':'等待验证','elapsed':0,'url':''}])
        app.bulk_count=Mock();app.bulk_count.get.return_value='1';view=app.task_view=Mock()
        view.get_children.return_value=('task',);view.exists.return_value=True
        def item(iid,option=None,**kwargs):
            if option=='values':return ('1','旧标题','排队','等待验证','0 秒','')
            if option=='tags':return ('queued',)
        view.item.side_effect=item;app.refresh_queue()
        view.delete.assert_not_called();view.insert.assert_not_called();view.move.assert_not_called()
        changes=[c for c in view.item.call_args_list if 'values' in c.kwargs]
        self.assertEqual(len(changes),1);self.assertEqual(changes[0].kwargs['values'][1],'中文视频')

    def test_tick_coalesces_refresh_logs_and_repeated_urls(self):
        app=App.__new__(App);app.events=queue.Queue();app.busy=False
        app.root=Mock();app.logs=Mock();app.logs.index.return_value='10.0'
        app.refresh_queue=Mock();app.path_label=Mock();app.latest_url=app.latest_mp4=''
        for _ in range(30):
            app.events.put(('queue',None));app.events.put(('url','https://verified'))
            app.events.put(('log','line'))
        # The GUI intentionally stops a tick after 12 ms; freeze the clock to
        # test event coalescing independently of CI runner scheduling jitter.
        with patch('studio.app.time.monotonic',return_value=0):
            app.tick()
        app.refresh_queue.assert_called_once();app.logs.insert.assert_called_once()
        self.assertEqual(app.path_label.set.call_args.args[0],'YouTube：https://verified')
        self.assertEqual(app.logs.insert.call_args.args[1].count('line'),30)

    def test_style_ids_remain_frozen_and_frame_progress_uses_render_counts(self):
        app=App.__new__(App);app.selection=lambda kind,box:({'id':kind,'reference':'test-voice'} if kind=='fish' else {'id':kind})
        app.account=app.channel=None;app.concurrency=Mock();app.concurrency.get.return_value='4'
        app.gpu_mode=Mock();app.gpu_mode.get.return_value='Auto';app.visual_theme=Mock()
        for label,ident in (('图片+视频（中英）','style3'),('数学板书','style4')):
            app.visual_theme.get.return_value=label;self.assertEqual(app.config()['visual_theme'],ident)
        for retired in ('科技感', '写实感'):
            app.visual_theme.get.return_value=retired
            with self.assertRaises(ValueError):app.config()
        from pipeline import rendering
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);out=root/'final.mp4';monitor=Mock();monitor.report.return_value={}
            def render(cmd,root,timeout,on_line):
                on_line('Rendered 3/4');out.write_bytes(b'mock media');return 'cpu'
            output=io.StringIO()
            with patch('studio.gpu.detect',return_value={'available':False}),patch('studio.gpu.Monitor',return_value=contextlib.nullcontext(monitor)),patch.object(rendering,'_run_remotion',side_effect=render),contextlib.redirect_stdout(output):
                rendering._desktop_render(['remotion'],{'root':root,'job':root},out)
            counts=[json.loads(line.split(' ',1)[1]) for line in output.getvalue().splitlines() if line.startswith('REMOTION_RENDER_PROGRESS ')]
            self.assertEqual(counts,[{'percent':75,'frames':3,'total':4},{'percent':100,'frames':4,'total':4}])


if __name__=='__main__':unittest.main()
