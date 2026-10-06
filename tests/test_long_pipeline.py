import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import publish_finance as pub
from scripts import run_long_pipeline as ctl


class LongControllerTests(unittest.TestCase):
    def make_root(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        prezip = root / "work/prezip"
        prezip.mkdir(parents=True)
        (prezip / "original_narration.txt").write_text("【Slide 1｜Test】\nHello world。", encoding="utf-8")
        return temp, root, prezip

    def test_checkpoint_creation_and_secret_nonleakage(self):
        temp, root, prezip = self.make_root()
        self.addCleanup(temp.cleanup)
        with patch.dict(os.environ, {
            "YOUTUBE_CLOUD_PUBLISHER_URL": "https://publisher.example",
            "YOUTUBE_CLOUD_PUBLISHER_KEY": "SENTINEL_SECRET_KEY",
        }, clear=False):
            state, state_path = ctl.create_initial_state(root, prezip, "run-a")
        self.assertTrue(state_path.is_file())
        raw = state_path.read_text(encoding="utf-8")
        self.assertNotIn("SENTINEL_SECRET_KEY", raw)
        self.assertEqual(state["terminal_status"], "running")
        self.assertEqual(state["run_id"], "run-a")

    def test_resume_and_changed_input_detection(self):
        temp, root, prezip = self.make_root()
        self.addCleanup(temp.cleanup)
        _, state_path = ctl.create_initial_state(root, prezip, "run-b")
        state, resolved = ctl.load_resume_state(root, state_path, prezip)
        self.assertEqual(state["run_id"], "run-b")
        self.assertEqual(resolved, prezip.resolve())
        (prezip / "original_narration.txt").write_text("changed", encoding="utf-8")
        with self.assertRaises(ctl.PipelineBlocked):
            ctl.load_resume_state(root, state_path, prezip)

    def test_cached_stage_reuse_and_mutation_block(self):
        temp, root, prezip = self.make_root()
        self.addCleanup(temp.cleanup)
        state, state_path = ctl.create_initial_state(root, prezip, "run-c")
        output = root / "work/jobs/run-c/example.txt"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("stable", encoding="utf-8")
        ctl.record_stage(root, state, state_path, 4, [output])
        self.assertTrue(ctl.cached_stage_ok(root, state, 4))
        output.write_text("mutated", encoding="utf-8")
        with self.assertRaises(ctl.PipelineBlocked):
            ctl.cached_stage_ok(root, state, 4)

    def test_controller_dry_run_never_external(self):
        temp, root, prezip = self.make_root()
        self.addCleanup(temp.cleanup)
        result = ctl.dry_run_assess(root, prezip)
        self.assertTrue(result["ok"])
        self.assertFalse(result["fish_called"])
        self.assertFalse(result["publisher_posted"])
        self.assertEqual(result["stages"][9]["status"], "NO_FISH_IN_DRY_RUN")
        self.assertEqual(result["stages"][17]["status"], "NO_POST_IN_DRY_RUN")


class PublisherTests(unittest.TestCase):
    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        video = root / "final.mp4"; video.write_bytes(b"video-bytes")
        timing = root / "final-timing.json"; timing.write_text('{"segments":[{"id":"a"}]}', encoding="utf-8")
        final_receipt = root / "final.validation.json"
        final_receipt.write_text(json.dumps({
            "ok": True, "errors": [],
            "media": {"video_decoded": True, "audio_present": True, "width": 1920, "height": 1080},
            "final_mp4_sha256": pub.sha256(video), "timing_sha256": pub.sha256(timing),
        }), encoding="utf-8")
        thumbnail = root / "thumbnail.png"; thumbnail.write_bytes(b"thumb")
        prezip_receipt = root / "prezip-validation.json"
        prezip_receipt.write_text(json.dumps({"ok": True, "thumbnail_sha256": pub.sha256(thumbnail)}), encoding="utf-8")
        metadata = root / "long-metadata.json"
        metadata.write_text(json.dumps({
            "schema_version": 1, "frozen": True, "title": "Title", "description": "Desc",
            "privacy": "unlisted", "category_id": "22", "channel": "finance",
        }), encoding="utf-8")
        return temp, root, video, timing, final_receipt, metadata, thumbnail, prezip_receipt

    def test_upload_dry_path_does_not_require_credentials_or_post(self):
        fixture = self.fixture(); self.addCleanup(fixture[0].cleanup)
        _, root, video, timing, final_receipt, metadata, thumbnail, prezip_receipt = fixture
        attempt = root / "attempt.json"; result = root / "result.json"
        with patch.dict(os.environ, {}, clear=True):
            out = pub.publish_long(
                video=video, timing=timing, validation_receipt=final_receipt,
                metadata_path=metadata, thumbnail=thumbnail,
                prezip_validation_receipt=prezip_receipt, run_id="r1",
                result_path=result, attempt_path=attempt, dry_run=True,
            )
        self.assertTrue(out["dry_run"])
        self.assertFalse(out["would_post"])
        self.assertFalse(attempt.exists())
        self.assertFalse(result.exists())

    def test_ambiguous_upload_blocks_blind_retry(self):
        fixture = self.fixture(); self.addCleanup(fixture[0].cleanup)
        _, root, video, timing, final_receipt, metadata, thumbnail, prezip_receipt = fixture
        identity = pub.upload_identity(video, metadata, thumbnail, "r2", 17)
        attempt = root / "attempt.json"; result = root / "result.json"
        pub.write_json_atomic(attempt, {**identity, "status": "uncertain", "attempt_count": 1})
        with self.assertRaises(pub.UploadUncertain):
            pub.publish_long(
                video=video, timing=timing, validation_receipt=final_receipt,
                metadata_path=metadata, thumbnail=thumbnail,
                prezip_validation_receipt=prezip_receipt, run_id="r2",
                result_path=result, attempt_path=attempt, dry_run=True,
            )

    def test_confirmed_attempt_recovers_without_post(self):
        fixture = self.fixture(); self.addCleanup(fixture[0].cleanup)
        _, root, video, timing, final_receipt, metadata, thumbnail, prezip_receipt = fixture
        identity = pub.upload_identity(video, metadata, thumbnail, "r3", 17)
        attempt = root / "attempt.json"; result = root / "result.json"
        pub.write_json_atomic(attempt, {**identity, "status": "confirmed", "attempt_count": 1, "video_id": "abcdefghijk"})
        out = pub.publish_long(
            video=video, timing=timing, validation_receipt=final_receipt,
            metadata_path=metadata, thumbnail=thumbnail,
            prezip_validation_receipt=prezip_receipt, run_id="r3",
            result_path=result, attempt_path=attempt, dry_run=True,
        )
        self.assertEqual(out["video_id"], "abcdefghijk")
        self.assertTrue(result.is_file())

    def test_definite_pre_post_failure_is_retryable(self):
        fixture = self.fixture(); self.addCleanup(fixture[0].cleanup)
        _, root, video, timing, final_receipt, metadata, thumbnail, prezip_receipt = fixture
        identity = pub.upload_identity(video, metadata, thumbnail, "r4", 17)
        attempt = root / "attempt.json"

        class FakeResponse:
            ok = True

        class FakeSession:
            verify = True
            cert = None
            proxies = {}
            def __init__(self): self.calls = 0
            def send(self, prepared, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise pub.requests.exceptions.ConnectTimeout("connect only")
                return FakeResponse()

        session = FakeSession()
        response = pub.send_publisher_request(session, object(), attempt_path=attempt, identity=identity, connect_retries=2)
        self.assertTrue(response.ok)
        self.assertEqual(session.calls, 2)
        saved = json.loads(attempt.read_text(encoding="utf-8"))
        self.assertEqual(saved["attempt_count"], 1)
        self.assertEqual(saved["status"], "request_sent")

    def test_publisher_source_has_no_hardcoded_url_or_key_default(self):
        source = (ROOT / "scripts/publish_finance.py").read_text(encoding="utf-8")
        self.assertNotIn("DEFAULT_PUBLISHER_KEY", source)
        self.assertNotIn("youtube-cloud-publisher.onrender.com", source)


if __name__ == "__main__":
    unittest.main()
