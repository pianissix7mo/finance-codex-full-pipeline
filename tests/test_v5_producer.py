"""Unit tests for producer gates; official V2 validation is never mocked in production."""
import hashlib
import json
import tempfile
import subprocess
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from unittest import mock

from PIL import Image

import v5_producer as v5


class V5ProducerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def image(self, filename, color=(240, 240, 240), size=(1920, 1080)):
        path = self.root / filename
        Image.new('RGB', size, color).save(path)
        return path

    def spec(self, name='clean-001.png', content='原稿第1页'):
        spec = dict(name=name, source_slice=content, scene_heading='第一张图',
                    display_title='简明标题',
                    visual_prompt='16:9 editorial civic institutions; left 40% empty for cards; top visible title: 简明标题; single-line title within x=80-1840px in top 0-160px; cards y=224px; 64px clear gap; no fabricated documentary scenes',
                    prompt_version='clean-v5.6-short-title', generator='Image Generation',
                    generation_parameters={'aspect_ratio': '16:9'},
                    style='news_editorial', qa_profile='multigenre-clean-v5',
                    visual_plan={'format':'news_context','subject':'politics','question':'如何监督政府？',
                                 'hero_fact':'国会、法院、选民和媒体监督',
                                 'render_method':'imagegen_only','chart':None,
                                 'visual_language':'conceptual_editorial',
                                 'palette':'paper_ink','composition':'institutional_focus',
                                 'motifs':['parliament_building'],'sources':[]})
        file = self.root / 'spec.json'
        file.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
        return file

    def test_cache_hit_and_miss(self):
        image = self.image('original.png')
        spec = self.spec()
        self.assertFalse(v5.cache_get(self.root/'cache', spec, self.root/'clean-001.png')['cache_hit'])
        with self.assertRaises(v5.GateError):
            v5.cache_put(self.root/'cache', spec, image)
        inserted = v5.cache_put(self.root/'cache', spec, image, approved=True)
        self.assertFalse(inserted['cache_hit'])
        restored = v5.cache_get(self.root/'cache', spec, self.root/'clean-001.png')
        self.assertTrue(restored['cache_hit'])
        self.assertEqual(image.read_bytes(), (self.root/'clean-001.png').read_bytes())
        changed = self.spec(content='第1页变化')
        self.assertFalse(v5.cache_get(self.root/'cache', changed, self.root/'clean-001.png')['cache_hit'])

    def test_image_cache_blocks_photorealistic_or_old_qa(self):
        image = self.image('realistic.png')
        spec_path = self.spec()
        good = json.loads(spec_path.read_text(encoding='utf-8'))
        for change in (
            {'style': 'realistic'},
            {'qa_profile': 'long-clean-v1'},
            {'visual_prompt': '写实新闻摄影，办公室里人物正在开会'},
        ):
            with self.subTest(change=change):
                spec_path.write_text(json.dumps({**good, **change}, ensure_ascii=False),
                                     encoding='utf-8')
                with self.assertRaises(v5.GateError):
                    v5.cache_get(self.root/'cache', spec_path, self.root/'clean-001.png')
                with self.assertRaises(v5.GateError):
                    v5.cache_put(self.root/'cache', spec_path, image, approved=True)
        spec_path.write_text(json.dumps(good, ensure_ascii=False), encoding='utf-8')

    def test_clean_prompt_requires_display_title_and_card_safe_zone(self):
        spec = json.loads(self.spec().read_text(encoding='utf-8'))
        v5.asset_key(spec)
        for required in ('visible title: 简明标题', 'single-line title',
                         'top 0-160px', 'cards y=224px'):
            with self.subTest(required=required):
                bad = json.loads(json.dumps(spec))
                bad['visual_prompt'] = bad['visual_prompt'].replace(required, '')
                with self.assertRaises(v5.GateError):
                    v5.asset_key(bad)

    def test_redundant_prompt_literals_are_not_hard_gates(self):
        spec = json.loads(self.spec().read_text(encoding='utf-8'))
        spec['visual_prompt'] = spec['visual_prompt'].replace('x=80-1840px', '').replace('64px', '')
        self.assertTrue(v5.asset_key(spec))

    def test_display_title_may_shorter_than_frozen_heading_but_not_overflow(self):
        good = json.loads(self.spec().read_text(encoding='utf-8'))
        self.assertEqual(good['scene_heading'], '第一张图')
        self.assertEqual(good['display_title'], '简明标题')
        self.assertTrue(v5.asset_key(good))
        for bad_title in ('太长标题'*12, '标题\n第二行', '标题…'):
            with self.subTest(bad_title=bad_title):
                bad = json.loads(json.dumps(good))
                bad['display_title'] = bad_title
                bad['visual_prompt'] = bad['visual_prompt'].replace('简明标题', bad_title)
                with self.assertRaises(v5.GateError):
                    v5.asset_key(bad)

    def test_visual_qa_rejects_fake_documentary_style(self):
        folder, qa_path = self.make_package()
        result = {'hook_required': False, 'source_sha256': v5.sha256(folder/'original_narration.txt')}
        segments = [{'id': f's1-b{i}', 'scene_id': 'scene-001'} for i in range(1, 5)]
        report = json.loads(qa_path.read_text(encoding='utf-8'))
        for field in ('no_fake_documentary_ok', 'subject_visual_fit_ok',
                      'source_provenance_ok', 'verified_figures_ok', 'chart_geometry_ok',
                      'legibility_ok', 'no_generic_ai_art_ok', 'cross_slide_diversity_ok',
                      'single_line_title_ok', 'title_cards_clearance_ok', 'title_semantics_ok'):
            with self.subTest(field=field):
                bad = json.loads(json.dumps(report))
                bad['images']['clean-001.png'][field] = False
                with self.assertRaises(v5.GateError):
                    v5.validate_review(folder, bad, result, ['clean-001.png', 'thumbnail.png'], segments)
                del bad['images']['clean-001.png'][field]
                with self.assertRaises(v5.GateError):
                    v5.validate_review(folder, bad, result, ['clean-001.png', 'thumbnail.png'], segments)

    def test_hook_speech_survives_manifest_and_preflight(self):
        for with_hook in (True, False):
            with self.subTest(with_hook=with_hook):
                folder = self.root / ('hook' if with_hook else 'no-hook')
                folder.mkdir()
                hook = '【HOOK】\n\n[worried]开场第一段。\n\n[emphasis]开场第二段。\n\n' if with_hook else ''
                beats = ['[confident]第一段。', '第二段。', '[emphasis]第三段。', '第四段。']
                scene = '\n\n' + '\n\n'.join(beats) + '\n'
                narration = '完整视频标题\n副标题\n\n' + hook + 'Slide 1｜测试\n' + scene
                source = folder / 'original_narration.txt'
                source.write_text(narration, encoding='utf-8')
                frozen = source.read_bytes()
                offsets = [scene.index(beat) for beat in beats[1:]]
                cuts = folder / 'cuts.json'
                cuts.write_text(json.dumps({'scenes': [{'id': 'scene-001', 'cuts': offsets}],
                                            'tts_replacements': {}}), encoding='utf-8')
                manifest_path = folder / 'fish_manifest.json'
                # Uses the real official manifest validator, including tag integrity.
                v5.manifest_from_cuts(source, cuts, manifest_path)
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
                lines = narration.splitlines()
                excluded = manifest['excluded_heading_lines']
                for n, line in enumerate(lines, 1):
                    if line.startswith(('[worried]', '[emphasis]开场')):
                        self.assertNotIn(n, excluded)
                        self.assertIn(line, manifest['source_body_text'])
                self.assertEqual(manifest['segments'][0]['scene_id'], 'hook' if with_hook else 'scene-001')
                if with_hook:
                    self.assertEqual(manifest['segments'][0]['tts_text'],
                                     '[worried]开场第一段。\n\n[emphasis]开场第二段。')
                    (folder / 'hook.mp4').write_bytes(b'preflight checks presence only')
                cards = {'schema_version': 1, 'scenes': [{'id': 'scene-001', 'cards': [
                    {'text': text, 'fontSize': 38, 'emphasis_terms': [], 'count_up': False}
                    for text in ('第一段', '第二段', '第三段', '第四段')]}]}
                (folder / 'visual_cards.json').write_text(json.dumps(cards), encoding='utf-8')
                # Even the placeholder hook fixture must exercise the early
                # inspection path, without calling Fish or relying on audio timing.
                with mock.patch('pipeline.visual_assets.inspect_hook') as inspect:
                    self.assertEqual(v5.preflight(folder)['hook_required'], with_hook)
                    self.assertEqual(inspect.call_count, 1 if with_hook else 0)
                self.assertEqual(source.read_bytes(), frozen)

                if with_hook:
                    # Reject old manifests which silently exclude spoken Hook lines.
                    manifest['excluded_heading_lines'].append(lines.index('[worried]开场第一段。') + 1)
                    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
                    with self.assertRaisesRegex(v5.GateError, 'Incorrect excluded_heading_lines'):
                        v5.preflight(folder)

    def test_cache_never_overwrites_changed_asset(self):
        first = self.image('original.png')
        spec = self.spec()
        v5.cache_put(self.root/'cache', spec, first, approved=True)
        self.image('clean-001.png', color=(0, 0, 0))
        with self.assertRaises(v5.GateError):
            v5.cache_get(self.root/'cache', spec, self.root/'clean-001.png')

    def test_cache_refuses_wrong_ratio(self):
        source = self.image('original.png', size=(320, 200))
        with self.assertRaises(v5.GateError):
            v5.cache_put(self.root/'cache', self.spec(), source, approved=True)

    def test_cache_refuses_low_resolution_clean_even_if_16_9(self):
        source = self.image('lowres.png', size=(1280, 720))
        with self.assertRaisesRegex(v5.GateError, 'within 5%'):
            v5.cache_put(self.root/'cache', self.spec(), source, approved=True)

    def test_near_16_9_clean_within_five_percent_is_accepted_and_reused(self):
        # Do not force regeneration or resize for near-target clean images.
        for i, (width, height) in enumerate(((1824, 1026), (2016, 1134), (1920, 1040)), 1):
            with self.subTest(size=(width, height)):
                source = self.image(f'acceptable-{i}.png', size=(width, height))
                self.assertEqual(v5.check_png(source, final_clean=True)['width'], width)
        source = self.root / 'acceptable-1.png'
        spec = self.spec()
        self.assertTrue(v5.cache_put(self.root/'cache', spec, source, approved=True)['ok'])
        restored = self.root / 'out' / 'clean-001.png'
        self.assertTrue(v5.cache_get(self.root/'cache', spec, restored)['cache_hit'])
        self.assertEqual(Image.open(restored).size, (1824, 1026))

    def test_clean_more_than_five_percent_from_target_is_rejected(self):
        for i, dimensions in enumerate(((1823, 1026), (2017, 1134), (1920, 1025)), 1):
            with self.subTest(dimensions=dimensions):
                source = self.image(f'bad-{i}.png', size=dimensions)
                with self.assertRaisesRegex(v5.GateError, 'within 5%'):
                    v5.check_png(source, final_clean=True)

    def test_official_zip_size_gate_matches_producer(self):
        from pipeline.io import check_image, Blocked
        passing = self.image('studio-allowed.png', size=(1920, 1040))
        check_image(passing, clean=True)
        blocked = self.image('studio-rejected.png', size=(1823, 1026))
        with self.assertRaises(Blocked):
            check_image(blocked, clean=True)

    def test_metadata_hashtag_gate(self):
        path = self.root/'metadata.json'
        path.write_text(json.dumps({'long':{'title':'测试','description':'#一 #二 #三 #四 #五 #六 #七'}}), encoding='utf-8')
        with self.assertRaises(v5.GateError):
            v5.validate_metadata(path)
        path.write_text(json.dumps({'long':{'title':'测试','description':'#一 #二 #三 #四 #五 #六 #七 #八'}}), encoding='utf-8')
        self.assertEqual(v5.validate_metadata(path)['hashtags'], 8)

    def make_package(self):
        folder = self.root/'source';folder.mkdir()
        self.image('clean-001.png').replace(folder/'clean-001.png')
        self.image('thumbnail.png').replace(folder/'thumbnail.png')
        (folder/'original_narration.txt').write_text('视频标题\n', encoding='utf-8')
        for name in ('fish_manifest.json','visual_cards.json'):
            (folder/name).write_text('{}', encoding='utf-8')
        (folder/'metadata.json').write_text(json.dumps({'long':{'title':'测试','description':'#一 #二 #三 #四 #五 #六 #七 #八'}}), encoding='utf-8')
        (folder/'finance_input.json').write_text(json.dumps({
            'schema_version':2,'narration':'original_narration.txt', 'fish_manifest':'fish_manifest.json',
            'visual_cards':'visual_cards.json','thumbnail':'thumbnail.png','metadata':'metadata.json',
            'scenes':[{'id':'scene-001','clean_background':'clean-001.png'}]
        }),encoding='utf-8')
        (folder/'fish_manifest.json').write_text(json.dumps({'segments':[
            {'id':f's1-b{i}','scene_id':'scene-001'} for i in range(1,5)
        ]}),encoding='utf-8')
        common = dict(title_ok=True, composition_ok=True, topic_ok=True, science_ok=True,
                      no_fake_documentary_ok=True)
        qa = {
            'source_sha256': v5.sha256(folder/'original_narration.txt'),
            'images':{
                'clean-001.png':dict(sha256=v5.sha256(folder/'clean-001.png'),**common,
                                    subject_visual_fit_ok=True,source_provenance_ok=True,
                                    verified_figures_ok=True,chart_geometry_ok=True,
                                    legibility_ok=True,no_generic_ai_art_ok=True,
                                    cross_slide_diversity_ok=True,
                                    single_line_title_ok=True,title_cards_clearance_ok=True,
                                    title_semantics_ok=True),
                'thumbnail.png':dict(sha256=v5.sha256(folder/'thumbnail.png'),**common,
                                     real_person_portrait_ok=True,identity_accuracy_ok=True,
                                     portrait_relevance_ok=True,photographic_quality_ok=True),
            },
            'cards':{f's1-b{i}':{'facts_ok':True,'fit_ok':True} for i in range(1,5)},
            'metadata_ok':True,'hook':None,
        }
        qa_path = self.root/'review.json'
        qa_path.write_text(json.dumps(qa),encoding='utf-8')
        return folder,qa_path

    def test_package_exact_allowlist_and_official_gate(self):
        folder, qa = self.make_package()
        mock_preflight = {'ok':True, 'scenes':1, 'segments':4, 'cards':4, 'hook_required':False,
                          'title':'视频标题','source_sha256':v5.sha256(folder/'original_narration.txt')}
        with mock.patch.object(v5,'preflight',return_value=mock_preflight),\
             mock.patch.object(v5.subprocess,'run',return_value=subprocess.CompletedProcess(args=[],returncode=0,stdout='{"ok":true,"scenes":1}',stderr='')):
            # Validator location check must hold in a real repository.
            with mock.patch.object(v5,'ROOT',self.root):
                (self.root/'studio').mkdir();(self.root/'studio'/'validate_zip.py').write_text('# official stub for unit-test only')
                result = v5.package(folder,qa,self.root/'out')
                self.assertTrue(result['official_validation'])
                with __import__('zipfile').ZipFile(result['zip']) as archive:
                    self.assertEqual(set(archive.namelist()), set(v5.REQUIRED_FINAL)|{'clean-001.png'})
                (folder/'temporary.png').write_bytes(b'oops')
                with self.assertRaises(v5.GateError):
                    v5.package(folder,qa,self.root/'out')

    def test_hook_audio_duration_is_not_a_delivery_gate(self):
        folder, qa_path = self.make_package()
        (folder/'hook.mp4').write_bytes(b'mock-only video fixture')
        report = json.loads(qa_path.read_text(encoding='utf-8'))
        report['hook'] = {'validated': True}
        result = {'hook_required': True, 'source_sha256': v5.sha256(folder/'original_narration.txt')}
        segments = [{'id': f's1-b{i}', 'scene_id': 'scene-001'} for i in range(1, 5)]
        # Preflight has already decoded the HOOK MP4. Do not re-probe it
        # during the QA review, and do not gate ZIP delivery on Fish duration.
        with mock.patch('pipeline.visual_assets.inspect_hook') as inspector:
            v5.validate_review(folder, report, result, ['clean-001.png', 'thumbnail.png'], segments)
        inspector.assert_not_called()

        # Legacy reports remain importable even when old durations differ wildly:
        # the producer must not compare those values or request Fish audio.
        report['hook'] = {'validated': True, 'actual_audio_seconds': 900, 'video_seconds': 1}
        with mock.patch('pipeline.visual_assets.inspect_hook', return_value={'duration': 2.0}):
            v5.validate_review(folder, report, result, ['clean-001.png', 'thumbnail.png'], segments)

    def test_hook_review_rejects_unvalidated_qa(self):
        # Actual HOOK media inspection is a preflight requirement, tested by
        # test_hook_speech_survives_manifest_and_preflight. The review gate
        # independently requires an affirmative QA result.
        folder, qa_path = self.make_package()
        report = json.loads(qa_path.read_text(encoding='utf-8'))
        report['hook'] = {'validated': False}
        result = {'hook_required': True, 'source_sha256': v5.sha256(folder/'original_narration.txt')}
        segments = [{'id': f's1-b{i}', 'scene_id': 'scene-001'} for i in range(1, 5)]
        with self.assertRaisesRegex(v5.GateError, 'HOOK QA requires validated'):
            v5.validate_review(folder, report, result, ['clean-001.png', 'thumbnail.png'], segments)

    def test_semantic_gate_rejects_changed_asset(self):
        folder,qa_path=self.make_package()
        report=json.loads(qa_path.read_text())
        self.image('other.png',color=(0,0,0)).replace(folder/'clean-001.png')
        mock_preflight={'scenes':1,'hook_required':False,'source_sha256':v5.sha256(folder/'original_narration.txt')}
        with self.assertRaises(v5.GateError):
            v5.validate_review(folder, report, mock_preflight,['clean-001.png','thumbnail.png'],
                               [{'id':f's1-b{i}','scene_id':'scene-001'} for i in range(1,5)])


if __name__=='__main__':
    unittest.main()

