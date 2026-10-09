"""Offline regression coverage for Finance processing-gated cleanup."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cleanup_completed_job as cleanup
from pipeline.io import Blocked
from pipeline import processing_gate as gate
from pipeline.youtube_processing import FAILED, FINISHED, PENDING, UNKNOWN
from pipeline.runtime import recovery_guidance

VIDEO = "Abc12345678"


def processing(status, reason=None):
    result = {"video_id": VIDEO, "processing_status": status, "checked_at": 1234.0,
              "video_duration_seconds": 12.0}
    if reason:
        result["processing_reason"] = reason
    return result


class ProcessingCleanupGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job = self.root / "work/jobs/myjob"
        self.job.mkdir(parents=True)
        self.final = self.job / "final.mp4"
        self.final.write_bytes(b"must-survive")
        self.state_path = self.job / "pipeline_state.json"
        self.state_path.write_text(json.dumps({"run_id": "myjob", "input_fingerprint": "fingerprint",
                                               "stages": {}, "inputs": {}}))
        (self.job / "long-upload.json").write_text(json.dumps({
            "video_id": VIDEO, "video_uploaded": True, "url": "https://www.youtube.com/watch?v=" + VIDEO,
            "privacy": "unlisted", "media_sha256": "media", "metadata_sha256": "meta",
            "thumbnail_uploaded": True, "thumbnail_failed": False,
        }))
        self.ctx = patch.object(cleanup, "completion_status", return_value="cleanup_pending")
        self.ctx.start()
        self.addCleanup(self.ctx.stop)

    def test_pending_retains_job_and_no_terminal_receipt(self):
        error = Blocked("PROCESSING_PENDING", "Waiting", recoverable=True)
        with patch.object(cleanup, "require_processing_complete", side_effect=error) as verify:
            with self.assertRaises(Blocked):
                cleanup.cleanup(self.root, "myjob", state_path=self.state_path)
        verify.assert_called_once_with(self.root, "myjob", VIDEO)
        self.assertEqual(self.final.read_bytes(), b"must-survive")
        self.assertTrue(self.state_path.is_file())
        self.assertFalse((self.root / "work/receipts/myjob.json").exists())

    def test_processing_failed_retains_media(self):
        with patch.object(cleanup, "require_processing_complete", side_effect=Blocked("PROCESSING_FAILED", "Failed")):
            with self.assertRaises(Blocked):
                cleanup.cleanup(self.root, "myjob", state_path=self.state_path)
        self.assertTrue(self.final.exists())

    def test_confirmed_processing_allows_terminal_receipt_and_cleanup(self):
        with patch.object(cleanup, "require_processing_complete", return_value=processing(FINISHED)):
            cleanup.cleanup(self.root, "myjob", state_path=self.state_path)
        self.assertFalse(self.job.exists())
        terminal = json.loads((self.root / "work/receipts/myjob.json").read_text())
        self.assertEqual(terminal["uploads"][0]["video_id"], VIDEO)


class ProcessingGateProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.session = Mock()
        patches = [
            patch("publish_finance._http_session", return_value=self.session),
            patch("publish_finance._access_token", return_value="token"),
            patch("publish_finance._verify_finance_channel", return_value="finance_channel"),
            patch.object(gate.time, "sleep", return_value=None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_pending_snapshot_is_recoverable(self):
        with patch.object(gate, "check_processing_once", return_value=processing(PENDING)):
            with self.assertRaises(Blocked) as ctx:
                gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        self.assertEqual(ctx.exception.data["code"], "PROCESSING_PENDING")
        self.assertEqual(ctx.exception.data["retry_scope"], "cleanup_only")
        saved = json.loads((self.root / "work/upload_events/myjob/processing.json").read_text())
        self.assertEqual(saved["processing_status"], PENDING)
        self.assertEqual(recovery_guidance(ctx.exception.data)["action"], "AUTO_CONTINUE")
        self.session.post.assert_not_called()
        self.session.put.assert_not_called()

    def test_processing_failure_is_blocker(self):
        with patch.object(gate, "check_processing_once", return_value=processing(FAILED, "transcodeFailed")):
            with self.assertRaises(Blocked) as ctx:
                gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        self.assertEqual(ctx.exception.data["code"], "PROCESSING_FAILED")
        self.session.post.assert_not_called()

    def test_hour_old_zero_second_processing_is_stalled_without_reupload(self):
        record = self.root / "work/upload_events/myjob/processing.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({
            "run_id": "myjob", "video_id": VIDEO,
            "processing_status": PENDING, "checked_at": 1.0, "first_pending_at": 1.0,
        }))
        with patch.object(gate, "check_processing_once", return_value={
            **processing(PENDING), "video_duration_seconds": 0.0,
        }):
            with self.assertRaises(Blocked) as raised:
                gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        self.assertEqual(raised.exception.data["code"], "PROCESSING_STALLED")
        self.session.post.assert_not_called()
        self.session.put.assert_not_called()

    def test_legacy_unverified_success_snapshot_is_rechecked(self):
        record = self.root / "work/upload_events/myjob/processing.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({
            "run_id": "myjob", "video_id": VIDEO, "processing_status": FINISHED,
            "checked_at": 1234,
        }))
        with patch.object(gate, "check_processing_once", return_value=processing(FINISHED)) as probe:
            gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        probe.assert_called_once()

    def test_pending_without_duration_for_two_hours_is_stalled(self):
        record = self.root / "work/upload_events/myjob" / "processing.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({
            "run_id": "myjob",
            
            "video_id": VIDEO, "processing_status": PENDING,
            "first_pending_at": 1.0, "checked_at": 1.0,
        }))
        with patch.object(gate, "check_processing_once", return_value={
                "video_id": VIDEO, "processing_status": PENDING,
                "checked_at": 7203.0,
        }):
            with self.assertRaises(Blocked) as err:
                gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        self.assertEqual(err.exception.data["code"], "PROCESSING_STALLED")
        self.assertEqual(err.exception.data["processing_reason"], "DURATION_UNAVAILABLE_STALLED")
        self.session.put.assert_not_called()
        self.session.post.assert_not_called()

    def test_read_permission_denied_is_blocker(self):
        with patch.object(gate, "check_processing_once", return_value=processing(UNKNOWN, "HTTP_403")):
            with self.assertRaises(Blocked) as ctx:
                gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        self.assertEqual(ctx.exception.data["code"], "PROCESSING_READ_ACCESS_REQUIRED")
        self.session.put.assert_not_called()

    def test_processing_success_saved_and_reused(self):
        with patch.object(gate, "check_processing_once", return_value=processing(FINISHED)) as probe:
            result = gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
            self.assertEqual(result["processing_status"], FINISHED)
            probe.assert_called_once()
        with patch("publish_finance._http_session", side_effect=AssertionError("Do not need OAuth again")):
            recovered = gate.require_processing_complete(self.root, "myjob", VIDEO, wait_seconds=0)
        self.assertEqual(recovered["processing_status"], FINISHED)

    def test_identity_mismatch_rejected_before_network(self):
        p = self.root / "work/upload_events/myjob/processing.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"run_id": "myjob", "video_id": "Other123456", "processing_status": FINISHED}))
        with self.assertRaises(Blocked) as ctx:
            gate.require_processing_complete(self.root, "myjob", VIDEO)
        self.assertEqual(ctx.exception.data["code"], "PROCESSING_IDENTITY_MISMATCH")

    def test_pending_then_succeeded_rechecks_without_upload(self):
        with patch.object(gate, "check_processing_once", side_effect=[processing(PENDING), processing(FINISHED)]) as probe:
            result = gate.require_processing_complete(self.root, "myjob", VIDEO,
                                                      wait_seconds=0.5, poll_seconds=0.01)
        self.assertEqual(result["processing_status"], FINISHED)
        self.assertEqual(probe.call_count, 2)
        self.session.post.assert_not_called()
        self.session.put.assert_not_called()


if __name__ == "__main__":
    unittest.main()
