"""Regression probes of real upload/recovery paths; all HTTP and clocks are fake."""
import io
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import publish_finance as upload
import run_pipeline
from pipeline.display import _normalize_display_text
from pipeline.io import Blocked, read_json, write_json


def response(code, payload=None, headers=None):
    r = upload.requests.Response()
    r.status_code = code
    r._content = json.dumps(payload or {}).encode()
    r.headers.update(headers or {})
    return r


class AuditRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / 'final.mp4'
        self.video.write_bytes(b'original-video')
        self.attempt = self.root / 'stage_11.external-attempt.json'
        self.session = Mock()
        self.session._finance_access_token = 'old-token'
        self.data = {'title': 'T', 'description': 'D', 'privacy': 'private',
                     'category_id': '22', 'channel': 'finance',
                     'publish_at': '2030-01-01T00:00:00Z'}
        self.identity = upload.upload_identity(self.video, self.data, 'r', 11)

    def test_expiry_during_backoff_never_creates_second_session(self):
        self.session.post.return_value = response(503)
        # Initial guard and attempt 1 pass; attempt 2 has crossed the deadline.
        with patch.object(upload, '_access_token', return_value='token'), \
             patch.object(upload, '_verify_finance_channel', return_value='channel'), \
             patch.object(upload, 'normalize_publish_at', side_effect=[self.data['publish_at'],
                 self.data['publish_at'], ValueError('publishAt must be in the future')]), \
             patch.object(upload.time, 'sleep'), self.assertRaises(ValueError):
            upload.upload_direct_to_youtube(self.session, self.video, self.data, None,
                                           attempt_state=self.attempt, identity=self.identity)
        self.assertEqual(self.session.post.call_count, 1)
        self.session.put.assert_not_called()
        self.assertEqual(read_json(self.attempt)['attempt_count'], 1)
        self.assertEqual(read_json(self.attempt)['status'], 'request_rejected')

    def test_saved_session_still_resumes_after_scheduled_time(self):
        write_json(self.attempt, {**self.identity, 'status': 'uploading',
            'upload_url': 'https://www.googleapis.com/upload/old', 'attempt_count': 1})
        self.session.put.return_value = response(200, {'id': 'Abc12345678'})
        with patch.object(upload, '_access_token', return_value='token'), \
             patch.object(upload, '_verify_finance_channel', return_value='channel'), \
             patch.object(upload, 'normalize_publish_at', side_effect=AssertionError('Do not reschedule')):
            result = upload.upload_direct_to_youtube(self.session, self.video, self.data, None,
                                                     attempt_state=self.attempt, identity=self.identity)
        self.session.post.assert_not_called()
        self.assertEqual(result['publish_at'], self.data['publish_at'])

    def test_saved_session_query_has_one_five_attempt_budget(self):
        self.session.put.return_value = response(503)
        with patch.object(upload.time, 'sleep') as sleep, self.assertRaises(upload.requests.RequestException):
            upload._put_resumable_video(self.session, 'saved-session', self.video, 'token', resume=True)
        self.assertEqual(self.session.put.call_count, 5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2, 4, 8])
        self.session.post.assert_not_called()

    def test_thumbnail_401_resends_identical_body_with_fresh_token(self):
        thumb = self.root / 'thumb.png'
        thumb.write_bytes(b'complete-thumbnail')
        bodies, tokens = [], []
        def post(url, **kwargs):
            bodies.append(kwargs['data'].read())
            tokens.append(kwargs['headers']['Authorization'])
            return response(401 if len(bodies) == 1 else 200)
        self.session.post.side_effect = post
        with patch.object(upload, '_access_token', return_value='new-token'):
            ok, error = upload._upload_thumbnail_direct(self.session, 'old-token', 'Abc12345678', thumb)
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(bodies, [thumb.read_bytes()] * 2)
        self.assertEqual(tokens, ['Bearer old-token', 'Bearer new-token'])

    def test_wrong_run_is_rejected_before_thumbnail_recovery(self):
        write_json(self.root / 'long-metadata.json', {'title': 'T', 'description': 'D'})
        ctx = {'job': self.root, 'privacy': 'unlisted', 'run_id': 'r'}
        identity = run_pipeline._expected_upload_identity(11, ctx)
        write_json(self.attempt, {**identity, 'run_id': 'other-run', 'status': 'confirmed',
                                 'video_id': 'Abc12345678', 'thumbnail_uploaded': False})
        with self.assertRaises(Blocked) as raised:
            run_pipeline._recover_saved_upload(11, ctx)
        self.assertEqual(raised.exception.data['code'], 'UPLOAD_ATTEMPT_IDENTITY_MISMATCH')
        self.assertFalse((self.root / 'long-upload.json').exists())

    def test_approximate_amounts_keep_scale_units(self):
        for text in ['30来万人民币', '200余万美元', '500多亿美元', '七八个人', '两三家']:
            with self.subTest(text=text):
                self.assertEqual(_normalize_display_text(text), text)

    def test_cold_dependency_install_completes_without_nested_lock(self):
        root = Path(run_pipeline.__file__).resolve().parents[1]
        code = '''
import json,sys,tempfile
from pathlib import Path
from unittest.mock import patch
import run_pipeline
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    root.joinpath('package.json').write_text(json.dumps({'dependencies':{
        'remotion':'4.0.534','@remotion/cli':'4.0.534'}}))
    calls=[]
    def install(cmd,cwd,timeout):
        calls.append(cmd)
        cli=root/'node_modules/.bin/remotion'; cli.parent.mkdir(parents=True);cli.touch()
        for name in ['remotion','@remotion/cli']:
            p=root/'node_modules'/name/'package.json';p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps({'version':'4.0.534'}))
        return ''
    with patch.object(run_pipeline,'run',side_effect=install),patch.object(run_pipeline,'_require_command'):
        run_pipeline._ensure_remotion_dependencies({'root':root},8)
        run_pipeline._ensure_remotion_dependencies({'root':root},8)
    assert len(calls)==1
'''
        result = subprocess.run([sys.executable, '-c', code], cwd=root,
            env={**__import__('os').environ,'PYTHONPATH':str(root/'scripts')},
            capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_cli_does_not_hide_wrong_remotion_version(self):
        root=self.root
        (root/'package.json').write_text(json.dumps({'dependencies':{
            'remotion':'4.0.534','@remotion/cli':'4.0.534'}}))
        cli=root/'node_modules/.bin/remotion';cli.parent.mkdir(parents=True);cli.touch()
        for name in ('remotion','@remotion/cli'):
            p=root/'node_modules'/name/'package.json';p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps({'version':'4.0.529'}))
        def install(*args,**kw):
            for name in ('remotion','@remotion/cli'):
                (root/'node_modules'/name/'package.json').write_text(json.dumps({'version':'4.0.534'}))
        with patch.object(run_pipeline,'_require_command'),patch.object(run_pipeline,'run',side_effect=install) as npm:
            run_pipeline._ensure_remotion_dependencies({'root':root},8)
        npm.assert_called_once()


if __name__ == '__main__':
    unittest.main()
