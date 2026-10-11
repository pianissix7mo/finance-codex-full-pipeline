"""Offline safety tests for starting the next video at durable Remotion completion."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]

from pipeline.io import write_json
from studio.task_queue import TaskQueue
from studio.engine import Engine


class SyntheticPipeline:
    """Independent synthetic child controllers; NO Fish, render or network calls."""
    def __init__(self, root, behavior):
        self.jobs=root/'tasks'
        self.jobs.mkdir()
        self.behavior=behavior
        self.spawned=[]
        self.lock=threading.Lock()
    def save(self, path, config):
        write_json(path,config)
    def spawn(self, emitter):
        parent=self
        with self.lock:
            index=len(self.spawned)
            self.spawned.append(index)
        class Worker:
            def run(self, resume, on_render_confirmed):
                return parent.behavior(index, on_render_confirmed)
        return Worker()
    def release_worker(self, worker):
        pass


class RenderHandoffTests(unittest.TestCase):
    def make_queue(self, root, n):
        video=root/'video.zip'
        video.write_bytes(b'fixed ZIP input')
        queue=TaskQueue(root)
        queue.add([video]*n)
        return queue

    def test_b_starts_after_a_render_but_before_a_upload_finishes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);queue=self.make_queue(root,2)
            a_started=threading.Event()
            allow_a_render=threading.Event()
            b_started=threading.Event()
            a_uploaded=threading.Event()
            problems=[]
            def behavior(i, rendered):
                if i==0:
                    a_started.set()
                    if not allow_a_render.wait(4):raise AssertionError('missing render release')
                    rendered()
                    if not b_started.wait(4):raise AssertionError('B waited for A upload')
                    a_uploaded.set()
                else:
                    b_started.set()
                    self.assertFalse(a_uploaded.is_set())
                    rendered()
                return {'status':'uploaded_pending','video_url':'https://www.youtube.com/watch?v=Abc12345678'}
            engine=SyntheticPipeline(root,behavior)
            t=threading.Thread(target=lambda:run_queue(queue,engine,problems))
            t.start()
            try:
                self.assertTrue(a_started.wait(4))
                self.assertFalse(b_started.wait(.15),'B started before A render finished')
                allow_a_render.set()
                self.assertTrue(b_started.wait(4),'B did not start after render confirmation')
            finally:
                allow_a_render.set()
                t.join(8)
            self.assertFalse(t.is_alive())
            self.assertEqual(problems,[])
            self.assertTrue(a_uploaded.is_set())
            self.assertEqual([x['status'] for x in queue.tasks],['processing','processing'])

    def test_earlier_render_failure_never_starts_next_fish(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);queue=self.make_queue(root,3)
            def fail(index,rendered):
                self.assertEqual(index,0)
                raise ValueError('render interrupted before checkpoint')
            engine=SyntheticPipeline(root,fail)
            queue.run_all(engine,{},lambda *args:None,threading.Event())
            self.assertEqual(engine.spawned,[0])
            self.assertEqual([x['status'] for x in queue.tasks],['failed','queued','queued'])

    def test_no_missing_upload_receipt_counts_as_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);queue=self.make_queue(root,2)
            engine=SyntheticPipeline(root,lambda i,done:(done(),None)[1])
            queue.run_all(engine,{},lambda *args:None,threading.Event())
            # B can start at the render checkpoint even if A fails later.
            # Neither a missing upload receipt nor an upload failure is success.
            statuses=[x['status'] for x in queue.tasks]
            self.assertEqual(statuses[0],'failed')
            self.assertNotIn('completed',statuses)
            self.assertNotIn('processing',statuses)

    def test_max_three_inflight_controllers_even_when_render_finishes_fast(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);queue=self.make_queue(root,5)
            release=threading.Event()
            three_started=threading.Event()
            counts={'active':0,'max':0}
            lock=threading.Lock()
            def behavior(i,done):
                with lock:
                    counts['active']+=1
                    counts['max']=max(counts['active'],counts['max'])
                    if counts['active']==3:three_started.set()
                done()
                if not release.wait(6):raise AssertionError('release timed out')
                with lock:counts['active']-=1
                return {'status':'uploaded_pending','video_url':'https://www.youtube.com/watch?v=Abc12345678'}
            engine=SyntheticPipeline(root,behavior);errors=[]
            t=threading.Thread(target=lambda:run_queue(queue,engine,errors))
            t.start()
            try:
                self.assertTrue(three_started.wait(5))
                time.sleep(.15)
                with engine.lock:self.assertEqual(len(engine.spawned),3)
            finally:
                release.set()
                t.join(9)
            self.assertFalse(t.is_alive())
            self.assertEqual(errors,[])
            self.assertEqual(counts['max'],3)
            self.assertEqual(len(engine.spawned),5)

    def test_shared_abort_propagates_to_all_video_controllers(self):
        with tempfile.TemporaryDirectory() as folder:
            engine=Engine(folder,None,lambda *args:None)
            a=engine.spawn(lambda *args:None)
            b=engine.spawn(lambda *args:None)
            self.assertIs(a._abort,b._abort)
            engine.request_abort()
            with self.assertRaises(ValueError):a.require_active()
            with self.assertRaises(ValueError):b.require_active()
            engine.release_worker(a);engine.release_worker(b)
            self.assertEqual(len(engine._workers),1)


def run_queue(queue, engine, errors):
    try:
        queue.run_all(engine,{},lambda *args:None,threading.Event())
    except BaseException as e:
        errors.append(type(e).__name__+': '+str(e))


if __name__=='__main__':
    unittest.main()
