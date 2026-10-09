import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pipeline.concurrency import (  # noqa: E402
    RENDER_CPU_CREDITS,
    RENDER_CREDITS_PER_JOB,
    RENDER_CONCURRENCY,
    fish_slot,
    dependency_install_lock,
    _lock_dir,
    job_lock,
    render_slot,
)
from pipeline.concurrent_runner import _resume_command  # noqa: E402
import preflight  # noqa: E402
import process_voice  # noqa: E402


class PipelineConcurrencyTests(unittest.TestCase):
    def test_same_job_is_exclusive_but_different_jobs_are_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_a = root / 'work/jobs/a'
            job_b = root / 'work/jobs/b'
            job_a.mkdir(parents=True)
            job_b.mkdir(parents=True)
            with job_lock(job_a):
                with self.assertRaises(BlockingIOError):
                    with job_lock(job_a):
                        pass
                with job_lock(job_b):
                    pass

    def test_fish_allows_only_one_job_at_a_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entered = threading.Event()

            def second_job():
                with fish_slot(root):
                    entered.set()

            with fish_slot(root):
                worker = threading.Thread(target=second_job, daemon=True)
                worker.start()
                time.sleep(0.1)
                self.assertFalse(entered.is_set())
            worker.join(timeout=2)
            self.assertTrue(entered.is_set())

    def test_render_policy_is_fixed_two_plus_two(self):
        self.assertEqual(RENDER_CPU_CREDITS, 4)
        self.assertEqual(RENDER_CREDITS_PER_JOB, 2)
        self.assertEqual(RENDER_CONCURRENCY, 2)

    def test_two_renders_run_and_third_waits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first_cm = render_slot(root)
            second_cm = render_slot(root)
            first = first_cm.__enter__()
            second = second_cm.__enter__()
            first_released = False
            second_released = False
            try:
                self.assertEqual(first['concurrency'], 2)
                self.assertEqual(second['concurrency'], 2)
                self.assertEqual(first['credits'], 2)
                self.assertEqual(second['credits'], 2)
                self.assertFalse(set(first['slots']) & set(second['slots']))
                self.assertEqual(set(first['slots']) | set(second['slots']), {0, 1, 2, 3})

                entered = threading.Event()
                acquired = []

                def third_render():
                    with render_slot(root, poll_seconds=0.01) as lease:
                        acquired.append(lease)
                        entered.set()

                worker = threading.Thread(target=third_render, daemon=True)
                worker.start()
                time.sleep(0.1)
                self.assertFalse(entered.is_set())

                first_cm.__exit__(None, None, None)
                first_released = True
                worker.join(timeout=2)
                self.assertTrue(entered.is_set())
                self.assertEqual(acquired[0]['concurrency'], 2)
                self.assertEqual(acquired[0]['credits'], 2)
                self.assertTrue(acquired[0]['waited'])
            finally:
                if not first_released:
                    first_cm.__exit__(None, None, None)
                if not second_released:
                    second_cm.__exit__(None, None, None)

    def test_resume_command_is_bound_to_job_local_state(self):
        root = Path('/repo')
        state = root / 'work/jobs/run-123/pipeline_state.json'
        command = _resume_command(root, state)
        self.assertIn('--state work/jobs/run-123/pipeline_state.json', command)

    def test_preflight_identity_covers_concurrency_implementation(self):
        for path in (
            'scripts/pipeline/concurrency.py',
            'scripts/pipeline/concurrent_runner.py',
        ):
            self.assertIn(path, preflight.CORE_FILES)

    def test_entrypoints_no_longer_take_repository_wide_pipeline_lock(self):
        runner = (SCRIPTS / 'run_pipeline.py').read_text(encoding='utf-8')
        cleanup = (SCRIPTS / 'cleanup_completed_job.py').read_text(encoding='utf-8')
        self.assertNotIn("work/pipeline.lock", runner)
        self.assertNotIn("work/pipeline.lock", cleanup)

    def test_post_processing_speed_range(self):
        self.assertEqual((process_voice.SPEED_MIN, process_voice.SPEED_MAX), (1.08, 1.11))



    def test_git_worktrees_share_resource_locks(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / 'repo'
            second = Path(tmp) / 'branch'
            first.mkdir()
            subprocess.run(['git','init','-q',str(first)],check=True)
            subprocess.run(['git','-C',str(first),'config','user.email','test@example.com'],check=True)
            subprocess.run(['git','-C',str(first),'config','user.name','Test'],check=True)
            (first/'init').write_text('x')
            subprocess.run(['git','-C',str(first),'add','init'],check=True)
            subprocess.run(['git','-C',str(first),'commit','-qm','init'],check=True)
            subprocess.run(['git','-C',str(first),'worktree','add','-qb','other',str(second)],check=True)
            self.assertEqual(_lock_dir(first), _lock_dir(second))

    def test_independent_clones_share_finance_resource_slots(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            clones = [Path(tmp)/'a', Path(tmp)/'b']
            for clone in clones:
                clone.mkdir()
                subprocess.run(['git','init','-q',str(clone)],check=True)
                subprocess.run(['git','-C',str(clone),'remote','add','origin',
                                'https://github.com/pianissix7mo/youtube-short-publisher.git'],check=True)
            self.assertEqual(_lock_dir(clones[0]), _lock_dir(clones[1]))
            entered = threading.Event()
            def second():
                with fish_slot(clones[1]):
                    entered.set()
            with fish_slot(clones[0]):
                worker = threading.Thread(target=second,daemon=True)
                worker.start()
                time.sleep(0.1)
                self.assertFalse(entered.is_set())
            worker.join(timeout=2)
            self.assertTrue(entered.is_set())

    def test_dependency_repair_serializes_only_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            acquired = threading.Event()
            def repair():
                with dependency_install_lock(root): acquired.set()
            with dependency_install_lock(root):
                worker = threading.Thread(target=repair, daemon=True)
                worker.start()
                time.sleep(0.1)
                self.assertFalse(acquired.is_set())
                with fish_slot(root): pass
            worker.join(timeout=2)
            self.assertTrue(acquired.is_set())

    def test_checkpoint_requires_exact_path_and_never_writes_global_state(self):
        import run_pipeline
        from pipeline.io import Blocked
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / 'work/jobs/r1'
            state = job / 'pipeline_state.json'
            job.mkdir(parents=True)
            run_pipeline._save_state(state, {'run_id':'r1'}, job)
            self.assertFalse((Path(tmp) / 'work/pipeline_state.json').exists())
            self.assertEqual(run_pipeline._load_authoritative_state(state)['run_id'], 'r1')
            with self.assertRaises(Blocked):
                run_pipeline._save_state(Path(tmp)/'work/pipeline_state.json', {}, job)
            with self.assertRaises(Blocked):
                run_pipeline._state_path(SimpleNamespace(state=None))

    def test_cleanup_and_runner_only_use_job_lock(self):
        runner = (SCRIPTS / 'run_pipeline.py').read_text()
        cleanup = (SCRIPTS / 'cleanup_completed_job.py').read_text()
        self.assertNotIn("work/pipeline.lock", runner + cleanup)
        self.assertNotIn('fcntl.flock', runner + cleanup)


    def test_speed_and_docs_match_single_post_process(self):
        import fish_tts
        self.assertEqual(fish_tts.request_body('hello','voice')['prosody']['speed'], 1.0)
        voice = (SCRIPTS / 'process_voice.py').read_text()
        self.assertEqual(voice.count('atempo='), 1)
        self.assertEqual((process_voice.SPEED_MIN, process_voice.SPEED_MAX), (1.08, 1.11))

if __name__ == '__main__':
    unittest.main()
