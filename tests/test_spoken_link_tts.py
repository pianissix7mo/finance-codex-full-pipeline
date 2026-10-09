"""Regression tests for Fish-only embedded-English 2 -> to pronunciation."""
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


class SpokenLinkTtsTests(unittest.TestCase):
    def test_take_me_2_space_is_sent_as_to_for_fish_only(self):
        self.assertEqual(
            run_manifest(
                "TakeMe2Space今天宣布新计划。",
                "TakeMetoSpace今天宣布新计划。",
                [{
                    "original": "TakeMe2Space",
                    "spoken": "TakeMetoSpace",
                    "kind": "spoken_link",
                }],
            ),
            0,
        )

    def test_embedded_2_link_is_required(self):
        with self.assertRaisesRegex(ValueError, "embedded English 2-link"):
            run_manifest(
                "TakeMe2Space今天宣布新计划。",
                "TakeMe2Space今天宣布新计划。",
                [],
            )

    def test_chinese_two_is_not_an_allowed_substitute_for_to(self):
        with self.assertRaisesRegex(ValueError, "embedded English 2-link"):
            run_manifest(
                "TakeMe2Space今天宣布新计划。",
                "TakeMe二Space今天宣布新计划。",
                [{
                    "original": "TakeMe2Space",
                    "spoken": "TakeMe二Space",
                    "kind": "spoken_link",
                }],
            )

    def test_common_link_tokens_are_supported(self):
        for original, spoken in (
            ("B2B", "BtoB"),
            ("P2P", "PtoP"),
            ("A2B2C", "AtoBtoC"),
        ):
            self.assertEqual(
                validate_manifest.apply_declared_replacements(
                    original,
                    [{"original": original, "spoken": spoken, "kind": "spoken_link"}],
                    "seg-001",
                ),
                spoken,
            )

    def test_ordinary_numbers_do_not_trigger_spoken_link_rule(self):
        source = "2026年增长2%，价格2.0美元，融资2亿美元。"
        self.assertEqual(run_manifest(source, source, []), 0)


if __name__ == "__main__":
    unittest.main()
