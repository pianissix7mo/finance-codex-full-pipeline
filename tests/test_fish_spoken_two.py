from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import fish_tts


LIANG = "<|phoneme_start|>liang3<|phoneme_end|>"


class FishSpokenTwoTests(unittest.TestCase):
    def test_leading_large_cardinal_units_force_liang_phoneme(self):
        cases = {
            "二百亿美元": f"{LIANG}百亿美元",
            "二百二十五亿美元": f"{LIANG}百二十五亿美元",
            "二千万元": f"{LIANG}千万元",
            "二万亿": f"{LIANG}万亿",
            "二亿美元": f"{LIANG}亿美元",
            "[emphasis]二百亿": f"[emphasis]{LIANG}百亿",
            "两百亿美元": f"{LIANG}百亿美元",
            "二 百亿美元": f"{LIANG}百亿美元",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(fish_tts.normalize_spoken_two(source), expected)

    def test_arabic_two_hundreds_finance_quantities_are_hardened(self):
        cases = {
            "200亿美元": f"{LIANG}百亿美元",
            "200 亿美元": f"{LIANG}百 亿美元",
            "201亿美元": f"{LIANG}百零一亿美元",
            "210家公司": f"{LIANG}百一十家公司",
            "225亿美元": f"{LIANG}百二十五亿美元",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(fish_tts.normalize_spoken_two(source), expected)

    def test_compound_values_and_non_cardinal_contexts_do_not_overconvert(self):
        cases = [
            "二十二亿",
            "一百零二亿",
            "一千二百亿",
            "百分之二百",
            "第二百名",
            "二零二七财年",
            "200%",
            "第200名",
            "2000年",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(fish_tts.normalize_spoken_two(text), text)

    def test_request_body_applies_safeguard_only_to_fish_text(self):
        body = fish_tts.request_body("[confident]融资二百亿美元。", "voice")
        self.assertEqual(body["text"], f"[confident]融资{LIANG}百亿美元。")
        self.assertEqual(body["reference_id"], "voice")
        self.assertEqual(body["prosody"]["speed"], 1.0)
        self.assertEqual(fish_tts.FISH_SPEED, 1.0)
        self.assertTrue(body["normalize"])

    def test_exact_schneider_phrase_forces_liang(self):
        source = "Schneider Electric 据报道已经接近以大约二百亿美元收购这家美国工业软件公司"
        expected = f"Schneider Electric 据报道已经接近以大约{LIANG}百亿美元收购这家美国工业软件公司"
        self.assertEqual(fish_tts.request_body(source, "voice")["text"], expected)

    def test_identity_matches_actual_normalized_fish_input(self):
        self.assertEqual(
            fish_tts.identity_for("二百亿美元", "voice"),
            fish_tts.identity_for("两百亿美元", "voice"),
        )
        self.assertEqual(
            fish_tts.identity_for("200亿美元", "voice"),
            fish_tts.identity_for("两百亿美元", "voice"),
        )

    def test_request_identity_includes_current_speed(self):
        current = fish_tts.identity_for("测试", "voice")
        original_speed = fish_tts.FISH_SPEED
        try:
            fish_tts.FISH_SPEED = 0.95
            old_speed = fish_tts.identity_for("测试", "voice")
        finally:
            fish_tts.FISH_SPEED = original_speed
        self.assertNotEqual(current, old_speed)


if __name__ == "__main__":
    unittest.main()
