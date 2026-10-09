import sys
import json
import io
import tempfile
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import publish_finance
from run_pipeline import emit_terminal_summary
from pipeline.publish_schedule import normalize_publish_at, resolve_publish_at


class ScheduledPublishTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 7, 15, 52, 0, tzinfo=timezone.utc)

    def test_relative_two_hours_resolves_once_to_absolute_utc(self):
        self.assertEqual(
            resolve_publish_at(publish_after='2小时', now=self.now),
            '2026-10-07T17:52:00Z',
        )

    def test_relative_delay_anchors_to_original_user_request_not_work_start(self):
        late_start = datetime(2026, 10, 7, 19, 52, 0, tzinfo=timezone.utc)
        self.assertEqual(
            resolve_publish_at(publish_after='15h',
                               requested_at='2026-10-07T11:52:00-04:00',
                               now=late_start),
            '2026-10-08T06:52:00Z',
        )

    def test_elapsed_request_anchored_time_is_not_pushed_forward(self):
        late_start = datetime(2026, 10, 7, 19, 52, 0, tzinfo=timezone.utc)
        self.assertEqual(
            resolve_publish_at(publish_after='2h',
                               requested_at='2026-10-07T15:52:00Z',
                               now=late_start),
            '2026-10-07T17:52:00Z',
        )

    def test_request_anchor_requires_relative_delay(self):
        with self.assertRaises(ValueError):
            resolve_publish_at(requested_at='2026-10-07T15:52:00Z', now=self.now)

    def test_request_anchor_in_future_is_rejected(self):
        with self.assertRaises(ValueError):
            resolve_publish_at(publish_after='2h',
                               requested_at='2026-10-07T16:00:00Z',
                               now=self.now)

    def test_absolute_time_with_offset_normalizes_to_utc(self):
        self.assertEqual(
            normalize_publish_at('2026-10-07T13:52:00-04:00', now=self.now),
            '2026-10-07T17:52:00Z',
        )

    def test_past_absolute_time_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_publish_at('2026-10-07T15:51:59Z', now=self.now)

    def test_youtube_status_uses_private_plus_publish_at(self):
        publish_at = '2026-10-07T17:52:00Z'
        self.assertEqual(
            publish_finance._youtube_status({'privacy': 'private', 'publish_at': publish_at}),
            {'privacyStatus': 'private', 'publishAt': publish_at},
        )

    def test_unscheduled_status_remains_unlisted(self):
        self.assertEqual(
            publish_finance._youtube_status({'privacy': 'unlisted'}),
            {'privacyStatus': 'unlisted'},
        )

    def test_schedule_rejects_non_private_privacy(self):
        with self.assertRaises(RuntimeError):
            publish_finance._youtube_status({
                'privacy': 'unlisted',
                'publish_at': '2026-10-07T17:52:00Z',
            })


class FinalStatusTests(unittest.TestCase):
    def test_completed_receipt_emits_title_link_processing_and_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receipt_path = root / 'work/receipts/example.json'
            receipt_path.parent.mkdir(parents=True)
            receipt_path.write_text(json.dumps({
                'run_id': 'example', 'publish_at': '2026-10-08T06:52:00Z',
                'uploads': [{'kind': 'long', 'title': '财经分析',
                             'url': 'https://www.youtube.com/watch?v=abcdefghijk'}],
            }), encoding='utf-8')
            output = io.StringIO()
            with redirect_stdout(output):
                emit_terminal_summary(root, 'example')
            prefix = '[PIPELINE] PIPELINE_FINAL_STATUS '
            self.assertTrue(output.getvalue().startswith(prefix))
            result = json.loads(output.getvalue()[len(prefix):])
            self.assertEqual(result['status'], 'completed')
            self.assertEqual(result['title'], '财经分析')
            self.assertEqual(result['video_url'], 'https://www.youtube.com/watch?v=abcdefghijk')
            self.assertEqual(result['processing'], 'completed')
            self.assertEqual(result['publish_at'], '2026-10-08T06:52:00Z')

    def test_missing_terminal_receipt_never_claims_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            with redirect_stdout(output):
                emit_terminal_summary(Path(tmp), 'incomplete')
            self.assertEqual(output.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
