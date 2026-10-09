"""Current input boundaries: no cross-contract adoption, deterministic card injection."""
import argparse
import ast
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

from current_fixtures import fixture_discover, add_card_input

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from pipeline import stages
from pipeline.io import Blocked, digest, discover, read_json, write_json
import run_pipeline
from current_fixtures import current_ctx


class CurrentContractOnlyTests(unittest.TestCase):





    def test_state_and_handoff_schema_versions_remain_current(self):
        source=(ROOT/'scripts/run_pipeline.py').read_text()
        self.assertIn("'version': 4", (ROOT/'scripts/pipeline/concurrent_runner.py').read_text())
        self.assertIn("'version': 4",(ROOT/'scripts/pipeline/stages.py').read_text())


    def test_short_product_boundary(self):
        enabled=(ROOT/'scripts/pipeline/short.py').exists()
        self.assertEqual(len(stages.STAGES),16 if enabled else 12)
        self.assertEqual(stages.STAGES[-1][0],'UPLOAD_SHORT' if enabled else 'UPLOAD_LONG')
        if enabled:
            self.assertEqual([s[0] for s in stages.STAGES[12:]],['SHORT_IMAGES','SHORT_RENDER','SHORT_METADATA','UPLOAD_SHORT'])
        else:
            self.assertNotIn('short', (ROOT/'scripts/pipeline/stages.py').read_text().casefold().split('stages = [',1)[1].split(']',1)[0])

