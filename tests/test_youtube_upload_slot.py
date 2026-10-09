"""Upload slot regression: no multiple simultaneous media uploads in one Work sandbox."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pipeline.concurrency import upload_slot
from pipeline.concurrent_runner import _stage_resource


class FinanceUploadSlotTests(unittest.TestCase):
    def test_two_independent_uploads_are_serialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entered = threading.Event()
            waits = []
            def later():
                with upload_slot(root, on_wait=lambda: waits.append("wait")):
                    entered.set()
            with upload_slot(root):
                thread = threading.Thread(target=later, daemon=True)
                thread.start()
                time.sleep(.12)
                self.assertFalse(entered.is_set())
            thread.join(timeout=3)
            self.assertTrue(entered.is_set())
            self.assertEqual(waits, ["wait"])

    def test_upload_stage_owns_slot_but_processing_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            events = []
            stages = [("OTHER", "", "")] * 16
            stages[11] = ("UPLOAD_LONG", "", "")
            stages[15] = ("UPLOAD_SHORT", "", "")
            runner = SimpleNamespace(STAGES=stages,
                                     emit=lambda event, **kwargs: events.append(event))
            context = {"root": root, "run_id": "job-1"}
            with _stage_resource(runner, 11, context):
                self.assertIn("UPLOAD_SLOT_ACQUIRED", events)
                with _stage_resource(runner, 12, context):
                    self.assertNotIn("UPLOAD_SLOT_WAIT", events)
            self.assertIn("UPLOAD_SLOT_RELEASED", events)

if __name__ == "__main__":
    unittest.main()
