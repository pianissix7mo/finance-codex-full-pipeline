"""Offline regression tests for safe Finance YouTube pre-upload retries."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_finance as upload


def response(status=200, payload=None):
    item = requests.Response()
    item.status_code = status
    item._content = json.dumps(payload if payload is not None else {}).encode()
    return item


class YouTubePreflightRetryTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.credentials = {
            "client_id": "client",
            "client_secret": "private-client-secret",
            "refresh_token": "private-refresh-token",
        }
        self.credential_patch = patch.object(upload, "_direct_credential_info", return_value=self.credentials)
        self.credential_patch.start()
        self.addCleanup(self.credential_patch.stop)

    def token(self):
        return upload._access_token(self.session)

    def channel(self):
        return upload._verify_finance_channel(self.session, "private-access-token")

    def test_resumable_chunks_are_32_mib_and_256_kib_aligned(self):
        # Server-confirmed offsets and the original resumable session remain authoritative.
        self.assertEqual(upload.DIRECT_UPLOAD_CHUNK_BYTES, 32 * 1024 * 1024)
        self.assertEqual(upload.DIRECT_UPLOAD_CHUNK_BYTES % (256 * 1024), 0)

    def test_oauth_429_then_success_retries_only_token_endpoint(self):
        self.session.post.side_effect = [
            response(429, {"error": "rate_limit_exceeded"}),
            response(200, {"access_token": "private-access-token"}),
        ]
        with patch.object(upload.time, "sleep") as sleep:
            self.assertEqual(self.token(), "private-access-token")
        self.assertEqual(self.session.post.call_count, 2)
        sleep.assert_called_once_with(1)
        self.session.get.assert_not_called()

    def test_oauth_temporary_network_failure_redacts_exception(self):
        self.session.post.side_effect = [
            requests.ReadTimeout("https://oauth2.googleapis.com/token?refresh_token=secret"),
            response(200, {"access_token": "private-access-token"}),
        ]
        stream = io.StringIO()
        with patch.object(upload.time, "sleep"), contextlib.redirect_stderr(stream):
            self.assertEqual(self.token(), "private-access-token")
        self.assertIn("ReadTimeout", stream.getvalue())
        self.assertNotIn("secret", stream.getvalue())

    def test_oauth_503_exhausts_five_attempts_without_secrets(self):
        self.session.post.return_value = response(503, {
            "error": {"status": "UNAVAILABLE", "message": "private-refresh-token"}
        })
        with patch.object(upload.time, "sleep") as sleep, self.assertRaises(upload.YouTubePreflightError) as raised:
            self.token()
        self.assertIn("HTTP 503", str(raised.exception))
        self.assertNotIn("private-refresh-token", str(raised.exception))
        self.assertEqual(self.session.post.call_count, 5)
        self.assertEqual([x.args[0] for x in sleep.call_args_list], [1, 2, 4, 8])

    def test_invalid_grant_is_terminal_no_retry(self):
        self.session.post.return_value = response(400, {"error": "invalid_grant"})
        with patch.object(upload.time, "sleep") as sleep, self.assertRaises(upload.YouTubePreflightError) as raised:
            self.token()
        self.assertIn("invalid_grant", str(raised.exception))
        self.session.post.assert_called_once()
        sleep.assert_not_called()

    def test_channel_503_then_success(self):
        self.session.get.side_effect = [
            response(503),
            response(200, {"items": [{"id": upload.EXPECTED_FINANCE_CHANNEL_ID}]}),
        ]
        with patch.object(upload.time, "sleep") as sleep:
            self.assertEqual(self.channel(), upload.EXPECTED_FINANCE_CHANNEL_ID)
        self.assertEqual(self.session.get.call_count, 2)
        sleep.assert_called_once_with(1)
        self.session.post.assert_not_called()

    def test_channel_connect_timeout_recovers(self):
        self.session.get.side_effect = [
            requests.ConnectTimeout("private header"),
            response(200, {"items": [{"id": upload.EXPECTED_FINANCE_CHANNEL_ID}]}),
        ]
        with patch.object(upload.time, "sleep"):
            self.assertEqual(self.channel(), upload.EXPECTED_FINANCE_CHANNEL_ID)
        self.assertEqual(self.session.get.call_count, 2)

    def test_channel_403_non_scope_error_is_terminal(self):
        self.session.get.return_value = response(403, {
            "error": {"status": "PERMISSION_DENIED", "errors": [{"reason": "forbidden"}]}
        })
        with patch.object(upload.time, "sleep") as sleep, self.assertRaises(upload.YouTubePreflightError) as raised:
            self.channel()
        self.assertIn("HTTP 403", str(raised.exception))
        self.session.get.assert_called_once()
        sleep.assert_not_called()

    def test_channel_insufficient_read_scope_is_explicitly_unverified(self):
        self.session.get.return_value = response(403, {
            "error": {"status": "PERMISSION_DENIED",
                      "message": "Request had insufficient authentication scopes."}
        })
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.assertEqual(self.channel(), upload.EXPECTED_FINANCE_CHANNEL_ID)
        self.assertIn("pre-verification skipped", stream.getvalue())
        self.session.get.assert_called_once()

    def test_channel_id_mismatch_blocks_before_upload(self):
        self.session.get.return_value = response(200, {"items": [{"id": "wrong-channel"}]})
        with self.assertRaisesRegex(upload.YouTubePreflightError, "channel_mismatch"):
            self.channel()
        self.session.get.assert_called_once()
        self.session.post.assert_not_called()

    def test_tls_failure_is_terminal(self):
        self.session.get.side_effect = requests.exceptions.SSLError("secret-trust-path")
        with patch.object(upload.time, "sleep") as sleep, self.assertRaises(upload.YouTubePreflightError) as raised:
            self.channel()
        self.assertIn("TLS verification failed", str(raised.exception))
        self.assertNotIn("secret-trust-path", str(raised.exception))
        self.session.get.assert_called_once()
        sleep.assert_not_called()

    def test_preflight_failure_never_creates_attempt_or_upload_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "final.mp4"
            video.write_bytes(b"media")
            attempt = Path(tmp) / "stage_11.external-attempt.json"
            data = {"title": "test", "description": "", "privacy": "unlisted",
                    "channel": "finance", "category_id": "22"}
            identity = upload.upload_identity(video, data, "run-test", 11)
            self.session.post.return_value = response(503)
            with patch.object(upload.time, "sleep"), self.assertRaises(upload.YouTubePreflightError):
                upload.upload_direct_to_youtube(
                    self.session, video, data, None,
                    attempt_state=attempt, identity=identity
                )
            self.assertFalse(attempt.exists())
            self.assertEqual(self.session.post.call_count, 5)
            self.session.get.assert_not_called()
            self.session.put.assert_not_called()



    def test_50mb_thumbnail_boundary_is_consistent_in_zip_and_uploader(self):
        from PIL import Image
        from pipeline.contract import load_input
        from pipeline.io import Blocked, THUMBNAIL_UPLOAD_LIMIT_BYTES

        self.assertEqual(THUMBNAIL_UPLOAD_LIMIT_BYTES, 50_000_000)
        self.assertEqual(upload.THUMBNAIL_LIMIT, THUMBNAIL_UPLOAD_LIMIT_BYTES)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("original_narration.txt", "fish_manifest.json", "visual_cards.json"):
                (folder / name).write_text("fixture", encoding="utf-8")
            descriptor = {
                "schema_version": 2,
                "narration": "original_narration.txt",
                "fish_manifest": "fish_manifest.json",
                "visual_cards": "visual_cards.json",
                "thumbnail": "thumbnail.png",
                "metadata": "metadata.json",
            }
            (folder / "finance_input.json").write_text(json.dumps(descriptor), encoding="utf-8")
            thumbnail = folder / "thumbnail.png"
            Image.new("RGB", (160, 90)).save(thumbnail)

            # Pillow accepts the trailing bytes, allowing a real image to test
            # the exact file-size boundary without generating a huge picture.
            with thumbnail.open("r+b") as stream:
                stream.truncate(THUMBNAIL_UPLOAD_LIMIT_BYTES)
            self.assertEqual(upload.prepare_thumbnail(thumbnail), (thumbnail, None))
            with self.assertRaises(Blocked) as allowed:
                load_input(folder, ROOT, folder)
            self.assertEqual(allowed.exception.data["code"], "ZIP_MISSING")

            with thumbnail.open("r+b") as stream:
                stream.truncate(THUMBNAIL_UPLOAD_LIMIT_BYTES + 1)
            with self.assertRaises(Blocked) as rejected:
                load_input(folder, ROOT, folder)
            self.assertEqual(rejected.exception.data["code"], "THUMBNAIL_SIZE")

if __name__ == "__main__":
    unittest.main()
