"""Offline evidence, auth recovery and duplicate-prevention regressions."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import publish_finance as upload

URL = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=secret-session'
VIDEO = 'Abc12345678'

def response(code=200, payload=None, headers=None):
    result = requests.Response()
    result.status_code = code
    result._content = json.dumps(payload or {}).encode()
    result.headers.update(headers or {})
    return result

class UploadDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.video = root / 'final.mp4'
        self.video.write_bytes(b'media')
        self.state = root / 'attempt.json'
        self.data = {'title': 'test', 'privacy': 'private', 'channel': 'finance'}
        self.identity = upload.upload_identity(self.video, self.data, 'test-run', 11)
        self.session = Mock()
        self.session.post.return_value = response(headers={'Location': URL})
        self.session.put.return_value = response(payload={'id': VIDEO})
        for name, value in [('_access_token', 'secret-token'), ('_verify_finance_channel', upload.EXPECTED_FINANCE_CHANNEL_ID)]:
            item = patch.object(upload, name, return_value=value)
            item.start()
            self.addCleanup(item.stop)

    def send(self):
        with contextlib.redirect_stderr(io.StringIO()):
            return upload.upload_direct_to_youtube(self.session, self.video, self.data, None,
                                                  attempt_state=self.state, identity=self.identity)

    def saved(self):
        return json.loads(self.state.read_text())

    def events(self):
        return [json.loads(line) for line in self.state.with_suffix('.events.jsonl').read_text().splitlines()]

    def test_insert_401_refreshes_but_each_insert_is_budgeted(self):
        self.session.post.side_effect = [response(401), response(headers={'Location': URL})]
        self.assertEqual(self.send()['video_id'], VIDEO)
        self.assertEqual(self.saved()['attempt_count'], 2)
        self.assertEqual(self.session.post.call_count, 2)
        self.assertEqual(self.session.put.call_count, 1)

    def test_persistent_insert_401_is_bounded(self):
        self.session.post.return_value = response(401)
        with self.assertRaises(upload.DirectUploadRejected):
            self.send()
        self.assertEqual(self.session.post.call_count, 5)
        self.assertEqual(self.saved()['attempt_count'], 5)
        self.session.put.assert_not_called()

    def test_ambiguous_insert_is_never_replayed(self):
        self.session.post.side_effect = requests.ReadTimeout('secret-token ' + URL)
        with self.assertRaises(RuntimeError):
            self.send()
        with self.assertRaises(RuntimeError):
            self.send()
        self.assertEqual(self.session.post.call_count, 1)

    def test_explicit_transient_session_rejections_auto_retry_with_budget(self):
        self.session.post.side_effect = [response(503), response(429),
                                         response(headers={'Location': URL})]
        with patch.object(upload.time, "sleep") as sleep:
            self.assertEqual(self.send()["video_id"], VIDEO)
        self.assertEqual(self.session.post.call_count, 3)
        self.assertEqual(self.saved()["attempt_count"], 3)
        self.assertEqual([x.args[0] for x in sleep.call_args_list], [1, 2])

    def test_four_temporary_rejections_then_success_on_fifth_attempt(self):
        self.session.post.side_effect = [
            response(503), response(429), response(502), response(504),
            response(headers={'Location': URL}),
        ]
        with patch.object(upload.time, 'sleep') as sleep:
            self.assertEqual(self.send()['video_id'], VIDEO)
        self.assertEqual(self.session.post.call_count, 5)
        self.assertEqual(self.saved()['attempt_count'], 5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2, 4, 8])

    def test_network_chunk_size_is_thirty_two_mebibytes(self):
        self.assertEqual(upload.DIRECT_UPLOAD_CHUNK_BYTES, 32 * 1024 * 1024)

    def test_repeated_failed_chunk_probes_only_count_once_per_cycle(self):
        self.session.put.side_effect = [
            requests.ReadTimeout('temporary'), response(308),
            requests.ReadTimeout('temporary'), response(308),
            requests.ReadTimeout('temporary'), response(308),
            response(payload={'id': VIDEO}),
        ]
        with patch.object(upload.time, 'sleep'):
            self.assertEqual(self.send()['video_id'], VIDEO)
        self.assertEqual(self.session.put.call_count, 7)
        self.assertEqual(self.session.post.call_count, 1)

    def test_ambiguous_post_does_not_auto_retry_on_network_timeout(self):
        self.session.post.side_effect = requests.ReadTimeout("session creation may have succeeded")
        with self.assertRaises(RuntimeError):
            self.send()
        self.assertEqual(self.session.post.call_count, 1)
        self.assertEqual(self.saved()["status"], "uncertain")

    def test_expired_session_retains_410_and_stops_next_resume(self):
        upload.write_json_atomic(self.state, {**self.identity, 'status': 'uncertain',
                                              'attempt_count': 1, 'upload_url': URL})
        self.session.put.return_value = response(410)
        with self.assertRaisesRegex(RuntimeError, '410'):
            self.send()
        self.assertEqual(self.saved()['status_code'], 410)
        self.assertTrue(self.saved()['reconciliation_required'])
        self.session.reset_mock()
        with self.assertRaisesRegex(RuntimeError, 'reconcile'):
            self.send()
        self.session.put.assert_not_called()
        self.session.post.assert_not_called()

    def test_chunk_progress_records_only_server_acknowledged_bytes(self):
        self.session.put.side_effect = [
            response(308, headers={"Range": "bytes=0-1"}),
            response(payload={"id": VIDEO}),
        ]
        self.assertEqual(self.send()["video_id"], VIDEO)
        self.assertEqual(self.saved()["bytes_confirmed"], 2)
        self.assertEqual(self.saved()["total_bytes"], self.video.stat().st_size)
        self.assertTrue(any(e["event"] == "media_progress" for e in self.events()))

    def test_chunk_401_reuses_session_after_refresh(self):
        self.session.put.side_effect = [response(401), response(payload={'id': VIDEO})]
        self.assertEqual(self.send()['video_id'], VIDEO)
        self.assertEqual(self.session.post.call_count, 1)
        self.assertEqual([c.args[0] for c in self.session.put.call_args_list], [URL, URL])

    def test_query_transient_failure_is_retried_without_insert(self):
        upload.write_json_atomic(self.state, {**self.identity, 'status': 'uncertain',
                                              'attempt_count': 1, 'upload_url': URL})
        self.session.put.side_effect = [response(503), response(payload={'id': VIDEO})]
        with patch.object(upload.time, 'sleep'):
            self.assertEqual(self.send()['video_id'], VIDEO)
        self.session.post.assert_not_called()

    def test_events_keep_previous_failure_without_secrets(self):
        self.session.post.side_effect = [response(401), response(headers={'Location': URL})]
        self.send()
        events = self.events()
        self.assertTrue(any(e.get('http_status') == 401 for e in events))
        self.assertTrue(any(e['event'] == 'video_id_received' for e in events))
        self.assertTrue(all('timestamp' in e for e in events))
        raw = json.dumps(events)
        self.assertNotIn('secret-session', raw)
        self.assertNotIn('secret-token', raw)
        self.assertNotIn('Authorization', raw)

    def test_first_started_survives_rejected_retry(self):
        self.session.post.return_value = response(403)
        with self.assertRaises(upload.DirectUploadRejected):
            self.send()
        first = self.saved()['first_started_at']
        self.session.post.return_value = response(headers={'Location': URL})
        self.send()
        self.assertEqual(self.saved()['first_started_at'], first)
        self.assertEqual(self.saved()['attempt_count'], 2)

    def test_channel_401_refresh_is_bounded_and_new_token_used(self):
        self.session.get.side_effect = [response(401), response(200)]
        with patch.object(upload, '_access_token', return_value='new-token') as refresh:
            upload._youtube_request(self.session, 'get', 'https://www.googleapis.com/youtube/v3/channels',
                                    'channel_verification', headers={'Authorization': 'Bearer old-token'})
        refresh.assert_called_once()
        self.assertEqual(self.session.get.call_args.kwargs['headers']['Authorization'], 'Bearer new-token')

    def test_confirmed_restart_never_inserts_again(self):
        self.send()
        self.session.reset_mock()
        self.assertEqual(self.send()['video_id'], VIDEO)
        self.session.post.assert_not_called()
        self.session.put.assert_not_called()

    def test_thumbnail_retries_five_times_without_reuploading_media(self):
        image = Path(self.tmp.name) / "thumb.png"
        image.write_bytes(b"image")
        self.session.post.side_effect = [
            response(503), response(502), response(504), response(429),
            response(200),
        ]
        with patch.object(upload.time, "sleep") as sleep:
            ok, error = upload._upload_thumbnail_direct(
                self.session, "secret-token", VIDEO, image)
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(self.session.post.call_count, 5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2, 4, 8])
        self.session.put.assert_not_called()

    def test_thumbnail_auth_retry_rewinds_file_body(self):
        body = io.BytesIO(b'thumbnail')
        reads = []
        def post(url, **kwargs):
            reads.append(kwargs['data'].read())
            return response(401 if len(reads) == 1 else 200)
        self.session.post.side_effect = post
        upload._youtube_request(self.session, 'post', 'https://www.googleapis.com/upload/youtube/v3/thumbnails/set',
                                'thumbnail', data=body, headers={'Authorization': 'Bearer old'})
        self.assertEqual(reads, [b'thumbnail', b'thumbnail'])

    def test_production_journal_survives_job_cleanup(self):
        state = Path(self.tmp.name) / 'work/jobs/run-1/stage_11.external-attempt.json'
        self.assertEqual(upload._upload_audit_path(state),
                         Path(self.tmp.name) / 'work/upload_events/run-1/stage_11.external-attempt.events.jsonl')

    def test_sanitizes_youtube_title_and_description_preserving_retry_identity(self):
        self.assertEqual(
            upload.sanitize_youtube_text("M >= 9, x <= 5, a > b, c < d"),
            "M ≥ 9, x ≤ 5, a ＞ b, c ＜ d",
        )
        self.data = {
            'title': 'Check a < b and c > d',
            'description': 'proving M >= 9 and k <= 3',
            'privacy': 'private',
            'channel': 'finance',
        }
        self.identity = upload.upload_identity(self.video, self.data, 'test-run', 11)
        upload.write_json_atomic(self.state, {
            **self.identity,
            'status': 'request_rejected',
            'status_code': 400,
            'attempt_count': 1,
        })
        result = self.send()
        self.assertEqual(result['video_id'], VIDEO)
        sent = self.session.post.call_args.kwargs['json']['snippet']
        self.assertEqual(sent['title'], 'Check a ＜ b and c ＞ d')
        self.assertEqual(sent['description'], 'proving M ≥ 9 and k ≤ 3')
        self.assertEqual(self.saved()['metadata'], self.data)
        self.assertEqual(self.saved()['metadata_sha256'], self.identity['metadata_sha256'])

if __name__ == '__main__':
    unittest.main()
