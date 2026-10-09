"""Production-path regressions; no paid TTS, model dispatch or upload is invoked."""
import argparse
import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fish_tts
import run_pipeline
from pipeline import stages
from current_fixtures import add_card_input
from pipeline.io import Blocked, Handoff, digest, object_digest, read_json, write_json
from pipeline.runtime import recovery_guidance


class MetadataBeforeFishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job = self.root/'work/jobs/fixture-run'
        self.public = self.root/'public/jobs/fixture-run'
        self.job.mkdir(parents=True)
        self.public.mkdir(parents=True)
        self.narration = self.root/'narration.txt'
        self.narration.write_text('第一句。第二句。第三句。第四句。')
        assets = []
        for name in ('clean.png', 'thumbnail.png'):
            path = self.root/name
            path.write_bytes(name.encode())
            assets.append({'path':str(path), 'sha256':digest(path)})
        self.inputs = {
            'narration':str(self.narration), 'narration_sha256':digest(self.narration),
            'scenes':[{'id':'scene-001', **assets[0], 'clean_background':assets[0]['path'], 'clean_sha256':assets[0]['sha256']}],
            'thumbnail':assets[1], 'overrides':{}, 'provided_metadata':{}, 'order_source':'descriptor',
        }
        fingerprint = object_digest(self.inputs)[:20]
        self.inputs.update(job_id=fingerprint, input_fingerprint=fingerprint)
        self.ctx = {'root':ROOT, 'job':self.job, 'public':self.public, 'run_id':'fixture-run', 'input':self.inputs, 'privacy':'unlisted'}
        self.planning = {
            'excluded_heading_lines':[], 'closing_in_source':False,
            'segments':[{'id':f'seg-00{i}', 'scene_id':'scene-001', 'display_text':text,
                         'tts_text':text, 'tts_replacements':[]}
                        for i, text in enumerate(('第一句。','第二句。','第三句。','第四句。'), 1)],
            'long_metadata':{'title':'valid title', 'description':'description', 'hashtags':['fixture']},
        }

    def plan(self, planning):
        try:
            stages.manifest(add_card_input(self.ctx))
        except Handoff:
            pass
        request = read_json(self.job/'handoffs/stage_2_plan.request.json')
        write_json(self.job/'handoffs/stage_2_plan.response.json', {'request_sha256':request['request_sha256'], 'data':planning})
        try:
            return stages.manifest(add_card_input(self.ctx))
        except Handoff as exc:
            if exc.data.get('handoff_id') != 'card_numeric_truth':
                raise
            review = read_json(self.job/'handoffs/card_numeric_truth.request.json')
            write_json(self.job/'handoffs/card_numeric_truth.response.json',
                       {'request_sha256':review['request_sha256'], 'data':review['response_schema']})
            return stages.manifest(add_card_input(self.ctx))



    def test_invalid_generated_metadata_fails_before_stage2a_completion(self):
        for kind, field, value in [('long_metadata','title','x'*101)]:
            with self.subTest(kind=kind):
                planning = copy.deepcopy(self.planning)
                planning[kind][field] = value
                with self.assertRaises(Blocked):
                    self.plan(planning)
                self.assertFalse((self.job/'stage-2a-plan.json').exists())
                self.assertFalse((self.job/'tts').exists())

    def test_valid_metadata_freezes_with_supplied_precedence(self):
        self.inputs['provided_metadata'] = {'long':{'title':'supplied title'}}
        self.plan(self.planning)
        saved = read_json(self.job/'stage-2a-plan.json')
        self.assertEqual(saved['long_metadata']['title'], 'supplied title')
        self.assertIn('#fixture', saved['long_metadata']['description'])
        with patch.object(stages, '_finalize_metadata', side_effect=AssertionError('must reuse frozen metadata')):
            self.assertEqual(stages.frozen_metadata(self.ctx, saved), saved['long_metadata'])







class FishConnectRecoveryTests(unittest.TestCase):
    def run_fish(self, base, effects):
        manifest = base/'manifest.json'
        write_json(manifest, {'segments':[{'id':f'seg-00{i}','scene_id':'scene-001',
            'display_text':str(i), 'tts_text':str(i)} for i in (1,2)]})
        with patch.object(sys, 'argv', ['fish_tts.py',str(manifest),'--out',str(base/'tts'),'--resume']), \
             patch.dict(os.environ, {'FISH_AUDIO_API_KEY':'fixture-key','FISH_AUDIO_REFERENCE_ID':'fixture-voice','FISH_TTS_CONCURRENCY':'1'}), \
             patch.object(fish_tts, 'ffprobe_duration', return_value=1.0), \
             patch.object(fish_tts.time, 'sleep'), patch.object(fish_tts, 'synthesize', side_effect=effects) as synth:
            result = fish_tts.main()
            return result, synth.call_count

    def test_first_and_bulk_connect_failures_retry_and_resume_reuses_all_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            result, count = self.run_fish(base, [requests.ConnectTimeout(), b'first', requests.ConnectTimeout(), b'second'])
            self.assertEqual((result, count), (0, 4))
            self.assertFalse(list((base/'tts').glob('*.pending')))
            result, count = self.run_fish(base, AssertionError('completed Fish must never be replayed'))
            self.assertEqual((result, count), (0, 0))

    def test_exhausted_connect_failure_leaves_no_pending_and_next_resume_can_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with self.assertRaises(requests.ConnectTimeout):
                self.run_fish(base, [requests.ConnectTimeout()]*(fish_tts.CONNECT_MAX_ATTEMPTS*2))
            self.assertFalse(list((base/'tts').glob('*.pending')))
            self.assertEqual(self.run_fish(base, [b'first',b'second']), (0,2))

    def test_read_timeout_disconnect_and_process_uncertainty_preserve_pending(self):
        for exception in (requests.ReadTimeout(), requests.ConnectionError(), OSError('process I/O')):
            for bulk in (False, True):
                with self.subTest(error=type(exception).__name__, bulk=bulk), tempfile.TemporaryDirectory() as tmp:
                    base = Path(tmp)
                    effects = [b'first', exception] if bulk else [exception]
                    with self.assertRaises(type(exception)):
                        self.run_fish(base, effects)
                    self.assertEqual(len(list((base/'tts').glob('*.pending'))), 1)
                    with self.assertRaisesRegex(RuntimeError, 'uncertain'):
                        self.run_fish(base, AssertionError('uncertain Fish must never be replayed'))


class ControllerActionTests(unittest.TestCase):
    def test_operational_failures_never_infer_permission(self):
        for stage in (4,11):
            for code in ('COMMAND_TIMEOUT','PUBLISHER_HTTP','UPLOAD_UNCONFIRMED','RECONCILE_IDENTITY'):
                result = recovery_guidance({'code':code,'message':'401/403 OAuth error','authorization_required':True}, stage)
                self.assertFalse(result['user_interaction_required'])
                self.assertFalse(result['authorization_required'])
                self.assertEqual(result['action'], 'REPORT_OPERATIONAL_ERROR')

    def test_hydration_handoff_and_real_challenge_have_distinct_actions(self):
        self.assertEqual(recovery_guidance({'code':'RUNTIME_AUTO_HYDRATION_PENDING'},4)['action'], 'AUTO_HYDRATE')
        self.assertEqual(recovery_guidance({'code':'MODEL_HANDOFF_REQUIRED'},2)['action'], 'EXECUTE_HANDOFF')
        result = recovery_guidance({'code':'PLATFORM_APPROVAL','authorization_required':True,'challenge_id':'observed'},11)
        self.assertEqual(result['action'], 'PLATFORM_ACTION_REQUIRED')

    def test_normal_fish_long_guards_emit_auto_continue_without_consent(self):
        output = io.StringIO()
        with patch('sys.stdout', output), patch.object(run_pipeline, '_ensure_python_module'), \
             patch.object(run_pipeline, '_require_command'), patch.object(run_pipeline, '_require_runtime_credential'):
            for stage in (4,11):
                run_pipeline.guard_stage(stage, {'privacy':'unlisted'})
        markers = [json.loads(line.split(' ',2)[2]) for line in output.getvalue().splitlines()]
        self.assertEqual(len(markers),2)
        self.assertTrue(all(item['action']=='AUTO_CONTINUE' and item['consent_checkpoint'] is False for item in markers))


if __name__ == '__main__':
    unittest.main()
