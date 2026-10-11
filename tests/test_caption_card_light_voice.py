"""Focused regressions for readable captions, visual card numbers, and light Fish audio."""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from pipeline.display import _normalize_display_text
from pipeline.visual_cards import _format_card_numbers, EXPECTED_CARD_GEOMETRY
from process_voice import reference_level_db


class CaptionDisplayTests(unittest.TestCase):
    def test_natural_chinese_classifiers(self):
        self.assertEqual(
            _normalize_display_text("一家上市公司、两家公司、三个人和二个客户。"),
            "一家上市公司、两家公司、三个人和两个客户。",
        )
        self.assertEqual(
            _normalize_display_text("1家公司、2个客户、3名员工、第2个季度。"),
            "一家公司、两个客户、三名员工、第二个季度。",
        )
        self.assertEqual(_normalize_display_text("两三家公司"), "两三家公司")

    def test_keep_financial_numbers_and_identifiers(self):
        value = "15家公司、2026年、2.5倍、35亿美元、RTX5090"
        self.assertEqual(_normalize_display_text(value), value)


class CardDisplayTests(unittest.TestCase):
    def test_group_numeric_quantities_but_not_years_or_model_ids(self):
        self.assertEqual(
            _format_card_numbers("2029年，收入1234567.89美元；RTX5090 H10000"),
            "2029年，收入1,234,567.89美元；RTX5090 H10000",
        )
        self.assertEqual(_format_card_numbers("2000人"), "2,000人")
        self.assertEqual(_format_card_numbers("2026"), "2026")
        self.assertEqual(_format_card_numbers("1,234,567.89"), "1,234,567.89")
        self.assertEqual(_format_card_numbers("1234567,下一句"), "1,234,567,下一句")

    def test_tech_card_left_edge_stays_dark_on_white_backgrounds(self):
        # Do not reintroduce the near-transparent accent gradient below white text.
        source = (ROOT / 'src' / 'video.tsx').read_text(encoding='utf-8')
        self.assertIn('linear-gradient(112deg, rgba(32,53,72,0.97) 0%, rgba(18,37,56,0.98) 45%, rgba(7,19,35,0.99) 100%)', source)
        self.assertIn('paper.tint} 0%, ${paper.surface} 38%', source)

    def test_fixed_position_keeps_right_edge_inside_clean_space(self):
        self.assertEqual(EXPECTED_CARD_GEOMETRY, tuple((60, y, 684, 148) for y in (224, 392, 560, 728)))
        self.assertLessEqual(60 + 684, 768)


class VoiceLevelTests(unittest.TestCase):
    def test_meter_does_not_process_samples(self):
        samples = np.full(4800, 0.125, dtype=np.float32)
        before = samples.copy()
        self.assertAlmostEqual(reference_level_db(samples), -18.06, places=1)
        np.testing.assert_array_equal(samples, before)
        self.assertEqual(reference_level_db(np.zeros(4800, dtype=np.float32)), -90.0)


if __name__ == "__main__":
    unittest.main()
