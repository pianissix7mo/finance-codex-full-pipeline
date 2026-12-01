"""Producer checks use the same Stage 3 input loader as Studio."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_style3_delivery import check_delivery


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.photos = self.base / "approved"
        self.photos.mkdir()
        for i in range(1, 5):
            folder = self.photos if i <= 3 else self.base
            Image.new("RGB", (1920, 1080), (i * 50, 0, 0)).save(folder / f"slide{i}.png")
        Image.new("RGB", (1280, 720), "blue").save(self.base / "thumbnail.jpg")

    def package(self, cover=True, description="车间里的变化。\n#生产"):
        target = self.base / "video.zip"
        with ZipFile(target, "w") as archive:
            lines = ["测试标题"]
            for i in range(1, 5):
                lines.extend([f"### Slide {i}", "[serious]工厂里的设备正在运转。"])
                name = f"slide{i}.png"
                source = self.photos / name
                archive.write(source if source.exists() else self.base / name, name)
            archive.writestr("original_narration.txt", "\n".join(lines))
            archive.writestr("metadata.json", json.dumps({"long": {"title": lines[0], "description": description}}))
            if cover:
                archive.write(self.base / "thumbnail.jpg", "thumbnail.jpg")
        return target

    def test_fraction_rounds_up_and_approved_bytes_survive(self):
        target = self.package()
        self.assertEqual(check_delivery(target, self.photos)["approved_photo_slides"], [1, 2, 3])
        (self.photos / "slide3.png").rename(self.base / "slide3.png")
        with self.assertRaisesRegex(ValueError, "need 3"):
            check_delivery(target, self.photos)
        Image.new("RGB", (1920, 1080), "pink").save(self.photos / "slide3.png")
        with self.assertRaisesRegex(ValueError, "differs"):
            check_delivery(target, self.photos)

    def test_low_resolution_cover_and_description(self):
        for kwargs, message in [({"cover": False}, "thumbnail"),
                                ({"description": "车间纪实。"}, "hashtag"),
                                ({"description": "#生产"}, "written description")]:
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, message):
                check_delivery(self.package(**kwargs), self.photos)
        Image.new("RGB", (320, 180), "green").save(self.photos / "slide1.png")
        with self.assertRaisesRegex(ValueError, "insufficient pixels"):
            check_delivery(self.package(), self.photos)

    def test_expected_tts_cannot_pass_as_ordinary(self):
        with self.assertRaisesRegex(ValueError, "no audio imported"):
            check_delivery(self.package(), self.photos, require_precomputed_tts=True)
