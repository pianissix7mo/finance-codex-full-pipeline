"""Regression tests for bilingual image/video slides and paired Fish profiles."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]

from pipeline.contract import load_input, verify_snapshot
from pipeline.io import Blocked, read_json, write_json
from pipeline.stages import bind_slideshow
from pipeline.rendering import prepare_remotion
from studio.store import Profiles
import fish_tts
from validate_manifest import TAG_RE, validate_fish_tag_positions
from pipeline.slideshow_fish import build_slide_segment


class MemoryVault:
    def __init__(self):
        self.secrets = {}
    def put(self, name, value):
        self.secrets[name] = value
    def get(self, name):
        return self.secrets[name]
    def delete(self, name):
        self.secrets.pop(name, None)


def fixture(folder: Path, first_video=False):
    folder.mkdir()
    (folder/'original_narration.txt').write_text(
        '# Amazing discoveries\n\n'
        '### 【Slide 1｜First discovery】\n'
        '[excited]In 2026, the discovery changed the field.\n\n'
        '### 【Slide 2｜Second discovery】\n'
        'Researchers found 3.5 billion examples.\n', encoding='utf-8',
    )
    if first_video:
        subprocess.run([
            'ffmpeg','-nostdin','-y','-v','error','-f','lavfi',
            '-i','color=c=blue:s=640x360:r=30:d=1.0',
            '-f','lavfi','-i','sine=frequency=450:duration=1.0',
            '-shortest','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',
            str(folder/'slide1.mp4'),
        ], check=True, capture_output=True, timeout=90)
    else:
        Image.new('RGB',(640,360),color='#556677').save(folder/'slide1.png')
    Image.new('RGB',(640,360),color='#334455').save(folder/'slide2.jpg')
    (folder/'metadata.json').write_text(
        json.dumps({'long': {'title': 'Amazing discoveries',
                             'description': 'An overview of two discoveries.'}}),
        encoding='utf-8',
    )
    return folder


class SlideshowContractTests(unittest.TestCase):
    def test_free_form_fish_tags_survive_zip_manifest_and_request_not_captions(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            cues = [
                '[soft tone]', '[speaking slowly, almost hesitant]',
                '[低声说]', '[停顿 2 秒]', '[像在二百年前讲故事]',
                '[B2B announcer, pitch up]', '[long pause]',
            ]
            body = ''.join(cues[:3]) + '2026年，这项历史发现改变了整个领域。' + ''.join(cues[3:]) + '研究人员继续工作。'
            caption = '2026年，这项历史发现改变了整个领域。研究人员继续工作。'
            source = folder/'original_narration.txt'
            source.write_text(
                '# 历史发现与研究\n\n### Slide 1｜发现\n' + body
                + '\n\n### Slide 2｜后续\n研究人员公布了更多历史资料。\n',
                encoding='utf-8',
            )
            frozen = source.read_bytes()
            load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            segment = manifest['segments'][0]
            self.assertEqual(manifest['language'], 'zh')
            self.assertEqual(segment['display_text'], caption)
            self.assertEqual(segment['tts_text'], body)
            self.assertEqual(source.read_bytes(), frozen)
            request = fish_tts.request_body(body, 'voice', display_text=caption, language='zh')['text']
            self.assertEqual(TAG_RE.findall(request), cues)
            self.assertIn('二零二六年', request)
            self.assertNotIn('BtoB announcer', request)
            self.assertEqual(fish_tts.request_body(body, 'voice', language='en')['text'], body)

    def test_free_form_tags_still_enforce_original_positions(self):
        body = '[soft tone]第一句话。[低声说，慢一点]第二句话。'
        segment = build_slide_segment(1, body)
        self.assertEqual(segment['display_text'], '第一句话。第二句话。')
        validate_fish_tag_positions(body, [segment])
        segment['tts_text'] = '第一句话。[soft tone][低声说，慢一点]第二句话。'
        with self.assertRaisesRegex(ValueError, 'original source positions'):
            validate_fish_tag_positions(body, [segment])

    def test_numeric_brackets_are_not_fish_tags(self):
        self.assertEqual(TAG_RE.findall('[1, 2] [42] [pause] [低声说]'), ['[pause]', '[低声说]'])

    def test_input_manifest_english_captions_and_unmodified_image_source(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            folder=fixture(base/'input')
            job=base/'job'
            result=load_input(folder,ROOT,job,visual_theme='style3')
            verify_snapshot(result)
            self.assertEqual(result['mode'],'slideshow')
            self.assertEqual(len(result['scenes']),2)
            self.assertTrue(Path(result['thumbnail']['path']).is_file())
            manifest=read_json(job/'manifest.json')
            self.assertEqual(manifest['language'],'en')
            self.assertEqual([s['scene_id'] for s in manifest['segments']],
                             ['scene-001','scene-002'])
            self.assertEqual(manifest['segments'][0]['display_text'],
                             'In 2026, the discovery changed the field.')
            self.assertEqual(manifest['segments'][0]['tts_text'],
                             '[excited]In 2026, the discovery changed the field.')
            self.assertEqual(read_json(job/'manifest-validation.json')['manifest_sha256'],
                             result['fish_manifest']['sha256'])
            self.assertEqual(result['provided_metadata']['long']['title'],'Amazing discoveries')
            (folder/'slide2.jpg').write_bytes(b'changed')
            with self.assertRaises(Blocked):
                verify_snapshot(result)

    def test_chinese_zip_uses_existing_fish_numeric_normalization(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            body1 = '[emphasis]2026年，RTX5090上市，性能提升0.25%，设备功率为3.59GW。'
            body2 = '研究团队公布了更多测试结果，第二季度将展示具体数据和新产品。'
            (folder/'original_narration.txt').write_text(
                '# 科技突破与芯片新闻\n\n'
                '### Slide 1｜数字与性能\n' + body1 + '\n\n'
                '### Slide 2｜后续进展\n' + body2 + '\n',
                encoding='utf-8',
            )
            result = load_input(folder, ROOT, base/'job', visual_theme='style3')
            verify_snapshot(result)
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['language'], 'zh')
            segment = manifest['segments'][0]
            self.assertEqual(segment['tts_text'], body1)
            self.assertEqual(segment['display_text'], body1.replace('[emphasis]', ''))
            spoken = fish_tts.request_body(
                segment['tts_text'], 'test-voice',
                display_text=segment['display_text'],
                language=manifest['language'],
            )['text']
            for expected in ('二零二六年', 'RTX 五零九零', '百分之零点二五',
                             '三点五九吉瓦'):
                self.assertIn(expected, spoken)
            self.assertIn('RTX5090', segment['display_text'])
            self.assertNotIn('二零二六年', segment['display_text'])

    def test_english_with_chinese_proper_noun_stays_english(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'original_narration.txt').write_text(
                '# Wukong and the legends\n\n'
                '### Slide 1｜An old story\n'
                'The legendary 孙悟空 traveled across the world in 2026 and met new friends.\n\n'
                '### Slide 2｜The next day\n'
                'He studied the world and discovered an astonishing 3.5GW of power.\n',
                encoding='utf-8',
            )
            load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['language'], 'en')
            body = manifest['segments'][0]['tts_text']
            self.assertEqual(fish_tts.request_body(body, 'voice', language='en')['text'], body)

    def test_metadata_is_required_before_paid_fish(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'metadata.json').unlink()
            with self.assertRaises(Blocked) as blocked:
                load_input(folder, ROOT, base/'job', visual_theme='style3')
            self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_METADATA')
            self.assertFalse((base/'job'/'manifest.json').exists())

    def test_explicit_language_override_and_invalid_override(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            meta = {'long': {'title': 'Example', 'description': 'Narration'}}
            (folder/'metadata.json').write_text(
                json.dumps({**meta, 'language': 'zh'}), encoding='utf-8')
            load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['language'], 'zh')
            self.assertEqual(manifest['segments'][0]['tts_text'],
                             '[excited]In 2026, the discovery changed the field.')
            (folder/'metadata.json').write_text(
                json.dumps({**meta, 'language': 'fr'}), encoding='utf-8')
            with self.assertRaises(Blocked):
                load_input(folder, ROOT, base/'invalid', visual_theme='style3')

    def test_no_hook_duplicate_or_missing_media(self):
        for kind in ('hook','missing','duplicate'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp)
                folder=fixture(base/'input')
                if kind=='hook':
                    text=(folder/'original_narration.txt').read_text()
                    (folder/'original_narration.txt').write_text(text.replace('### 【Slide 1',
                                                          '### 【HOOK】\nStart now.\n### 【Slide 1'))
                if kind=='missing':
                    (folder/'slide2.jpg').unlink()
                if kind=='duplicate':
                    Image.new('RGB',(640,360)).save(folder/'scene1.png')
                with self.assertRaises(Blocked):
                    load_input(folder,ROOT,base/'job',visual_theme='style3')

    def test_english_voice_never_converts_units_or_dates_to_chinese(self):
        spoken='[excited]In 2026, production hit 3.5GW.'
        self.assertEqual(fish_tts.final_fish_text(spoken, spoken, language='en'),spoken)
        self.assertEqual(fish_tts.request_body(spoken,'voice',language='en')['text'],spoken)
        self.assertNotEqual(fish_tts.request_body(spoken,'voice')['text'],spoken)
        self.assertNotEqual(fish_tts.identity_for(spoken,'voice',language='en'),
                            fish_tts.identity_for(spoken,'voice'))

    def test_media_video_and_freeze_and_remotion_props(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            folder=fixture(base/'input',first_video=True)
            job=base/'job'
            inputs=load_input(folder,ROOT,job,visual_theme='style3')
            public=base/'public'/'jobs'/'test'
            public.mkdir(parents=True)
            # The production renderer resolves media relative to ROOT/public.
            # A fixture context can use base/public with base as the root.
            ctx={'input':inputs,'root':base,'job':job,'public':public}
            write_json(job/'final-timing.json', {
                'final_duration':5.0,
                'segments':[
                    {'id':'seg-001','scene_id':'scene-001',
                     'display_text':'In 2026, the discovery changed the field.',
                     'final_start':0.0,'final_end':2.0},
                    {'id':'seg-002','scene_id':'scene-002',
                     'display_text':'Researchers found 3.5 billion examples.',
                     'final_start':2.0,'final_end':5.0},
                ],
            })
            outputs=bind_slideshow(ctx)
            self.assertTrue(all(Path(p).is_file() for p in outputs))
            plates=read_json(job/'backgrounds.json')
            self.assertEqual(plates[0]['media_type'],'video')
            self.assertTrue((base/'public'/plates[0]['freeze']).is_file())
            self.assertEqual(plates[1]['media_type'],'image')

            props_path=prepare_remotion(ctx)[0]
            props=read_json(props_path)
            self.assertEqual(props['visualTheme'],'style3')
            self.assertEqual(props['durationInFrames'],150)
            self.assertEqual(len(props['scenes']),2)
            self.assertEqual(props['scenes'][0]['durationInFrames'],60)
            self.assertLess(props['scenes'][0]['videoFrames'],60)
            self.assertGreater(props['scenes'][0]['videoFrames'],0)
            self.assertEqual(props['scenes'][1]['durationInFrames'],90)
            self.assertEqual(props['scenes'][1]['blocks'],[])
            self.assertNotIn('hook',props)
            self.assertEqual(len(props['captions']),2)



    def test_mp4_longer_than_narration_skips_unused_hold_frame(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input', first_video=True)
            job = base/'job'
            inputs = load_input(folder, ROOT, job, visual_theme='style3')
            public = base/'public'/'jobs'/'test'
            public.mkdir(parents=True)
            ctx = {'input': inputs, 'root': base, 'job': job, 'public': public}
            write_json(job/'final-timing.json', {
                'final_duration': 1.0,
                'segments': [
                    {'id': 'seg-001', 'scene_id': 'scene-001',
                     'display_text': 'First.', 'final_start': 0.0, 'final_end': 0.5},
                    {'id': 'seg-002', 'scene_id': 'scene-002',
                     'display_text': 'Second.', 'final_start': 0.5, 'final_end': 1.0},
                ],
            })
            outputs = bind_slideshow(ctx)
            plates = read_json(job/'backgrounds.json')
            self.assertEqual(len(outputs), 3)  # manifest + two assets, no freeze JPEG
            self.assertNotIn('freeze', plates[0])
            self.assertFalse((public/'scene-001-last.jpg').exists())
            props = read_json(prepare_remotion(ctx)[0])
            self.assertEqual(props['scenes'][0]['videoFrames'], 15)
            self.assertNotIn('freezeImage', props['scenes'][0])
            self.assertTrue(all(Path(path).is_file() for path in outputs))

    def test_auto_fish_pronunciation_and_strict_source_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            slide = '[emphasis]2026年，GLP-1与GPT-4引起关注，P2P平台使用RTX5090，增长0.25%。'
            (folder/'original_narration.txt').write_text(
                '# 财经技术新闻\n\n'
                '### Slide 1｜口播测试\n' + slide + '\n\n'
                '### Slide 2｜结论\n[confident]公司正在扩张。\n', encoding='utf-8')
            inputs = load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            receipt = read_json(base/'job'/'manifest-validation.json')
            self.assertTrue(receipt['body_integrity'])
            self.assertTrue(receipt['fish_tags_preserved'])
            self.assertTrue(receipt['tts_equivalence_valid'])
            self.assertEqual(manifest['source_sha256'], inputs['narration_sha256'])
            first = manifest['segments'][0]
            self.assertIn('GLP-1', first['display_text'])
            self.assertIn('GPT-4', first['display_text'])
            self.assertIn('P2P', first['display_text'])
            self.assertIn('GLP-one', first['tts_text'])
            self.assertIn('GPT-four', first['tts_text'])
            self.assertIn('PtoP', first['tts_text'])
            self.assertIn('[emphasis]', first['tts_text'])
            spoken = fish_tts.request_body(
                first['tts_text'], 'voice', display_text=first['display_text'],
                language='zh')['text']
            self.assertIn('二零二六年', spoken)
            self.assertIn('百分之零点二五', spoken)
            self.assertEqual(len(manifest['segments']), 2)

    def test_optional_pronunciation_override_is_frozen_and_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'original_narration.txt').write_text(
                '# 简单财经报道\n\n'
                '### Slide 1｜公司\n[confident]NVIDIA公布了业绩。\n\n'
                '### Slide 2｜结论\n下一季度继续增长。\n', encoding='utf-8')
            overrides = folder/'fish_pronunciation.json'
            overrides.write_text(json.dumps({
                'slides': {'1': [{'original': 'NVIDIA', 'spoken': '英伟达',
                                  'kind': 'pronunciation'}]}
            }, ensure_ascii=False), encoding='utf-8')
            inputs = load_input(folder, ROOT, base/'job', visual_theme='style3')
            manifest = read_json(base/'job'/'manifest.json')
            self.assertIn('NVIDIA', manifest['segments'][0]['display_text'])
            self.assertIn('英伟达', manifest['segments'][0]['tts_text'])
            self.assertTrue(read_json(base/'job'/'manifest-validation.json')['ok'])
            overrides.write_text('{"slides":{}}', encoding='utf-8')
            with self.assertRaises(Blocked):
                verify_snapshot(inputs)

    def test_numeric_mispronunciation_override_blocks_before_paid_fish(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            (folder/'original_narration.txt').write_text(
                '# 财报\n\n'
                '### Slide 1｜年份\n2026年营收增长。\n\n'
                '### Slide 2｜结论\n没有进一步调整。\n', encoding='utf-8')
            (folder/'fish_pronunciation.json').write_text(json.dumps({
                'slides': {'1': [{'original': '2026', 'spoken': '2025'}]}
            }), encoding='utf-8')
            with self.assertRaises(Blocked) as blocked:
                load_input(folder, ROOT, base/'job', visual_theme='style3')
            self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_FISH_VALIDATION')

    def test_only_style3_and_style4_allowed_for_new_pipeline_runs(self):
        from run_pipeline import checked_visual_theme
        self.assertEqual(checked_visual_theme('style3'), 'style3')
        self.assertEqual(checked_visual_theme('style4'), 'style4')
        for theme in ('style1', 'style2'):
            with self.assertRaises(Blocked):
                checked_visual_theme(theme)
            self.assertEqual(checked_visual_theme(theme, resumed=True), theme)

    def test_long_first_line_title_preserves_bytes_hash_and_receipt_while_keeping_other_checks(self):
        import hashlib
        long_title = (
            'Moral Letters to Lucilius | EP11: How to Grieve Without Breaking — '
            'And the Heroic Soul in a Broken Body'
        )
        self.assertGreater(len(long_title), 100)
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            folder = fixture(base/'input')
            narration = folder/'original_narration.txt'
            narration.write_text(
                f'{long_title}\n\n'
                'Slide 01\n'
                '[warmly] In 2026, the first reflection remained calm and clear.\n\n'
                'Slide 02\n'
                'Researchers preserved 3.5 billion examples without changing a byte.\n',
                encoding='utf-8',
            )
            raw_bytes = narration.read_bytes()
            expected_sha = hashlib.sha256(raw_bytes).hexdigest()
            result = load_input(folder, ROOT, base/'job', visual_theme='style3')
            verify_snapshot(result)
            self.assertEqual(narration.read_bytes(), raw_bytes)
            self.assertEqual(result['narration_sha256'], expected_sha)
            manifest = read_json(base/'job'/'manifest.json')
            self.assertEqual(manifest['source_sha256'], expected_sha)
            receipt = read_json(base/'job'/'manifest-validation.json')
            self.assertTrue(receipt['ok'])
            self.assertEqual(receipt['manifest_sha256'], result['fish_manifest']['sha256'])

            # YouTube metadata.json title limit (100 chars) stays enforced.
            (folder/'metadata.json').write_text(
                json.dumps({'long': {'title': 'T' * 101, 'description': 'Valid description.'}}),
                encoding='utf-8',
            )
            with self.assertRaises(Blocked) as blocked:
                load_input(folder, ROOT, base/'job-meta-too-long', visual_theme='style3')
            self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_METADATA')

            # Restore valid metadata and confirm non-title first lines and prelude are still rejected.
            (folder/'metadata.json').write_text(
                json.dumps({'long': {'title': 'Valid YouTube title', 'description': 'Valid description.'}}),
                encoding='utf-8',
            )
            for idx, first_line in enumerate(('###   ', 'Slide 1', '[warmly]')):
                narration.write_text(
                    f'{first_line}\n\nSlide 01\nBody one.\n\nSlide 02\nBody two.\n',
                    encoding='utf-8',
                )
                with self.subTest(first_line=first_line), self.assertRaises(Blocked) as blocked:
                    load_input(folder, ROOT, base/f'job-bad-title-{idx}', visual_theme='style3')
                self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_TITLE')
            narration.write_text(
                f'{long_title}\nUnexpected prelude line.\n\nSlide 01\nBody one.\n\nSlide 02\nBody two.\n',
                encoding='utf-8',
            )
            with self.assertRaises(Blocked) as blocked:
                load_input(folder, ROOT, base/'job-prelude', visual_theme='style3')
            self.assertEqual(blocked.exception.data['code'], 'SLIDESHOW_PRELUDE')



class FishPairedConfigTests(unittest.TestCase):
    def test_legacy_account_voice_migration_keeps_credential_and_both_voices(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            data={'fish':[{'id':'api1','name':'Mofei API','secret':'fish-old'}],
                  'voices':[{'id':'voice1','name':'Finance','account':'api1','reference':'ref1'},
                            {'id':'voice2','name':'English','account':'api1','reference':'ref2'}],
                  'channels':[], 'last':{'fish':'api1','voice':'voice2'}}
            (root/'profiles.json').write_text(json.dumps(data),encoding='utf-8')
            vault=MemoryVault()
            vault.put('fish-old','test-old-key')
            profiles=Profiles(root,vault)
            self.assertEqual(len(profiles.data['fish']),2)
            original=next(x for x in profiles.data['fish'] if x['id']=='api1')
            self.assertEqual(original['reference'],'ref2')
            self.assertTrue(all(vault.get(pair['secret'])=='test-old-key'
                                for pair in profiles.data['fish']))
            again=Profiles(root,vault)
            self.assertEqual(len(again.data['fish']),2)
            changed=again.fish_pair('Finance English','ref-updated',profile='api1')
            self.assertEqual(changed['secret'],'fish-old')
            self.assertEqual(vault.get('fish-old'),'test-old-key')

    def test_new_pair_needs_key_and_preserves_existing_key_on_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            store=Profiles(temp,MemoryVault())
            with self.assertRaises(ValueError):
                store.fish_pair('English','ref-english')
            pair=store.fish_pair('English','ref-english','valid-key')
            edited=store.fish_pair('English Rev','ref-next',profile=pair['id'])
            self.assertEqual(store.vault.get(edited['secret']),'valid-key')
            self.assertEqual(edited['reference'],'ref-next')


if __name__ == '__main__':
    unittest.main()
