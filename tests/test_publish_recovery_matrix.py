"""Fresh offline tests for input parsing, asset role inference, metadata precedence and handoff envelopes.

"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pipeline import io as pipeline_io, stages


class MetadataHeadingFreshTests(unittest.TestCase):
    pass


HEADING_CASES = [
    ("long_title_plain", "Long Title:", ("long", "title"), ""),
    ("long_title_inline", "Long Video Title: Alpha", ("long", "title"), "Alpha"),
    ("video_title_markdown", "## Video Title：Beta", ("long", "title"), "Beta"),
    ("cn_long_title", "长视频标题：伽马", ("long", "title"), "伽马"),
    ("long_description", "Long Description:", ("long", "description"), ""),
    ("video_description", "> Video Description: body", ("long", "description"), "body"),
    ("cn_long_description", "长视频描述：正文", ("long", "description"), "正文"),
]

for label, line, expected_heading, expected_inline in HEADING_CASES:
    def make_test(line=line, expected_heading=expected_heading, expected_inline=expected_inline):
        def test(self):
            heading, inline = pipeline_io._metadata_heading(line)
            self.assertEqual(heading, expected_heading)
            self.assertEqual(inline, expected_inline)
        return test
    setattr(MetadataHeadingFreshTests, f"test_heading_{label}", make_test())


class MetadataParserFreshTests(unittest.TestCase):
    def test_multiline_description_preserves_line_breaks(self):
        parsed = pipeline_io.parse_metadata_text(
            "Long Description:\n第一行\n第二行\n\n第三行"
        )
        self.assertEqual(parsed["long"]["description"], "第一行\n第二行\n\n第三行")

    def test_text_before_first_heading_is_ignored(self):
        parsed = pipeline_io.parse_metadata_text("garbage\nLong Title: T")
        self.assertEqual(parsed, {"long": {"title": "T"}})

    def test_empty_heading_does_not_create_empty_field(self):
        self.assertEqual(pipeline_io.parse_metadata_text("Long Title:\n"), {})

    def test_repeated_heading_uses_latest_nonempty_value(self):
        parsed = pipeline_io.parse_metadata_text("Long Title: First\nLong Title: Second")
        self.assertEqual(parsed["long"]["title"], "Second")


    def test_markdown_prefixes_are_removed_only_from_heading(self):
        parsed = pipeline_io.parse_metadata_text("### Long Title: T\n### body")
        self.assertEqual(parsed["long"]["title"], "T\n### body")

    def test_colon_inside_inline_value_is_preserved(self):
        parsed = pipeline_io.parse_metadata_text("Long Title: A:B:C")
        self.assertEqual(parsed["long"]["title"], "A:B:C")

    def test_unrecognized_heading_does_not_start_section(self):
        self.assertEqual(pipeline_io.parse_metadata_text("SEO Title: X\nbody"), {})

    def test_metadata_filename_recognition_is_specific(self):
        positives = ["metadata.txt", "youtube_metadata.md", "title_description.txt", "标题简介.txt"]
        negatives = ["narration.txt", "description_only.txt", "title_only.txt", "readme.md"]
        for name in positives:
            self.assertTrue(pipeline_io._looks_like_metadata_file(Path(name)), name)
        for name in negatives:
            self.assertFalse(pipeline_io._looks_like_metadata_file(Path(name)), name)


class MetadataPrecedenceFreshTests(unittest.TestCase):
    def _file(self, base: Path, content: str):
        path = base / "metadata.txt"
        path.write_text(content, encoding="utf-8")
        return path

    def test_descriptor_dict_title_beats_metadata_file_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); self._file(base, "Long Title: file")
            raw = {"long_metadata": {"title": "dict"}, "metadata_file": "metadata.txt"}
            self.assertEqual(pipeline_io._metadata_from_raw(raw, base)["long"]["title"], "dict")

    def test_metadata_file_fills_missing_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); self._file(base, "Long Description: from-file")
            raw = {"long_metadata": {"title": "dict"}, "metadata_file": "metadata.txt"}
            self.assertEqual(
                pipeline_io._metadata_from_raw(raw, base)["long"],
                {"title": "dict", "description": "from-file"},
            )


    def test_non_string_descriptor_metadata_field_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            result = pipeline_io._metadata_from_raw({"long_metadata": {"title": 123}}, base)
            self.assertEqual(result, {})

    def test_missing_metadata_file_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline_io.Blocked):
                pipeline_io._metadata_from_raw({"metadata_file": "missing.txt"}, Path(tmp))

    def test_blank_metadata_file_adds_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); self._file(base, "")
            self.assertEqual(pipeline_io._metadata_from_raw({"metadata_file": "metadata.txt"}, base), {})


class AssetClassifierFreshTests(unittest.TestCase):
    def _classify(self, names):
        paths = [Path("/tmp") / name for name in names]
        def fake_info(path):
            return (1600, 900)
        with patch.object(pipeline_io, "image_info", side_effect=fake_info):
            return pipeline_io._classify_named_assets(paths)

    def test_chinese_clean_aliases_are_recognized(self):
        names = ["scene1_背景.png", "封面.png"]
        result = self._classify(names)
        self.assertIsNotNone(result)
        self.assertTrue(result["images"][0].endswith("scene1_背景.png"))

    def test_clean_wins_over_full_for_same_scene_key(self):
        result = self._classify([
            "scene1_clean.png", "scene1_full.png", "thumbnail.png",
        ])
        self.assertTrue(result["images"][0].endswith("scene1_clean.png"))

    def test_full_is_not_used_when_clean_absent(self):
        self.assertIsNone(self._classify(['scene1_full.png', 'thumbnail.png']))

    def test_two_thumbnails_make_roles_ambiguous(self):
        self.assertIsNone(self._classify([
            "scene1_clean.png", "thumbnail.png", "cover.png",
        ]))

    def test_unknown_landscape_asset_makes_roles_ambiguous(self):
        self.assertIsNone(self._classify([
            "scene1_clean.png", "thumbnail.png", "mystery.png",
        ]))

    def test_duplicate_clean_scene_key_is_rejected(self):
        self.assertIsNone(self._classify([
            "scene1_clean.png", "slide1_bg.png", "thumbnail.png",
        ]))


    def test_scene_numeric_sort_is_natural_not_lexicographic(self):
        result = self._classify([
            "scene10_clean.png", "scene2_clean.png", "thumbnail.png",
        ])
        self.assertEqual([Path(x).name for x in result["images"]], ["scene2_clean.png", "scene10_clean.png"])

    def test_scene_key_uses_first_number(self):
        self.assertEqual(pipeline_io._scene_key(Path("scene007_clean_v2.png")), "000007")

    def test_scene_key_without_number_removes_role_tokens(self):
        self.assertEqual(pipeline_io._scene_key(Path("alpha_clean_background.png")), "alpha")


class HandoffEnvelopeFreshTests(unittest.TestCase):
    def _ctx(self, base: Path):
        job = base / "job"; job.mkdir()
        return {"job": job, "input": {"job_id": "job-x"}}

    def _request(self, ctx, **kwargs):
        return stages.handoff(
            ctx, 2, "task", {"x": 1}, {"answer": ""},
            handoff_id="fresh", rules=[], **kwargs,
        )

    def test_missing_response_writes_request_then_handoffs(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._ctx(Path(tmp))
            with self.assertRaises(pipeline_io.Handoff):
                self._request(ctx)
            request = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")
            self.assertEqual(request["job_id"], "job-x")
            self.assertEqual(request["stage"], 2)
            self.assertIn("request_sha256", request)

    def test_identical_request_hash_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._ctx(Path(tmp))
            for _ in range(2):
                try: self._request(ctx)
                except pipeline_io.Handoff: pass
                (ctx["job"] / "handoffs/fresh.response.json").unlink(missing_ok=True)
            a = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")["request_sha256"]
            try: self._request(ctx)
            except pipeline_io.Handoff: pass
            b = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")["request_sha256"]
            self.assertEqual(a, b)

    def test_changed_input_changes_request_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._ctx(Path(tmp))
            try: self._request(ctx)
            except pipeline_io.Handoff: pass
            first = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")["request_sha256"]
            with self.assertRaises(pipeline_io.Handoff):
                stages.handoff(ctx, 2, "task", {"x": 2}, {"answer": ""}, handoff_id="fresh", rules=[])
            second = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")["request_sha256"]
            self.assertNotEqual(first, second)

    def test_stale_response_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._ctx(Path(tmp))
            with self.assertRaises(pipeline_io.Handoff):
                self._request(ctx)
            pipeline_io.write_json(ctx["job"] / "handoffs/fresh.response.json", {
                "request_sha256": "stale", "data": {"answer": "x"}
            })
            with self.assertRaises(pipeline_io.Handoff) as caught:
                self._request(ctx)
            self.assertEqual(caught.exception.data["code"], "MODEL_HANDOFF_STALE")

    def test_valid_response_returns_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._ctx(Path(tmp))
            try: self._request(ctx)
            except pipeline_io.Handoff: pass
            req = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")
            pipeline_io.write_json(ctx["job"] / "handoffs/fresh.response.json", {
                "request_sha256": req["request_sha256"], "data": {"answer": "ok"}
            })
            self.assertEqual(self._request(ctx), {"answer": "ok"})

    def test_response_data_must_be_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._ctx(Path(tmp))
            try: self._request(ctx)
            except pipeline_io.Handoff: pass
            req = pipeline_io.read_json(ctx["job"] / "handoffs/fresh.request.json")
            pipeline_io.write_json(ctx["job"] / "handoffs/fresh.response.json", {
                "request_sha256": req["request_sha256"], "data": []
            })
            with self.assertRaises(pipeline_io.Blocked) as caught:
                self._request(ctx)
            self.assertEqual(caught.exception.data["code"], "HANDOFF_SCHEMA")







