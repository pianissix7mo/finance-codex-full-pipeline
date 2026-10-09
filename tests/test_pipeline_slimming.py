import json
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from current_fixtures import fixture_discover, add_card_input

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import publish_finance
from pipeline import io as pipeline_io, stages, rendering


class PipelineSlimmingTests(unittest.TestCase):
    def _image(self, path, size):
        Image.new('RGB', size, 'white').save(path)

    def test_metadata_sidecar_is_not_mistaken_for_narration_and_clean_is_used_directly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'narration.txt').write_text('正文内容', encoding='utf-8')
            (base / 'title_description.txt').write_text(
                'Long Video Title: 原样长标题\n'
                'Long Video Description:\n原样长描述 #测试\n\n',
                encoding='utf-8',
            )
            self._image(base / 'scene1_clean.png', (1600, 900))
            self._image(base / 'youtube_thumbnail.png', (1600, 900))

            result = fixture_discover(ROOT, input_dir=base)
            self.assertEqual(result['scenes'][0]['path'], result['scenes'][0]['clean_background'])
            self.assertEqual(result['provided_metadata']['long']['title'], '原样长标题')
            self.assertEqual(result['provided_metadata']['long']['description'], '原样长描述 #测试')

    def test_failed_subprocess_preserves_stdout_stderr_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline_io.Blocked) as cm:
                pipeline_io.run(
                    [sys.executable, '-c', "import sys; print('real-out'); print('real-err', file=sys.stderr); raise SystemExit(7)"],
                    Path(tmp),
                )
            self.assertEqual(cm.exception.data['exit_code'], 7)
            self.assertIn('real-out', cm.exception.data['stdout'])
            self.assertIn('real-err', cm.exception.data['stderr'])

    def test_validated_video_receipt_skips_second_full_decode(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            video = base / 'final.mp4'
            timing = base / 'final-timing.json'
            receipt = base / 'audio-validation.json'
            video.write_bytes(b'validated-video-bytes')
            timing.write_text('{}', encoding='utf-8')
            receipt.write_text(json.dumps({'ok': True, 'sha256': publish_finance.sha256(video), 'timing_sha256': publish_finance.sha256(timing), 'media': {'video_decoded': True, 'audio_present': True, 'width': 1920, 'height': 1080}, 'errors': []}), encoding='utf-8')
            with patch.object(publish_finance.subprocess, 'run', side_effect=AssertionError('validator reran')):
                publish_finance.validate_before_upload(video, timing, receipt)


    def test_manifest_validator_preserves_upstream_fish_tags_without_whitelist(self):
        import validate_manifest
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / 'manifest.json'
            manifest.write_text(json.dumps({
                'source_body_text': '[calm][emphasis] 正文',
                'closing_appended': False,
                'segments': [{
                    'id': 'seg-001', 'scene_id': 'scene-001',
                    'display_text': '正文', 'tts_text': '[calm][emphasis] 正文',
                    'tts_replacements': [],
                }],
            }, ensure_ascii=False), encoding='utf-8')
            with patch.object(sys, 'argv', ['validate_manifest.py', str(manifest)]):
                self.assertEqual(validate_manifest.main(), 0)

    def test_manifest_validator_rejects_pipeline_owned_closing_flag(self):
        import validate_manifest
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / 'manifest.json'
            manifest.write_text(json.dumps({
                'source_body_text': '正文',
                'closing_appended': True,
                'segments': [{
                    'id': 'seg-001', 'scene_id': 'scene-001',
                    'display_text': '正文', 'tts_text': '[confident] 正文', 'tts_replacements': [],
                }],
            }, ensure_ascii=False), encoding='utf-8')
            with patch.object(sys, 'argv', ['validate_manifest.py', str(manifest)]):
                with self.assertRaises(ValueError):
                    validate_manifest.main()

    def test_manifest_validator_rejects_internal_fish_tag_move(self):
        import validate_manifest
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / 'manifest.json'
            manifest.write_text(json.dumps({
                'source_body_text': '[calm]第一句，[emphasis]第二句。',
                'closing_appended': False,
                'segments': [{
                    'id':'seg-001','scene_id':'scene-001',
                    'display_text':'第一句，第二句。',
                    'tts_text':'[calm]第一句，第[emphasis]二句。',
                    'tts_replacements':[],
                }],
            }, ensure_ascii=False), encoding='utf-8')
            with patch.object(sys, 'argv', ['validate_manifest.py', str(manifest)]):
                with self.assertRaises(ValueError):
                    validate_manifest.main()

    def test_manifest_validator_preserves_decimal_and_sign_meaning(self):
        import validate_manifest
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / 'manifest.json'
            manifest.write_text(json.dumps({
                'source_body_text': '收入1.5亿美元，回撤-3%。',
                'closing_appended': False,
                'segments': [{
                    'id':'seg-001','scene_id':'scene-001',
                    'display_text':'收入15亿美元，回撤3%。',
                    'tts_text':'收入15亿美元，回撤3%。',
                    'tts_replacements':[],
                }],
            }, ensure_ascii=False), encoding='utf-8')
            with patch.object(sys, 'argv', ['validate_manifest.py', str(manifest)]):
                with self.assertRaises(ValueError):
                    validate_manifest.main()


if __name__ == '__main__':
    unittest.main()
