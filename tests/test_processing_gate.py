"""Offline targeted tests for Finance Codex read-only Processing verification."""
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts import publish_finance as pub
from scripts.pipeline import processing_gate as gate


class FakeResponse:
    def __init__(self, data, code=200):
        self._data = data
        self.status_code = code
        self.ok = 200 <= code < 300
    def json(self):
        return self._data


class FakeSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


class ProcessingGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.video = self.root / "final.mp4"
        self.video.write_bytes(b"original validated video bytes")
        self.receipt = self.root / "final.validation.json"
        self.receipt.write_text(json.dumps({
            "ok": True, "final_mp4_sha256": pub.sha256(self.video),
            "media": {"duration": 121.0},
        }), encoding="utf-8")
        self.output = self.root / "processing.json"

    def response(self, status, duration="PT2M1S", size=None):
        return FakeResponse({
            "ok": True, "video_id": "Abc12345678", "channel": "finance",
            "processing_status": status, "video_duration_iso8601": duration,
            "youtube_file_size": size, "upload_status": "processed",
        })

    def verify(self, responses):
        session = FakeSession(responses)
        with patch.object(gate, "publisher_config", return_value=("https://publisher.test", "secret")):
            result = gate.verify_processing(
                "Abc12345678", self.video, self.receipt, self.output,
                wait_seconds=0, session=session)
        self.assertEqual(len(session.calls), 1)
        self.assertIn("/processing/Abc12345678", session.calls[0][0])
        self.assertEqual(session.calls[0][1]["params"], {"channel": "finance"})
        return result

    def test_completed_matching_duration(self):
        result = self.verify([self.response("PROCESSING_COMPLETED", size=self.video.stat().st_size)])
        self.assertTrue(result["processing_verified"])
        self.assertTrue(json.loads(self.output.read_text())["processing_verified"])

    def test_pending_never_success(self):
        with self.assertRaises(gate.ProcessingPending):
            self.verify([self.response("PROCESSING_PENDING", "PT0S")])
        self.assertFalse(json.loads(self.output.read_text())["processing_verified"])

    def test_zero_second_completed_never_success(self):
        with self.assertRaises(gate.ProcessingPending):
            self.verify([self.response("PROCESSING_COMPLETED", "PT0S")])

    def test_failed_processing_blocks(self):
        with self.assertRaisesRegex(gate.ProcessingError, "PROCESSING_FAILED"):
            self.verify([self.response("PROCESSING_FAILED")])

    def test_duration_mismatch_blocks(self):
        with self.assertRaisesRegex(gate.ProcessingError, "PROCESSING_DURATION_MISMATCH"):
            self.verify([self.response("PROCESSING_COMPLETED", "PT30S")])

    def test_file_size_mismatch_blocks(self):
        with self.assertRaisesRegex(gate.ProcessingError, "PROCESSING_SIZE_MISMATCH"):
            self.verify([self.response("PROCESSING_COMPLETED", size=1)])

    def test_missing_api_endpoint_blocks_without_reupload(self):
        with self.assertRaisesRegex(gate.ProcessingError, "PROCESSING_ENDPOINT_UNAVAILABLE"):
            self.verify([FakeResponse({}, 404)])

    def test_read_scope_denial_blocks(self):
        with self.assertRaisesRegex(gate.ProcessingError, "YOUTUBE_READ_SCOPE_REQUIRED"):
            self.verify([FakeResponse({}, 403)])

    def test_duration_parser(self):
        self.assertEqual(gate.seconds_of_duration("PT1H2M3S"), 3723)
        self.assertIsNone(gate.seconds_of_duration("PT0S"))
        self.assertIsNone(gate.seconds_of_duration(None))

    def test_identity_changed_does_not_skip(self):
        self.output.write_text(json.dumps({"video_id": "OtherId123"}))
        with self.assertRaisesRegex(gate.ProcessingError, "PROCESSING_IDENTITY_MISMATCH"):
            self.verify([self.response("PROCESSING_COMPLETED")])


if __name__ == "__main__":
    unittest.main()
