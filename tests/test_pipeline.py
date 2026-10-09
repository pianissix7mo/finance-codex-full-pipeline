"""Offline Work-first regression checks. No production API or render is invoked."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
from current_fixtures import fixture_discover, add_card_input

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from pipeline import io as files, stages
import validate_manifest


from pipeline import display

class WorkPipelineTests(unittest.TestCase):
    def test_stage_contract_uses_prepared_assets(self):
        self.assertEqual(stages.EXTERNAL_STAGES, {4, 11})
        self.assertEqual(stages.STAGES[6][1], 'authoritative cards + four final Fish beats')
        self.assertEqual(len(stages.STAGES), 12)
        self.assertIn('supplied thumbnail', stages.STAGES[11][1])

    def test_descriptor_accepts_clean_and_thumbnail(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'narration.txt').write_text('正文不能改变。', encoding='utf-8')
            names = ['clean.png', 'thumbnail.png']
            for i, name in enumerate(names):
                (base / name).write_bytes(f'fixture-{i}'.encode())
            files.write_json(base / 'input.json', {
                'narration': 'narration.txt',
                'images': ['clean.png'],
                'thumbnail': 'thumbnail.png',
            })
            with patch.object(files, 'check_image'):
                result = fixture_discover(ROOT, base / 'input.json')
            self.assertEqual(Path(result['scenes'][0]['path']).name, 'clean.png')
            self.assertEqual(Path(result['scenes'][0]['clean_background']).name, 'clean.png')
            self.assertEqual(Path(result['thumbnail']['path']).name, 'thumbnail.png')

    def test_descriptor_prefers_explicit_clean_background_over_full_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'narration.txt').write_text('正文不能改变。', encoding='utf-8')
            for name in ('scene1_full.png', 'scene1_clean.png', 'thumbnail.png'):
                (base / name).write_bytes(name.encode())
            files.write_json(base / 'input.json', {
                'narration': 'narration.txt',
                'images': [{
                    'path': 'scene1_full.png',
                    'clean_background': 'scene1_clean.png',
                }],
                'thumbnail': 'thumbnail.png',
            })
            with patch.object(files, 'check_image'):
                result = fixture_discover(ROOT, base / 'input.json')
            self.assertEqual(Path(result['scenes'][0]['path']).name, 'scene1_clean.png')
            self.assertEqual(Path(result['scenes'][0]['clean_background']).name, 'scene1_clean.png')

    def test_long_upload_stage_uses_direct_client_thumbnail_and_category_22(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root / 'job'
            job.mkdir()
            thumbnail = root / 'thumbnail.png'
            thumbnail.write_bytes(b'x')
            meta = {'title': 'title', 'description': 'description'}
            files.write_json(job / 'long-metadata.json', meta)
            (job / 'final.mp4').write_bytes(b'validated-video')
            captured = {}
            ctx = {'root': root, 'job': job, 'privacy': 'unlisted', 'run_id': 'run-test',
                   'input': {'thumbnail': {'path': str(thumbnail)}}}

            def fake_script(root_arg, name, *args, **kwargs):
                captured['name'] = name
                captured['args'] = args
                result_path = Path(args[args.index('--result') + 1])
                identity = stages._upload_identity(ctx, 11, job / 'final.mp4', meta)
                result_path.write_text(json.dumps({
                    'ok': True,
                    'video_uploaded': True, 'thumbnail_uploaded': True,
                    'video_id': 'abcdefghijk',
                    'channel': 'finance',
                    'privacy': 'unlisted',
                    **identity,
                }), encoding='utf-8')
                return ''
            with patch.object(stages, 'check_image'), patch.object(stages, 'script', side_effect=fake_script):
                stages.execute_stage(11, ctx)

            self.assertEqual(captured['name'], 'publish_finance.py')
            self.assertEqual(captured['args'][captured['args'].index('--category-id') + 1], '22')
            self.assertEqual(Path(captured['args'][captured['args'].index('--thumbnail') + 1]), thumbnail)

    def test_upload_receipt_requires_confirmed_finance_unlisted_result(self):
        good = {'ok': True, 'video_uploaded': True, 'thumbnail_uploaded': True, 'video_id': 'abcdefghijk', 'channel': 'finance', 'privacy': 'unlisted'}
        result = stages.upload_receipt(json.dumps(good), 'unlisted')
        self.assertEqual(result['url'], 'https://www.youtube.com/watch?v=abcdefghijk')
        for key, value in [('channel', 'cooking'), ('privacy', 'public'), ('ok', False), ('video_id', '')]:
            with self.assertRaises(files.Blocked):
                stages.upload_receipt(json.dumps({**good, key: value}), 'unlisted')

    def test_upload_receipt_rejects_wrong_media_identity(self):
        expected = {
            'run_id':'run-a','stage':11,'media_sha256':'abc','metadata_sha256':'meta',
        }
        payload = {
            'ok':True,'video_uploaded':True,'thumbnail_uploaded':True,'video_id':'abcdefghijk',
            'channel':'finance','privacy':'unlisted',
            **expected,
        }
        self.assertEqual(
            stages.upload_receipt(json.dumps(payload), 'unlisted', expected)['media_sha256'],
            'abc',
        )
        with self.assertRaises(files.Blocked):
            stages.upload_receipt(
                json.dumps({**payload, 'media_sha256':'different'}),
                'unlisted', expected,
            )

    def test_upload_receipt_rejects_conflicting_metadata_with_matching_hash(self):
        metadata = {
            'title':'title','description':'desc','privacy':'unlisted',
            'category_id':'22','channel':'finance',
        }
        expected = {
            'run_id':'run-a','stage':11,'media_sha256':'abc',
            'metadata':metadata,'metadata_sha256':'same-hash',
        }
        payload = {
            'ok':True,'video_uploaded':True,'thumbnail_uploaded':True,'video_id':'abcdefghijk',
            'channel':'finance','privacy':'unlisted',
            **expected,
        }
        self.assertEqual(
            stages.upload_receipt(json.dumps(payload), 'unlisted', expected)['metadata'],
            metadata,
        )
        conflicting = {
            **payload,
            'metadata':{**metadata, 'title':'different'},
        }
        with self.assertRaises(files.Blocked) as caught:
            stages.upload_receipt(json.dumps(conflicting), 'unlisted', expected)
        self.assertEqual(caught.exception.data['code'], 'UPLOAD_IDENTITY_MISMATCH')
        self.assertEqual(caught.exception.data['field'], 'metadata')






    def test_integrity_keeps_numeric_symbols_semantic(self):
        self.assertNotEqual(
            validate_manifest.normalize_for_integrity('0.25%'),
            validate_manifest.normalize_for_integrity('025'),
        )
        for source, changed in [
            ('比例3：1', '比例31'),
            ('下跌- 3%', '下跌3%'),
            ('收入.5亿美元', '收入5亿美元'),
            ('增长3 %', '增长3'),
        ]:
            self.assertNotEqual(
                validate_manifest.normalize_for_integrity(source),
                validate_manifest.normalize_for_integrity(changed),
            )

    def test_tts_replacement_accepts_cosmetic_source_display_punctuation(self):
        validate_manifest.validate_fish_tag_positions(
            '金额1，000美元。',
            [{
                'id':'seg-001',
                'display_text':'金额1,000美元。',
                'tts_text':'金额一千美元。',
                'tts_replacements':[{'original':'1,000','spoken':'一千','kind':'pronunciation'}],
            }],
        )

    def test_tts_replacement_preserves_percentage_points_unit(self):
        source = '利润率提高10个百分点。'
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / 'manifest.json'

            valid = {
                'source_body_text': source,
                'segments': [{
                    'id':'seg-001',
                    'scene_id':'scene-001',
                    'display_text':source,
                    'tts_text':'利润率提高十个百分点。',
                    'tts_replacements':[{
                        'original':'10个百分点',
                        'spoken':'十个百分点',
                        'kind':'pronunciation',
                    }],
                }],
            }
            files.write_json(manifest, valid)
            with patch.object(sys, 'argv', ['validate_manifest.py', str(manifest)]), \
                 patch('builtins.print'):
                self.assertEqual(validate_manifest.main(), 0)

            invalid = {
                **valid,
                'segments': [{
                    **valid['segments'][0],
                    'tts_text':'利润率提高十。',
                    'tts_replacements':[{
                        'original':'10个百分点',
                        'spoken':'十',
                        'kind':'pronunciation',
                    }],
                }],
            }
            files.write_json(manifest, invalid)
            with patch.object(sys, 'argv', ['validate_manifest.py', str(manifest)]), \
                 self.assertRaisesRegex(ValueError, 'changes numeric unit meaning'):
                validate_manifest.main()

    def test_fish_tag_prefix_cannot_move_inside_segment(self):
        with self.assertRaises(ValueError):
            validate_manifest.validate_fish_tag_positions(
                '[confident]今天上涨',
                [{'id':'seg-001','display_text':'今天上涨','tts_text':'今天[confident]上涨'}],
            )


    def test_visual_block_numbers_use_arabic_display_format(self):
        cases = {
            '美元指数\n上涨约百分之零点二五\n美元兑日元超过百分之一点二':
                '美元指数\n上涨约0.25%\n美元兑日元超过1.2%',
            '二零二六年营收\n一百亿美元':
                '2026年营收\n100亿美元',
            '二零二七财年\n三点五亿日元':
                '2027财年\n3.5亿日元',
            '三十一年以来最高\n二十亿元人民币':
                '31年以来最高\n20亿元人民币',
            '百分之0.12':
                '0.12%',
            '融资一万亿美元':
                '融资1万亿美元',
        }
        for source, expected in cases.items():
            self.assertEqual(display._normalize_display_text(source), expected)

    def test_visual_number_normalization_does_not_invent_approximate_money(self):
        self.assertEqual(
            display._normalize_display_text('规模达到数十亿美元'),
            '规模达到数十亿美元',
        )


    def test_pronunciation_replacement_rejects_changed_numeric_meaning(self):
        with self.assertRaises(ValueError):
            validate_manifest.apply_declared_replacements(
                '利润增长10%',
                [{'original':'10%','spoken':'百分之九十','kind':'pronunciation'}],
                'seg-001',
            )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '利润增长10%',
                [{'original':'10%','spoken':'百分之十','kind':'pronunciation'}],
                'seg-001',
            ),
            '利润增长百分之十',
        )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '参数规模10万亿',
                [{'original':'10万亿','spoken':'十万亿','kind':'pronunciation'}],
                'seg-001',
            ),
            '参数规模十万亿',
        )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '回撤区间3-5%',
                [{'original':'3-5%','spoken':'百分之三到百分之五','kind':'pronunciation'}],
                'seg-001',
            ),
            '回撤区间百分之三到百分之五',
        )
        with self.assertRaises(ValueError):
            validate_manifest.apply_declared_replacements(
                '参数规模10万亿',
                [{'original':'10万亿','spoken':'一万亿','kind':'pronunciation'}],
                'seg-001',
            )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '利差扩大10bp',
                [{'original':'10bp','spoken':'十基点','kind':'pronunciation'}],
                'seg-001',
            ),
            '利差扩大十基点',
        )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '利润率提高10个百分点',
                [{'original':'10个百分点','spoken':'十个百分点','kind':'pronunciation'}],
                'seg-001',
            ),
            '利润率提高十个百分点',
        )
        with self.assertRaises(ValueError):
            validate_manifest.apply_declared_replacements(
                '收入10美元',
                [{'original':'10美元','spoken':'十欧元','kind':'pronunciation'}],
                'seg-001',
            )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '融资2000万',
                [{'original':'2000万','spoken':'两千万','kind':'pronunciation'}],
                'seg-001',
            ),
            '融资两千万',
        )
        for spoken in ('两千年', '二零零零年'):
            self.assertEqual(
                validate_manifest.apply_declared_replacements(
                    '2000年',
                    [{'original':'2000年','spoken':spoken,'kind':'pronunciation'}],
                    'seg-001',
                ),
                spoken,
            )
        with self.assertRaises(ValueError):
            validate_manifest.apply_declared_replacements(
                '收入10加币',
                [{'original':'10加币','spoken':'十港币','kind':'pronunciation'}],
                'seg-001',
            )
        with self.assertRaises(ValueError):
            validate_manifest.apply_declared_replacements(
                '收入10加币',
                [{'original':'10加币','spoken':'十加元','kind':'pronunciation'}],
                'seg-001',
            )
        self.assertEqual(
            validate_manifest.apply_declared_replacements(
                '收入10加币',
                [{'original':'10加币','spoken':'十加币','kind':'pronunciation'}],
                'seg-001',
            ),
            '收入十加币',
        )
        with self.assertRaises(ValueError):
            validate_manifest.apply_declared_replacements(
                '利润增长10%',
                [{'original':'10%','spoken':'百分之九十','kind':'spoken_link'}],
                'seg-001',
            )

    def test_upload_receipt_requires_explicit_video_uploaded_true(self):
        payload = {
            'ok': True, 'video_id': 'abcdefghijk',
            'channel': 'finance', 'privacy': 'unlisted',
        }
        with self.assertRaises(files.Blocked):
            stages.upload_receipt(json.dumps(payload), 'unlisted')

    def test_upload_receipt_rejects_non_object_json(self):
        for raw in ('[]', 'null', '"ok"'):
            with self.assertRaises(files.Blocked) as caught:
                stages.upload_receipt(raw, 'unlisted')
            self.assertEqual(caught.exception.data['code'], 'UPLOAD_UNCONFIRMED')


    def test_first_background_covers_opening_buffer_without_early_text(self):
        from current_fixtures import current_ctx
        with tempfile.TemporaryDirectory() as tmp:
            ctx=current_ctx(Path(tmp))
            props=files.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual(props['scenes'][0]['startFrame'],0)
            self.assertEqual(props['scenes'][0]['blocks'][0]['enterFrame'],6)
            self.assertEqual(props['scenes'][0]['blocks'][0]['textStartFrame'],45)



if __name__ == '__main__':
    unittest.main()

