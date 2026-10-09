"""Small offline checks for scheduling, extraction and production recovery."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import cleanup_completed_job as completed
import extract_input_zip
import fish_tts
import publish_finance
import run_pipeline
from pipeline import rendering, stages
from pipeline.io import digest, object_digest, read_json, write_json


class ProductionAuditSmokeTests(unittest.TestCase):
    def test_scheduled_receipts_finish_cleanup_and_terminal_resume_without_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_id = 'scheduled-run'
            job = root / 'work/jobs' / run_id
            job.mkdir(parents=True)
            inputs = {'provided_metadata': {}}
            fingerprint = object_digest(inputs)[:20]
            inputs.update(job_id=fingerprint, input_fingerprint=fingerprint)
            state = {'run_id': run_id, 'inputs': inputs, 'input_fingerprint': fingerprint,
                     'publish_at': '2000-01-01T00:00:00Z', 'stages': {}}
            ctx = {'run_id': run_id, 'privacy': 'private', 'publish_at': state['publish_at']}
            for stage, kind in completed.UPLOADS:
                video = job / ('final.mp4' if kind == 'long' else 'short.mp4')
                video.write_bytes(b'confirmed-media')
                meta = {'title': 'title', 'description': 'description'}
                write_json(job / f'{kind}-metadata.json', meta)
                receipt = {**stages._upload_identity(ctx, stage, video, meta),
                           'ok': True, 'video_uploaded': True, 'thumbnail_uploaded': True, 'video_id': 'Abc12345678',
                           'channel': 'finance', 'privacy': 'private',
                           'publish_at': state['publish_at']}
                # Crash after receipt persistence, before marking the stage completed.
                write_json(job / f'{kind}-upload.raw.json', receipt)
            write_json(job / 'pipeline_state.json', state)
            (job / 'tts').mkdir()
            (job / 'tts/segment.mp3').write_bytes(b'disposable')
            public = root / 'public/jobs' / run_id
            public.mkdir(parents=True)
            self.assertEqual(completed.completion_status(root, state), 'cleanup_pending')
            with patch.object(completed, 'require_processing_complete', return_value={'processing_status':'PROCESSING_COMPLETED'}):
                completed.cleanup(root, run_id)
            self.assertFalse(job.exists())
            self.assertFalse(public.exists())
            terminal = read_json(root / 'work/receipts' / (run_id + '.json'))
            self.assertEqual(terminal['run_id'], run_id)
            self.assertEqual([item['kind'] for item in terminal['uploads']],
                             [kind for _, kind in completed.UPLOADS])
            self.assertTrue(all(item['video_id'] == 'Abc12345678' for item in terminal['uploads']))
            with patch.object(run_pipeline, 'ROOT', root), \
                 patch.object(run_pipeline, 'execute_stage', side_effect=AssertionError('replay')), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run_pipeline.main([
                    '--execute', '--resume', '--state', str(job / 'pipeline_state.json')
                ]), 0)

    def test_existing_scheduled_session_can_resume_after_its_publish_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / 'final.mp4'
            video.write_bytes(b'video')
            attempt = Path(tmp) / 'attempt.json'
            data = {'title': 'title', 'privacy': 'private', 'publish_at': '2000-01-01T00:00:00Z'}
            identity = publish_finance.upload_identity(video, data, 'run', 11)
            write_json(attempt, {**identity, 'status': 'uncertain', 'attempt_count': 1,
                                'upload_url': 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=session'})
            session = Mock()
            response = Mock(status_code=200, ok=True)
            response.json.return_value = {'id': 'Abc12345678'}
            session.put.return_value = response
            with patch.object(publish_finance, '_access_token', return_value='token'), \
                 patch.object(publish_finance, '_verify_finance_channel', return_value='finance'):
                result = publish_finance.upload_direct_to_youtube(
                    session, video, data, None, attempt_state=attempt, identity=identity)
                self.assertEqual(result['video_id'], 'Abc12345678')
                session.post.assert_not_called()
            argv = ['upload', str(video), '--timing', str(video), '--title', 'title',
                    '--privacy', 'private', '--publish-at', data['publish_at']]
            with patch.object(sys, 'argv', argv), \
                 patch.object(publish_finance, 'validate_before_upload'), \
                 patch.object(publish_finance, '_http_session', return_value=session), \
                 patch.object(publish_finance, 'upload_direct_to_youtube', return_value=result), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(publish_finance.main(), 0)

    def test_expired_schedule_cannot_start_a_new_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / 'final.mp4'
            video.write_bytes(b'video')
            session = Mock()
            with patch.object(publish_finance, '_access_token', return_value='token'), \
                 patch.object(publish_finance, '_verify_finance_channel', return_value='finance'), \
                 self.assertRaises(ValueError):
                publish_finance.upload_direct_to_youtube(
                    session, video, {'privacy': 'private', 'publish_at': '2000-01-01T00:00:00Z'},
                    None, attempt_state=None, identity={})
            session.post.assert_not_called()

    def test_missing_python_dependency_is_repaired_once(self):
        with patch.object(run_pipeline.importlib.util, 'find_spec', side_effect=[None, None, object()]), \
             patch.object(run_pipeline, 'run') as install, \
             patch.object(run_pipeline, '_require_command'), \
             patch.object(run_pipeline, 'dependency_install_lock', return_value=contextlib.nullcontext()):
            run_pipeline._ensure_python_module('PIL', 1)
        install.assert_called_once()
        self.assertIn('requirements.txt', str(install.call_args.args[0]))

    def test_proxy_failure_retries_fish_without_an_uncertain_pending_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'segment.mp3'
            item = {'display_text': '正文', 'tts_text': '正文', 'identity': 'identity', 'target': target,
                    'receipt': target.with_suffix('.receipt.json'), 'pending': target.with_suffix('.pending')}
            with patch.object(fish_tts, 'synthesize', side_effect=[fish_tts.requests.exceptions.ProxyError(), b'audio']), \
                 patch.object(fish_tts, 'ffprobe_duration', return_value=1.0), \
                 patch.object(fish_tts.time, 'sleep'):
                fish_tts.generate_segment(item, 'key', 'voice')
            self.assertFalse(item['pending'].exists())
            self.assertEqual(read_json(item['receipt'])['sha256'], digest(target))

    def test_render_always_defaults_to_two_workers(self):
        ctx = {'root': ROOT, 'job': ROOT / 'work/jobs/smoke'}
        with patch.object(rendering, '_prepare_render_font'), \
             patch.object(rendering, '_prepare_remotion_browser', return_value=[]), \
             patch.object(rendering, '_run_remotion') as render:
            rendering.render(ctx)
        self.assertIn('--concurrency=2', render.call_args.args[0])

    def test_reextracting_same_zip_preserves_existing_input_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'input.zip'
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('narration.txt', '正文')
            target = extract_input_zip.extract(source, root)
            original = (target / 'narration.txt').stat().st_mtime_ns
            self.assertEqual(extract_input_zip.extract(source, root), target)
            self.assertEqual((target / 'narration.txt').stat().st_mtime_ns, original)


if __name__ == '__main__':
    unittest.main()
