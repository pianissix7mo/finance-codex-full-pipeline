"""Long-only input and production-run lifecycle regressions, without external calls."""
import argparse
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from current_fixtures import fixture_discover, add_card_input

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import run_pipeline
from pipeline import stages
from pipeline.io import Blocked, Handoff, discover, read_json, write_json


class LongOnlyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.package = self.root / 'package'
        self.package.mkdir()
        (self.package / 'narration.txt').write_text('第一句。第二句。第三句。第四句。')
        for name in ('scene1_clean.png', 'thumbnail.png'):
            Image.new('RGB', (160, 90)).save(self.package / name)
        self.inputs = fixture_discover(self.root, input_dir=self.package)
        self.args = argparse.Namespace(state=None, resume=False, invalidate_from=None,
            reconcile_stage=None, receipt=None,
            input_manifest=None, input_dir=None)

    def test_minimal_descriptor_and_directory_have_same_contract(self):
        descriptor = self.package / 'input.json'
        write_json(descriptor, {'narration':'narration.txt', 'images':['scene1_clean.png'],
                               'thumbnail':'thumbnail.png'})
        explicit = fixture_discover(self.root, descriptor=descriptor)
        self.assertEqual(explicit['scenes'], self.inputs['scenes'])
        self.assertEqual(explicit['provided_metadata'], {})
        self.assertEqual(set(explicit), set(self.inputs))
        self.assertEqual(run_pipeline._validate_resume_input_snapshot(explicit), explicit)

    def test_fresh_minimal_package_passes_real_cli_dry_run(self):
        import shutil
        checkout = self.root / 'checkout'
        shutil.copytree(ROOT, checkout, ignore=shutil.ignore_patterns('.git', '__pycache__', 'node_modules', 'work', 'public'))
        subprocess.run(['git', 'init', '-qb', 'feature/windows-local-oneclick-no-llm', checkout], check=True)
        for key, value in [('user.name', 'Test'), ('user.email', 'test@example.com')]:
            subprocess.run(['git', '-C', checkout, 'config', key, value], check=True)
        subprocess.run(['git', '-C', checkout, 'add', '.'], check=True)
        subprocess.run(['git', '-C', checkout, 'commit', '-qm', 'fixture'], check=True)
        subprocess.run(['git', '-C', checkout, 'remote', 'add', 'origin', str(checkout)], check=True)
        result = subprocess.run([sys.executable, '-B', checkout/'scripts/run_pipeline.py',
            '--dry-run', '--input-dir', self.package], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PIPELINE_DRY_RUN_OK', result.stdout)
        self.assertIn('STAGE_11_UPLOAD_LONG_CHECK', result.stdout)
        self.assertNotIn('STAGE_12_', result.stdout)

    def test_planning_requests_only_long_metadata(self):
        job = self.root / 'job'; job.mkdir()
        ctx = {'root':ROOT, 'job':job, 'input':self.inputs, 'run_id':'fixture'}
        with self.assertRaises(Handoff):
            stages.manifest(ctx)
        request = read_json(job / 'handoffs/stage_2_plan.request.json')
        self.assertIn('long_metadata', request['response_schema'])
        self.assertEqual(set(request['response_schema']), {'excluded_heading_lines','closing_in_source',
            'segments','long_metadata','card_numeric_reviews'})









if __name__ == '__main__':
    unittest.main()

