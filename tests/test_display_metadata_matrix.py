import copy
"""Fresh stage-boundary tests.

The two regressions that found real production bugs are intentionally preserved:
- 两三家 must not become 23家
- 两万人民币 must remain 2万人民币
Everything else in this file targets different pipeline boundaries.
"""
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pipeline import io as pipeline_io, stages
from current_fixtures import add_card_input


from pipeline import display

class PreservedRegressionTests(unittest.TestCase):
    def test_display_money_2wan_cny(self):
        self.assertEqual(display._normalize_display_text("两万人民币"), "2万人民币")

    def test_display_keeps_approx_two_or_three_companies(self):
        self.assertEqual(display._normalize_display_text("两三家"), "两三家")

    def test_display_preserves_approximate_large_currency_units(self):
        # Do not parse the lone "亿" after "500多" as 100,000,000.
        self.assertEqual(
            display._normalize_display_text("注意，这笔钱相当于500多亿美元的资金安排"),
            "注意，这笔钱相当于500多亿美元的资金安排",
        )
        self.assertEqual(
            display._normalize_display_text("200余万美元，30来万人民币，五百多亿美元"),
            "200余万美元，30来万人民币，五百多亿美元",
        )
        self.assertEqual(
            display._normalize_display_text("超过五百亿美元，投入两万人民币"),
            "超过500亿美元，投入2万人民币",
        )


class ManifestContractFreshTests(unittest.TestCase):
    def _base(self, root: Path):
        job = root / "job"; job.mkdir(parents=True)
        narration = root / "narration.txt"
        narration.write_text(
            "### Slide 1｜第一幕\n[confident]第一句。\n第二句。\n补充一句。\n"
            "### Slide 2｜第二幕\n第三句。\n第四句。\n补充二句。",
            encoding="utf-8",
        )
        refs = root / "skills/finance-remotion-video/references"
        refs.mkdir(parents=True)
        (refs / "visual-design.md").write_text("design", encoding="utf-8")
        ctx = {
            "root": root,
            "job": job,
            "input": {
                "job_id": "job-x",
                "narration": str(narration),
                "scenes": [{"id": "scene-001"}, {"id": "scene-002"}],
                "provided_metadata": {
                    "long": {"title": "L", "description": "LD"},
                },
                "overrides": {},
            },
        }
        planning = {
            "excluded_heading_lines": [1, 5],
            "closing_in_source": False,
            "segments": [
                {"id": "seg-001", "scene_id": "scene-001", "display_text": "第一句。", "tts_text": "[confident]第一句。", "tts_replacements": []},
                {"id": "seg-002", "scene_id": "scene-001", "display_text": "第二句。", "tts_text": "第二句。", "tts_replacements": []},
                {"id": "seg-003", "scene_id": "scene-001", "display_text": "补充", "tts_text": "补充", "tts_replacements": []},
                {"id": "seg-004", "scene_id": "scene-001", "display_text": "一句。", "tts_text": "一句。", "tts_replacements": []},
                {"id": "seg-005", "scene_id": "scene-002", "display_text": "第三句。", "tts_text": "第三句。", "tts_replacements": []},
                {"id": "seg-006", "scene_id": "scene-002", "display_text": "第四句。", "tts_text": "第四句。", "tts_replacements": []},
                {"id": "seg-007", "scene_id": "scene-002", "display_text": "补充", "tts_text": "补充", "tts_replacements": []},
                {"id": "seg-008", "scene_id": "scene-002", "display_text": "二句。", "tts_text": "二句。", "tts_replacements": []},
            ],
        }
        return ctx, planning

    def _run(self, ctx, planning):
        with patch.object(stages, 'handoff', side_effect=lambda *a, **kw: planning if kw.get('handoff_id')=='stage_2_plan' else a[4]):
            return stages.manifest(add_card_input(ctx))

    def test_valid_two_scene_plan_materializes_manifest_and_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp))
            outputs = self._run(ctx, p)
            self.assertEqual([x.name for x in outputs], ["manifest.json", "stage-2a-plan.json"])

    def test_excluded_slide_headings_are_removed_from_source_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp))
            self._run(ctx, p)
            source = pipeline_io.read_json(ctx["job"] / "manifest.json")["source_body_text"]
            self.assertNotIn("Slide 1", source)
            self.assertNotIn("Slide 2", source)
            self.assertIn("第一句。", source)

    def test_excluding_non_heading_line_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["excluded_heading_lines"] = [2, 4]
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._run(ctx, p)
            self.assertEqual(caught.exception.data["code"], "NARRATION_EXCLUSION")

    def test_excluded_line_zero_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["excluded_heading_lines"] = [0]
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_excluded_line_past_end_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["excluded_heading_lines"] = [999]
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_excluded_line_must_be_integer(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["excluded_heading_lines"] = ["1"]
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_segments_cannot_be_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"] = []
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._run(ctx, p)
            self.assertEqual(caught.exception.data["code"], "SEGMENTS_MISSING")

    def test_duplicate_segment_ids_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"][1]["id"] = "seg-001"
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._run(ctx, p)
            self.assertEqual(caught.exception.data["code"], "SEGMENT_ID")

    def test_segment_id_with_space_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"][0]["id"] = "seg 001"
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_segment_id_with_slash_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"][0]["id"] = "seg/001"
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_segment_id_over_80_chars_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"][0]["id"] = "a" * 81
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_unknown_scene_mapping_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"][0]["scene_id"] = "scene-999"
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._run(ctx, p)
            self.assertEqual(caught.exception.data["code"], "SCENE_MAPPING")

    def test_scene_order_cannot_run_backwards(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp))
            p["segments"] = [p["segments"][3], p["segments"][4], p["segments"][5], p["segments"][0], p["segments"][1], p["segments"][2]]
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_scene_cannot_reappear_after_next_scene_started(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp))
            p["segments"] = [p["segments"][0], p["segments"][3], p["segments"][1], p["segments"][2], p["segments"][4], p["segments"][5]]
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_all_input_scenes_must_be_covered(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["segments"] = p["segments"][:2]
            with self.assertRaises(pipeline_io.Blocked):
                self._run(ctx, p)

    def test_closing_decision_must_be_bool(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["closing_in_source"] = "false"
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._run(ctx, p)
            self.assertEqual(caught.exception.data["code"], "CLOSING_DECISION")

    def test_source_closing_is_an_observation_on_ordinary_narration(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp)); p["closing_in_source"] = True
            self._run(ctx, p)
            saved = pipeline_io.read_json(ctx["job"] / "manifest.json")
            self.assertTrue(saved["closing_in_source"])
            self.assertEqual(saved["segments"], p["segments"])
            self.assertFalse(saved["closing_appended"])

    def test_three_segment_scene_is_rejected_before_fish(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, p = self._base(Path(tmp))
            p["segments"] = [seg for seg in p["segments"] if seg["id"] != "seg-004"]
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._run(ctx, p)
            self.assertEqual(caught.exception.data["code"], "SCENE_SEGMENT_COUNT")








class Stage7FreshTests(unittest.TestCase):
    def _job(self, root: Path, two_scenes=False):
        from current_fixtures import current_ctx
        return current_ctx(root, two_scenes)






    def test_first_scene_background_starts_at_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp)); data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual(data["scenes"][0]["startFrame"], 0)

    def test_caption_text_uses_display_normalization(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp)); data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual([x["text"] for x in data["captions"]], ["30%","2027年","3倍","第四段"])

    def test_second_scene_starts_at_its_first_audio_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp), two_scenes=True); data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual(data["scenes"][1]["startFrame"], round(3.6*30))

    def test_scene_duration_ends_at_next_scene_audio_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp), two_scenes=True); data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual(data["scenes"][0]["durationInFrames"], round(3.6*30))

    def test_last_scene_extends_to_final_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp), two_scenes=True); data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual(data["scenes"][1]["startFrame"]+data["scenes"][1]["durationInFrames"], math.ceil(6.0*30))

    def test_layout_scene_order_mismatch_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp), two_scenes=True)
            plan=pipeline_io.read_json(ctx["job"]/"bound-cards.json"); plan["layouts"].reverse()
            pipeline_io.write_json(ctx["job"]/"bound-cards.json",plan,compact=True)
            with self.assertRaises(pipeline_io.Blocked): stages.prepare_remotion(ctx)

    def test_scene_without_audio_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp), two_scenes=True)
            timing=pipeline_io.read_json(ctx["job"]/"final-timing.json")
            timing["segments"]=[x for x in timing["segments"] if x["scene_id"]=="scene-001"]
            pipeline_io.write_json(ctx["job"]/"final-timing.json",timing,compact=True)
            plan=pipeline_io.read_json(ctx["job"]/"bound-cards.json")
            plan['timing_sha256']=pipeline_io.digest(ctx['job']/'final-timing.json')
            pipeline_io.write_json(ctx['job']/'bound-cards.json',plan)
            with self.assertRaises(pipeline_io.Blocked) as caught: stages.prepare_remotion(ctx)
            self.assertEqual(caught.exception.data["code"], "TIMING_SCENE")






    def test_enter_frames_are_strictly_staggered(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=self._job(Path(tmp)); data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            enters=[x["enterFrame"] for x in data["scenes"][0]["blocks"]]
            self.assertGreaterEqual(enters[1]-enters[0],12)
            self.assertGreaterEqual(enters[2]-enters[1],12)

