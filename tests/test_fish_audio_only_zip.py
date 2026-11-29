"""Offline ZIP contract tests; no Fish requests."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fish_audio_only import (prepare_zip, pack_zip, collect_inputs, read_fish_profiles,
                             fish_profile_label, resolve_fish_profile)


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
            audio.with_suffix(".receipt.json").write_text(json.dumps({
                "sha256": hashlib.sha256(audio.read_bytes()).hexdigest()
            }))
            (tts / "rendered_segments.json").write_text(json.dumps({
                "segments": [{"file": str(audio)}]
            }))
            pack_zip(source, target, job, prefix, narration, hashlib.sha256(before).hexdigest(), "test")
            self.assertEqual(source.read_bytes(), before)
            with zipfile.ZipFile(target) as archive:
                for name, value in originals.items():
                    self.assertEqual(archive.read(name), value.encode() if isinstance(value, str) else value)
                self.assertEqual(archive.read(prefix + "/" + audio.name), b"mock audio")
                rendered = json.loads(archive.read(prefix + "/rendered_segments.json"))
                self.assertEqual(rendered["segments"][0]["file"], "tts/" + audio.name)
                self.assertIsNone(archive.testzip())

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
            record = {"id":"p1","name":"Mofei API","voice_name":"mofei finance",
                      "reference":"voice-id","secret":"fish-existing"}
            path.write_text(json.dumps({"fish":[record], "last":{"fish":"p1"},
                                        "channels":[{"id":"untouched"}]}), encoding="utf-8")
            before = path.read_bytes()
            records, selected = read_fish_profiles(directory)
            self.assertEqual(selected, "p1")
            self.assertEqual(fish_profile_label(records[0]), "Mofei API — mofei finance")
            class FakeVault:
                def get(self, name):
                    if name != "fish-existing":
                        raise ValueError(name)
                    return "mock-key"
            self.assertEqual(resolve_fish_profile(directory, selected, FakeVault()),
                             ("mock-key", "voice-id"))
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


if __name__ == "__main__":
    unittest.main()
