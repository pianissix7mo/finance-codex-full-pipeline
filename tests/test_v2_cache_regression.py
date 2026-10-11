"""Focused no-network regression checks for the Windows V2 user workflow."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from fish_tts import exact_display_text, strip_slide_headings
from studio.task_queue import TaskQueue
from studio.cache import clean_all_cache


class FishDisplayContract(unittest.TestCase):
    def test_original_space_and_newlines_are_unchanged(self):
        source=' 如果一家公司的市盈率只有7倍多。\n\n今天我们来看看排名。'
        self.assertEqual(exact_display_text({'display_text':source}),source)
        self.assertNotEqual(strip_slide_headings(source),source)
    def test_empty_display_is_rejected(self):
        with self.assertRaises(ValueError):
            exact_display_text({'display_text':'   \n'})

class CacheAndQueue(unittest.TestCase):
    def test_emergency_cleanup_clears_cache_and_entire_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            first,second=root/'first.zip',root/'second.zip'
            first.write_bytes(b'original ZIP 1')
            second.write_bytes(b'original ZIP 2')
            directory=root/'app'
            queue=TaskQueue(directory)
            queue.add([first,second])
            queue.tasks[0].update(status='failed',publish_at='2026-10-09T12:00:00Z')
            queue.tasks[1].update(status='completed',url='https://www.youtube.com/watch?v=completed')
            queue.save()
            (directory/'runtime'/'commit'/'work').mkdir(parents=True)
            (directory/'runtime'/'commit'/'work'/'tts.mp3').write_bytes(b'cache')
            (directory/'tasks').mkdir()
            (directory/'tasks'/'x.json').write_text('{}',encoding='utf-8')
            result=clean_all_cache(directory,queue)
            self.assertEqual(result,{'cleared':2})
            self.assertFalse((directory/'runtime').exists())
            self.assertFalse((directory/'tasks').exists())
            self.assertEqual(queue.tasks,[])
            self.assertEqual(TaskQueue(directory).tasks,[])
            self.assertEqual(first.read_bytes(),b'original ZIP 1')
            self.assertEqual(second.read_bytes(),b'original ZIP 2')

    def test_emergency_cleanup_refuses_active_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/'video.zip';source.write_bytes(b'zip')
            directory=root/'app'
            queue=TaskQueue(directory)
            queue.add([source])
            queue.tasks[0]['status']='running'
            queue.save()
            (directory/'runtime').mkdir()
            with self.assertRaises(ValueError):
                clean_all_cache(directory,queue)
            self.assertTrue((directory/'runtime').exists())
            self.assertEqual(len(queue.tasks),1)
            self.assertTrue(source.is_file())

    def test_any_failure_stops_batch_before_next_paid_fish(self):
        class FakeEngine:
            def __init__(self, jobs):
                self.jobs=jobs; self.jobs.mkdir(parents=True,exist_ok=True)
                self.emit=lambda kind,value: None
                self.calls=0
            def save(self,path,config):
                import json
                path.write_text(json.dumps(config),encoding='utf8')
            def run(self,resume):
                self.calls+=1
                raise ValueError('intentional stage-6 failure')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            a,b=root/'a.zip',root/'b.zip'
            a.write_bytes(b'a');b.write_bytes(b'b')
            queue=TaskQueue(root/'app');queue.add([a,b])
            engine=FakeEngine(root/'app'/'tasks')
            events=[]
            queue.run_all(engine,{},lambda name,data:events.append((name,data)),threading.Event())
            self.assertEqual(engine.calls,1)
            self.assertEqual([t['status'] for t in queue.tasks],['failed','queued'])
            self.assertTrue(any(x[0]=='status' and '队列已停止' in x[1] for x in events))


if __name__ == '__main__':
    unittest.main()
