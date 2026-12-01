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


class FishCoordinatorAndStreamingTests(unittest.TestCase):
    def test_nonzero_delay_four_workers_does_not_hang_and_preserves_concurrency(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        import time
        import fish_tts

        delay = 0.05
        coord = fish_tts._RequestCoordinator(delay)
        lock = threading.Lock()
        starts = []
        active = 0
        peak_active = 0

        def worker(idx):
            nonlocal active, peak_active
            coord.wait_slot()
            t = time.monotonic()
            with lock:
                starts.append(t)
                active += 1
                if active > peak_active:
                    peak_active = active
            try:
                # Hold long enough that all 4 workers overlap in flight.
                time.sleep(0.25)
            finally:
                with lock:
                    active -= 1
            return idx

        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(worker, i) for i in range(8)]
            results = [f.result(timeout=5.0) for f in futures]
        elapsed = time.monotonic() - started

        self.assertEqual(sorted(results), list(range(8)))
        # Must remain concurrent (serialized 8 * 0.25s = 2.0s; 4-way parallel completes well under 1.2s).
        self.assertGreaterEqual(peak_active, 3)
        self.assertLess(elapsed, 1.5)
        # Global start spacing should respect delay across consecutive dispatches.
        starts.sort()
        total_span = starts[-1] - starts[0]
        self.assertGreaterEqual(total_span, delay * 6 * 0.8)

    def test_zero_delay_four_workers_runs_concurrently(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        import time
        import fish_tts

        coord = fish_tts._RequestCoordinator(0.0)
        barrier = threading.Barrier(4, timeout=2.0)

        def worker(_):
            coord.wait_slot()
            barrier.wait()
            return True

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [f.result(timeout=3.0) for f in [pool.submit(worker, i) for i in range(4)]]
        self.assertEqual(results, [True] * 4)

    def test_shared_429_cooldown_with_nonzero_delay_resumes_without_hanging(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        import time
        import fish_tts

        coord = fish_tts._RequestCoordinator(0.03)
        cooldown_until_expected = time.monotonic() + 0.15
        coord.note_rate_limit(0.15)
        release_times = []
        lock = threading.Lock()

        def worker(_):
            coord.wait_slot()
            with lock:
                release_times.append(time.monotonic())

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(worker, i) for i in range(4)]
            for f in futures:
                f.result(timeout=3.0)

        self.assertEqual(len(release_times), 4)
        # None may proceed before the 429 cooldown expires (allow small timer granularity).
        self.assertGreaterEqual(min(release_times), cooldown_until_expected - 0.02)

    def test_fatal_abort_wakes_workers_sleeping_on_large_delay_immediately(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        import time
        import fish_tts

        coord = fish_tts._RequestCoordinator(60.0)
        first_entered = threading.Event()

        def worker(i):
            if i == 0:
                coord.wait_slot()
                first_entered.set()
                time.sleep(0.05)
                coord.abort()
                return "aborted-trigger"
            first_entered.wait(timeout=2.0)
            coord.wait_slot()
            return "unexpected"

        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as pool:
            f0 = pool.submit(worker, 0)
            others = [pool.submit(worker, i) for i in range(1, 4)]
            self.assertEqual(f0.result(timeout=2.0), "aborted-trigger")
            for f in others:
                with self.assertRaises(fish_tts._BatchAborted):
                    f.result(timeout=2.0)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_fish_tts_main_logs_cache_reuse_and_live_segment_progress(self):
        from contextlib import redirect_stdout
        import io
        import fish_tts

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            out_dir = root / "tts"
            out_dir.mkdir()
            manifest = {
                "schema_version": 3,
                "language": "zh",
                "segments": [
                    {"id": "seg-001", "scene_id": "scene-001", "tts_text": "第一段正文。", "display_text": "第一段正文。"},
                    {"id": "seg-002", "scene_id": "scene-002", "tts_text": "第二段正文。", "display_text": "第二段正文。"},
                    {"id": "seg-003", "scene_id": "scene-003", "tts_text": "第三段正文。", "display_text": "第三段正文。"},
                ],
            }
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

            # Pre-seed segment 1 as cached so cache reuse reporting is exercised.
            seg1_mp3 = out_dir / "001-seg-001.mp3"
            seg1_mp3.write_bytes(b"cached-mp3-bytes")
            seg1_id = fish_tts.identity_for("第一段正文。", "voice-ref", display_text="第一段正文。", language="zh")
            seg1_mp3.with_suffix(".receipt.json").write_text(
                json.dumps(
                    {
                        "identity": seg1_id,
                        "sha256": hashlib.sha256(seg1_mp3.read_bytes()).hexdigest(),
                        "duration": 1.25,
                    }
                ),
                encoding="utf-8",
            )

            def fake_write(audio_bytes, target, receipt_path, identity):
                target.write_bytes(audio_bytes)
                receipt_path.write_text(
                    json.dumps(
                        {
                            "identity": identity,
                            "sha256": hashlib.sha256(audio_bytes).hexdigest(),
                            "duration": 2.5,
                        }
                    ),
                    encoding="utf-8",
                )
                return 2.5

            buf = io.StringIO()
            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "mock-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-ref",
                        "FISH_TTS_CONCURRENCY": "4",
                        "FISH_TTS_REQUEST_DELAY": "0.02",
                    },
                ),
                patch.object(fish_tts, "ffprobe_duration", return_value=1.25),
                patch.object(fish_tts, "synthesize", return_value=b"mock-audio"),
                patch.object(fish_tts, "write_segment", side_effect=fake_write),
                patch.object(sys, "argv", ["fish_tts.py", str(manifest_path), "--out", str(out_dir), "--resume"]),
                redirect_stdout(buf),
            ):
                rc = fish_tts.main()

            self.assertEqual(rc, 0)
            output = buf.getvalue()
            self.assertIn("Fish audio cache reused: 1/3 segments cached; 2 to generate", output)
            self.assertIn("Fish bulk generation: 2/3 segments, concurrency=2, delay=0.02s", output)
            self.assertIn("Fish segment complete [2/3]:", output)
            self.assertIn("Fish segment complete [3/3]:", output)
            self.assertIn("duration=2.50s", output)
            self.assertIn("elapsed=", output)

    def test_run_checked_streams_stdout_and_stderr_in_real_time(self):
        import time
        import fish_audio_only as app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            helper = scripts_dir / "emit_progress.py"
            helper.write_text(
                "import sys, time\n"
                "print('LINE_1_STDOUT', flush=True)\n"
                "time.sleep(0.25)\n"
                "print('LINE_2_STDERR', file=sys.stderr, flush=True)\n",
                encoding="utf-8",
            )
            received = []

            class TimestampCapture:
                def write(self, data):
                    if data:
                        received.append((time.monotonic(), data))
                    return len(data)

                def flush(self):
                    pass

            with patch.object(app, "ROOT", root), patch.object(sys, "stdout", TimestampCapture()):
                app.run_checked("emit_progress.py")

            combined = "".join(chunk for _, chunk in received)
            self.assertIn("LINE_1_STDOUT", combined)
            self.assertIn("LINE_2_STDERR", combined)
            t1 = next(ts for ts, chunk in received if "LINE_1_STDOUT" in chunk)
            t2 = next(ts for ts, chunk in received if "LINE_2_STDERR" in chunk)
            # Line 1 must arrive incrementally BEFORE line 2 (not buffered until process exit).
            self.assertGreaterEqual(t2 - t1, 0.15)


if __name__ == "__main__":
    unittest.main()
