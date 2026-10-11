"""Offline regression coverage for overlapped save/upload and read-only background finalization."""
import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]

from studio.output import retain_mp4
from studio.task_queue import TaskQueue
from pipeline.io import Blocked, object_digest, write_json
import finalize_processing as finalizer


class LocalRetentionTests(unittest.TestCase):
    def test_copy_hashes_destination_in_one_pass_without_rehashing_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);job=root/'work/jobs/run';job.mkdir(parents=True)
            data=(b'verified immutable final mp4'*4000)
            video=job/'final.mp4';video.write_bytes(data)
            sha=hashlib.sha256(data).hexdigest()
            write_json(job/'audio-validation.json',{'ok':True,'sha256':sha})
            narration=root/'narration.txt';narration.write_text('测试标题\nSlide 1',encoding='utf-8')
            ctx={'root':root,'job':job,'run_id':'run','input':{'narration':narration}}
            with patch('studio.output.check_output_root',return_value=root/'saved'), \
                 patch('studio.output.digest',side_effect=AssertionError('Avoid extra full-file digest')):
                result=retain_mp4(ctx,sha)
            self.assertEqual(result.read_bytes(),data)
            self.assertEqual(json.loads((root/'work/retained/run.json').read_text())['sha256'],sha)
            self.assertFalse(result.with_suffix('.mp4.tmp').exists())

    def test_mismatched_preverified_sha_fails_before_save(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);job=root/'work/jobs/run';job.mkdir(parents=True)
            (job/'final.mp4').write_bytes(b'source')
            write_json(job/'audio-validation.json',{'ok':True,'sha256':hashlib.sha256(b'source').hexdigest()})
            narration=root/'narration.txt';narration.write_text('标题',encoding='utf-8')
            with self.assertRaises(Blocked),patch('studio.output.check_output_root') as check:
                retain_mp4({'root':root,'job':job,'run_id':'run','input':{'narration':narration}},'0'*64)
            check.assert_not_called()


class AsyncQueueTests(unittest.TestCase):
    def test_uploaded_pending_does_not_block_next_job_or_claim_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'x.zip';src.write_bytes(b'zip')
            q=TaskQueue(root);q.add([src,src]);engine=Mock()
            engine.jobs=root/'tasks';engine.jobs.mkdir()
            engine.emit=lambda *a:None
            engine.save.side_effect=lambda p,c:write_json(p,c)
            engine.run.side_effect=lambda resume:{'status':'uploaded_pending','video_url':'https://www.youtube.com/watch?v=Abc12345678'}
            q.run_all(engine,{},lambda *a:None,threading.Event())
            self.assertEqual(engine.run.call_count,2)
            self.assertEqual([t['status'] for t in TaskQueue(root).tasks],['processing','processing'])

    def test_restart_uses_only_confirmed_upload_for_processing_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/'x.zip';src.write_bytes(b'zip')
            q=TaskQueue(root);q.add([src])
            t=q.tasks[0];t['status']='running'
            run_id='desktop-'+t['id'];runtime=root/'runtime'
            state=runtime/'work/jobs'/run_id/'pipeline_state.json';state.parent.mkdir(parents=True)
            write_json(state,{'run_id':run_id,'stages':{'11':{'status':'completed'}}})
            (root/'tasks').mkdir(exist_ok=True)
            write_json(root/'tasks'/(t['id']+'.json'),{'state':str(state),'run_id':run_id,
                       'result':{'status':'uploaded_pending'}})
            q.save()
            self.assertEqual(TaskQueue(root).tasks[0]['status'],'processing')
            write_json(root/'tasks'/(t['id']+'.json'),{'state':str(state),'run_id':run_id})
            q.tasks[0]['status']='running';q.save()
            self.assertEqual(TaskQueue(root).tasks[0]['status'],'blocked')


class Stage11OverlapTests(unittest.TestCase):
    def test_save_and_upload_overlap_but_both_are_required(self):
        from pipeline import stages
        import os

        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);job=root/'job';job.mkdir()
            (job/'final.mp4').write_bytes(b'validated media'*100)
            sha=hashlib.sha256((job/'final.mp4').read_bytes()).hexdigest()
            write_json(job/'audio-validation.json',{'ok':True,'sha256':sha})
            write_json(job/'long-metadata.json',{'title':'test','description':'summary'})
            thumbnail=root/'thumb.png';thumbnail.write_bytes(b'image')
            ctx={'root':root,'job':job,'run_id':'desktop-test','privacy':'unlisted',
                 'publish_at':None,'input':{'thumbnail':{'path':thumbnail}}}
            payload={'title':'test','description':'summary','privacy':'unlisted',
                     'category_id':'22','channel':'finance','target_channel_id':'UCtest'}
            receipt={'ok':True,'video_uploaded':True,'video_id':'Abc12345678',
                     'channel':'finance','channel_id':'UCtest','privacy':'unlisted',
                     'thumbnail_uploaded':True,'run_id':'desktop-test','stage':11,
                     'media_sha256':sha,'metadata':payload,'metadata_sha256':object_digest(payload)}
            from threading import Event
            upload_started=Event();save_started=Event()
            def save(*args):
                save_started.set()
                if not upload_started.wait(4):raise AssertionError('upload did not overlap save')
            def upload_script(*args,**kwargs):
                upload_started.set()
                if not save_started.wait(4):raise AssertionError('save did not overlap upload')
                write_json(job/'long-upload.raw.json',receipt)
            with patch.dict(os.environ,{'FINANCE_DESKTOP':'1','EXPECTED_FINANCE_CHANNEL_ID':'UCtest'}), \
                 patch('studio.output.check_output_root'), \
                 patch('studio.output.retain_mp4',side_effect=save), \
                 patch.object(stages,'check_image'),patch.object(stages,'script',side_effect=upload_script):
                self.assertEqual(stages.execute_stage(11,ctx),[job/'long-upload.json'])
            self.assertTrue(save_started.is_set() and upload_started.is_set())
            self.assertTrue((job/'long-upload.json').is_file())

    def test_local_save_failure_after_upload_does_not_complete_stage(self):
        from pipeline import stages
        import os

        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);job=root/'job';job.mkdir()
            (job/'final.mp4').write_bytes(b'verified')
            sha=hashlib.sha256(b'verified').hexdigest()
            write_json(job/'audio-validation.json',{'ok':True,'sha256':sha})
            write_json(job/'long-metadata.json',{'title':'t','description':'d'})
            thumb=root/'thumb.png';thumb.write_bytes(b'image')
            ctx={'root':root,'job':job,'run_id':'r','privacy':'unlisted',
                 'publish_at':None,'input':{'thumbnail':{'path':thumb}}}
            def fake_upload(*args,**kwargs):
                (job/'long-upload.raw.json').write_text('confirmed session receipt',encoding='utf-8')
            with patch.dict(os.environ,{'FINANCE_DESKTOP':'1','EXPECTED_FINANCE_CHANNEL_ID':'UCtest'}), \
                 patch('studio.output.check_output_root'), \
                 patch('studio.output.retain_mp4',side_effect=Blocked('MP4_COPY','disk error')), \
                 patch.object(stages,'check_image'),patch.object(stages,'script',side_effect=fake_upload):
                with self.assertRaises(Blocked):
                    stages.execute_stage(11,ctx)
            self.assertFalse((job/'long-upload.json').exists())
            self.assertTrue((job/'final.mp4').exists())
            self.assertTrue((job/'long-upload.raw.json').exists())


class DesktopUploadProbeTests(unittest.TestCase):
    def test_desktop_skips_duplicate_processing_probe_after_upload(self):
        import os
        import publish_finance as upload
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);video=root/'final.mp4';video.write_bytes(b'test')
            data={'title':'t','description':'d','privacy':'unlisted','category_id':'22','channel':'finance'}
            ident=upload.upload_identity(video,data,'desktop-test',11)
            session=Mock()
            from requests import Response
            response=Response();response.status_code=200
            response._content=json.dumps({'id':'Abc12345678'}).encode('utf-8')
            session.post.return_value=Response()
            session.post.return_value.status_code=200
            session.post.return_value.headers['Location']='https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test'
            session.put.return_value=response
            # Channel/credentials are preflight-only, no processing read.
            with patch.dict(os.environ,{'FINANCE_DESKTOP':'1'}), \
                 patch('studio.protected.protect',return_value='dpapi:v1:offline-fixture') as protect, \
                 patch.object(upload,'_access_token',return_value='token'), \
                 patch.object(upload,'_verify_finance_channel',return_value='UCtest'), \
                 patch.object(upload,'check_processing_once') as processing:
                result=upload.upload_direct_to_youtube(session,video,data,None,
                                                        attempt_state=root/'attempt.json',identity=ident)
            self.assertTrue(protect.called)
            self.assertEqual(result['processing_status'],'PROCESSING_PENDING')
            processing.assert_not_called()


class ReadOnlyFinalizerTests(unittest.TestCase):
    def fixture(self,root):
        run_id='desktop-verified';job=root/'work/jobs'/run_id;job.mkdir(parents=True)
        (job/'final.mp4').write_bytes(b'valid local media')
        sha=hashlib.sha256((job/'final.mp4').read_bytes()).hexdigest()
        write_json(job/'audio-validation.json',{'ok':True,'sha256':sha,'media':{'duration':30}})
        write_json(job/'long-metadata.json',{'title':'已验证','description':'说明'})
        state={'version':2,'run_id':run_id,'stages':{'11':{'status':'completed'}},
               'publish_at':None,'processing_pending':True}
        write_json(job/'pipeline_state.json',state)
        payload={'title':'已验证','description':'说明','privacy':'unlisted','category_id':'22','channel':'finance'}
        receipt={'ok':True,'video_uploaded':True,'video_id':'Abc12345678','channel':'finance',
                 'privacy':'unlisted','thumbnail_uploaded':True,'run_id':run_id,'stage':11,
                 'media_sha256':sha,'metadata':payload,'metadata_sha256':object_digest(payload)}
        write_json(job/'long-upload.json',receipt)
        return run_id,job

    def test_pending_processing_never_completes_or_cleans(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);run_id,job=self.fixture(root)
            with patch.object(finalizer,'ROOT',root), \
                 patch.object(finalizer,'require_processing_complete',side_effect=Blocked('PROCESSING_PENDING','pending')):
                with self.assertRaises(Blocked):
                    finalizer.finalize_run(run_id)
            self.assertTrue((job/'final.mp4').exists())
            self.assertFalse(json.loads((job/'pipeline_state.json').read_text()).get('completed',False))

    def test_finished_processing_marks_completed_before_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);run_id,job=self.fixture(root)
            with patch.object(finalizer,'ROOT',root), \
                 patch.object(finalizer,'require_processing_complete',return_value={'processing_status':'PROCESSING_COMPLETED'}):
                result=finalizer.finalize_run(run_id)
            self.assertEqual(result['status'],'completed')
            state=json.loads((job/'pipeline_state.json').read_text())
            self.assertTrue(state['completed']);self.assertTrue(state['cleanup_complete'])
            self.assertFalse((job/'final.mp4').exists())
            self.assertTrue((job/'long-upload.json').exists())

    def test_no_reupload_or_repeat_processing_after_completion(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);run_id,job=self.fixture(root)
            state=json.loads((job/'pipeline_state.json').read_text())
            state.update(completed=True,cleanup_complete=False,
                         result={'status':'completed','video_url':'https://www.youtube.com/watch?v=Abc12345678'})
            write_json(job/'pipeline_state.json',state)
            with patch.object(finalizer,'ROOT',root), \
                 patch.object(finalizer,'require_processing_complete') as probe:
                result=finalizer.finalize_run(run_id)
            probe.assert_not_called()
            self.assertEqual(result['status'],'completed')
            self.assertTrue(json.loads((job/'pipeline_state.json').read_text())['cleanup_complete'])


if __name__=='__main__':
    unittest.main()
