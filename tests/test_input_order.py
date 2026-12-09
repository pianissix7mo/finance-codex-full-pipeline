"""Offline regression tests for natural ZIP input ordering in both EXEs."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT / "scripts"), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from studio.input_order import filename_sort_key
from studio.task_queue import TaskQueue
from fish_audio_only import collect_inputs


class InputOrderTests(unittest.TestCase):
    def test_numbers_ranges_chinese_and_case(self):
        names = ["第100-110集.zip", "第11-12集.zip", "第2-3集.zip",
                 "Episode10.zip", "episode2.ZIP", "Episode1.zip"]
        self.assertEqual(sorted(names, key=filename_sort_key),
                         ["Episode1.zip", "episode2.ZIP", "Episode10.zip",
                          "第2-3集.zip", "第11-12集.zip", "第100-110集.zip"])
        ties = ["2.zip", "02.zip", "002.zip"]
        self.assertEqual(sorted(ties, key=filename_sort_key),
                         sorted(reversed(ties), key=filename_sort_key))

    def test_video_import_preserves_existing_manual_order_and_schedule(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = [root / f"Episode{i}.zip" for i in (100, 2, 11, 1, 3)]
            for file in files:
                file.touch()
            queue = TaskQueue(root / "queue")
            queue.add(files[:3])
            self.assertEqual([Path(t["zip"]).name for t in queue.tasks],
                             ["Episode2.zip", "Episode11.zip", "Episode100.zip"])
            queue.move(queue.tasks[2]["id"], -1)
            ids = [t["id"] for t in queue.tasks]
            queue.set_bulk_schedule(ids, ["a", "b", "c"])
            queue.add(list(reversed(files[3:])))
            expected = ["Episode2.zip", "Episode100.zip", "Episode11.zip",
                        "Episode1.zip", "Episode3.zip"]
            self.assertEqual([Path(t["zip"]).name for t in queue.tasks], expected)
            self.assertEqual([t["id"] for t in queue.tasks[:3]], ids)
            self.assertEqual([t["publish_at"] for t in queue.tasks[:3]], ["a", "b", "c"])
            reopened = TaskQueue(root / "queue")
            self.assertEqual([Path(t["zip"]).name for t in reopened.tasks], expected)

    def test_audio_direct_inputs_and_multiple_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "folder"
            nested = folder / "nested"
            nested.mkdir(parents=True)
            files = [root / "Episode100.zip", nested / "Episode2.zip",
                     folder / "Episode11.zip", root / "Episode1.zip"]
            for file in files:
                file.touch()
            output = root / "output"
            result = collect_inputs(files, output)
            self.assertEqual([file.name for file, _ in result],
                             ["Episode1.zip", "Episode2.zip", "Episode11.zip", "Episode100.zip"])
            result = collect_inputs([files[0], folder, files[3], files[1]], output)
            self.assertEqual([file.name for file, _ in result],
                             ["Episode1.zip", "Episode2.zip", "Episode11.zip", "Episode100.zip"])
            self.assertEqual(result[1][1], Path("nested/Episode2.zip"))
            self.assertEqual(result[2][1], Path("Episode11.zip"))


if __name__ == "__main__":
    unittest.main()
