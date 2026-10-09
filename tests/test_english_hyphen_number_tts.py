"""Regression tests for Fish-only English hyphen-number pronunciation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_manifest


def run_manifest(source, tts, replacements):
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "manifest.json"
        manifest.write_text(json.dumps({
            "source_body_text": source,
            "segments": [{
                "id": "seg-001",
                "scene_id": "scene-001",
                "display_text": source,
                "tts_text": tts,
                "tts_replacements": replacements,
            }],
        }, ensure_ascii=False), encoding="utf-8")
        with patch.object(sys, "argv", ["validate_manifest.py", str(manifest)]), patch("builtins.print"):
            return validate_manifest.main()


class EnglishHyphenNumberTtsTests(unittest.TestCase):
    def test_glp_1_is_sent_as_english_one(self):
        self.assertEqual(
            run_manifest(
                "GLP-1 时代正在改变消费习惯。",
                "GLP-one 时代正在改变消费习惯。",
                [{"original": "GLP-1", "spoken": "GLP-one", "kind": "english_number"}],
            ),
            0,
        )

    def test_common_english_hyphen_number_tokens(self):
        for original, spoken in (
            ("GPT-4", "GPT-four"),
            ("COVID-19", "COVID-nineteen"),
            ("V-2", "V-two"),
        ):
            self.assertEqual(
                validate_manifest.apply_declared_replacements(
                    original,
                    [{"original": original, "spoken": spoken, "kind": "english_number"}],
                    "seg-001",
                ),
                spoken,
            )

    def test_english_hyphen_number_replacement_is_required(self):
        with self.assertRaisesRegex(ValueError, "English hyphen-number token"):
            run_manifest("GLP-1 时代。", "GLP-1 时代。", [])

    def test_chinese_suffix_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "English hyphen-number token"):
            run_manifest(
                "GLP-1 时代。",
                "GLP-一 时代。",
                [{"original": "GLP-1", "spoken": "GLP-一", "kind": "pronunciation"}],
            )

    def test_wrong_english_number_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "English hyphen-number token"):
            run_manifest(
                "GLP-1 时代。",
                "GLP-two 时代。",
                [{"original": "GLP-1", "spoken": "GLP-two", "kind": "english_number"}],
            )

    def test_plain_numbers_still_use_existing_rules(self):
        source = "2026年增长2%，价格2.0美元。"
        self.assertEqual(run_manifest(source, source, []), 0)


if __name__ == "__main__":
    unittest.main()
