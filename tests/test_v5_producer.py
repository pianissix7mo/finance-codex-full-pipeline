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

    def image(self, filename, color=(240, 240, 240), size=(320, 180)):
        path = self.root / filename
        Image.new('RGB', size, color).save(path)
        return path

    def spec(self, name='clean-001.png', content='原稿第1页'):
        spec = dict(name=name, source_slice=content, scene_heading='第一张图',
                    visual_prompt='写实摄影，左侧留白，右侧人物', prompt_version='v5.0',
                    generator='ImageGen', generation_parameters={'aspect_ratio': '16:9'},
                    style='realistic', qa_profile='long-clean-v1')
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
        qa = {
            'source_sha256': v5.sha256(folder/'original_narration.txt'),
            'images':{name: dict(sha256=v5.sha256(folder/name),
                                 title_ok=True,composition_ok=True,topic_ok=True,science_ok=True)
                      for name in ['clean-001.png','thumbnail.png']},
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
        with mock.patch('pipeline.visual_assets.inspect_hook', return_value={'duration': 2.0}) as inspector:
            v5.validate_review(folder, report, result, ['clean-001.png', 'thumbnail.png'], segments)
        inspector.assert_called_once_with(folder/'hook.mp4')

        # Legacy reports remain importable even when old durations differ wildly:
        # the producer must not compare those values or request Fish audio.
        report['hook'] = {'validated': True, 'actual_audio_seconds': 900, 'video_seconds': 1}
        with mock.patch('pipeline.visual_assets.inspect_hook', return_value={'duration': 2.0}):
            v5.validate_review(folder, report, result, ['clean-001.png', 'thumbnail.png'], segments)

    def test_hook_mp4_inspection_is_still_required(self):
        folder, qa_path = self.make_package()
        report = json.loads(qa_path.read_text(encoding='utf-8'))
        report['hook'] = {'validated': True}
        result = {'hook_required': True, 'source_sha256': v5.sha256(folder/'original_narration.txt')}
        segments = [{'id': f's1-b{i}', 'scene_id': 'scene-001'} for i in range(1, 5)]
        with mock.patch('pipeline.visual_assets.inspect_hook', side_effect=v5.GateError('invalid MP4')):
            with self.assertRaisesRegex(v5.GateError, 'invalid MP4'):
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
