"""Offline ZIP contract tests for FishAudioZIPStudio; no Fish requests."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "scripts"), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from fish_audio_only import (
    _cleanup_exported_audio,
    collect_inputs,
    fish_profile_label,
    pack_zip,
    prepare_zip,
    read_fish_profiles,
    resolve_fish_profile,
)


class FishAudioZipTests(unittest.TestCase):
    def test_preserves_original_assets_and_adds_portable_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target, job = root / "input.zip", root / "output.zip", root / "job"
            job.mkdir()
            originals = {
                "wrapper/narration.txt": "标题\n\n## Slide 1｜标题\n[serious] 这是第一段口播正文。",
                "wrapper/slide1.jpg": b"original image bytes",
                "wrapper/metadata.json": "not needed for TTS",
            }
            with zipfile.ZipFile(source, "w") as archive:
                for name, value in originals.items():
                    archive.writestr(name, value)
            before = source.read_bytes()
            manifest, prefix, narration = prepare_zip(source, job, "auto")
            self.assertEqual(prefix, "wrapper/tts")
            self.assertEqual(len(manifest["segments"]), 1)
            self.assertEqual(manifest["segments"][0]["tts_text"], "[serious] 这是第一段口播正文。")
            (job / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (job / "manifest-validation.json").write_text("{}", encoding="utf-8")
            tts = job / "tts"
            tts.mkdir()
            audio = tts / "001-seg-001.mp3"
            audio.write_bytes(b"mock audio")
            audio.with_suffix(".receipt.json").write_text(
                json.dumps({"sha256": hashlib.sha256(audio.read_bytes()).hexdigest()})
            )
            (tts / "rendered_segments.json").write_text(
                json.dumps({"segments": [{"file": str(audio)}]})
            )
            pack_zip(source, target, job, prefix, narration, hashlib.sha256(before).hexdigest(), "test")
            self.assertEqual(source.read_bytes(), before)
            with zipfile.ZipFile(target) as archive:
                for name, value in originals.items():
                    self.assertEqual(archive.read(name), value.encode() if isinstance(value, str) else value)
                self.assertEqual(archive.read(prefix + "/" + audio.name), b"mock audio")
                rendered = json.loads(archive.read(prefix + "/rendered_segments.json"))
                self.assertEqual(rendered["segments"][0]["file"], "tts/" + audio.name)
                self.assertIsNone(archive.testzip())
            _cleanup_exported_audio(job)
            self.assertFalse(audio.exists())
            self.assertTrue(audio.with_suffix(".receipt.json").exists())
            self.assertTrue((job / "export.json").exists())

    def test_narration_only_zip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("口播稿.txt", "标题\nSlide 1\n这是正文。")
            manifest, prefix, name = prepare_zip(source, root, "zh")
            self.assertEqual(name, "口播稿.txt")
            self.assertEqual(prefix, "tts")
            self.assertEqual(len(manifest["segments"]), 1)

    def test_ignores_macos_junk_inside_zip_and_input_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = root / "inputs"
            (inputs / "__MACOSX").mkdir(parents=True)
            (inputs / "__MACOSX" / "._good.zip").write_bytes(b"junk")
            (inputs / "._good.zip").write_bytes(b"junk")
            source = inputs / "good.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("__MACOSX/._narration.txt", b"junk")
                archive.writestr(".DS_Store", b"junk")
                archive.writestr("narration.txt", "标题\nSlide 1\n这是正文。")
            selected = collect_inputs([inputs], root / "output")
            self.assertEqual(len(selected), 1)
            self.assertEqual(selected[0][1], Path("good.zip"))
            manifest, prefix, name = prepare_zip(source, root / "job", "zh")
            self.assertEqual(name, "narration.txt")
            self.assertEqual(prefix, "tts")
            self.assertEqual(len(manifest["segments"]), 1)

    def test_queue_over_100_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "inputs"
            source.mkdir()
            files = [source / f"article-{i:04d}.zip" for i in range(150)]
            for file in files:
                file.touch()
            selected = collect_inputs([source, files[0]], root / "output")
            self.assertEqual(len(selected), 150)
            self.assertEqual(selected[0][1], Path("article-0000.zip"))

    def test_rejects_duplicate_output_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = [root / folder / "same.zip" for folder in ("a", "b")]
            for file in files:
                file.parent.mkdir()
                file.touch()
            with self.assertRaises(ValueError):
                collect_inputs(files, root / "output")

    def test_shared_profiles_read_without_writing_and_reuse_vault(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            record = {
                "id": "p1",
                "name": "Mofei API",
                "voice_name": "mofei finance",
                "reference": "voice-id",
                "secret": "fish-existing",
            }
            path.write_text(
                json.dumps({"fish": [record], "last": {"fish": "p1"}, "channels": [{"id": "untouched"}]}),
                encoding="utf-8",
            )
            before = path.read_bytes()
            records, selected = read_fish_profiles(directory)
            self.assertEqual(selected, "p1")
            self.assertEqual(fish_profile_label(records[0]), "Mofei API — mofei finance")

            class FakeVault:
                def get(self, name):
                    if name != "fish-existing":
                        raise ValueError(name)
                    return "mock-key"

            self.assertEqual(resolve_fish_profile(directory, selected, FakeVault()), ("mock-key", "voice-id"))
            self.assertEqual(path.read_bytes(), before)

    def test_refuses_existing_tts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("narration.txt", "Hello.")
                archive.writestr("tts/existing.mp3", b"existing")
            with self.assertRaises(ValueError):
                prepare_zip(source, root, "en")

    def test_corrupted_export_receipt_skips_instead_of_crashing_unhandled(self):
        import fish_audio_only as app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input.zip"
            output = root / "out"
            output.mkdir()
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("narration.txt", "Title\nSlide 1\nHello world.")
            target = output / "input.zip"
            target.write_bytes(b"already there")
            source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            identity = hashlib.sha256(
                json.dumps(["input.zip", source_hash, "voice-id", app.MODEL, "auto"], ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            job = output / ".fish-work" / identity
            job.mkdir(parents=True)
            (job / "export.json").write_text("{corrupt json", encoding="utf-8")
            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "secret",
                        "FISH_AUDIO_REFERENCE_ID": "voice-id",
                        "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                    },
                ),
                patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
            ):
                with self.assertRaisesRegex(RuntimeError, r"1 ZIP\(s\) skipped"):
                    app._batch([source], output, "auto", 0, 1)

    def test_cli_runtime_credentials_stdin_hydrates_without_env_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad_zip = root / "not-a-zip.zip"
            bad_zip.write_bytes(b"not a real zip")
            env = {k: v for k, v in os.environ.items() if not k.startswith("FISH_")}
            env["FINANCE_RESOURCE_LOCK_DIR"] = str(root / "locks")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "fish_audio_only.py"),
                    "--input", str(bad_zip),
                    "--output", str(root / "out"),
                    "--delay", "0",
                    "--concurrency", "1",
                    "--runtime-credentials-stdin",
                ],
                input=json.dumps({"FISH_AUDIO_API_KEY": "stdin-secret", "FISH_AUDIO_REFERENCE_ID": "voice-1"}) + "\n",
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            # Credentials hydrated (no "Fish API key ... required" error); failed only on invalid ZIP.
            self.assertNotIn("Fish API key and voice reference ID are required", proc.stderr)
            self.assertIn("Skipped:", proc.stdout)


class FishBatchPowerTests(unittest.TestCase):
    def test_power_request_scoped_to_batch_success_and_error(self):
        from contextlib import contextmanager
        import fish_audio_only as app

        events = []

        @contextmanager
        def guard():
            events.append("acquire")
            try:
                yield
            finally:
                events.append("release")

        def work(*args):
            events.append(args)
            if args[0] == "error":
                raise RuntimeError("mock API failure")

        with patch.object(app, "keep_awake", side_effect=guard), patch.object(app, "_batch", side_effect=work):
            app.batch("source", "output")
            with self.assertRaises(RuntimeError):
                app.batch("error", "output", delay=5, concurrency=2)
        self.assertEqual(
            events,
            [
                "acquire",
                ("source", "output", "auto", 1, 4),
                "release",
                "acquire",
                ("error", "output", "auto", 5, 2),
                "release",
            ],
        )

    def test_invalid_speed_does_not_start_batch(self):
        import fish_audio_only as app

        with patch.object(app, "keep_awake") as guard, patch.object(app, "_batch") as work:
            for delay, concurrency in [(-1, 4), (61, 4), (1, 0), (1, 5)]:
                with self.assertRaises(ValueError):
                    app.batch("source", "output", delay=delay, concurrency=concurrency)
        guard.assert_not_called()
        work.assert_not_called()


class FishRetryTests(unittest.TestCase):
    def setUp(self):
        import fish_tts

        self.engine = fish_tts
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.item = {
            "identity": "test",
            "segment_id": "seg-001",
            "tts_text": "正文",
            "display_text": "正文",
            "pending": root / "a.pending",
            "target": root / "a.mp3",
            "receipt": root / "a.receipt.json",
        }
        self.sleep = patch.object(fish_tts.time, "sleep").start()
        self.addCleanup(patch.stopall)

    def test_interrupted_response_recovers_without_unbounded_requests(self):
        from requests.exceptions import ChunkedEncodingError

        with (
            patch.object(self.engine, "synthesize", side_effect=[ChunkedEncodingError(), ChunkedEncodingError(), b"audio"]) as req,
            patch.object(self.engine, "write_segment", return_value=1.0),
        ):
            self.engine.generate_segment(self.item, "key", "voice")
        self.assertEqual(req.call_count, 3)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [30, 60])
        self.assertFalse(self.item["pending"].exists())

    def test_interrupted_response_exhaustion_keeps_pending(self):
        from requests.exceptions import ChunkedEncodingError

        with patch.object(self.engine, "synthesize", side_effect=ChunkedEncodingError()) as req:
            with self.assertRaises(ChunkedEncodingError):
                self.engine.generate_segment(self.item, "key", "voice")
        self.assertEqual(req.call_count, 3)
        self.assertTrue(self.item["pending"].exists())

    def test_opt_in_retry_interrupted_recovers_read_timeout(self):
        import requests

        with (
            patch.dict(os.environ, {"FISH_TTS_RETRY_INTERRUPTED": "1"}),
            patch.object(self.engine, "synthesize", side_effect=[requests.ReadTimeout(), b"audio"]) as req,
            patch.object(self.engine, "write_segment", return_value=1.0),
        ):
            self.engine.generate_segment(self.item, "key", "voice")
        self.assertEqual(req.call_count, 2)
        self.assertFalse(self.item["pending"].exists())

    def test_rate_limit_waits_and_retries_once(self):
        import requests

        response = requests.Response()
        response.status_code = 429
        response.headers["Retry-After"] = "150"
        error = requests.HTTPError(response=response)
        with (
            patch.object(self.engine, "synthesize", side_effect=[error, b"audio"]) as req,
            patch.object(self.engine, "write_segment", return_value=1.0),
        ):
            self.engine.generate_segment(self.item, "key", "voice")
        self.assertEqual(req.call_count, 2)
        self.sleep.assert_called_once_with(150)

    def test_payment_and_permission_failures_stop_immediately(self):
        import requests

        for code in (402, 403):
            response = requests.Response()
            response.status_code = code
            with patch.object(self.engine, "synthesize", side_effect=requests.HTTPError(response=response)) as req:
                with self.assertRaises(requests.HTTPError):
                    self.engine.generate_segment(self.item, "key", "voice")
            self.assertEqual(req.call_count, 1)
            self.assertFalse(self.item["pending"].exists())
        self.sleep.assert_not_called()

    def test_coordinator_shared_429_cooldown_and_abort(self):
        coord = self.engine._RequestCoordinator(0.0)
        coord.note_rate_limit(120.0)
        self.assertGreater(coord._cooldown_until, 0.0)
        coord.abort()
        with self.assertRaises(RuntimeError):
            coord.wait_slot()


if __name__ == "__main__":
    unittest.main()
