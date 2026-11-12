"""Windows sleep requests are active-work scoped; idle GUI does not inhibit sleep."""
from contextlib import contextmanager
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from studio import app as studio_app
from studio.app import App


class SleepLifecycleTests(unittest.TestCase):
    def test_idle_gui_main_does_not_hold_power_request(self):
        with patch("studio.app._run_app", return_value="closed") as gui, \
             patch("pipeline.power.keep_awake", side_effect=AssertionError("idle GUI must not inhibit sleep")):
            self.assertEqual(studio_app.main(), "closed")
            gui.assert_called_once_with()

    def test_worker_requests_awake_only_during_real_work(self):
        events = []

        @contextmanager
        def guard():
            events.append("acquire")
            try:
                yield
            finally:
                events.append("release")

        app = App.__new__(App)
        app.closing = False
        app.busy = False
        app.started = None
        app.render_percentage = Mock()
        app.render_progress_label = Mock()
        app.action_states = Mock()
        app.emit = Mock()

        with patch("pipeline.power.keep_awake", side_effect=guard), \
             patch("studio.app.threading.Thread") as thread:
            # Execute the background worker deterministically without a GUI.
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
            app.worker(lambda: events.append("work"))
            self.assertEqual(events, ["acquire", "work", "release"])
            app.busy = False
            app.worker(lambda: events.append("quiet-work"), quiet=True)
            self.assertEqual(events, ["acquire", "work", "release", "quiet-work"])

    def test_processing_probe_guard_is_released_before_idle_poll(self):
        events = []

        @contextmanager
        def guard():
            events.append("acquire")
            try:
                yield
            finally:
                events.append("release")

        app = App.__new__(App)
        app.task_queue = Mock()
        app.task_queue.tasks = [{"id": "video-1", "status": "processing", "stage": ""}]
        app.task_queue.lock = threading.RLock()
        app.processing_stop = threading.Event()
        app.emit = Mock()
        app.engine = Mock()
        app.engine.finalize_processing.side_effect = (
            lambda task_id: events.append("probe") or {"status": "pending"}
        )

        def finish_wait(seconds):
            self.assertEqual(seconds, 30)
            self.assertEqual(events, ["acquire", "probe", "release"])
            app.processing_stop.set()

        app.processing_stop.wait = finish_wait
        with patch("pipeline.power.keep_awake", side_effect=guard):
            app._processing_loop()
        app.engine.finalize_processing.assert_called_once_with("video-1")

    def test_no_pending_processing_leaves_windows_sleep_untouched(self):
        app = App.__new__(App)
        app.task_queue = Mock()
        app.task_queue.tasks = []
        app.task_queue.lock = threading.RLock()
        app.processing_stop = threading.Event()
        app.processing_stop.wait = lambda seconds: app.processing_stop.set()
        with patch("pipeline.power.keep_awake", side_effect=AssertionError("no active processing")):
            app._processing_loop()


if __name__ == "__main__":
    unittest.main()
