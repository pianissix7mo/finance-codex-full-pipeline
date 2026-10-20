"""Consistent Slide headings across all video style contracts."""
import sys
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from pipeline.io import is_narration_heading, slide_heading_number
from pipeline.slideshow import SLIDE_HEADING


class HeadingsAcrossStyles(unittest.TestCase):
    def test_supported_headings_are_identical_for_styles_1_2_and_3(self):
        headings=[
            'Slide 1｜Stone Monkey',
            '### Slide 1｜Stone Monkey',
            '## Slide 01 — Stone Monkey',
            '### 【Slide 1｜Stone Monkey】',
            '### 【Slide 01｜Stone Monkey】',
            '### Scene 1｜Stone Monkey',
        ]
        for line in headings:
            with self.subTest(heading=line):
                self.assertTrue(is_narration_heading(line))
                self.assertEqual(slide_heading_number(line),1)
                self.assertEqual(int(SLIDE_HEADING.match(line).group(1)),1)

    def test_does_not_turn_story_prose_or_main_title_into_slide(self):
        for line in ('The Origin of Sun Wukong','He saw Slide 1 of the story.',
                     'The words Slide 1 appeared on the rock.',
                     '### 【Slide 1｜incomplete'):
            with self.subTest(text=line):
                self.assertIsNone(slide_heading_number(line))

    def test_multiple_slide_numbers(self):
        self.assertEqual(slide_heading_number('### Slide 10｜The Great Sage'),10)
        self.assertEqual(slide_heading_number('### 【Slide 10｜The Great Sage】'),10)


if __name__ == '__main__':
    unittest.main()
