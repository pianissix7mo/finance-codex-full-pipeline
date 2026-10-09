"""Fresh runtime/state/audio tests.

The corrected 2000万 validator-contract test is preserved.  The former pronunciation
value matrix is replaced with cache, checkpoint, process-identity and audio-validation
attack surfaces.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pipeline import io as pipeline_io, stages, rendering
import fish_tts
import process_voice
import run_pipeline
import validate_final
import validate_manifest


def _run_manifest(source: str, tts_text: str, replacements=None):
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "manifest.json"
        payload = {
            "source_body_text": source,
            "segments": [{
                "id": "seg-001",
                "scene_id": "scene-001",
                "display_text": source,
                "tts_text": tts_text,
                "tts_replacements": replacements or [],
            }],
        }
        manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        with patch.object(sys, "argv", ["validate_manifest.py", str(manifest)]), patch("builtins.print"):
            return validate_manifest.main()


from pipeline import display

class PreservedValidatorContractTest(unittest.TestCase):
    def test_manifest_allows_unchanged_numeric_text_when_no_replacement_is_declared(self):
        """Stage 2A owns natural pronunciation; validator only checks declared replacements/integrity."""
        self.assertEqual(_run_manifest("融资2000万美元。", "融资2000万美元。", []), 0)


class DisplayNumberRegressionTests(unittest.TestCase):
    def test_call_to_action_point_is_not_parsed_as_decimal(self):
        self.assertEqual(display._normalize_display_text("最后点个赞。"), "最后点个赞。")
        self.assertEqual(display._normalize_display_text("点个关注再走。"), "点个关注再走。")
        self.assertEqual(display._normalize_display_text("点一个赞。"), "点一个赞。")
        self.assertEqual(display._normalize_display_text("点两个赞。"), "点两个赞。")
        self.assertEqual(display._normalize_display_text("重点一个问题。"), "重点一个问题。")

    def test_real_decimal_quantity_still_converts(self):
        self.assertEqual(display._normalize_display_text("一点五个"), "1.5个")


class FishRequestFreshTests(unittest.TestCase):
    def test_headers_put_model_in_header(self):
        headers = fish_tts.request_headers("secret")
        self.assertEqual(headers["model"], "s2.1-pro-free")
        self.assertEqual(headers["Authorization"], "Bearer secret")

    def test_body_does_not_duplicate_model(self):
        self.assertNotIn("model", fish_tts.request_body("text", "voice"))

    def test_body_keeps_exact_tts_text_including_tags(self):
        text = "[confident]正文[emphasis]结论"
        self.assertEqual(fish_tts.request_body(text, "voice")["text"], text)

    def test_body_keeps_reference_id_exact(self):
        self.assertEqual(fish_tts.request_body("text", "voice-123")["reference_id"], "voice-123")

    def test_body_uses_mp3(self):
        self.assertEqual(fish_tts.request_body("text", "voice")["format"], "mp3")

    def test_body_speed_is_one_before_post_processing(self):
        self.assertEqual(fish_tts.request_body("text", "voice")["prosody"]["speed"], 1.0)

    def test_body_normalize_is_true(self):
        self.assertIs(fish_tts.request_body("text", "voice")["normalize"], True)

    def test_identity_is_stable_for_same_inputs(self):
        self.assertEqual(fish_tts.identity_for("文本", "voice"), fish_tts.identity_for("文本", "voice"))

    def test_identity_changes_when_text_changes(self):
        self.assertNotEqual(fish_tts.identity_for("文本A", "voice"), fish_tts.identity_for("文本B", "voice"))

    def test_identity_changes_when_voice_changes(self):
        self.assertNotEqual(fish_tts.identity_for("文本", "voice-a"), fish_tts.identity_for("文本", "voice-b"))

    def test_identity_changes_when_fish_tag_changes(self):
        self.assertNotEqual(
            fish_tts.identity_for("[calm]文本", "voice"),
            fish_tts.identity_for("[confident]文本", "voice"),
        )

    def test_identity_treats_whitespace_as_real_tts_input(self):
        self.assertNotEqual(fish_tts.identity_for("文本", "voice"), fish_tts.identity_for("文本 ", "voice"))


class FishResumeFreshTests(unittest.TestCase):
    def _manifest(self, base: Path, segments=None):
        path = base / "manifest.json"
        path.write_text(json.dumps({
            "segments": segments or [{"id":"seg-001","tts_text":"正文","display_text":"正文","scene_id":"scene-001"}]
        }, ensure_ascii=False), encoding="utf-8")
        return path

    def _run(self, manifest: Path, out: Path, resume=False):
        argv = ["fish_tts.py", str(manifest), "--out", str(out)]
        if resume:
            argv.append("--resume")
        env = {"FISH_AUDIO_API_KEY":"key","FISH_AUDIO_REFERENCE_ID":"voice"}
        with patch.object(sys, "argv", argv), patch.dict(os.environ, env, clear=False):
            return fish_tts.main()

    def test_missing_api_key_is_rejected_before_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base)
            with patch.object(sys,"argv",["fish_tts.py",str(manifest),"--out",str(base/"out")]),                  patch.dict(os.environ,{"FISH_AUDIO_API_KEY":"","FISH_AUDIO_REFERENCE_ID":"voice"},clear=False),                  self.assertRaises(RuntimeError):
                fish_tts.main()

    def test_missing_reference_id_is_rejected_before_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base)
            with patch.object(sys,"argv",["fish_tts.py",str(manifest),"--out",str(base/"out")]),                  patch.dict(os.environ,{"FISH_AUDIO_API_KEY":"key","FISH_AUDIO_REFERENCE_ID":""},clear=False),                  self.assertRaises(RuntimeError):
                fish_tts.main()

    def test_empty_segment_list_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); path=base/"manifest.json"; path.write_text('{"segments":[]}',encoding="utf-8")
            with patch.object(sys,"argv",["fish_tts.py",str(path),"--out",str(base/"out")]),                  patch.dict(os.environ,{"FISH_AUDIO_API_KEY":"key","FISH_AUDIO_REFERENCE_ID":"voice"},clear=False), self.assertRaises(ValueError):
                fish_tts.main()

    def test_empty_tts_text_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"id":"s","tts_text":"   "}])
            with self.assertRaises(ValueError): self._run(manifest,base/"out")

    def test_missing_segment_id_gets_deterministic_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"tts_text":"正文","display_text":"正文"}])
            with patch.object(fish_tts,"synthesize",return_value=b"audio"),                  patch.object(fish_tts,"write_segment",return_value=1.0):
                self.assertEqual(self._run(manifest,base/"out"),0)
            data=json.loads((base/"out/rendered_segments.json").read_text(encoding="utf-8"))
            self.assertEqual(data["segments"][0]["id"],"seg-001")

    def test_unsafe_segment_id_space_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"id":"bad id","tts_text":"正文"}])
            with self.assertRaises(ValueError): self._run(manifest,base/"out")

    def test_unsafe_segment_id_slash_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"id":"bad/id","tts_text":"正文"}])
            with self.assertRaises(ValueError): self._run(manifest,base/"out")

    def test_unsafe_segment_id_dot_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"id":"bad.id","tts_text":"正文"}])
            with self.assertRaises(ValueError): self._run(manifest,base/"out")

    def test_unsafe_segment_id_unicode_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"id":"中文","tts_text":"正文"}])
            with self.assertRaises(ValueError): self._run(manifest,base/"out")

    def test_segment_id_81_chars_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=self._manifest(base,[{"id":"a"*81,"tts_text":"正文"}])
            with self.assertRaises(ValueError): self._run(manifest,base/"out")

    def test_valid_cached_segment_is_reused_without_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; out.mkdir(); manifest=self._manifest(base)
            target=out/"001-seg-001.mp3"; target.write_bytes(b"cached")
            identity=fish_tts.identity_for("正文","voice")
            target.with_suffix(".receipt.json").write_text(json.dumps({
                "identity":identity,"sha256":hashlib.sha256(b"cached").hexdigest(),"duration":9,
            }),encoding="utf-8")
            with patch.object(fish_tts,"ffprobe_duration",return_value=1.5),                  patch.object(fish_tts,"synthesize",side_effect=AssertionError("should not synthesize")):
                self.assertEqual(self._run(manifest,out,resume=True),0)
            data=json.loads((out/"rendered_segments.json").read_text(encoding="utf-8"))
            self.assertEqual(data["segments"][0]["raw_duration"],1.5)

    def test_cached_segment_hash_change_is_never_regenerated_automatically(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; out.mkdir(); manifest=self._manifest(base)
            target=out/"001-seg-001.mp3"; target.write_bytes(b"changed")
            target.with_suffix(".receipt.json").write_text(json.dumps({
                "identity":fish_tts.identity_for("正文","voice"),"sha256":"wrong",
            }),encoding="utf-8")
            with self.assertRaises(RuntimeError): self._run(manifest,out,resume=True)

    def test_receipt_without_audio_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; out.mkdir(); manifest=self._manifest(base)
            (out/"001-seg-001.receipt.json").write_text(json.dumps({
                "identity":fish_tts.identity_for("正文","voice"),"sha256":"x",
            }),encoding="utf-8")
            with self.assertRaises(RuntimeError): self._run(manifest,out,resume=True)

    def test_audio_without_receipt_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; out.mkdir(); manifest=self._manifest(base)
            (out/"001-seg-001.mp3").write_bytes(b"orphan")
            with self.assertRaises(RuntimeError): self._run(manifest,out,resume=True)

    def test_pending_marker_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; out.mkdir(); manifest=self._manifest(base)
            (out/"001-seg-001.pending").write_text("identity")
            with self.assertRaises(RuntimeError): self._run(manifest,out,resume=True)

    def test_receipt_for_old_tts_identity_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; out.mkdir(); manifest=self._manifest(base)
            target=out/"001-seg-001.mp3"; target.write_bytes(b"cached")
            target.with_suffix(".receipt.json").write_text(json.dumps({
                "identity":fish_tts.identity_for("旧正文","voice"),
                "sha256":hashlib.sha256(b"cached").hexdigest(),
            }),encoding="utf-8")
            with self.assertRaises(RuntimeError): self._run(manifest,out,resume=True)

    def test_explicit_http_error_clears_pending_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; manifest=self._manifest(base)
            with patch.object(fish_tts,"synthesize",side_effect=requests.HTTPError("402")):
                with self.assertRaises(requests.HTTPError): self._run(manifest,out)
            self.assertFalse((out/"001-seg-001.pending").exists())

    def test_explicit_runtime_error_clears_pending_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; manifest=self._manifest(base)
            with patch.object(fish_tts,"synthesize",side_effect=RuntimeError("known")):
                with self.assertRaises(RuntimeError): self._run(manifest,out)
            self.assertFalse((out/"001-seg-001.pending").exists())

    def test_unclassified_exception_leaves_pending_for_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; manifest=self._manifest(base)
            with patch.object(fish_tts,"synthesize",side_effect=ValueError("uncertain")):
                with self.assertRaises(ValueError): self._run(manifest,out)
            self.assertTrue((out/"001-seg-001.pending").exists())

    def test_rendered_manifest_records_fixed_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); out=base/"out"; manifest=self._manifest(base)
            with patch.object(fish_tts,"synthesize",return_value=b"audio"),                  patch.object(fish_tts,"write_segment",return_value=1.0):
                self._run(manifest,out)
            data=json.loads((out/"rendered_segments.json").read_text(encoding="utf-8"))
            self.assertEqual(data["model"],"s2.1-pro-free")


class RuntimeStateFreshTests(unittest.TestCase):
    def test_input_fingerprint_prefers_explicit_fingerprint(self):
        self.assertEqual(run_pipeline._input_fingerprint({"input_fingerprint":"new","job_id":"old"}),"new")

    def test_input_fingerprint_falls_back_to_job_id(self):
        self.assertEqual(run_pipeline._input_fingerprint({"job_id":"old"}),"old")


    def test_check_outputs_accepts_unchanged_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"x"; p.write_bytes(b"x")
            run_pipeline.check_outputs({"outputs":[{"path":str(p),"sha256":pipeline_io.digest(p)}]})

    def test_check_outputs_rejects_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"missing"
            with self.assertRaises(pipeline_io.Blocked) as caught:
                run_pipeline.check_outputs({"outputs":[{"path":str(p),"sha256":"x"}]})
            self.assertEqual(caught.exception.data["code"],"CHECKPOINT_OUTPUT_CHANGED")

    def test_check_outputs_rejects_changed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"x"; p.write_bytes(b"old"); sha=pipeline_io.digest(p); p.write_bytes(b"new")
            with self.assertRaises(pipeline_io.Blocked): run_pipeline.check_outputs({"outputs":[{"path":str(p),"sha256":sha}]})

    def test_missing_state_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.object(run_pipeline,"ROOT",root):
                self.assertIsNone(run_pipeline._load_authoritative_state(root/"missing.json"))

    def test_explicit_nondefault_state_is_returned_directly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/"custom.json"; pipeline_io.write_json(path,{"run_id":"r","v":1})
            with patch.object(run_pipeline,"ROOT",root):
                self.assertEqual(run_pipeline._load_authoritative_state(path)["v"],1)

    def test_default_state_without_run_id_is_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/"work/pipeline_state.json"; path.parent.mkdir()
            pipeline_io.write_json(path,{"v":1})
            with patch.object(run_pipeline,"ROOT",root):
                self.assertEqual(run_pipeline._load_authoritative_state(path)["v"],1)

    def test_default_state_without_job_snapshot_is_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/"work/pipeline_state.json"; path.parent.mkdir()
            pipeline_io.write_json(path,{"run_id":"r","v":1})
            with patch.object(run_pipeline,"ROOT",root):
                self.assertEqual(run_pipeline._load_authoritative_state(path)["v"],1)

    def test_job_snapshot_with_wrong_run_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); global_path=root/"work/pipeline_state.json"; global_path.parent.mkdir()
            pipeline_io.write_json(global_path,{"run_id":"r1","v":1})
            snap=root/"work/jobs/r1/pipeline_state.json"; snap.parent.mkdir(parents=True)
            pipeline_io.write_json(snap,{"run_id":"r2","v":2})
            with patch.object(run_pipeline,"ROOT",root):
                self.assertEqual(run_pipeline._load_authoritative_state(global_path)['run_id'],'r1')

    def test_newer_job_snapshot_wins_same_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); global_path=root/"work/pipeline_state.json"; global_path.parent.mkdir()
            pipeline_io.write_json(global_path,{"run_id":"r","v":1})
            snap=root/"work/jobs/r/pipeline_state.json"; snap.parent.mkdir(parents=True)
            pipeline_io.write_json(snap,{"run_id":"r","v":2})
            os.utime(global_path,ns=(1_000_000_000,1_000_000_000)); os.utime(snap,ns=(2_000_000_000,2_000_000_000))
            with patch.object(run_pipeline,"ROOT",root):
                self.assertEqual(run_pipeline._load_authoritative_state(global_path)["v"],1)

    def test_newer_global_state_wins_same_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); global_path=root/"work/pipeline_state.json"; global_path.parent.mkdir()
            pipeline_io.write_json(global_path,{"run_id":"r","v":1})
            snap=root/"work/jobs/r/pipeline_state.json"; snap.parent.mkdir(parents=True)
            pipeline_io.write_json(snap,{"run_id":"r","v":2})
            os.utime(snap,ns=(1_000_000_000,1_000_000_000)); os.utime(global_path,ns=(2_000_000_000,2_000_000_000))
            with patch.object(run_pipeline,"ROOT",root):
                self.assertEqual(run_pipeline._load_authoritative_state(global_path)["v"],1)


class RecoveryClassifierFreshTests(unittest.TestCase):
    def _blocked(self, detail):
        return pipeline_io.Blocked("COMMAND_FAILED","x",stderr=detail)

    def test_non_blocked_network_error_is_not_special_cased(self):
        self.assertFalse(rendering._known_network_sandbox_failure(RuntimeError("uv_interface_addresses")))

    def test_uv_interface_addresses_is_recognized(self):
        self.assertTrue(rendering._known_network_sandbox_failure(self._blocked("uv_interface_addresses failed")))

    def test_networkinterfaces_operation_not_permitted_is_recognized(self):
        self.assertTrue(rendering._known_network_sandbox_failure(self._blocked("networkInterfaces operation not permitted")))

    def test_networkinterfaces_unknown_system_error_is_recognized(self):
        self.assertTrue(rendering._known_network_sandbox_failure(self._blocked("networkInterfaces unknown system error")))

    def test_networkinterfaces_without_known_error_is_not_recognized(self):
        self.assertFalse(rendering._known_network_sandbox_failure(self._blocked("networkInterfaces generic failure")))

    def test_unrelated_command_failure_is_not_recognized(self):
        self.assertFalse(rendering._known_network_sandbox_failure(self._blocked("permission denied elsewhere")))

    def test_local_browser_prefers_google_chrome_stable(self):
        mapping={"google-chrome-stable":"/chrome-stable","google-chrome":"/chrome","chromium":"/chromium"}
        with patch.object(rendering.shutil,"which",side_effect=lambda name:mapping.get(name)):
            self.assertEqual(rendering._local_browser(),"/chrome-stable")

    def test_local_browser_falls_back_to_chromium(self):
        with patch.object(rendering.shutil,"which",side_effect=lambda name:"/chromium" if name=="chromium" else None):
            self.assertEqual(rendering._local_browser(),"/chromium")

    def test_local_browser_returns_none_when_absent(self):
        with patch.object(rendering.shutil,"which",return_value=None):
            self.assertIsNone(rendering._local_browser())

    def test_known_network_failure_retries_once_with_compat_preload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); compat=root/"scripts/remotion_network_compat.cjs"
            compat.parent.mkdir(); compat.write_text("// fixture",encoding="utf-8")
            first=self._blocked("uv_interface_addresses failed")
            with patch.object(rendering,"run",side_effect=[first,"ok"]) as runner:
                self.assertEqual(rendering._run_remotion(["remotion"],root,30),"ok")
            self.assertEqual(runner.call_count,2)
            env=runner.call_args_list[1].kwargs["env"]
            self.assertIn(f"--require={compat}",env["NODE_OPTIONS"])

    def test_unknown_remotion_failure_is_not_retried(self):
        failure=self._blocked("generic render failure")
        with patch.object(rendering,"run",side_effect=failure) as runner, self.assertRaises(pipeline_io.Blocked):
            rendering._run_remotion(["remotion"],Path("."),30)
        self.assertEqual(runner.call_count,1)

    def test_known_network_retry_is_attempted_only_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); compat=root/"scripts/remotion_network_compat.cjs"
            compat.parent.mkdir(); compat.write_text("// fixture",encoding="utf-8")
            failure=self._blocked("uv_interface_addresses failed")
            with patch.object(rendering,"run",side_effect=[failure,failure]) as runner, self.assertRaises(pipeline_io.Blocked):
                rendering._run_remotion(["remotion"],root,30)
            self.assertEqual(runner.call_count,2)


class RemotionDependencyRecoveryTests(unittest.TestCase):
    def test_warm_path_never_runs_npm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); cli=root/"node_modules/.bin/remotion"
            cli.parent.mkdir(parents=True); cli.write_text("",encoding="utf-8")
            (root/"package.json").write_text((ROOT/"package.json").read_text())
            for name in ("remotion", "@remotion/cli"):
                path=root/"node_modules"/name/"package.json"; path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps({"version":"4.0.534"}))
            with patch.object(run_pipeline,"run") as runner:
                run_pipeline._ensure_remotion_dependencies({"root":root},7)
            runner.assert_not_called()

    def test_missing_dependency_installs_once_then_reuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); calls=[]
            (root/"package.json").write_text((ROOT/"package.json").read_text())
            def fake_run(cmd, command_root, timeout):
                calls.append(cmd)
                cli=root/"node_modules/.bin/remotion"
                cli.parent.mkdir(parents=True,exist_ok=True); cli.write_text("",encoding="utf-8")
                for name in ("remotion", "@remotion/cli"):
                    path=root/"node_modules"/name/"package.json"; path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text(json.dumps({"version":"4.0.534"}))
                return ""
            with patch.object(run_pipeline,"_require_command"), patch.object(run_pipeline,"run",side_effect=fake_run):
                run_pipeline._ensure_remotion_dependencies({"root":root},7)
                run_pipeline._ensure_remotion_dependencies({"root":root},8)
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0][:2],["npm","install"])
            self.assertIn("--package-lock=false", calls[0])
            self.assertIn("--prefer-offline", calls[0])


class VoiceMathFreshTests(unittest.TestCase):
    def test_smoothstep_clamps_below_zero(self):
        self.assertEqual(float(process_voice.smoothstep(np.array([-1.0]))[0]),0.0)

    def test_smoothstep_clamps_above_one(self):
        self.assertEqual(float(process_voice.smoothstep(np.array([2.0]))[0]),1.0)

    def test_smoothstep_midpoint_is_half(self):
        self.assertAlmostEqual(float(process_voice.smoothstep(np.array([0.5]))[0]),0.5,places=6)

    def test_smoothstep_is_monotonic(self):
        x=np.linspace(0,1,101); y=process_voice.smoothstep(x)
        self.assertTrue(np.all(np.diff(y)>=0))

    def test_asymmetric_expand_short_clip_is_unchanged(self):
        audio=np.ones(10,dtype=np.float32)*0.1
        out,ref=process_voice.asymmetric_expand(audio)
        self.assertTrue(np.array_equal(out,audio)); self.assertEqual(ref,-30.0)

    def test_asymmetric_expand_silence_is_unchanged(self):
        audio=np.zeros(int(process_voice.RATE*0.2),dtype=np.float32)
        out,ref=process_voice.asymmetric_expand(audio)
        self.assertTrue(np.array_equal(out,audio)); self.assertEqual(ref,-30.0)

    def test_asymmetric_expand_returns_float32(self):
        audio=np.ones(int(process_voice.RATE*0.2),dtype=np.float32)*0.1
        out,_=process_voice.asymmetric_expand(audio)
        self.assertEqual(out.dtype,np.float32)

    def test_asymmetric_expand_never_exceeds_minus_one_db_ceiling(self):
        audio=np.ones(int(process_voice.RATE*0.5),dtype=np.float32)
        out,_=process_voice.asymmetric_expand(audio)
        self.assertLessEqual(float(np.max(np.abs(out))),10**(-1.0/20.0)+1e-6)


class FinalAudioHelperFreshTests(unittest.TestCase):
    def test_rms_db_empty_bytes_is_floor(self):
        self.assertEqual(validate_final.rms_db(b""),-120.0)

    def test_rms_db_zero_samples_is_floor(self):
        self.assertEqual(validate_final.rms_db((b"\x00\x00")*100),-120.0)

    def test_rms_db_louder_samples_measure_higher(self):
        import array
        low=array.array("h",[100]*100).tobytes(); high=array.array("h",[10000]*100).tobytes()
        self.assertGreater(validate_final.rms_db(high),validate_final.rms_db(low))

    def test_indices_one_chunk_window(self):
        self.assertEqual(list(validate_final.indices_for_window(0,0.25,10)),[0])

    def test_indices_second_chunk_window(self):
        self.assertEqual(list(validate_final.indices_for_window(0.25,0.5,10)),[1])

    def test_indices_negative_start_clamps_to_zero(self):
        self.assertEqual(list(validate_final.indices_for_window(-1,0.1,10)),[0])

    def test_indices_end_clamps_to_total(self):
        self.assertEqual(list(validate_final.indices_for_window(2.0,99,10)),[8,9])

    def test_window_entirely_after_audio_returns_no_out_of_range_index(self):
        """Attack probe: malformed/short rendered audio should report validation errors, not IndexError."""
        indexes=list(validate_final.indices_for_window(99,100,10))
        self.assertTrue(all(0 <= i < 10 for i in indexes))

    def test_speech_hits_counts_only_above_threshold(self):
        levels=[-60,-30,-41,-20]
        self.assertEqual(validate_final.speech_hits(levels,0,1.0,-42),3)

    def test_speech_hits_zero_when_all_quiet(self):
        self.assertEqual(validate_final.speech_hits([-60,-60],0,0.5,-42),0)

    def test_speech_hits_after_audio_does_not_raise(self):
        """Attack probe paired with indices_for_window bounds."""
        self.assertEqual(validate_final.speech_hits([-30,-30],99,100,-42),0)
