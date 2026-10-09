"""Direct production upload, resumable recovery and final Fish boundary tests (offline)."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fish_tts
import process_voice
import publish_finance as upload
from pipeline import stages
from pipeline.io import Blocked, digest, is_narration_heading, read_json, write_json
import run_pipeline

SESSION_URL = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=private-session'
VIDEO_ID = 'Abc12345678'


def response(status=200, payload=None, headers=None):
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers or {})
    result._content = json.dumps(payload or {}).encode()
    return result


class DirectUploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.video = self.root / 'final.mp4'; self.video.write_bytes(b'validated-media')
        self.attempt = self.root / 'stage_11.external-attempt.json'
        self.data = {'title': 'title', 'description': 'description', 'privacy': 'unlisted',
                     'category_id': '22', 'channel': 'finance'}
        self.identity = upload.upload_identity(self.video, self.data, 'run-test', 11)
        self.token = patch.object(upload, '_access_token', return_value='private-access-token')
        self.channel = patch.object(upload, '_verify_finance_channel', return_value=upload.EXPECTED_FINANCE_CHANNEL_ID)
        self.token.start(); self.channel.start()
        self.addCleanup(self.token.stop); self.addCleanup(self.channel.stop)
        from unittest.mock import Mock
        self.session = Mock()
        self.session.post.return_value = response(headers={'Location': SESSION_URL})
        self.session.put.return_value = response(payload={'id': VIDEO_ID})

    def send(self, thumbnail=None):
        return upload.upload_direct_to_youtube(self.session, self.video, self.data, thumbnail,
                                               attempt_state=self.attempt, identity=self.identity)

    def test_session_is_persisted_before_any_video_bytes(self):
        def put(*args, **kwargs):
            saved = read_json(self.attempt)
            self.assertEqual(saved['upload_url'], SESSION_URL)
            self.assertEqual(saved['status'], 'uploading')
            self.assertEqual(saved['media_sha256'], digest(self.video))
            self.assertEqual(kwargs['data'], self.video.read_bytes())
            return response(payload={'id': VIDEO_ID})
        self.session.put.side_effect = put
        result = self.send()
        self.assertEqual(result['video_id'], VIDEO_ID)
        self.assertEqual(read_json(self.attempt)['status'], 'confirmed')
        self.assertEqual(self.session.post.call_args.kwargs['json']['status']['privacyStatus'], 'unlisted')

    def test_confirmation_is_saved_before_thumbnail_failure(self):
        thumb = self.root / 'thumb.png'; thumb.write_bytes(b'thumbnail')
        def thumbnail(*args):
            self.assertEqual(read_json(self.attempt)['status'], 'confirmed')
            self.assertEqual(read_json(self.attempt)['video_id'], VIDEO_ID)
            return False, 'failed'
        with patch.object(upload, '_upload_thumbnail_direct', side_effect=thumbnail):
            with self.assertRaisesRegex(RuntimeError, 'thumbnail pending'):
                self.send(thumb)
        self.assertTrue(read_json(self.attempt)['thumbnail_failed'])
        self.session.reset_mock()
        with patch.object(upload, '_upload_thumbnail_direct', return_value=(True, None)):
            self.assertEqual(self.send(thumb)['video_id'], VIDEO_ID)
        self.session.post.assert_not_called(); self.session.put.assert_not_called()

    def test_restart_queries_completed_session_without_new_insert(self):
        write_json(self.attempt, {**self.identity, 'attempt_count': 3, 'status': 'uncertain',
                                 'transport': 'direct_youtube', 'upload_url': SESSION_URL})
        self.session.put.return_value = response(payload={'id': VIDEO_ID})
        self.assertEqual(self.send()['video_id'], VIDEO_ID)
        self.session.post.assert_not_called()
        self.assertEqual(self.session.put.call_args.kwargs['headers']['Content-Range'],
                         f'bytes */{self.video.stat().st_size}')
        self.assertEqual(read_json(self.attempt)['attempt_count'], 3)

    def test_resume_uploads_only_unacknowledged_bytes(self):
        write_json(self.attempt, {**self.identity, 'attempt_count': 1, 'status': 'uploading',
                                 'transport': 'direct_youtube', 'upload_url': SESSION_URL})
        self.session.put.side_effect = [response(308, headers={'Range': 'bytes=0-4'}),
                                        response(payload={'id': VIDEO_ID})]
        self.send()
        self.session.post.assert_not_called()
        self.assertEqual(self.session.put.call_args.kwargs['data'], self.video.read_bytes()[5:])

    def test_lost_final_chunk_response_queries_same_session(self):
        self.session.put.side_effect = [requests.ReadTimeout('secret-url'), response(payload={'id': VIDEO_ID})]
        with patch.object(upload.time, 'sleep'):
            self.assertEqual(self.send()['video_id'], VIDEO_ID)
        self.assertEqual(self.session.post.call_count, 1)
        self.assertEqual(self.session.put.call_count, 2)

    def test_rejected_initiation_consumes_budget_and_never_uploads_bytes(self):
        self.session.post.return_value = response(403)
        with self.assertRaises(upload.DirectUploadRejected): self.send()
        self.assertEqual(read_json(self.attempt)['status'], 'request_rejected')
        self.assertEqual(read_json(self.attempt)['attempt_count'], 1)
        self.session.put.assert_not_called()

    def test_preconnect_failure_does_not_consume_budget(self):
        self.session.post.side_effect = requests.ConnectTimeout('connect')
        with self.assertRaises(RuntimeError): self.send()
        self.assertEqual(read_json(self.attempt)['status'], 'transport_not_sent')
        self.assertEqual(read_json(self.attempt)['attempt_count'], 0)

    def test_ambiguous_initiation_never_blindly_replays(self):
        self.session.post.side_effect = requests.ReadTimeout('private')
        with self.assertRaises(RuntimeError): self.send()
        self.assertEqual(read_json(self.attempt)['status'], 'uncertain')
        with self.assertRaisesRegex(RuntimeError, 'uncertain'): self.send()
        self.assertEqual(self.session.post.call_count, 1)

    def test_attempt_budget_is_enforced(self):
        write_json(self.attempt, {**self.identity, 'attempt_count': upload._UPLOAD_INITIATION_ATTEMPTS, 'status': 'request_rejected'})
        with self.assertRaisesRegex(RuntimeError, 'budget'): self.send()
        self.session.post.assert_not_called()

    def test_conflicting_identity_never_queries_or_sends(self):
        write_json(self.attempt, {**self.identity, 'media_sha256': 'changed', 'attempt_count': 1,
                                 'status': 'uncertain', 'upload_url': SESSION_URL})
        with self.assertRaisesRegex(RuntimeError, 'identity'): self.send()
        self.session.post.assert_not_called(); self.session.put.assert_not_called()

    def test_expired_session_never_creates_new_video(self):
        write_json(self.attempt, {**self.identity, 'attempt_count': 1, 'status': 'uncertain',
                                 'transport': 'direct_youtube', 'upload_url': SESSION_URL})
        self.session.put.return_value = response(404)
        with self.assertRaises(RuntimeError): self.send()
        self.session.post.assert_not_called()
        self.assertNotEqual(read_json(self.attempt)['status'], 'confirmed')

    def test_no_progress_is_bounded(self):
        self.session.put.return_value = response(308)
        with self.assertRaises(RuntimeError): self.send()
        self.assertLessEqual(self.session.put.call_count, 6)
        self.assertEqual(self.session.post.call_count, 1)

    def test_invalid_result_preserves_session_for_reconciliation(self):
        self.session.put.return_value = response(payload={'id': 'bad'})
        with self.assertRaises(RuntimeError): self.send()
        self.assertEqual(read_json(self.attempt)['status'], 'uncertain')
        self.assertEqual(read_json(self.attempt)['upload_url'], SESSION_URL)

    def test_credentials_resolve_repo_token_and_explicit_overrides(self):
        info = {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh'}
        repo = self.root / 'private_credentials'; repo.mkdir()
        write_json(repo / 'finance_youtube_token.json', info)
        with patch.dict(os.environ, {}, clear=True), patch.object(upload, '__file__', str(self.root/'scripts/publish_finance.py')):
            self.assertEqual(upload._direct_credential_info(), info)
            with patch.dict(os.environ, {'YOUTUBE_FINANCE_TOKEN_JSON': json.dumps({**info, 'client_id': 'override'})}):
                self.assertEqual(upload._direct_credential_info()['client_id'], 'override')

    def test_long_cli_cannot_select_render_even_with_stale_env(self):
        timing = self.root / 'final-timing.json'; timing.write_text('{}')
        receipt = self.root / 'receipt.json'
        argv = ['publish_finance.py', str(self.video), '--timing', str(timing), '--title', 'title',
                '--run-id', 'run-test', '--stage', '11', '--attempt-state', str(self.attempt), '--result', str(receipt)]
        with patch.object(sys, 'argv', argv), patch.object(upload, 'validate_before_upload'), \
             patch.object(upload, '_http_session', return_value=self.session), \
             patch.dict(os.environ, {'YOUTUBE_UPLOAD_TRANSPORT': 'publisher', 'YOUTUBE_CLOUD_PUBLISHER_URL': 'https://invalid'}), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(upload.main(), 0)
        self.assertEqual(read_json(receipt)['transport'], 'direct_youtube')
        self.assertTrue(self.session.post.call_args.args[0].startswith(upload.YOUTUBE_UPLOAD_BASE))

    def test_bad_session_url_cannot_receive_credentials(self):
        self.session.post.return_value = response(headers={'Location': 'https://attacker.invalid/upload'})
        with self.assertRaises(RuntimeError): self.send()
        self.session.put.assert_not_called()



class FinalBoundaryTests(unittest.TestCase):
    def test_all_ordered_segments_send_and_cache_identical_final_text(self):
        # No network: exercise the actual Fish main -> generate -> synthesize -> HTTP body path.
        samples = ['[confident]433MW', '3.59GW', '2.7GWh', '$1.2T 25bps FY2027']
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); manifest = base / 'manifest.json'; out = base / 'tts'
            write_json(manifest, {'segments': [{'id': f's{i}', 'scene_id': 'scene-001',
                'display_text': sample, 'tts_text': sample} for i, sample in enumerate(samples)]})
            bodies = []
            def post(url, **kwargs):
                bodies.append(kwargs['json']); return response()
            with patch.object(fish_tts.requests, 'post', side_effect=post), \
                 patch.object(fish_tts, 'ffprobe_duration', return_value=1.0), \
                 patch.dict(os.environ, {'FISH_AUDIO_API_KEY': 'key', 'FISH_AUDIO_REFERENCE_ID': 'voice'}), \
                 patch.object(sys, 'argv', ['fish', str(manifest), '--out', str(out), '--resume']), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(fish_tts.main(), 0)
                self.assertEqual(fish_tts.main(), 0)
            self.assertEqual(len(bodies), 4)
            rendered = read_json(out/'rendered_segments.json')['segments']
            for seg in rendered:
                expected = fish_tts.request_body(seg['tts_text'], 'voice')['text']
                self.assertIn(expected, [b['text'] for b in bodies])
                receipt = Path(seg['file']).with_suffix('.receipt.json')
                self.assertEqual(read_json(receipt)['identity'], fish_tts.identity_for(seg['tts_text'], 'voice'))
            self.assertEqual([s['display_text'] for s in rendered], samples)

    def test_lower_chinese_number_groups_keep_one_before_ten(self):
        self.assertEqual(fish_tts.request_body('100010MW', 'voice')['text'], '十万零一十兆瓦')
        self.assertEqual(fish_tts.request_body('10MW', 'voice')['text'], '十兆瓦')

    def test_bracketed_titles_are_recognized_and_never_spoken(self):
        self.assertTrue(is_narration_heading('【Slide 1｜AI 电力】'))
        self.assertTrue(is_narration_heading('## Slide 1｜AI 电力'))
        self.assertFalse(is_narration_heading('这里是正文 Slide 1'))
        body = fish_tts.request_body('【Slide 1｜AI 电力】\n433MW', 'voice')
        self.assertEqual(body['text'], '四百三十三兆瓦')

    def test_missing_speed_state_with_existing_timing_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            timing = Path(tmp)/'final-timing.json'; write_json(timing, {'speed': 1.095})
            with self.assertRaises(ValueError): process_voice.resolve_voice_speed(timing)
            self.assertFalse((timing.parent/'voice-speed.json').exists())


if __name__ == '__main__':
    unittest.main()

