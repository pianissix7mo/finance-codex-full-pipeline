"""Offline tests for nonblocking post-upload YouTube processing state."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publish_finance as upload
from pipeline.youtube_processing import (
    FAILED, FINISHED, PENDING, UNKNOWN, check_processing_once,
)
import check_finance_processing as checker

VIDEO = "Abc12345678"
CHANNEL = upload.EXPECTED_FINANCE_CHANNEL_ID
SESSION_URL = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=private_session"


def http_result(code=200, payload=None, headers=None):
    result = requests.Response()
    result.status_code = code
    result._content = json.dumps(payload if payload is not None else {}).encode()
    result.headers.update(headers or {})
    return result


def processing_payload(processing=None, uploaded="uploaded", channel=CHANNEL):
    return {"items": [{"id": VIDEO, "snippet": {"channelId": channel},
                        "status": {"uploadStatus": uploaded},
                        "contentDetails": {"duration": "PT12S"},
                        "fileDetails": {"fileSize": "1234"},
                        "processingDetails": {"processingStatus": processing}}]}


class ProcessingProbeTests(unittest.TestCase):
    def test_processing_states(self):
        combinations = [
            ("processing", "uploaded", PENDING),
            ("succeeded", "processed", FINISHED),
            (None, "processed", FINISHED),
            ("failed", "uploaded", FAILED),
            ("terminated", "uploaded", FAILED),
            (None, "rejected", FAILED),
            (None, "deleted", FAILED),
        ]
        for processing, uploaded, expected in combinations:
            with self.subTest(processing=processing, uploaded=uploaded):
                session = Mock()
                session.get.return_value = http_result(payload=processing_payload(processing, uploaded))
                result = check_processing_once(session, "token", VIDEO, CHANNEL)
                self.assertEqual(result["processing_status"], expected)
                self.assertEqual(session.get.call_count, 1)
                self.assertEqual(session.get.call_args.kwargs["timeout"], (5, 12))
                self.assertEqual(session.post.call_count, 0)

    def test_success_requires_positive_duration_and_matching_source(self):
        for iso, expected, reason in [
            ("PT0S", FAILED, "ZERO_DURATION"),
            ("PT", UNKNOWN, "DURATION_UNAVAILABLE"),
            ("PT3S", FAILED, "DURATION_MISMATCH"),
            ("PT12S", FINISHED, None),
        ]:
            with self.subTest(duration=iso):
                payload = processing_payload("succeeded", "processed")
                payload["items"][0]["contentDetails"]["duration"] = iso
                session = Mock(get=Mock(return_value=http_result(payload=payload)))
                result = check_processing_once(session, "token", VIDEO, CHANNEL,
                                               expected_duration=12.0, expected_size=1234)
                self.assertEqual(result["processing_status"], expected)
                if reason:
                    self.assertEqual(result["processing_reason"], reason)

    def test_remote_size_mismatch_is_not_success(self):
        payload = processing_payload("succeeded", "processed")
        payload["items"][0]["fileDetails"]["fileSize"] = "11"
        session = Mock(get=Mock(return_value=http_result(payload=payload)))
        result = check_processing_once(session, "token", VIDEO, CHANNEL,
                                       expected_duration=12.0, expected_size=1234)
        self.assertEqual(result["processing_status"], FAILED)
        self.assertEqual(result["processing_reason"], "FILE_SIZE_MISMATCH")

    def test_file_details_permission_fallback_only_reads_existing_video(self):
        payload = processing_payload("succeeded", "processed")
        session = Mock(get=Mock(side_effect=[http_result(403), http_result(payload=payload)]))
        result = check_processing_once(session, "token", VIDEO, CHANNEL)
        self.assertEqual(result["processing_status"], FINISHED)
        self.assertEqual(session.get.call_count, 2)
        self.assertNotIn("fileDetails", session.get.call_args.kwargs["params"]["part"])
        session.post.assert_not_called()

    def test_processing_unavailable_never_misreports_success(self):
        for response in [
            http_result(403),
            http_result(404),
            http_result(503),
            http_result(payload={"items": []}),
            http_result(payload=processing_payload("succeeded", "processed", "wrong-channel")),
        ]:
            session = Mock()
            session.get.return_value = response
            self.assertEqual(check_processing_once(session, "token", VIDEO, CHANNEL)["processing_status"], UNKNOWN)

    def test_network_error_does_not_leak_details(self):
        session = Mock()
        session.get.side_effect = requests.ReadTimeout("private token should not appear")
        result = check_processing_once(session, "token", VIDEO, CHANNEL)
        self.assertEqual(result["processing_status"], UNKNOWN)
        self.assertEqual(result["processing_reason"], "ReadTimeout")
        self.assertNotIn("private", json.dumps(result))

    def test_invalid_video_id_rejected_without_requests(self):
        session = Mock()
        with self.assertRaises(ValueError):
            check_processing_once(session, "token", "bogus", CHANNEL)
        session.get.assert_not_called()

    def test_processing_failure_reason_is_allowlisted(self):
        payload = processing_payload("failed")
        payload["items"][0]["processingDetails"]["processingFailureReason"] = "transcodeFailed"
        session = Mock(get=Mock(return_value=http_result(payload=payload)))
        result = check_processing_once(session, "token", VIDEO, CHANNEL)
        self.assertEqual(result["processing_reason"], "transcodeFailed")


class ProcessingUploadIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.video = root / "final.mp4"
        self.video.write_bytes(b"test")
        self.state = root / "work/jobs/test-run/stage_11.external-attempt.json"
        self.data = {"title": "diagnostics", "privacy": "private", "channel": "finance"}
        self.identity = upload.upload_identity(self.video, self.data, "test-run", 11)
        self.session = Mock()
        self.session.post.return_value = http_result(headers={"Location": SESSION_URL})
        self.session.put.return_value = http_result(payload={"id": VIDEO})
        self.session.get.return_value = http_result(payload=processing_payload("processing"))
        for method, answer in [("_access_token", "token"), ("_verify_finance_channel", CHANNEL)]:
            patcher = patch.object(upload, method, return_value=answer)
            patcher.start()
            self.addCleanup(patcher.stop)

    def send(self):
        with contextlib.redirect_stderr(io.StringIO()):
            return upload.upload_direct_to_youtube(self.session, self.video, self.data, None,
                                                    attempt_state=self.state, identity=self.identity)

    def test_pending_is_upload_success_and_persists_outside_job(self):
        result = self.send()
        self.assertTrue(result["video_uploaded"])
        self.assertEqual(result["video_id"], VIDEO)
        self.assertEqual(result["processing_status"], PENDING)
        record = self.state.parents[2] / "upload_events" / "test-run" / "processing.json"
        self.assertTrue(record.is_file())
        self.assertEqual(json.loads(record.read_text())["processing_status"], PENDING)
        self.assertNotIn("private_session", record.read_text())
        self.assertEqual(self.session.post.call_count, 1)

    def test_repeated_probe_cannot_reinsert_existing_video(self):
        self.send()
        self.session.post.reset_mock()
        self.session.put.reset_mock()
        self.session.get.return_value = http_result(payload=processing_payload("succeeded", "processed"))
        result = self.send()
        self.assertEqual(result["processing_status"], FINISHED)
        self.session.post.assert_not_called()
        self.session.put.assert_not_called()

    def test_forbidden_processing_scope_does_not_break_confirmed_upload(self):
        self.session.get.return_value = http_result(403)
        self.assertEqual(self.send()["processing_status"], UNKNOWN)
        self.assertEqual(json.loads(self.state.read_text())["status"], "confirmed")

    def test_recheck_finds_video_from_terminal_receipt(self):
        root = Path(self.temp.name)
        receipt = root / "work/receipts/abc.json"
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps({"uploads": [{"kind": "long", "stage": 11, "video_id": VIDEO}]}))
        with patch.object(checker, "ROOT", root):
            self.assertEqual(checker.get_recorded_video_id("abc"), VIDEO)
            with self.assertRaises(ValueError):
                checker.get_recorded_video_id("../escape")


if __name__ == "__main__":
    unittest.main()
