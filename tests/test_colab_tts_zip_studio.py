"""Offline unit & end-to-end compatibility tests for ColabTTSZIPStudio and VoiceBankStudio.

Proves 100% compatibility with FishAudioZIPStudio, studio/validate_zip.py,
scripts/pipeline/stages.py:import_precomputed_tts, and scripts/process_voice.py
without requiring a GPU or external network requests.
"""

from __future__ import annotations

import ast
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave
import zipfile

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "colab"), str(ROOT / "scripts"), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import numpy as np
from PIL import Image
import soundfile as sf

import colab_tts_core as core


def _make_speech_wav_bytes(
    duration_sec: float = 2.4,
    sr: int = 24000,
    amplitude: float = 0.25,
    channels: int = 1,
) -> bytes:
    """Generate a clean synthetic voice-band WAV (fundamental + harmonics + envelope)."""
    n = int(round(duration_sec * sr))
    t = np.arange(n, dtype=np.float32) / float(sr)
    # Modulated harmonic tone so RMS (~0.15) and active ratio (>0.75) resemble speech
    env = 0.65 + 0.35 * np.sin(2.0 * np.pi * 3.0 * t)
    sig = amplitude * env * (
        0.6 * np.sin(2.0 * np.pi * 180.0 * t)
        + 0.3 * np.sin(2.0 * np.pi * 360.0 * t)
        + 0.1 * np.sin(2.0 * np.pi * 720.0 * t)
    )
    if channels == 2:
        sig = np.stack([sig, sig], axis=1)
    buf = io.BytesIO()
    sf.write(buf, sig.astype(np.float32), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _make_silent_wav_bytes(duration_sec: float = 2.0, sr: int = 24000) -> bytes:
    n = int(round(duration_sec * sr))
    buf = io.BytesIO()
    sf.write(buf, np.zeros(n, dtype=np.float32), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _make_style3_zip(
    zip_path: Path,
    *,
    title: str = "Why Capex Matters",
    slides: list[str] | None = None,
    pronunciations: dict | None = None,
    include_media: bool = True,
    wrapper: str = "",
) -> None:
    if slides is None:
        slides = [
            "[analytical, confident] In 2026, TSMC and NVDA led a massive B2B shift powered by GPT-4 hardware.",
            "[measured] Meanwhile, global energy grids doubled capacity to keep liquid-cooled data centers online.",
        ]
    lines = [f"# {title}", ""]
    for idx, body in enumerate(slides, 1):
        lines.append(f"### Slide {idx}｜Part {idx}")
        lines.append(body)
        lines.append("")
    narration = "\n".join(lines)

    prefix = (wrapper.rstrip("/") + "/") if wrapper else ""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("__MACOSX/._original_narration.txt", b"macos junk")
        zf.writestr(".DS_Store", b"ds store junk")
        zf.writestr(prefix + "original_narration.txt", narration.encode("utf-8"))
        if pronunciations is not None:
            zf.writestr(
                prefix + "fish_pronunciation.json",
                json.dumps(pronunciations, ensure_ascii=False).encode("utf-8"),
            )
        if include_media:
            zf.writestr(
                prefix + "metadata.json",
                json.dumps(
                    {
                        "long": {
                            "title": title,
                            "description": "Offline test description.\n\n#finance #tech",
                        },
                        "language": "en",
                    },
                    ensure_ascii=False,
                ).encode("utf-8"),
            )
            for idx in range(1, len(slides) + 1):
                img_buf = io.BytesIO()
                Image.new("RGB", (1920, 1080), (30 * idx, 50, 80)).save(img_buf, format="PNG")
                zf.writestr(prefix + f"slide{idx}.png", img_buf.getvalue())


class _MockOmniServer:
    """Local threaded HTTP server mimicking vLLM-Omni /v1/audio/voices and /v1/audio/speech."""

    def __init__(self):
        self.registered_voices: dict[str, dict] = {}
        self.speech_calls: list[dict] = []
        self.injected_preemptions: dict[str, int] = {}
        self.injected_silent: dict[str, int] = {}
        self.permanent_fail_substrings: set[str] = set()
        self.lock = threading.Lock()
        self.server = None
        self.thread = None

    def start(self) -> str:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                if self.path == "/v1/audio/voices":
                    body = json.dumps({"voices": sorted(parent.registered_voices)}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                if self.path == "/v1/audio/voices":
                    text = raw.decode("latin1")
                    name_m = None
                    ref_m = None
                    consent_m = None
                    import re as _re
                    if m := _re.search(r'name="name"\r\n\r\n([^\r\n]+)', text):
                        name_m = m.group(1)
                    if m := _re.search(r'name="ref_text"\r\n\r\n([^\r\n]+)', text):
                        ref_m = m.group(1)
                    if m := _re.search(r'name="consent"\r\n\r\n([^\r\n]+)', text):
                        consent_m = m.group(1)
                    with parent.lock:
                        parent.registered_voices[name_m or "unknown"] = {
                            "ref_text": ref_m,
                            "consent": consent_m,
                            "has_wav": b"RIFF" in raw,
                        }
                    body = json.dumps({"status": "ok", "voice": name_m}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if self.path == "/v1/audio/speech":
                    payload = json.loads(raw.decode("utf-8"))
                    inp = payload.get("input", "")
                    task_type = payload.get("task_type")
                    voice = payload.get("voice")
                    with parent.lock:
                        parent.speech_calls.append(payload)

                        # Validate Base task constraints
                        if task_type == "Base":
                            if "instructions" in payload:
                                err = json.dumps({"error": "Base task must not pass instructions"}).encode()
                                self.send_response(400)
                                self.end_headers()
                                self.wfile.write(err)
                                return
                            if voice not in parent.registered_voices:
                                err = json.dumps({"error": f"Unknown voice {voice}"}).encode()
                                self.send_response(404)
                                self.end_headers()
                                self.wfile.write(err)
                                return

                        # Inject permanent failures if configured
                        for sub in parent.permanent_fail_substrings:
                            if sub in inp:
                                err = json.dumps({"error": "Request was preempted"}).encode()
                                self.send_response(500)
                                self.end_headers()
                                self.wfile.write(err)
                                return

                        # Inject transient HTTP 500 preemption
                        for sub, remaining in list(parent.injected_preemptions.items()):
                            if sub in inp and remaining > 0:
                                parent.injected_preemptions[sub] = remaining - 1
                                err = json.dumps({"error": "Request was preempted"}).encode()
                                self.send_response(500)
                                self.end_headers()
                                self.wfile.write(err)
                                return

                        # Inject transient silent WAV QA failure
                        for sub, remaining in list(parent.injected_silent.items()):
                            if sub in inp and remaining > 0:
                                parent.injected_silent[sub] = remaining - 1
                                wav = _make_silent_wav_bytes(2.0)
                                self.send_response(200)
                                self.send_header("Content-Type", "audio/wav")
                                self.send_header("Content-Length", str(len(wav)))
                                self.end_headers()
                                self.wfile.write(wav)
                                return

                    dur = 10.0 if task_type == "VoiceDesign" else max(1.8, min(6.0, len(inp.split()) * 0.25))
                    wav = _make_speech_wav_bytes(dur)
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(wav)))
                    self.end_headers()
                    self.wfile.write(wav)
                    return

                self.send_response(404)
                self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{port}"

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()


class ColabTTSConstraintsTests(unittest.TestCase):
    def test_constraint1_deploy_yaml_updates_only_vram_and_forbids_prefix_caching(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "builtin.yaml"
            dst = root / "out.yaml"
            src.write_text(
                "stage_args:\n"
                "  - stage_id: 0\n"
                "    engine_args:\n"
                "      gpu_memory_utilization: 0.5\n"
                "      enable_prefix_caching: false\n"
                "      enforce_eager: false\n",
                encoding="utf-8",
            )
            info = core.build_fused_deploy_yaml(src, dst, gpu_memory_utilization=0.72)
            self.assertEqual(info["replacements"], 1)
            self.assertEqual(info["new_value"], "0.72")
            self.assertFalse(info["enable_prefix_caching"])
            out_text = dst.read_text(encoding="utf-8")
            self.assertIn("gpu_memory_utilization: 0.72", out_text)
            self.assertIn("enable_prefix_caching: false", out_text)
            self.assertNotIn("gpu_memory_utilization: 0.5", out_text)

            # Reject enable_prefix_caching: true
            bad_src = root / "bad.yaml"
            bad_src.write_text(
                "gpu_memory_utilization: 0.5\nenable_prefix_caching: true\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                core.build_fused_deploy_yaml(bad_src, dst, gpu_memory_utilization=0.72)

    def test_constraint2_kill_vllm_gpu_processes_protects_kernel_pid(self):
        my_pid = os.getpid()
        parent_pid = os.getppid()
        killed = []

        def fake_run(cmd, **kwargs):
            if cmd[0] == "pkill":
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[0] == "nvidia-smi" and "--query-compute-apps=pid" in cmd:
                return subprocess.CompletedProcess(cmd, 0, f"{my_pid}\n{parent_pid}\n99991\n99992\n", "")
            return subprocess.CompletedProcess(cmd, 0, "NVIDIA L4, 0 MiB, 23034 MiB\n", "")

        with (
            patch.object(core.subprocess, "run", side_effect=fake_run) as mock_run,
            patch.object(core.os, "kill", side_effect=lambda pid, sig: killed.append((pid, sig))),
            # Colab is Linux; Windows CI must simulate the POSIX signal too.
            patch.object(core.signal, "SIGKILL", 9, create=True),
        ):
            report = core.kill_vllm_gpu_processes("/content/omni_env", wait_seconds=0)

        self.assertEqual(report["killed_gpu_pids"], [99991, 99992])
        self.assertIn(my_pid, report["skipped_pids"])
        self.assertEqual([pid for pid, _ in killed], [99991, 99992])
        pkill_cmd = mock_run.call_args_list[0].args[0]
        self.assertEqual(pkill_cmd, ["pkill", "-9", "-f", "/content/omni_env"])

    def test_constraint3_pooled_session_exceeds_concurrency(self):
        session = core.create_pooled_session(92)
        try:
            adapter = session.get_adapter("http://127.0.0.1:8091")
            self.assertGreaterEqual(adapter._pool_connections, 92 + 16)
            self.assertGreaterEqual(adapter._pool_maxsize, 92 + 16)
        finally:
            session.close()

    def test_constraint4_audio_qa_accepts_good_and_rejects_bad_audio(self):
        good = _make_speech_wav_bytes(3.0)
        res = core.validate_wav_audio(good, text="This is a normal ten word test sentence for speech.")
        self.assertTrue(res["ok"], res)
        self.assertGreater(res["rms"], 0.005)
        self.assertGreater(res["active_ratio"], 0.10)

        silent = _make_silent_wav_bytes(3.0)
        bad_silent = core.validate_wav_audio(silent, text="Some spoken words here.")
        self.assertFalse(bad_silent["ok"])
        self.assertIn("rms", bad_silent["reason"])

        corrupt = core.validate_wav_audio(b"not a wav file")
        self.assertFalse(corrupt["ok"])

        too_short = _make_speech_wav_bytes(0.15)
        bad_short = core.validate_wav_audio(too_short, text="Too short audio clip.")
        self.assertFalse(bad_short["ok"])

    def test_constraint5_length_interleaving_flattens_window_load(self):
        lengths = [20 + i * 10 for i in range(40)]  # 20..410
        scheduled = core.interleave_by_length(lengths, key=lambda x: x, num_buckets=4)
        self.assertEqual(sorted(scheduled), sorted(lengths))
        # Compare max sliding-window sum (window=8) vs naive sorted input
        naive_max = max(sum(lengths[i : i + 8]) for i in range(len(lengths) - 7))
        sched_max = max(sum(scheduled[i : i + 8]) for i in range(len(scheduled) - 7))
        self.assertLess(sched_max, naive_max * 0.70)

    def test_text_cleaning_strips_fish_tags_and_preserves_english_naturalness(self):
        seg = {
            "id": "seg-001",
            "display_text": "In 2026, **NVDA** led a B2B boom using GPT-4o — truly remarkable.",
            "tts_text": "[analytical, confident] In 2026, **NVDA** led a BtoB boom using GPT-four o — truly remarkable.",
            "tts_replacements": [
                {"original": "B2B", "spoken": "BtoB", "kind": "spoken_link"},
                {"original": "NVDA", "spoken": "Nvidia", "kind": "pronunciation"},
            ],
        }
        cleaned = core.clean_text_for_qwen_tts(seg, language="en")
        self.assertNotIn("[analytical", cleaned)
        self.assertNotIn("BtoB", cleaned)
        self.assertIn("B2B", cleaned)
        self.assertIn("Nvidia", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertIn("GPT-4o", cleaned)


class VoiceBankAndEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.mock_server = _MockOmniServer()
        self.base_url = self.mock_server.start()

    def tearDown(self):
        self.mock_server.stop()

    def test_voice_bank_normalization_save_discover_register_and_voicedesign(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            voices_dir = root / "voices"
            raw_stereo = root / "raw_44k.wav"
            raw_stereo.write_bytes(_make_speech_wav_bytes(8.5, sr=44100, amplitude=0.12, channels=2))

            ref_text = "When everyone stares at the headline revenue number, they usually miss the real story buried in capital expenditure."
            meta = core.save_voice_to_bank(
                voices_dir,
                "us_stocks_analyst",
                raw_stereo,
                ref_text,
                channel_name="US Stocks",
                source_type="owner_dry_recording",
                normalize=True,
            )
            self.assertEqual(meta["sample_rate"], 24000)
            self.assertTrue((voices_dir / "us_stocks_analyst.wav").is_file())
            self.assertTrue((voices_dir / "us_stocks_analyst.txt").is_file())
            self.assertTrue((voices_dir / "voice_bank.json").is_file())

            # VoiceDesign gacha takes
            takes = core.generate_voicedesign_candidates(
                instructions="Warm British male documentary narrator",
                ref_text=ref_text,
                num_candidates=3,
                base_url=self.base_url,
                out_dir=root / "vd_takes",
                concurrency=2,
            )
            self.assertEqual(len(takes), 3)
            self.assertTrue(all(t["ok"] for t in takes))
            core.save_voice_to_bank(
                voices_dir,
                "one_book_a_day",
                takes[0]["wav_path"],
                ref_text,
                channel_name="Daily Books",
                source_type="qwen3_tts_voice_design",
                normalize=False,
            )

            discovered, issues = core.discover_voice_bank(voices_dir, validate_audio=True)
            self.assertEqual(issues, [])
            self.assertEqual(sorted(discovered.keys()), ["one_book_a_day", "us_stocks_analyst"])

            log_file = root / "server.log"
            log_file.write_text(
                "Auto-set ref_audio for uploaded voice: us_stocks_analyst (icl=True)\n"
                "Auto-set ref_audio for uploaded voice: one_book_a_day (icl=True)\n",
                encoding="utf-8",
            )
            regs = core.register_voices_with_server(
                discovered, base_url=self.base_url, server_log_path=log_file
            )
            self.assertEqual(len(regs), 2)
            self.assertTrue(all(r["icl_verified_in_log"] for r in regs))
            self.assertEqual(self.mock_server.registered_voices["us_stocks_analyst"]["consent"], "owner_self_authorized")
            self.assertTrue(self.mock_server.registered_voices["us_stocks_analyst"]["has_wav"])

    def test_long_reference_voice_bank_accepts_90_and_120_seconds(self):
        self.assertEqual(core.REF_MAX_DURATION_SEC, 120.0)
        with tempfile.TemporaryDirectory() as td:
            voices_dir = Path(td) / "voices"
            for duration in (90, 120):
                voice_id = f"long_ref_{duration}"
                meta = core.save_voice_to_bank(
                    voices_dir,
                    voice_id,
                    _make_speech_wav_bytes(duration),
                    "Synthetic reference transcript for offline duration test.",
                    normalize=False,
                )
                self.assertAlmostEqual(meta["duration"], duration, places=3)
            discovered, issues = core.discover_voice_bank(voices_dir, validate_audio=True)
            self.assertEqual(issues, [])
            self.assertEqual(set(discovered), {"long_ref_90", "long_ref_120"})
            over_limit = core.validate_wav_audio(
                _make_speech_wav_bytes(121),
                min_duration=core.REF_MIN_DURATION_SEC,
                max_duration=core.REF_MAX_DURATION_SEC,
            )
            self.assertFalse(over_limit["ok"])
            self.assertIn("max", over_limit["reason"])

    def test_end_to_end_multi_channel_batch_preemption_retry_resume_and_finance_video_studio_import(self):
        from extract_input_zip import extract as extract_zip
        from pipeline.contract import load_input
        from pipeline.stages import import_precomputed_tts

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            voices_dir = root / "voices"
            input_dir = root / "input_zips"
            output_dir = root / "output_zips"
            work_dir = root / "work"

            # Populate 2 channel voices
            for vid in ("finance_ch", "tech_ch"):
                wav_bytes = _make_speech_wav_bytes(9.0, sr=24000)
                core.save_voice_to_bank(
                    voices_dir,
                    vid,
                    wav_bytes,
                    f"This is the ten second English reference master recording for {vid}.",
                    channel_name=vid,
                    normalize=False,
                )

            discovered, issues = core.discover_voice_bank(voices_dir, validate_audio=True)
            self.assertEqual(issues, [])
            core.register_voices_with_server(discovered, base_url=self.base_url)

            # Create 3 ZIPs across 2 channels:
            # 1) Full Style 3 ZIP in finance_ch/ with fish_pronunciation.json + Fish tags + B2B + GPT-4
            z1 = input_dir / "finance_ch" / "ep01_capex.zip"
            _make_style3_zip(
                z1,
                title="Semiconductor Capex Surge",
                slides=[
                    "[analytical, confident] In 2026, NVDA and TSMC drove a B2B surge with GPT-4 chips.",
                    "[measured] PREEMPT_ONCE Liquidity tightened across global bond markets in Q3.",
                    "[calm] SILENT_ONCE Long term compounders still expanded free cash flow margins.",
                ],
                pronunciations={"slides": {"1": [{"original": "NVDA", "spoken": "Nvidia", "kind": "pronunciation"}]}},
                include_media=True,
            )
            # 2) Full Style 3 ZIP in tech_ch/ with one slide that will fail permanently on run 1 (tests resume!)
            z2 = input_dir / "tech_ch" / "ep02_cooling.zip"
            _make_style3_zip(
                z2,
                title="Liquid Cooling Revolution",
                slides=[
                    "[clear] Modern server racks draw over one hundred kilowatts of continuous power.",
                    "[serious] FAIL_RUN1_ONLY Immersion tanks replace noisy fans with dielectric fluid.",
                ],
                include_media=True,
            )
            # 3) Narration-only nested ZIP in tech_ch/ (FishAudioZIPStudio narration-only compatibility)
            z3 = input_dir / "tech_ch" / "ep03_narration_only.zip"
            _make_style3_zip(
                z3,
                title="Nested Narration Only",
                slides=["[warm] Single slide narration inside a wrapper folder."],
                include_media=False,
                wrapper="nested_episode",
            )

            z1_before = z1.read_bytes()

            # Inject: 1 transient HTTP 500 preemption, 1 transient silent WAV QA failure, 1 permanent failure on run 1
            self.mock_server.injected_preemptions["PREEMPT_ONCE"] = 1
            self.mock_server.injected_silent["SILENT_ONCE"] = 1
            self.mock_server.permanent_fail_substrings.add("FAIL_RUN1_ONLY")

            plans1 = core.plan_batch_jobs(
                sources=[input_dir],
                output_dir=output_dir,
                work_dir=work_dir,
                registered_voices=discovered,
                language="en",
                voice_routing="auto",
            )
            summary1 = core.run_batch_production(
                plans1,
                work_dir=work_dir,
                base_url=self.base_url,
                concurrency=4,
                max_retries=2,
                cleanup_work_mp3=True,
            )

            # Run 1 assertions: z1 & z3 packed, z2 partial_failed with failed_segments.json written
            self.assertEqual(summary1["stats"]["packed_zips"], 2)
            self.assertEqual(summary1["stats"]["failed_zips"], 1)
            self.assertEqual(summary1["stats"]["preemptions"], 1)
            self.assertEqual(summary1["stats"]["qa_failures"], 1)
            self.assertTrue((output_dir / "finance_ch" / "ep01_capex.zip").is_file())
            self.assertTrue((output_dir / "tech_ch" / "ep03_narration_only.zip").is_file())
            self.assertFalse((output_dir / "tech_ch" / "ep02_cooling.zip").exists())
            self.assertTrue((work_dir / "failed_segments.json").is_file())
            self.assertEqual(z1.read_bytes(), z1_before)  # Input ZIP never modified

            # Verify no Fish tags or instructions leaked to Qwen3-TTS Base
            for call in self.mock_server.speech_calls:
                self.assertEqual(call["task_type"], "Base")
                self.assertIs(call["stream"], False)
                self.assertNotIn("instructions", call)
                self.assertNotIn("[analytical", call["input"])
                self.assertNotIn("[measured", call["input"])

            # Verify output ZIP #1 and #3 against full FishAudioZIPStudio + FinanceVideoStudio contracts!
            v1 = core.verify_output_zip_contract(output_dir / "finance_ch" / "ep01_capex.zip")
            self.assertTrue(v1["ok"])
            self.assertTrue(v1["style3_import_validated"])
            self.assertEqual(v1["segments"], 3)

            v3 = core.verify_output_zip_contract(output_dir / "tech_ch" / "ep03_narration_only.zip")
            self.assertTrue(v3["ok"])
            self.assertEqual(v3["prefix"], "nested_episode/tts")
            self.assertEqual(v3["segments"], 1)

            # Verify REAL downstream FinanceVideoStudio Stage 4 (import_precomputed_tts) + Stage 5 (process_voice.py)!
            with tempfile.TemporaryDirectory() as stage_td:
                stage_root = Path(stage_td)
                extracted = extract_zip(output_dir / "finance_ch" / "ep01_capex.zip", stage_root)
                job_dir = stage_root / "job"
                inputs = load_input(extracted, ROOT, job_dir, visual_theme="style3")
                imported = import_precomputed_tts({"job": job_dir, "input": inputs})
                self.assertIsNotNone(imported)
                rendered_manifest = job_dir / "tts" / "rendered_segments.json"
                self.assertTrue(rendered_manifest.is_file())

                out_m4a = job_dir / "voice_final.m4a"
                out_timing = job_dir / "timing.json"
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "scripts" / "process_voice.py"),
                        str(rendered_manifest),
                        "--out-audio",
                        str(out_m4a),
                        "--out-timing",
                        str(out_timing),
                        "--workers",
                        "2",
                    ],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertTrue(out_m4a.is_file())
                timing = json.loads(out_timing.read_text(encoding="utf-8"))
                self.assertEqual(len(timing["segments"]), 3)
                self.assertGreater(timing["final_duration"], 3.0)

            # Run 2: Clear injected failure and resume! ONLY the 1 failed slide of z2 should call /v1/audio/speech!
            self.mock_server.permanent_fail_substrings.clear()
            calls_before_resume = len(self.mock_server.speech_calls)

            plans2 = core.plan_batch_jobs(
                sources=[input_dir],
                output_dir=output_dir,
                work_dir=work_dir,
                registered_voices=discovered,
                language="en",
                voice_routing="auto",
            )
            self.assertEqual(sum(1 for p in plans2 if p.status == "skipped_complete"), 2)
            z2_plan = next(p for p in plans2 if p.status == "pending")
            self.assertEqual(sum(1 for t in z2_plan.tasks if t.status == "cached"), 1)
            self.assertEqual(sum(1 for t in z2_plan.tasks if t.status == "pending"), 1)

            summary2 = core.run_batch_production(
                plans2,
                work_dir=work_dir,
                base_url=self.base_url,
                concurrency=4,
                max_retries=2,
            )
            self.assertEqual(summary2["stats"]["packed_zips"], 1)
            self.assertEqual(summary2["stats"]["failed_zips"], 0)
            self.assertEqual(len(self.mock_server.speech_calls) - calls_before_resume, 1)
            self.assertFalse((work_dir / "failed_segments.json").exists())

            v2 = core.verify_output_zip_contract(output_dir / "tech_ch" / "ep02_cooling.zip")
            self.assertTrue(v2["ok"])
            self.assertTrue(v2["style3_import_validated"])

            # Run 3: All complete -> 0 API requests!
            calls_before_run3 = len(self.mock_server.speech_calls)
            plans3 = core.plan_batch_jobs(
                sources=[input_dir],
                output_dir=output_dir,
                work_dir=work_dir,
                registered_voices=discovered,
                language="en",
                voice_routing="auto",
            )
            self.assertTrue(all(p.status == "skipped_complete" for p in plans3))
            core.run_batch_production(plans3, work_dir=work_dir, base_url=self.base_url, concurrency=4)
            self.assertEqual(len(self.mock_server.speech_calls), calls_before_run3)


class NotebookIntegrityTests(unittest.TestCase):
    def test_both_notebooks_are_valid_nbformat_and_valid_python(self):
        for name in ("ColabTTSZIPStudio.ipynb", "VoiceBankStudio.ipynb"):
            nb_path = ROOT / "colab" / name
            self.assertTrue(nb_path.is_file(), f"Missing {nb_path}")
            nb = json.loads(nb_path.read_text(encoding="utf-8"))
            self.assertEqual(nb["nbformat"], 4)
            self.assertGreaterEqual(len(nb["cells"]), 8)
            for idx, cell in enumerate(nb["cells"]):
                if cell["cell_type"] == "code":
                    src = "".join(cell["source"])
                    ast.parse(src, filename=f"{name}:cell[{idx}]")

        studio_text = (ROOT / "colab" / "ColabTTSZIPStudio.ipynb").read_text(encoding="utf-8")
        self.assertIn("Qwen/Qwen3-TTS-12Hz-1.7B-Base", studio_text)
        self.assertIn("vllm==0.34.0", studio_text)
        self.assertIn("vllm-omni==0.34.0", studio_text)
        self.assertIn("GPU_MEMORY_UTILIZATION = 0.72", studio_text)
        self.assertIn("CONCURRENCY = 92", studio_text)
        self.assertIn("kill_vllm_gpu_processes", studio_text)

        vb_text = (ROOT / "colab" / "VoiceBankStudio.ipynb").read_text(encoding="utf-8")
        self.assertIn("Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", vb_text)
        self.assertIn("normalize_reference_audio", vb_text)
        self.assertIn("generate_voicedesign_candidates", vb_text)
        self.assertIn("save_voice_to_bank", vb_text)
        self.assertEqual(len(core.VOICE_DESIGN_PRESETS), 19)


if __name__ == "__main__":
    unittest.main()
