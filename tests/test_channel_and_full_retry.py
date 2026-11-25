"""Offline regression tests: channel selection and one safe full-pipeline retry."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from studio.app import App
from studio.cache import reset_task_cache_for_retry
from studio.task_queue import TaskQueue


class FakeCombo:
    def __init__(self):
        self.index = -1
        self.values = []
    def current(self, index=None):
        if index is not None:
            self.index = index
        return self.index
    def __setitem__(self, key, value):
        assert key == 'values'
        self.values = value
    def set(self, value):
        self.index = -1


class ChannelSelectionTests(unittest.TestCase):
    def test_user_channel_survives_refresh_and_profile_reorder(self):
        app = App.__new__(App)
        app.profiles = SimpleNamespace(data={
            'last': {'channels': 'old', 'fish': 'fish'},
            'fish': [{'id': 'fish', 'name': 'Fish'}],
            'channels': [
                {'id': 'old', 'name': 'Old', 'channel_id': 'UC_old', 'status': 'verified'},
                {'id': 'new', 'name': 'New', 'channel_id': 'UC_new', 'status': 'verified'},
            ],
        })
        app.account, app.channel = FakeCombo(), FakeCombo()
        app.refresh_voices = lambda: None
        app.busy = True
        app.refresh()
        self.assertEqual(app.channel.current(), 0)
        app.channel.current(1)
        app.remember_channel()
        app.refresh()
        self.assertEqual(app.profiles.data['channels'][app.channel.current()]['id'], 'new')
        app.profiles.data['channels'].reverse()
        app.refresh()
        self.assertEqual(app.profiles.data['channels'][app.channel.current()]['id'], 'new')


class SafeResetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.task_id = 'a' * 32
        self.run_id = 'desktop-' + self.task_id
        self.root = self.base / 'runtime' / 'frozen-build'
        self.job = self.root / 'work' / 'jobs' / self.run_id
        self.public = self.root / 'public' / 'jobs' / self.run_id
        self.job.mkdir(parents=True)
        self.public.mkdir(parents=True)
        self.config = {'run_id': self.run_id, 'runtime': str(self.root),
                       'state': str(self.job / 'pipeline_state.json')}
        (self.job / 'pipeline_state.json').write_text(
            json.dumps({'run_id': self.run_id, 'stages': {'8': {'status': 'failed'}}}))
        (self.job / 'final.mp4').write_bytes(b'temporary media')
        (self.public / 'frame.png').write_bytes(b'frame')

    def test_only_the_failed_video_generated_files_are_deleted(self):
        original = self.base / 'original.zip'
        original.write_bytes(b'original')
        other = self.root / 'work' / 'jobs' / ('desktop-' + 'b'*32)
        other.mkdir()
        (other / 'keep.txt').write_text('another active video')
        self.assertTrue(reset_task_cache_for_retry(self.base, self.task_id, self.config))
        self.assertFalse(self.job.exists())
        self.assertFalse(self.public.exists())
        self.assertTrue(original.exists())
        self.assertTrue((other / 'keep.txt').exists())

    def test_pending_fish_blocks_replay_without_deleting_files(self):
        tts = self.job / 'tts'
        tts.mkdir()
        (tts / 'beat.pending').write_text('unknown paid request')
        with self.assertRaisesRegex(ValueError, 'Fish Audio'):
            reset_task_cache_for_retry(self.base, self.task_id, self.config)
        self.assertTrue((self.job / 'final.mp4').exists())

    def test_possible_youtube_upload_blocks_replay(self):
        (self.job / 'stage_11.external-attempt.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'YouTube'):
            reset_task_cache_for_retry(self.base, self.task_id, self.config)
        self.assertTrue((self.job / 'pipeline_state.json').exists())
        (self.job / 'stage_11.external-attempt.json').unlink()
        (self.job / 'pipeline_state.json').write_text(
            json.dumps({'run_id': self.run_id, 'stages': {'11': {'status': 'failed'}}}))
        with self.assertRaisesRegex(ValueError, '上传'):
            reset_task_cache_for_retry(self.base, self.task_id, self.config)

    def test_path_mismatch_cannot_delete_unrelated_run(self):
        changed = dict(self.config, run_id='desktop-' + 'b'*32)
        with self.assertRaises(ValueError):
            reset_task_cache_for_retry(self.base, self.task_id, changed)
        self.assertTrue(self.job.exists())


class FullRetryQueueTests(unittest.TestCase):
    def run_case(self, fail_twice, cached_audio=False):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            video = base / 'original.zip'
            video.write_bytes(b'original ZIP')
            queue = TaskQueue(base)
            queue.add([video, video])
            task_id = queue.tasks[0]['id']
            run_id = 'desktop-' + task_id
            root = base / 'runtime' / 'snapshot'
            job = root / 'work' / 'jobs' / run_id
            calls = []
            events = []

            class Engine:
                def __init__(self):
                    self.jobs = base / 'tasks'
                    self.jobs.mkdir(exist_ok=True)
                def save(self, path, config):
                    path.write_text(json.dumps(config))
                def spawn(self, forward):
                    engine = self
                    class Worker:
                        def run(self, resume, on_render_confirmed):
                            config = json.loads(resume.read_text())
                            calls.append(config)
                            if len(calls) == 1:
                                job.mkdir(parents=True)
                                (job / 'pipeline_state.json').write_text(json.dumps({
                                    'run_id': run_id, 'stages': {'8': {'status': 'failed'}, **({str(n): {'status': 'completed'} for n in (4, 5, 6, 7)} if cached_audio else {})}}))
                                (job / 'partial.mp4').write_bytes(b'partial')
                                config.update(runtime=str(root),
                                              state=str(job / 'pipeline_state.json'))
                                engine.save(resume, config)
                                raise ValueError('render failed')
                            if len(calls) == 2:
                                assert job.exists() == cached_audio, 'retry must preserve completed audio checkpoints'
                                assert config['channel']['channel_id'] == 'UC_selected'
                                assert config['publish_at'] == '2027-01-01T12:00:00Z'
                                assert ('state' in config) == cached_audio
                                if fail_twice:
                                    raise ValueError('render failed again')
                            on_render_confirmed()
                            return {'status': 'uploaded_pending',
                                    'video_url': 'https://www.youtube.com/watch?v=Abc12345678'}
                    return Worker()
                def release_worker(self, worker):
                    pass

            # Prevent starting a second synthetic video once the first task finishes.
            queue.tasks[1]['status'] = 'completed'
            queue.tasks[0]['publish_at'] = '2027-01-01T12:00:00Z'
            engine = Engine()
            queue.run_all(engine, {
                'channel': {'channel_id': 'UC_selected'}, 'gpu': 'Auto'
            }, lambda *args: events.append(args), threading.Event())
            self.assertEqual(len(calls), 2)
            self.assertEqual(queue.tasks[0]['retry_count'], 1)
            self.assertEqual(queue.tasks[0]['status'],
                             'failed' if fail_twice else 'processing')
            if fail_twice:
                self.assertIn('重做一次仍失败', queue.tasks[0]['stage'])
            self.assertTrue(video.exists())

    def test_safe_failure_gets_one_complete_retry(self):
        self.run_case(False)

    def test_render_retry_reuses_paid_audio(self):
        self.run_case(False, cached_audio=True)

    def test_second_failure_stops_without_third_attempt(self):
        self.run_case(True)


if __name__ == '__main__':
    unittest.main()
