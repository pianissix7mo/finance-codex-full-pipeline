"""Stage 2 must complete both saved handoffs before freezing production input."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from pipeline import stages
from pipeline.io import Blocked, Handoff, digest, read_json, write_json
from current_fixtures import card_data


class SemanticCardReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        job = root / 'job'
        job.mkdir()
        narration = root / 'narration.txt'
        texts = ['每一股盈利六美元。', '上涨百分之六。', '两个季度。', '最后一句。']
        narration.write_text(''.join(texts), encoding='utf-8')
        cards = card_data(['scene-001'])
        for card, text in zip(cards['scenes'][0]['cards'],
                              ['1 股盈利6美元', '+6%', '2 个季度', '最后一句']):
            card['text'] = text
        path = root / 'visual_cards.json'
        write_json(path, cards)
        self.card_sha = digest(path)
        self.ctx = {'root': root, 'job': job, 'input': {
            'job_id': 'fixture', 'narration': str(narration),
            'scenes': [{'id': 'scene-001'}],
            'visual_cards': {'path': str(path), 'sha256': self.card_sha},
            'provided_metadata': {
                'long': {'title': 'L', 'description': 'LD'},
                'short': {'title': 'S', 'description': 'SD'}},
            'overrides': {}}}
        self.plan = {'excluded_heading_lines': [], 'closing_in_source': False,
                     'segments': [{'id': f'seg-{i}', 'scene_id': 'scene-001',
                                   'display_text': text, 'tts_text': text,
                                   'tts_replacements': []}
                                  for i, text in enumerate(texts, 1)]}

    def respond(self, handoff_id, data):
        folder = self.ctx['job'] / 'handoffs'
        request = read_json(folder / (handoff_id + '.request.json'))
        write_json(folder / (handoff_id + '.response.json'),
                   {'request_sha256': request['request_sha256'], 'data': data})
        return request

    def reach_review(self):
        with self.assertRaises(Handoff) as caught:
            stages.manifest(self.ctx)
        self.assertEqual(caught.exception.data['handoff_id'], 'stage_2_plan')
        plan_request = read_json(self.ctx['job'] / 'handoffs/stage_2_plan.request.json')
        self.assertTrue(all((ROOT / rule).is_file() for rule in plan_request['rules']))
        self.respond('stage_2_plan', self.plan)
        with self.assertRaises(Handoff) as caught:
            stages.manifest(self.ctx)
        self.assertEqual(caught.exception.data['handoff_id'], 'card_numeric_truth')
        self.assertFalse((self.ctx['job'] / 'manifest.json').exists())
        request = read_json(self.ctx['job'] / 'handoffs/card_numeric_truth.request.json')
        self.assertTrue(all((ROOT / rule).is_file() for rule in request['rules']))
        return request, {'reviews': copy.deepcopy(request['response_schema']['reviews'])}

    def test_two_handoffs_accept_semantic_verdict_preserve_copy_and_reuse_hash(self):
        request, review = self.reach_review()
        scene = request['inputs']['scenes'][0]
        self.assertEqual(scene['narration'], ' '.join(s['display_text'] for s in self.plan['segments']))
        self.assertEqual([c['text'] for c in scene['cards']],
                         ['1 股盈利6美元', '+6%', '2 个季度', '最后一句'])
        self.respond('card_numeric_truth', review)
        outputs = stages.manifest(self.ctx)
        self.assertEqual([p.name for p in outputs], ['manifest.json', 'stage-2a-plan.json'])
        before = [digest(p) for p in outputs]
        stages.manifest(self.ctx)
        self.assertEqual(before, [digest(p) for p in outputs])
        self.assertEqual(request, read_json(self.ctx['job'] / 'handoffs/card_numeric_truth.request.json'))
        self.assertEqual(self.card_sha, digest(self.ctx['input']['visual_cards']['path']))

    def test_unsupported_verdict_blocks_before_manifest_or_fish(self):
        _, review = self.reach_review()
        review['reviews'][1].update(supported=False, reason='direction unsupported')
        self.respond('card_numeric_truth', review)
        with self.assertRaises(Blocked) as caught:
            stages.manifest(self.ctx)
        self.assertEqual(caught.exception.data['code'], 'CARD_NUMERIC_TRUTH')
        self.assertFalse((self.ctx['job'] / 'manifest.json').exists())
        self.assertFalse((self.ctx['job'] / 'tts').exists())
        self.assertEqual(self.card_sha, digest(self.ctx['input']['visual_cards']['path']))

    def test_missing_reordered_nonboolean_or_wrong_scene_verdict_is_rejected(self):
        _, valid = self.reach_review()
        variants = [
            {'reviews': valid['reviews'][:3]},
            {'reviews': list(reversed(valid['reviews']))},
            copy.deepcopy(valid), copy.deepcopy(valid)]
        variants[2]['reviews'][0]['supported'] = 'true'
        variants[3]['reviews'][0]['scene_id'] = 'scene-002'
        for review in variants:
            with self.subTest(review=review):
                self.respond('card_numeric_truth', review)
                with self.assertRaises(Blocked) as caught:
                    stages.manifest(self.ctx)
                self.assertEqual(caught.exception.data['code'], 'CARD_NUMERIC_REVIEW_SCHEMA')
                self.assertFalse((self.ctx['job'] / 'manifest.json').exists())

