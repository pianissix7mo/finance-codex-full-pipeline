import sys
from unittest.mock import patch
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


def load_script(name):
    path = ROOT / 'scripts' / name
    spec = importlib.util.spec_from_file_location(name.replace('.py', ''), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


extractor = load_script('extract_input_zip.py')
cleanup = load_script('cleanup_completed_job.py')
preflight = load_script('preflight.py')


class BatchHelperTests(unittest.TestCase):
    def test_zip_extracts_without_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'job.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('narration.txt', 'hello')
                z.writestr('scene1_clean.png', b'fake')
            target = extractor.extract(archive, root)
            self.assertEqual((target / 'narration.txt').read_text(), 'hello')
            self.assertTrue((target / '.extracted-ok').is_file())

    def test_zip_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'bad.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('../escape.txt', 'no')
            with self.assertRaises(ValueError):
                extractor.extract(archive, root)


    def test_fish_starts_uncached_segments_in_one_parallel_batch(self):
        source = (ROOT / 'scripts/fish_tts.py').read_text(encoding='utf-8')
        self.assertIn('DEFAULT_CONCURRENCY = 4', source)
        self.assertNotIn('Fish voice preflight OK', source)
        self.assertNotIn('validate_manifest(manifest_path)', source)



if __name__ == '__main__':
    unittest.main()

class CurrentCleanupContractTests(unittest.TestCase):
    def test_cleanup_requires_confirmed_processing_and_preserves_only_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); run_id = 'run-1'
            job = root / 'work/jobs' / run_id; job.mkdir(parents=True)
            public = root / 'public/jobs' / run_id; public.mkdir(parents=True)
            inputs = {'provided_metadata': {}}
            fingerprint = cleanup.object_digest(inputs)[:20]
            inputs.update(job_id=fingerprint, input_fingerprint=fingerprint)
            state = {'run_id':run_id, 'inputs':inputs, 'input_fingerprint':fingerprint, 'stages':{}}
            cleanup.write_json(job/'pipeline_state.json', state)
            with self.assertRaises(cleanup.Blocked): cleanup.cleanup(root, run_id)
            ctx = {'run_id':run_id, 'privacy':'unlisted'}
            for stage, kind in cleanup.UPLOADS:
                video = job / ('final.mp4' if kind == 'long' else 'short.mp4'); video.write_bytes(b'media')
                meta = {'title':kind, 'description':'D'}
                cleanup.write_json(job/f'{kind}-metadata.json', meta)
                cleanup.write_json(job/f'{kind}-upload.json', {
                    **cleanup._upload_identity(ctx,stage,video,meta), 'ok':True,
                    'video_uploaded':True, 'video_id':'Abc12345678', 'channel':'finance',
                    'privacy':'unlisted', 'thumbnail_uploaded':True})
            with patch.object(cleanup, 'require_processing_complete',
                              side_effect=cleanup.Blocked('PROCESSING_PENDING','pending')):
                with self.assertRaises(cleanup.Blocked): cleanup.cleanup(root,run_id)
            self.assertTrue(job.is_dir())
            self.assertFalse((root/'work/receipts'/f'{run_id}.json').exists())
            with patch.object(cleanup, 'require_processing_complete', return_value={'processing_status':'PROCESSING_COMPLETED'}):
                cleanup.cleanup(root,run_id)
            self.assertFalse(job.exists()); self.assertFalse(public.exists())
            terminal=cleanup.read_json(root/'work/receipts'/f'{run_id}.json')
            self.assertEqual([x['kind'] for x in terminal['uploads']], [kind for _,kind in cleanup.UPLOADS])
            self.assertTrue(all(x['video_id']=='Abc12345678' for x in terminal['uploads']))

    def test_current_code_identity_includes_zip_and_cleanup_but_not_docs(self):
        self.assertIn('scripts/extract_input_zip.py', preflight.CORE_FILES)
        self.assertIn('scripts/cleanup_completed_job.py', preflight.CORE_FILES)
        self.assertFalse(any(path.startswith('skills/') for path in preflight.CORE_FILES))
        self.assertIn('skills/finance-remotion-video/SKILL.md', preflight.REFERENCE_FILES)
