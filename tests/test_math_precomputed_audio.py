"""Offline contract: frozen math beats survive Audio ZIP export and Video import."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fish_audio_only import prepare_zip, pack_zip
from fish_tts import MODEL, final_fish_text, strip_slide_headings
from pipeline.io import Blocked
from pipeline.stages import import_precomputed_tts


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture():
    raw = b"Math title\n\nRead the question.\n\nThe answer is four.\n"
    manifest = {
        "schema_version": 2, "mode": "math_board_v2", "language": "en",
        "source_sha256": sha(raw), "closing_appended": False,
        "source_body_text": "\nRead the question.\n\nThe answer is four.",
        "segments": [
            {"id": sid, "scene_id": f"scene-{i:03d}", "display_text": body,
             "tts_text": body, "tts_replacements": []}
            for i, (sid, body) in enumerate(
                [("reading", "Read the question."), ("answer", "The answer is four.")], 1)
        ],
    }
    return raw, manifest


class MathPrecomputedAudioTests(unittest.TestCase):
    def test_prepare_preserves_math_manifest_and_rejects_mismatch(self):
        raw, manifest = fixture()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input.zip"
            for invalid in (False, True):
                with zipfile.ZipFile(source, "w") as archive:
                    archive.writestr("original_narration.txt", raw)
                    archive.writestr("fish_manifest.json", json.dumps(manifest if not invalid else {
                        **manifest, "source_sha256": "0" * 64}))
                if invalid:
                    with self.assertRaisesRegex(ValueError, "mismatch"):
                        prepare_zip(source, root, "auto")
                else:
                    supplied, prefix, narration = prepare_zip(source, root, "auto")
                    self.assertEqual(supplied, manifest)
                    self.assertEqual(prefix, "tts")
                    self.assertEqual(narration, "original_narration.txt")
                    with self.assertRaisesRegex(ValueError, "language"):
                        prepare_zip(source, root, "zh")

    def test_audio_export_then_video_import_preserves_beats_and_assets(self):
        raw, manifest = fixture()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, target, job = root / "input.zip", root / "voiced.zip", root / "audio-job"
            job.mkdir()
            originals = {"original_narration.txt": raw,
                         "fish_manifest.json": json.dumps(manifest).encode(),
                         "math_script.json": b"original authored board",
                         "thumbnail.png": b"original thumbnail"}
            with zipfile.ZipFile(source, "w") as archive:
                for name, value in originals.items():
                    archive.writestr(name, value)
            source_hash = sha(source.read_bytes())
            supplied, prefix, narration = prepare_zip(source, job, "auto")
            self.assertEqual(supplied, manifest)
            manifest_path = job / "manifest.json"
            manifest_path.write_text(json.dumps(supplied), encoding="utf-8")
            (job / "manifest-validation.json").write_text(json.dumps({
                "ok": True, "manifest_sha256": sha(manifest_path.read_bytes())}), encoding="utf-8")
            tts = job / "tts"
            tts.mkdir()
            rendered = []
            for i, seg in enumerate(supplied["segments"], 1):
                audio = tts / f"{i:03d}-{seg['id']}.mp3"
                audio.write_bytes(f"mock audio {i}".encode())
                audio.with_suffix(".receipt.json").write_text(json.dumps({
                    "sha256": sha(audio.read_bytes()), "identity": "a" * 64, "duration": 1.25}),
                    encoding="utf-8")
                rendered.append({**seg, "tts_text": final_fish_text(
                    strip_slide_headings(seg["tts_text"]), seg["display_text"], language="en"),
                    "file": str(audio), "raw_duration": 1.25})
            (tts / "rendered_segments.json").write_text(json.dumps({
                **supplied, "model": MODEL, "segments": rendered}), encoding="utf-8")
            pack_zip(source, target, job, prefix, narration, source_hash, "test")
            self.assertEqual(sha(source.read_bytes()), source_hash)
            extracted = root / "extracted"
            with zipfile.ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())
                for name, value in originals.items():
                    self.assertEqual(archive.read(name), value)
                archive.extractall(extracted)
            video_job = root / "video-job"
            video_job.mkdir()
            (video_job / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            ctx = {"job": video_job, "input": {"mode": "math_board_v2",
                   "narration": str(extracted / "original_narration.txt")}}
            with patch("fish_tts.ffprobe_duration", return_value=1.25):
                imported = import_precomputed_tts(ctx)
            self.assertTrue(imported)
            output = json.loads((video_job / "tts/rendered_segments.json").read_text(encoding="utf-8"))
            self.assertEqual([s["id"] for s in output["segments"]], ["reading", "answer"])
            # A mismatched authored manifest must never fall back to API generation.
            (video_job / "manifest.json").write_text(json.dumps({
                **manifest, "source_sha256": "b" * 64}), encoding="utf-8")
            with self.assertRaises(Blocked):
                import_precomputed_tts(ctx)

    def test_prepare_allows_long_math_title_and_keeps_hash_and_empty_checks(self):
        _, base_manifest = fixture()
        long_title = b"Long Frozen Math Narration Title " * 4
        self.assertGreater(len(long_title), 100)
        body_bytes = b"\nRead the question.\n\nThe answer is four.\n"
        raw = long_title + b"\n" + body_bytes
        manifest = {
            **base_manifest,
            "source_sha256": sha(raw),
            "source_body_text": "\nRead the question.\n\nThe answer is four.",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("original_narration.txt", raw)
                archive.writestr("fish_manifest.json", json.dumps(manifest))
            supplied, prefix, narration = prepare_zip(source, root, "auto")
            self.assertEqual(supplied, manifest)
            self.assertEqual(prefix, "tts")
            self.assertEqual(narration, "original_narration.txt")

            empty_title_raw = b"###\n" + body_bytes
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("original_narration.txt", empty_title_raw)
                archive.writestr("fish_manifest.json", json.dumps({
                    **manifest, "source_sha256": sha(empty_title_raw),
                }))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                prepare_zip(source, root, "auto")

            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("original_narration.txt", raw)
                archive.writestr("fish_manifest.json", json.dumps({
                    **manifest, "source_sha256": "0" * 64,
                }))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                prepare_zip(source, root, "auto")


if __name__ == "__main__":
    unittest.main()
