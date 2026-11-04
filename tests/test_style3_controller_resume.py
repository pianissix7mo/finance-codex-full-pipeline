"""Regression: Style3 remains valid when the video job reloads saved state."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from pipeline.io import Blocked
from run_pipeline import SUPPORTED_VISUAL_THEMES, checked_visual_theme


class Style3ControllerResumeTests(unittest.TestCase):
    def test_new_and_saved_jobs_accept_only_slideshow_and_math(self):
        self.assertEqual(SUPPORTED_VISUAL_THEMES, frozenset(('style3', 'style4')))
        for resumed in (False, True):
            for theme in ('style3', 'style4'):
                with self.subTest(resumed=resumed, theme=theme):
                    self.assertEqual(checked_visual_theme(theme, resumed=resumed), theme)

    def test_retired_card_styles_only_resume_frozen_checkpoints(self):
        for theme in ('style1', 'style2'):
            with self.assertRaises(Blocked):
                checked_visual_theme(theme, resumed=False)
            self.assertEqual(checked_visual_theme(theme, resumed=True), theme)

    def test_unknown_style_is_blocked_for_new_and_saved_jobs(self):
        for resumed in (False, True):
            for theme in ('style5', '', None):
                with self.subTest(resumed=resumed, theme=theme):
                    with self.assertRaises(Blocked) as error:
                        checked_visual_theme(theme, resumed=resumed)
                    self.assertEqual(error.exception.data['code'], 'VISUAL_THEME')
                    expected = ('Saved job contains an unsupported visual style'
                                if resumed else 'Unknown visual style')
                    self.assertEqual(error.exception.data['message'], expected)


if __name__ == '__main__':
    unittest.main()
