import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scripts import final_visual_qa as vqa
from scripts import remotion_studio as studio
from scripts import run_long_pipeline as controller
from scripts.pipeline import rendering


class RemotionRuntimeTests(unittest.TestCase):
    def test_package_dependencies_are_exactly_pinned(self):
        rendering.validate_pinned_package(Path(__file__).resolve().parents[1])

    def test_studio_recognizes_only_codex_recovery_classes(self):
        self.assertTrue(studio._known_watcher_failure("EMFILE: too many open files, watch"))
        self.assertTrue(studio._known_network_failure("uv_interface_addresses returned operation not permitted"))
        self.assertFalse(studio._known_watcher_failure("ordinary TypeScript compile error"))

    def test_render_long_always_passes_generated_props(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            props = root / "job.json"
            props.write_text("{}", encoding="utf-8")
            output = root / "final.mp4"
            commands = []

            def fake_run(command, *_args, **_kwargs):
                commands.append(command)
                output.write_bytes(b"video")

            with patch.object(rendering, "ensure_remotion_runtime", return_value={"cli": "/x/remotion", "browser": None, "browser_args": []}), \
                 patch.object(rendering, "_run_remotion", side_effect=fake_run):
                rendering.render_long(root, props, output)
            self.assertIn("--props", commands[0])
            self.assertEqual(commands[0][commands[0].index("--props") + 1], str(props))


class FinalVisualQATests(unittest.TestCase):
    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        prezip = root / "work/prezip"
        prezip.mkdir(parents=True)
        public = root / "public"
        bgdir = public / "jobs/current"
        bgdir.mkdir(parents=True)
        (prezip / "source_lock.json").write_text(json.dumps({"slide_count": 1}), encoding="utf-8")
        cards = [{"text": f"Card {i}", "fontSize": 38, "emphasis_terms": [], "count_up": False} for i in range(1, 5)]
        (prezip / "visual_cards.json").write_text(json.dumps({"schema_version": 1, "scenes": [{"id": "scene-001", "cards": cards}]}), encoding="utf-8")
        Image.new("RGB", (1920, 1080), (20, 30, 40)).save(bgdir / "clean_scene_001.png")
        blocks = []
        for i, (x, y, w, h) in enumerate(vqa.EXPECTED_GEOMETRY):
            blocks.append({"x": x, "y": y, "width": w, "height": h, "fontSize": 38, "text": f"Card {i+1}"})
        props = root / "remotion-job.json"
        props.write_text(json.dumps({
            "audio": "jobs/current/final-voice.m4a",
            "durationInFrames": 300,
            "scenes": [{"id": "scene-001", "background": "jobs/current/clean_scene_001.png", "startFrame": 0, "durationInFrames": 300, "blocks": blocks}],
            "captions": [{"text": "hello", "startFrame": 30, "endFrame": 60}],
        }), encoding="utf-8")
        video = root / "final.mp4"
        video.write_bytes(b"video")
        return temp, root, prezip, public, props, video

    def test_structural_visual_audit_passes_bound_scene(self):
        fixture = self.fixture()
        self.addCleanup(fixture[0].cleanup)
        _, _, prezip, public, props, _ = fixture
        result = vqa.structural_audit(props, prezip, public)
        self.assertTrue(result["ok"], result["issues"])

    def test_structural_visual_audit_catches_third_line(self):
        fixture = self.fixture()
        self.addCleanup(fixture[0].cleanup)
        _, _, prezip, public, props, _ = fixture
        data = json.loads(props.read_text(encoding="utf-8"))
        data["scenes"][0]["blocks"][0]["text"] = "a\nb\nc"
        props.write_text(json.dumps(data), encoding="utf-8")
        result = vqa.structural_audit(props, prezip, public)
        self.assertFalse(result["ok"])
        self.assertIn("CARD_LINE_LIMIT", {issue["code"] for issue in result["issues"]})

    def test_model_receipt_is_bound_to_video_props_and_evidence(self):
        fixture = self.fixture()
        self.addCleanup(fixture[0].cleanup)
        _, root, _, _, props, video = fixture
        evidence = root / "evidence.json"
        evidence.write_text(json.dumps({"scenes": [{"id": "scene-001"}]}), encoding="utf-8")
        receipt = root / "final-visual-qa.json"
        receipt.write_text(json.dumps({
            "schema_version": 1,
            "status": "passed",
            "final_mp4_sha256": vqa.sha256(video),
            "remotion_job_sha256": vqa.sha256(props),
            "evidence_sha256": vqa.sha256(evidence),
            "checks": {name: "passed" for name in vqa.REQUIRED_MODEL_CHECKS},
            "scenes": [{"id": "scene-001", "status": "passed"}],
        }), encoding="utf-8")
        self.assertEqual(vqa.validate_model_receipt(receipt, evidence, video, props)["status"], "passed")
        video.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            vqa.validate_model_receipt(receipt, evidence, video, props)


class StageGraphTests(unittest.TestCase):
    def test_long_only_graph_and_visual_qa_gate(self):
        self.assertEqual(len(controller.STAGES), 19)
        self.assertEqual(controller.STAGES[15], "FINAL_VISUAL_QA")
        self.assertEqual(controller.STAGES[17], "UPLOAD_LONG")
        self.assertNotIn("SHORT", " ".join(controller.STAGES))


if __name__ == "__main__":
    unittest.main()
