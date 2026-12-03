"""Regression tests for audit fixes and 100% compatibility with existing pre-voiced Fish ZIPs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "scripts"), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from PIL import Image

import fish_tts
from pipeline.contract import load_input
from pipeline.io import Blocked, digest, read_json, write_json
from pipeline.math_hybrid import _has_animated_active_item
from pipeline.stages import import_precomputed_tts
import run_pipeline
from studio.engine import Engine, _prune_stale_runtimes
from studio.output import check_output_root, retain_mp4, safe_title
from studio.task_queue import TaskQueue
from studio.validate_zip import validate as validate_zip
import tts_normalization


def _make_mp3(path: Path, seconds: float = 0.6) -> float:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-c:a", "libmp3lame", "-b:a", "64k", str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return fish_tts.ffprobe_duration(path)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
class LegacyPrevoicedFishZipCompatTests(unittest.TestCase):
    def test_pre_fix_fish_audio_zip_imports_without_revoicing(self):
        """A ZIP voiced before our TTS/manifest fixes (H2O->HtoO, 3D->三天, GPT-4o, --- and **Slide**)
        must validate and import cleanly without any Fish API request or Fish credentials."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            zip_path = root / "55_legacy_Style3.zip"
            narration_text = (
                "\ufeff皮埃尔·居里与化学发现\n\n"
                "**Slide 1｜实验发现**\n"
                "我们测试了H2O和CO2e，还对比了GPT-4o与3D打印模型。\n"
                "---\n"
                "**Slide 2｜资金规模**\n"
                "项目预算在400万-500万美元之间，覆盖B2B合作。\n"
            )
            raw_narration = narration_text.encode("utf-8")
            narration_sha = hashlib.sha256(raw_narration).hexdigest()

            # Simulate an OLD FishAudioZIPStudio bundle built BEFORE our fixes:
            # 1) Old validate_manifest/slideshow_fish declared H2O->HtoO and CO2e->COtoe as spoken_link.
            # 2) Old tts_normalization used legacy_compat=True (GPT负四 o, 三天, 400万负500万).
            seg1_display = "我们测试了H2O和CO2e，还对比了GPT-4o与3D打印模型。"
            seg1_legacy_manifest_tts = "我们测试了HtoO和COtoe，还对比了GPT-4o与3D打印模型。"
            seg1_legacy_reps = [
                {"original": "H2O", "spoken": "HtoO", "kind": "spoken_link"},
                {"original": "CO2e", "spoken": "COtoe", "kind": "spoken_link"},
            ]
            seg2_display = "项目预算在400万-500万美元之间，覆盖B2B合作。"
            seg2_legacy_manifest_tts = "项目预算在400万-500万美元之间，覆盖BtoB合作。"
            seg2_legacy_reps = [
                {"original": "B2B", "spoken": "BtoB", "kind": "spoken_link"},
            ]
            legacy_manifest = {
                "schema_version": 3,
                "source_sha256": narration_sha,
                "closing_appended": False,
                "mode": "slideshow",
                "language": "zh",
                "source_body_text": f"{seg1_display}\n\n{seg2_display}",
                "segments": [
                    {
                        "id": "seg-001",
                        "scene_id": "scene-001",
                        "display_text": seg1_display,
                        "tts_text": seg1_legacy_manifest_tts,
                        "tts_replacements": seg1_legacy_reps,
                    },
                    {
                        "id": "seg-002",
                        "scene_id": "scene-002",
                        "display_text": seg2_display,
                        "tts_text": seg2_legacy_manifest_tts,
                        "tts_replacements": seg2_legacy_reps,
                    },
                ],
            }
            manifest_bytes = json.dumps(legacy_manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            manifest_validation = {
                "ok": True,
                "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            }

            audio_dir = root / "gen"
            audio_dir.mkdir()
            rendered_segments = []
            audio_blobs = {}
            for idx, seg in enumerate(legacy_manifest["segments"], 1):
                mp3 = audio_dir / f"{idx:03d}-{seg['id']}.mp3"
                dur = _make_mp3(mp3, 0.55)
                mp3_bytes = mp3.read_bytes()
                audio_sha = hashlib.sha256(mp3_bytes).hexdigest()
                legacy_tts_text = fish_tts.final_fish_text(
                    seg["tts_text"], seg["display_text"], language="zh", legacy_compat=True
                )
                receipt = {
                    "identity": hashlib.sha256(f"legacy-{idx}".encode()).hexdigest(),
                    "sha256": audio_sha,
                    "duration": dur,
                }
                audio_blobs[f"tts/{mp3.name}"] = mp3_bytes
                audio_blobs[f"tts/{mp3.with_suffix('.receipt.json').name}"] = json.dumps(receipt).encode("utf-8")
                rendered_segments.append(
                    {
                        **seg,
                        "tts_text": legacy_tts_text,
                        "file": f"tts/{mp3.name}",
                        "raw_duration": dur,
                    }
                )

            rendered_doc = {
                **{k: v for k, v in legacy_manifest.items() if k != "segments"},
                "model": "s2.1-pro-free",
                "segments": rendered_segments,
            }

            slide1 = root / "slide1.png"
            slide2 = root / "slide2.png"
            Image.new("RGB", (1920, 1080), (40, 60, 80)).save(slide1)
            Image.new("RGB", (1920, 1080), (80, 60, 40)).save(slide2)

            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("__MACOSX/._narration.txt", b"junk")
                archive.writestr("narration.txt", raw_narration)
                archive.write(slide1, "slide1.png")
                archive.write(slide2, "slide2.png")
                archive.writestr(
                    "Metadata.JSON",
                    json.dumps({"long": {"title": "皮埃尔·居里与化学发现", "description": "离线测试"}}, ensure_ascii=False),
                )
                archive.writestr("tts/manifest.json", manifest_bytes)
                archive.writestr("tts/manifest-validation.json", json.dumps(manifest_validation))
                archive.writestr("tts/rendered_segments.json", json.dumps(rendered_doc, ensure_ascii=False))
                for arcname, blob in audio_blobs.items():
                    archive.writestr(arcname, blob)

            # 1) Offline validate_zip succeeds and flags precomputed_tts=True!
            report = validate_zip(zip_path, ROOT, visual_theme="style3")
            self.assertTrue(report["ok"])
            self.assertTrue(report["precomputed_tts"])
            self.assertEqual(report["scenes"], 2)

            # 2) Real load_input + import_precomputed_tts succeeds with zero Fish calls!
            job_dir = root / "job"
            job_dir.mkdir()
            inputs = load_input(Path(report["input_dir"]), ROOT, job_dir, visual_theme="style3")
            imported = import_precomputed_tts({"job": job_dir, "input": inputs})
            self.assertIsNotNone(imported)
            rendered_local = read_json(job_dir / "tts" / "rendered_segments.json")
            self.assertEqual(rendered_local["model"], "s2.1-pro-free")
            self.assertEqual(len(rendered_local["segments"]), 2)
            self.assertTrue(all(Path(s["file"]).is_file() for s in rendered_local["segments"]))


class TtsNormalizationAuditTests(unittest.TestCase):
    def test_model_identifiers_dimensions_chemicals_and_chinese_ranges(self):
        norm = tts_normalization.normalize_mixed_tts_text
        self.assertNotIn("负", norm("我们测试了GPT-4o、Qwen-72B和Llama-3.1-8B。"))
        self.assertIn("four", norm("GPT-4o"))
        self.assertIn("seventy-two B", norm("Qwen-72B"))
        self.assertNotIn("天", norm("2D与3D打印技术"))
        self.assertIn("七天", norm("最近7d的涨幅"))
        self.assertNotIn("HtoO", norm("H2O与CO2e排放和Fe2O3氧化铁"))
        self.assertIn("BtoB", norm("B2B业务增长"))
        self.assertEqual(norm("融资400万-500万美元"), "融资四百万到五百万美元")
        self.assertEqual(norm("市值100亿-200亿元"), "市值一百亿到二百亿元")

    def test_legacy_compat_preserves_historical_outputs(self):
        old_3d = tts_normalization.normalize_mixed_tts_text("3D模型", legacy_compat=True)
        self.assertIn("三天", old_3d)
        old_h2o = tts_normalization.normalize_mixed_tts_text("H2O分子", legacy_compat=True)
        self.assertIn("HtoO", old_h2o)


class OutputAndQueueFixesTests(unittest.TestCase):
    def test_custom_output_dir_and_bounded_outer_folder_with_bom(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out_base = root / "custom-mp4-out"
            job = root / "job"
            job.mkdir()
            video = job / "final.mp4"
            video.write_bytes(b"fake-verified-mp4")
            sha = digest(video)
            write_json(job / "audio-validation.json", {"ok": True, "sha256": sha})
            long_title = "这是一个非常非常长的中文视频标题用于测试Windows路径长度保护机制防止超过260字符上限" * 2
            narration = root / "narration.txt"
            narration.write_text("\ufeff" + long_title + "\nSlide 1\n正文", encoding="utf-8")

            checked = check_output_root(base_override=str(out_base))
            self.assertEqual(checked, out_base)
            with patch.dict(os.environ, {"FINANCE_OUTPUT_DIR": str(out_base)}):
                saved = retain_mp4({"root": root, "job": job, "run_id": "run-001", "input": {"narration": str(narration)}}, sha)
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.name, safe_title(long_title) + ".mp4")
            self.assertLessEqual(len(saved.parents[1].name), 48)

    def test_stage4_audio_preserved_when_stage5_fails_and_deterministic_error_not_retried(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            z = root / "a.zip"
            z.write_bytes(b"zip")
            q = TaskQueue(root)
            q.add([z])

            # 1) Deterministic PRECOMPUTED_TTS_INVALID must NOT trigger a retry.
            calls = []

            class DeterministicFailEngine:
                def __init__(self, jobs_dir):
                    self.jobs = jobs_dir
                    self.jobs.mkdir(parents=True, exist_ok=True)
                    self._abort = threading.Event()

                def save(self, p, c):
                    write_json(p, c)

                def spawn(self, emit):
                    class Worker:
                        def run(self_w, resume, on_render_confirmed=None):
                            calls.append(resume)
                            cfg = read_json(resume)
                            cfg["runtime"] = str(root)
                            cfg["result"] = {"status": "blocked", "reason": "PRECOMPUTED_TTS_INVALID"}
                            write_json(resume, cfg)
                            raise ValueError("PRECOMPUTED_TTS_INVALID")
                    return Worker()

                def release_worker(self, w):
                    pass

            q.run_all(DeterministicFailEngine(root / "tasks"), {}, lambda *a: None, threading.Event())
            self.assertEqual(len(calls), 1)
            self.assertEqual(q.tasks[0]["status"], "failed")

            # 2) Stage 5 failure after Stage 4 completed MUST preserve Stage 4 (resume_only=True).
            q2 = TaskQueue(root / "q2")
            q2.add([z])
            seen_states = []

            class Stage5TransientEngine:
                def __init__(self, jobs_dir):
                    self.jobs = jobs_dir
                    self.jobs.mkdir(parents=True, exist_ok=True)
                    self._abort = threading.Event()

                def save(self, p, c):
                    write_json(p, c)

                def spawn(self, emit):
                    class Worker:
                        def run(self_w, resume, on_render_confirmed=None):
                            cfg = read_json(resume)
                            cfg["runtime"] = str(root / "q2")
                            state_path = Path(
                                cfg.get("state")
                                or (root / "q2" / "work/jobs" / cfg["run_id"] / "pipeline_state.json")
                            )
                            cfg["state"] = str(state_path)
                            if not seen_states:
                                write_json(
                                    state_path,
                                    {"stages": {"4": {"status": "completed"}, "5": {"status": "failed"}}},
                                )
                                cfg["result"] = {"status": "blocked", "reason": "FFMPEG_TRANSIENT"}
                                write_json(resume, cfg)
                                seen_states.append(state_path.exists())
                                raise ValueError("stage 5 transient error")
                            # On retry, the Stage 4 state file MUST still exist (not wiped!)
                            seen_states.append(state_path.exists())
                            return {"status": "completed", "video_url": "https://example.invalid/ok"}
                    return Worker()

                def release_worker(self, w):
                    pass

            q2.run_all(Stage5TransientEngine(root / "q2" / "tasks"), {}, lambda *a: None, threading.Event())
            self.assertEqual(seen_states, [True, True])
            self.assertEqual(q2.tasks[0]["status"], "completed")

    def test_stale_runtime_and_incoming_pruning(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            rt_old = root / "runtime" / "oldcommit"
            rt_used = root / "runtime" / "usedcommit"
            rt_curr = root / "runtime" / "currcommit"
            for d in (rt_old, rt_used, rt_curr):
                d.mkdir(parents=True)
                (d / "marker.txt").write_text("x")
            tasks = root / "tasks"
            tasks.mkdir()
            write_json(tasks / "t1.json", {"runtime": str(rt_used)})
            _prune_stale_runtimes(root, rt_curr)
            self.assertFalse(rt_old.exists())
            self.assertTrue(rt_used.exists())
            self.assertTrue(rt_curr.exists())

            # Test incoming pruning: completed job's unreferenced incoming is pruned,
            # while another active job's incoming is preserved.
            inc_old = root / "work/incoming/oldhash"
            inc_live = root / "work/incoming/livehash"
            inc_old.mkdir(parents=True)
            inc_live.mkdir(parents=True)
            done_job = root / "work/jobs/done-job"
            done_job.mkdir(parents=True)
            write_json(
                root / "work/jobs/active/pipeline_state.json",
                {"completed": False, "inputs": {"narration": str(inc_live / "narration.txt")}},
            )
            run_pipeline._prune_unused_incoming(done_job, {"inputs": {"narration": str(inc_old / "narration.txt")}})
            self.assertFalse(inc_old.exists())
            self.assertTrue(inc_live.exists())

    def test_math_hybrid_skips_fade_on_page_entry_and_svg_only_beats(self):
        page_entry_state = {
            "pageEntry": True,
            "activeIds": ["it1"],
            "left": [{"id": "it1", "kind": "equation", "latex": "x=1"}],
            "right": [],
        }
        self.assertFalse(_has_animated_active_item(page_entry_state))

        svg_only_state = {
            "pageEntry": False,
            "activeIds": ["svg1"],
            "left": [],
            "right": [{"id": "svg1", "kind": "svg", "svg": "<svg/>"}],
        }
        self.assertFalse(_has_animated_active_item(svg_only_state))

        text_step_state = {
            "pageEntry": False,
            "activeIds": ["it2"],
            "left": [{"id": "it2", "kind": "equation", "latex": "y=2"}],
            "right": [],
        }
        self.assertTrue(_has_animated_active_item(text_step_state))

    def test_engine_requires_fish_only_when_no_precomputed_tts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            vault = Mock()
            vault.get.return_value = '{"token":"t"}'
            engine = Engine(root, Mock(vault=vault), lambda *a: None)
            cfg = {
                "runtime": str(root),
                "zip": str(root / "in.zip"),
                "gpu": "CPU Only",
                "concurrency": 1,
                "visual_theme": "style3",
                "fish": None,
                "voice": {"reference": ""},
                "channel": {"secret": "yt", "channel_id": "UCtest"},
            }
            with (
                patch("studio.engine.inspect_bundle"),
                patch("studio.output.check_output_root"),
                patch("studio.accounts.verify_channel"),
                patch.object(engine, "validate", side_effect=lambda *a: (setattr(engine, "last_validation", {"precomputed_tts": False}), str(root))[1]),
            ):
                with self.assertRaisesRegex(ValueError, "不含预生成 Fish 配音"):
                    engine.run(config=dict(cfg))


if __name__ == "__main__":
    unittest.main()
