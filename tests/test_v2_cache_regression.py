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
    def test_one_click_cache_preserves_zip_and_resets_failed_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            zip_path=root/'video.zip';zip_path.write_bytes(b'source ZIP')
            directory=root/'app'
            queue=TaskQueue(directory)
            queue.add([zip_path])
            old_id=queue.tasks[0]['id']
            queue.tasks[0].update(status='failed',publish_at='2026-10-09T12:00:00Z')
            queue.save()
            (directory/'runtime'/'commit'/'work').mkdir(parents=True)
            (directory/'runtime'/'commit'/'work'/'tts.mp3').write_bytes(b'cache')
            (directory/'tasks').mkdir()
            (directory/'tasks'/'x.json').write_text('{}',encoding='utf8')
            result=clean_all_cache(directory,queue)
            self.assertEqual(result,{'reset':1,'completed':0})
            self.assertFalse((directory/'runtime').exists())
            self.assertFalse((directory/'tasks').exists())
            self.assertEqual(zip_path.read_bytes(),b'source ZIP')
            current=queue.tasks[0]
            self.assertNotEqual(current['id'],old_id)
            self.assertEqual(current['status'],'queued')
            self.assertEqual(current['zip'],str(zip_path.resolve()))
            self.assertNotIn('publish_at',current)
            self.assertEqual(TaskQueue(directory).tasks[0]['id'],current['id'])

    def test_completed_record_remains_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'movie.zip';path.write_bytes(b'zip')
            queue=TaskQueue(Path(tmp)/'app');queue.add([path])
            queue.tasks[0].update(status='completed',url='https://www.youtube.com/watch?v=completed',title='Done')
            queue.save()
            clean_all_cache(Path(tmp)/'app',queue)
            self.assertEqual(queue.tasks[0]['status'],'completed')
            self.assertEqual(queue.tasks[0]['url'],'https://www.youtube.com/watch?v=completed')

    def test_clear_queue_does_not_delete_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'movie.zip';path.write_bytes(b'zip')
            queue=TaskQueue(Path(tmp)/'app');queue.add([path])
            (Path(tmp)/'app'/'runtime').mkdir()
            queue.clear_queue()
            self.assertEqual(queue.tasks,[])
            self.assertTrue((Path(tmp)/'app'/'runtime').is_dir())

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
