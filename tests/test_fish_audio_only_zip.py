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

    def test_offline_cli_preserves_inputs_and_reports_bad_segment_then_continues(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "01.zip").write_bytes(b"not a zip")
            body = "Compare to-2 now."
            raw = ("# Title\n" + body).encode()
            for name, fixed in (("02.zip", False), ("03.zip", True)):
                beat = {
                    "id": "b7", "scene_id": "scene-001", "display_text": body,
                    "tts_text": body.replace("to-2", "to-two") if fixed else body,
                    "tts_replacements": [
                        {"kind": "english_number", "original": "to-2", "spoken": "to-two"}
                    ] if fixed else [],
                }
                manifest = {
                    "mode": "math_board_v2", "schema_version": 2, "language": "en",
                    "source_body_text": body, "source_sha256": hashlib.sha256(raw).hexdigest(),
                    "closing_appended": False, "segments": [beat],
                }
                with zipfile.ZipFile(root / name, "w") as archive:
                    archive.writestr("original_narration.txt", raw)
                    archive.writestr("fish_manifest.json", json.dumps(manifest))

            before = {p.name: p.read_bytes() for p in root.iterdir()}
            env = {k: v for k, v in os.environ.items() if not k.startswith("FISH_")}
            env.update(PYTHONUTF8="1", FINANCE_RESOURCE_LOCK_DIR=str(root / "locks"))
            def check(path):
                return subprocess.run(
                    [sys.executable, str(ROOT / "scripts" / "fish_audio_only.py"),
                     "--validate-only", "--input", str(path)],
                    capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
                )
            proc = check(root)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("验证失败：01.zip", proc.stdout)
            self.assertIn("验证失败：02.zip", proc.stdout)
            self.assertIn("segment b7 English hyphen-number token 'to-2'", proc.stdout)
            self.assertIn("to-two", proc.stdout)
            self.assertIn("验证通过：03.zip", proc.stdout)
            self.assertIn("1 通过，2 失败", proc.stdout)
            self.assertEqual(check(root / "03.zip").returncode, 0)
            self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)

    def test_offline_validation_no_account_slot_or_synthesis(self):
        import fish_audio_only as app
        import threading

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slide.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("narration.txt", "Example narration for the first slide.")
            with patch.object(app, "fish_slot") as slot, patch.object(app, "Vault") as vault, \
                    patch.object(app, "run_checked", wraps=app.run_checked) as runner:
                self.assertEqual(app.validate_only([path], report=lambda _: None), 0)
                slot.assert_not_called()
                vault.assert_not_called()
                self.assertEqual([c.args[0] for c in runner.call_args_list], ["validate_manifest.py"])
                stop = threading.Event()
                stop.set()
                with self.assertRaises(app._BatchCancelled):
                    app.validate_only([path], stop_event=stop)
                self.assertEqual(runner.call_count, 1)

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
            self.assertIn("跳过无效 ZIP", proc.stdout)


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


class FishUnattendedRecoveryTests(unittest.TestCase):
    def _make_input_zip(self, path: Path, title: str = "标题", body: str = "第一段正文。") -> bytes:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("narration.txt", f"{title}\n\nSlide 1\n{body}\n")
        return path.read_bytes()

    def _produce_mock_tts_outputs(self, manifest_path: Path, out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rendered = []
        for idx, seg in enumerate(manifest["segments"], 1):
            mp3 = out_dir / f"{idx:03d}-{seg['id']}.mp3"
            mp3.write_bytes(b"mock-audio-bytes")
            sha = hashlib.sha256(mp3.read_bytes()).hexdigest()
            mp3.with_suffix(".receipt.json").write_text(
                json.dumps({"identity": "a" * 64, "sha256": sha, "duration": 1.5}),
                encoding="utf-8",
            )
            rendered.append({**seg, "file": str(mp3), "raw_duration": 1.5})
        (out_dir / "rendered_segments.json").write_text(
            json.dumps({**manifest, "model": "s3-pro-free", "segments": rendered}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _seed_partial_tts(self, out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "001-seg-001.mp3").write_bytes(b"partial-audio")
        (out_dir / "001-seg-001.receipt.json").write_text("{}", encoding="utf-8")
        (out_dir / "002-seg-002.pending").write_text("pending-id", encoding="utf-8")

    def test_simplified_gui_logs_two_lines_per_normal_zip_and_keeps_diagnostics(self):
        from contextlib import redirect_stdout
        import io
        import fish_audio_only as app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            z1 = root / "01_alpha.zip"
            z2 = root / "02_beta.zip"
            self._make_input_zip(z1, "标题一", "内容一。")
            self._make_input_zip(z2, "标题二", "内容二。")
            out = root / "out"
            real_run_checked = app.run_checked

            def fake_run(script, *args, **kwargs):
                if script == "validate_manifest.py":
                    return real_run_checked(script, *args, **kwargs)
                self.assertEqual(script, "fish_tts.py")
                self.assertIsNotNone(kwargs.get("log_file"))
                app._append_diag(kwargs["log_file"], "Fish segment complete [1/1]: seg-001 duration=1.50s")
                manifest_path = Path(args[0])
                tts_out = Path(args[2])
                self._produce_mock_tts_outputs(manifest_path, tts_out)
                return subprocess.CompletedProcess([script], 0)

            buf = io.StringIO()
            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "secret-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-1",
                        "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                    },
                ),
                patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
                patch.object(app, "run_checked", side_effect=fake_run),
                redirect_stdout(buf),
            ):
                app._batch([z1, z2], out, "zh", 1, 4)

            lines = [line.strip() for line in buf.getvalue().splitlines() if line.strip()]
            self.assertEqual(
                lines,
                [
                    "[1/2] 正在配音：01_alpha.zip",
                    "[1/2] 配音完成，ZIP 已保存",
                    "[2/2] 正在配音：02_beta.zip",
                    "[2/2] 配音完成，ZIP 已保存",
                ],
            )
            diag_text = (out / ".fish-work" / "diagnostics.log").read_text(encoding="utf-8")
            self.assertIn("Fish segment complete [1/1]", diag_text)
            self.assertNotIn("secret-key", diag_text)
            self.assertTrue((out / "01_alpha.zip").is_file())
            self.assertTrue((out / "02_beta.zip").is_file())

    def test_transient_errors_reset_only_current_job_cooldown_respects_retry_after_and_preserves_history(self):
        from contextlib import redirect_stdout
        import io
        import fish_audio_only as app

        transient_cases = [
            {"category": "transient", "error_type": "ChunkedEncodingError", "http_status": None, "retry_after_seconds": None, "uncertain_usage": True, "message": "chunked drop"},
            {"category": "transient", "error_type": "HTTPError", "http_status": 429, "retry_after_seconds": 480.0, "uncertain_usage": False, "message": "429"},
            {"category": "transient", "error_type": "HTTPError", "http_status": 502, "retry_after_seconds": None, "uncertain_usage": True, "message": "502"},
            {"category": "transient", "error_type": "HTTPError", "http_status": 503, "retry_after_seconds": None, "uncertain_usage": True, "message": "503"},
            {"category": "transient", "error_type": "HTTPError", "http_status": 504, "retry_after_seconds": None, "uncertain_usage": True, "message": "504"},
            {"category": "transient", "error_type": "HTTPError", "http_status": 500, "retry_after_seconds": None, "uncertain_usage": True, "message": "500"},
            {"category": "transient", "error_type": "ConnectionError", "http_status": None, "retry_after_seconds": None, "uncertain_usage": True, "message": "reset"},
            {"category": "transient", "error_type": "ReadTimeout", "http_status": None, "retry_after_seconds": None, "uncertain_usage": True, "message": "read timeout"},
            {"category": "transient", "error_type": "ConnectTimeout", "http_status": None, "retry_after_seconds": None, "uncertain_usage": False, "message": "connect timeout"},
        ]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            z1 = root / "01_done.zip"
            z2 = root / "02_flaky.zip"
            z3 = root / "03_fresh.zip"
            z1_orig = self._make_input_zip(z1, "第一篇", "已完成正文。")
            z2_orig = self._make_input_zip(z2, "第二篇", "波动正文。")
            z3_orig = self._make_input_zip(z3, "第三篇", "恢复后正文。")
            out = root / "out"

            # Seed another unrelated job's cache to verify it is NEVER deleted during z2 retries.
            other_cache = out / ".fish-work" / "unrelated-job-id" / "tts" / "keep.mp3"
            other_cache.parent.mkdir(parents=True)
            other_cache.write_bytes(b"other-job-audio")

            real_run_checked = app.run_checked
            cooldowns = []
            z2_attempts = {"count": 0}
            z3_attempts = {"count": 0}
            seen_clean_on_retry = []

            def fake_run(script, *args, **kwargs):
                if script == "validate_manifest.py":
                    return real_run_checked(script, *args, **kwargs)
                manifest_path = Path(args[0])
                tts_out = Path(args[2])
                manifest_text = manifest_path.read_text(encoding="utf-8")
                if "已完成正文" in manifest_text:
                    self._produce_mock_tts_outputs(manifest_path, tts_out)
                    return subprocess.CompletedProcess([script], 0)
                if "波动正文" in manifest_text:
                    idx = z2_attempts["count"]
                    if idx > 0:
                        # Every retry must start clean with zero stale audio/receipts/pending.
                        seen_clean_on_retry.append(not tts_out.exists() or not any(tts_out.iterdir()))
                    z2_attempts["count"] += 1
                    if idx < len(transient_cases):
                        self._seed_partial_tts(tts_out)
                        Path(os.environ["FISH_TTS_ERROR_FILE"]).write_text(
                            json.dumps(transient_cases[idx]), encoding="utf-8"
                        )
                        raise subprocess.CalledProcessError(1, [script])
                    self._produce_mock_tts_outputs(manifest_path, tts_out)
                    return subprocess.CompletedProcess([script], 0)
                # z3 fails once to prove retry counter reset back to 1/12!
                idx = z3_attempts["count"]
                z3_attempts["count"] += 1
                if idx == 0:
                    self._seed_partial_tts(tts_out)
                    Path(os.environ["FISH_TTS_ERROR_FILE"]).write_text(
                        json.dumps(transient_cases[0]), encoding="utf-8"
                    )
                    raise subprocess.CalledProcessError(1, [script])
                self._produce_mock_tts_outputs(manifest_path, tts_out)
                return subprocess.CompletedProcess([script], 0)

            buf = io.StringIO()
            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "secret-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-1",
                        "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                    },
                ),
                patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
                patch.object(app, "run_checked", side_effect=fake_run),
                patch.object(app, "_wait_cooldown", side_effect=lambda sec, stop=None: (cooldowns.append(sec), True)[1]),
                redirect_stdout(buf),
            ):
                app._batch([z1, z2, z3], out, "zh", 1, 4)

            text = buf.getvalue()
            # All 9 retries on z2 + 1 retry on z3 started clean from segment 1.
            self.assertEqual(seen_clean_on_retry, [True] * len(transient_cases))
            # Default 300s cooldown, except HTTP 429 with Retry-After=480 -> waited 480s!
            self.assertEqual(cooldowns[0], 300.0)
            self.assertEqual(cooldowns[1], 480.0)
            self.assertEqual(len(cooldowns), len(transient_cases) + 1)
            # Uncertain errors note possible duplicate usage; z3 restarted counter at 1/12.
            self.assertIn("网络断流，等待300秒后重新配音（重试 1/12；可能产生重复用量）", text)
            self.assertIn("触发限流（HTTP 429），等待480秒后重新配音（重试 2/12）", text)
            self.assertIn("[3/3] 网络断流，等待300秒后重新配音（重试 1/12；可能产生重复用量）", text)
            self.assertIn("[2/3] 冷却结束，重新开始配音", text)
            # Historical exported ZIP #1, unrelated cache, and original inputs are 100% intact.
            self.assertTrue((out / "01_done.zip").is_file())
            self.assertTrue((out / "02_flaky.zip").is_file())
            self.assertTrue((out / "03_fresh.zip").is_file())
            self.assertEqual(other_cache.read_bytes(), b"other-job-audio")
            self.assertEqual(z1.read_bytes(), z1_orig)
            self.assertEqual(z2.read_bytes(), z2_orig)
            self.assertEqual(z3.read_bytes(), z3_orig)

    def test_exhausting_12_retries_stops_queue_without_starting_next_zip(self):
        from contextlib import redirect_stdout
        import io
        import fish_audio_only as app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            z1 = root / "01_always_fails.zip"
            z2 = root / "02_should_not_run.zip"
            self._make_input_zip(z1, "失败篇", "总是断流。")
            self._make_input_zip(z2, "下一篇", "不应执行。")
            out = root / "out"
            real_run_checked = app.run_checked
            attempts = []
            cooldowns = []

            def fake_run(script, *args, **kwargs):
                if script == "validate_manifest.py":
                    return real_run_checked(script, *args, **kwargs)
                manifest_text = Path(args[0]).read_text(encoding="utf-8")
                self.assertNotIn("不应执行", manifest_text)
                attempts.append(len(attempts) + 1)
                self._seed_partial_tts(Path(args[2]))
                Path(os.environ["FISH_TTS_ERROR_FILE"]).write_text(
                    json.dumps(
                        {
                            "category": "transient",
                            "error_type": "ChunkedEncodingError",
                            "http_status": None,
                            "retry_after_seconds": None,
                            "uncertain_usage": True,
                            "message": "drop",
                        }
                    ),
                    encoding="utf-8",
                )
                raise subprocess.CalledProcessError(1, [script])

            buf = io.StringIO()
            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "secret-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-1",
                        "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                    },
                ),
                patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
                patch.object(app, "run_checked", side_effect=fake_run),
                patch.object(app, "_wait_cooldown", side_effect=lambda sec, stop=None: (cooldowns.append(sec), True)[1]),
                redirect_stdout(buf),
            ):
                with self.assertRaisesRegex(RuntimeError, r"最大重试次数（12/12）"):
                    app._batch([z1, z2], out, "zh", 1, 4)

            # 1 initial try + 12 automatic retries = 13 total attempts, 12 cooldown waits.
            self.assertEqual(len(attempts), 13)
            self.assertEqual(cooldowns, [300.0] * 12)
            self.assertFalse((out / "02_should_not_run.zip").exists())

    def test_stop_cancels_300s_cooldown_immediately_with_no_further_requests(self):
        import threading
        import time
        import fish_audio_only as app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            z1 = root / "01_wait.zip"
            self._make_input_zip(z1, "冷却取消", "测试取消。")
            out = root / "out"
            real_run_checked = app.run_checked
            stop_event = threading.Event()
            tts_calls = []

            def fake_run(script, *args, **kwargs):
                if script == "validate_manifest.py":
                    return real_run_checked(script, *args, **kwargs)
                tts_calls.append(1)
                Path(os.environ["FISH_TTS_ERROR_FILE"]).write_text(
                    json.dumps(
                        {
                            "category": "transient",
                            "error_type": "ReadTimeout",
                            "http_status": None,
                            "retry_after_seconds": None,
                            "uncertain_usage": True,
                            "message": "timeout",
                        }
                    ),
                    encoding="utf-8",
                )
                # Trigger stop shortly after entering the real 300s cooldown!
                threading.Timer(0.08, stop_event.set).start()
                raise subprocess.CalledProcessError(1, [script])

            started = time.monotonic()
            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "secret-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-1",
                        "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                    },
                ),
                patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
                patch.object(app, "run_checked", side_effect=fake_run),
            ):
                with self.assertRaises(app._BatchCancelled):
                    app._batch([z1], out, "zh", 1, 4, stop_event=stop_event)

            self.assertLess(time.monotonic() - started, 1.5)
            self.assertEqual(len(tts_calls), 1)

    def test_permanent_auth_and_disk_errors_stop_immediately_without_retry(self):
        import fish_audio_only as app

        cases = [
            ({"category": "auth_fatal", "error_type": "HTTPError", "http_status": 401, "retry_after_seconds": None, "uncertain_usage": False, "message": "401"}, "HTTP 401"),
            ({"category": "auth_fatal", "error_type": "HTTPError", "http_status": 402, "retry_after_seconds": None, "uncertain_usage": False, "message": "402"}, "HTTP 402"),
            ({"category": "auth_fatal", "error_type": "HTTPError", "http_status": 403, "retry_after_seconds": None, "uncertain_usage": False, "message": "403"}, "HTTP 403"),
            ({"category": "disk_or_io", "error_type": "OSError", "http_status": None, "retry_after_seconds": None, "uncertain_usage": False, "message": "No space left on device"}, "磁盘空间不足"),
        ]
        for error_payload, expected_text in cases:
            with self.subTest(expected=expected_text), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                z1 = root / "01.zip"
                z2 = root / "02.zip"
                self._make_input_zip(z1, "第一篇", "正文一。")
                self._make_input_zip(z2, "第二篇", "正文二。")
                out = root / "out"
                real_run_checked = app.run_checked
                tts_calls = []

                def fake_run(script, *args, **kwargs):
                    if script == "validate_manifest.py":
                        return real_run_checked(script, *args, **kwargs)
                    tts_calls.append(1)
                    Path(os.environ["FISH_TTS_ERROR_FILE"]).write_text(json.dumps(error_payload), encoding="utf-8")
                    raise subprocess.CalledProcessError(1, [script])

                with (
                    patch.dict(
                        os.environ,
                        {
                            "FISH_AUDIO_API_KEY": "secret-key",
                            "FISH_AUDIO_REFERENCE_ID": "voice-1",
                            "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                        },
                    ),
                    patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
                    patch.object(app, "run_checked", side_effect=fake_run),
                    patch.object(app, "_wait_cooldown") as wait_mock,
                ):
                    with self.assertRaisesRegex(RuntimeError, expected_text):
                        app._batch([z1, z2], out, "zh", 1, 4)
                self.assertEqual(len(tts_calls), 1)
                wait_mock.assert_not_called()

    def test_invalid_zip_is_skipped_while_next_valid_zip_completes(self):
        import fish_audio_only as app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = root / "01_corrupt.zip"
            bad.write_bytes(b"corrupt zip bytes")
            good = root / "02_good.zip"
            self._make_input_zip(good, "正常篇", "合法正文。")
            out = root / "out"
            real_run_checked = app.run_checked

            def fake_run(script, *args, **kwargs):
                if script == "validate_manifest.py":
                    return real_run_checked(script, *args, **kwargs)
                self._produce_mock_tts_outputs(Path(args[0]), Path(args[2]))
                return subprocess.CompletedProcess([script], 0)

            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "secret-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-1",
                        "FINANCE_RESOURCE_LOCK_DIR": str(root / "locks"),
                    },
                ),
                patch.object(app.shutil, "which", return_value="/usr/bin/ffprobe"),
                patch.object(app, "run_checked", side_effect=fake_run),
            ):
                with self.assertRaisesRegex(RuntimeError, r"1 ZIP\(s\) skipped"):
                    app._batch([bad, good], out, "zh", 1, 4)

            self.assertFalse((out / "01_corrupt.zip").exists())
            self.assertTrue((out / "02_good.zip").is_file())

    def test_fish_tts_fail_fast_drains_inflight_threads_and_writes_classified_report(self):
        import threading
        import time
        import requests
        import fish_tts

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            out_dir = root / "tts"
            error_file = root / "tts-error.json"
            manifest = {
                "schema_version": 3,
                "language": "zh",
                "segments": [
                    {"id": f"seg-{i:03d}", "scene_id": f"scene-{i:03d}", "tts_text": f"第{i}段正文。", "display_text": f"第{i}段正文。"}
                    for i in range(1, 9)
                ],
            }
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

            in_flight_lock = threading.Lock()
            in_flight = 0
            inflight_finished = threading.Event()
            synth_calls = []

            def fake_synthesize(text, api_key, reference_id, **kwargs):
                nonlocal in_flight
                coord = kwargs.get("coordinator")
                if coord is not None:
                    coord.wait_slot()
                with in_flight_lock:
                    in_flight += 1
                    call_idx = len(synth_calls)
                    synth_calls.append(text)
                try:
                    if call_idx == 0:
                        # Worker 1 starts first and stays in flight briefly while Worker 2 hits 429.
                        time.sleep(0.18)
                        inflight_finished.set()
                        return b"audio"
                    resp = requests.Response()
                    resp.status_code = 429
                    resp.headers["Retry-After"] = "420"
                    raise requests.HTTPError(response=resp)
                finally:
                    with in_flight_lock:
                        in_flight -= 1

            with (
                patch.dict(
                    os.environ,
                    {
                        "FISH_AUDIO_API_KEY": "mock-key",
                        "FISH_AUDIO_REFERENCE_ID": "voice-ref",
                        "FISH_TTS_CONCURRENCY": "4",
                        "FISH_TTS_REQUEST_DELAY": "0.02",
                        "FISH_TTS_FAIL_FAST": "1",
                        "FISH_TTS_ERROR_FILE": str(error_file),
                    },
                ),
                patch.object(fish_tts, "synthesize", side_effect=fake_synthesize),
                patch.object(fish_tts, "write_segment", return_value=1.0),
                patch.object(sys, "argv", ["fish_tts.py", str(manifest_path), "--out", str(out_dir), "--resume"]),
            ):
                with self.assertRaises(requests.HTTPError):
                    fish_tts.main()

            # Zero in-flight threads left behind, worker 1 safely drained, and remaining segments were NOT dispatched!
            self.assertEqual(in_flight, 0)
            self.assertTrue(inflight_finished.is_set())
            self.assertLess(len(synth_calls), 8)
            report = json.loads(error_file.read_text(encoding="utf-8"))
            self.assertEqual(report["category"], "transient")
            self.assertEqual(report["http_status"], 429)
            self.assertEqual(report["retry_after_seconds"], 420.0)


if __name__ == "__main__":
    unittest.main()
