# Part 3 — Existing tests, CI and production standard

Baseline: 74fc6c13e64b0cf4014df3d857eb8e9def91f347

## FILE: `tests/test_style3_hybrid.py`

Blob SHA: 88dc648f3f2c62d6eb8c38790e2baba41930609e

```python
"""Offline regressions for Style 3 FFmpeg zoom and Remotion subtitle sampling."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.style3_hybrid import caption_change_frames, _input_image, _scene_zoom_filter
from pipeline.io import write_json
from pipeline.rendering import render


class Style3HybridTests(unittest.TestCase):
    def props(self):
        return {
            "visualTheme": "style3", "durationInFrames": 180,
            "scenes": [
                {"layoutFamily": "slideshow", "mediaType": "image",
                 "background": "jobs/example/slide1.png",
                 "startFrame": 0, "durationInFrames": 90},
                {"layoutFamily": "slideshow", "mediaType": "image",
                 "background": "jobs/example/slide2.png",
                 "startFrame": 90, "durationInFrames": 90},
            ],
            "captions": [
                {"text": "The Monkey King discovers a surprising new world.",
                 "startFrame": 12, "endFrame": 89},
                {"text": "He continues exploring the great mountain.",
                 "startFrame": 90, "endFrame": 175},
            ],
        }

    def test_samples_caption_changes_not_180_zoom_frames(self):
        selected = caption_change_frames(self.props())
        self.assertEqual(selected[:2], [0, 12])
        self.assertIn(89, selected)
        self.assertIn(90, selected)
        self.assertIn(175, selected)
        self.assertLess(len(selected), 12)
        self.assertTrue(all(a < b for a, b in zip(selected, selected[1:])))

    def test_multi_chunk_caption_keeps_precise_reveal(self):
        props = self.props()
        props["captions"][0]["text"] = (
            "The Monkey King discovers a surprising new world. "
            "Then the waterfall opens into a vast palace deep inside the mountain.")
        selected = caption_change_frames(props)
        self.assertTrue(any(12 < f < 89 for f in selected))

    def test_video_scene_and_bad_timelines_fall_back(self):
        props = self.props()
        props["scenes"][0]["mediaType"] = "video"
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["scenes"][1]["startFrame"] += 1
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["captions"][1]["startFrame"] = 88
        with self.assertRaises(ValueError):
            caption_change_frames(props)
        props = self.props()
        props["visualTheme"] = "style4"
        with self.assertRaises(ValueError):
            caption_change_frames(props)

    def test_zoom_uses_fractional_coordinates_and_a_30fps_time_base(self):
        graph = _scene_zoom_filter(0, 60)
        self.assertIn("perspective=", graph)
        self.assertIn("eval=frame", graph)
        self.assertIn("settb=1/30,setpts=N,fps=30", graph)
        self.assertNotIn("zoompan=", graph)
        self.assertIn("loop=loop=59", graph)
        self.assertIn("loop=loop=0", _scene_zoom_filter(0, 1))
        with self.assertRaises(ValueError):
            _scene_zoom_filter(0, 0)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is not installed")
    def test_slow_zoom_moves_smoothly_on_every_frame(self):
        # A thin vertical stripe at x=90 moves about 0.23px per 30fps frame
        # on a 640px canvas. Integer crop snapping used to skip/jump frames.
        width, height, frames = 640, 360, 60
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "stripe.png"
            picture = Image.new("RGB", (width, height), (0, 0, 0))
            ImageDraw.Draw(picture).rectangle((90, 30, 96, 330),
                                               fill=(255, 255, 255))
            picture.save(source)
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-i", str(source),
                "-filter_complex", _scene_zoom_filter(
                    0, frames, width=width, height=height),
                "-map", "[s0]", "-r", "30", "-fps_mode", "cfr",
                "-frames:v", str(frames), "-pix_fmt", "rgb24",
                "-f", "rawvideo", "-",
            ]
            output = subprocess.run(cmd, check=True, capture_output=True,
                                    timeout=90).stdout

        self.assertEqual(len(output), frames * width * height * 3)
        positions = []
        for frame in range(frames):
            start = ((frame * height + height // 2) * width) * 3
            brightness = output[start:start + width * 3:3]
            total = sum(brightness)
            self.assertGreater(total, 0)
            positions.append(sum(x * value for x, value in
                                 enumerate(brightness)) / total)
        steps = [positions[i] - positions[i + 1]
                 for i in range(frames - 1)]
        self.assertGreater(positions[0] - positions[-1], 12)
        self.assertTrue(all(0.05 < step < 0.40 for step in steps),
                        "Zoom has stationary/jumping frames: " + repr(steps))


    def test_missing_and_unsafe_media_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                _input_image(tmp, "jobs/missing.png")
            with self.assertRaises(ValueError):
                _input_image(tmp, "../secret.png")

    def test_style3_hybrid_error_reverts_to_standard_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root / "job"
            job.mkdir()
            write_json(job / "remotion-job.json", self.props())
            ctx = {"root": root, "job": job,
                   "input": {"mode": "slideshow"}, "render_concurrency": 2}
            with (patch("pipeline.rendering._prepare_render_font"),
                  patch("pipeline.rendering._prepare_remotion_browser", return_value=[]),
                  patch("pipeline.style3_hybrid.render_hybrid_style3",
                        side_effect=RuntimeError("simulated failure")),
                  patch("pipeline.rendering._run_remotion") as remotion):
                render(ctx)
            self.assertEqual(remotion.call_count, 1)
            self.assertNotIn("--sequence", remotion.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
```

## FILE: `tests/test_style3_slideshow.py`

Blob SHA: b4a6eaece97c66a64d81882833998647d1e00ed1

```python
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
```

## FILE: `tests/test_final_media.py`

Blob SHA: 05e69a85a523c3d033db230d6d7780b241d7157e

```python
"""Final media decoding and exact media/timing publication gates."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import validate_final
import publish_finance


class FinalMediaTests(unittest.TestCase):
    def probe(self):
        return {'streams':[{'codec_type':'video','width':1920,'height':1080},
                           {'codec_type':'audio'}],'format':{'duration':'6.0'}}

    def test_correct_streams_require_full_video_decode(self):
        with patch.object(validate_final,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(self.probe())),
                                                          subprocess.CompletedProcess([],0,'')]) as runner:
            result=validate_final.validate_video_stream(Path('video.mp4'))
        self.assertTrue(result['video_decoded'])
        self.assertEqual(runner.call_count,2)
        self.assertIn('-xerror',runner.call_args.args[0])
        self.assertIn('0:v:0',runner.call_args.args[0])

    def test_wrong_resolution_missing_audio_and_bad_duration_are_rejected(self):
        cases=[]
        for width,height in ((1280,720),(1080,1920)):
            data=self.probe();data['streams'][0].update(width=width,height=height);cases.append(data)
        data=self.probe();data['streams'].pop();cases.append(data)
        data=self.probe();data['streams']=data['streams'][1:];cases.append(data)
        for duration in ('0','nan','inf','-1'):
            data=self.probe();data['format']['duration']=duration;cases.append(data)
        for data in cases:
            with self.subTest(probe=data),patch.object(validate_final,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(data))),self.assertRaises(RuntimeError):
                validate_final.validate_video_stream(Path('video.mp4'))

    def test_decode_failure_is_not_certified_by_successful_ffprobe(self):
        with patch.object(validate_final,'run',side_effect=[subprocess.CompletedProcess([],0,json.dumps(self.probe())),
                subprocess.CalledProcessError(1,['ffmpeg'])]),self.assertRaises(subprocess.CalledProcessError):
            validate_final.validate_video_stream(Path('video.mp4'))

    def test_narrated_math_intro_avoids_250ms_silence_false_positive(self):
        import array
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / 'intro.wav'
            samples = array.array('h', [0] * 1920 + [12000] * 6400)
            with wave.open(str(wav), 'wb') as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(samples.tobytes())
            levels, _ = validate_final.chunk_db_levels(wav)
            # Old check accidentally included voiced audio at 0.12s.
            self.assertGreater(validate_final.speech_hits(levels, 0.0, 0.02, -42), 0)
            self.assertEqual(validate_final.opening_buffer_speech_hits(wav, 0.02, -42), 0)
            # Real speech inside the required quiet interval must still fail.
            samples[0:320] = array.array('h', [12000] * 320)
            with wave.open(str(wav), 'wb') as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(samples.tobytes())
            self.assertGreater(validate_final.opening_buffer_speech_hits(wav, 0.02, -42), 0)

    def test_narrated_math_final_qa_passes_full_main_after_temp_wav_cleanup(self):
        import array
        import contextlib
        import io
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            movie = root / 'final.mp4'
            movie.write_bytes(b'stub')
            timings = root / 'timing.json'
            timings.write_text(json.dumps({
                'final_duration': 3.0,
                'intro_silence_seconds': 0.12,
                'narrated_reading_segment_id': 'b01',
                'segments': [
                    {'id': 'b01', 'final_start': 0.12, 'final_end': 1.5},
                    {'id': 'b02', 'final_start': 1.5, 'final_end': 3.0},
                ],
            }))
            def fake_decode(unused_video, target):
                samples = array.array('h', [0] * 1920 + [12000] * (48000 - 1920))
                with wave.open(str(target), 'wb') as writer:
                    writer.setnchannels(1)
                    writer.setsampwidth(2)
                    writer.setframerate(16000)
                    writer.writeframes(samples.tobytes())
            stdout = io.StringIO()
            media = {'width': 1920, 'height': 1080,
                     'video_decoded': True, 'audio_present': True, 'duration': 3.0}
            with (patch.object(validate_final, 'validate_video_stream', return_value=media),
                  patch.object(validate_final, 'decode_audio', side_effect=fake_decode),
                  patch.object(validate_final.shutil, 'which', return_value='ffmpeg'),
                  patch.object(sys, 'argv', ['validate_final.py', str(movie), '--timing', str(timings)]),
                  contextlib.redirect_stdout(stdout)):
                self.assertEqual(validate_final.main(), 0)
            receipt = json.loads(stdout.getvalue())
            self.assertEqual(receipt['segments_checked'], 2)
            self.assertEqual(receipt['errors'], [])

    def test_uploader_reuses_only_valid_same_media_and_timing_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);video=base/'final.mp4';video.write_bytes(b'validated')
            timing=base/'timing.json';timing.write_text('{}');receipt=base/'receipt.json'
            data={'ok':True,'errors':[],'sha256':publish_finance.sha256(video),
                  'timing_sha256':publish_finance.sha256(timing),
                  'media':{'video_decoded':True,'audio_present':True,'width':1920,'height':1080}}
            receipt.write_text(json.dumps(data))
            with patch.object(publish_finance.subprocess,'run',side_effect=AssertionError('unnecessary redecode')):
                publish_finance.validate_before_upload(video,timing,receipt)
            for field,value in [('ok',False),('media',{}),('sha256','wrong'),('timing_sha256','wrong'),('errors',['decode failure'])]:
                bad=copy.deepcopy(data);bad[field]=value;receipt.write_text(json.dumps(bad))
                with self.subTest(field=field),self.assertRaises(RuntimeError):publish_finance.validate_before_upload(video,timing,receipt)
            receipt.write_text(json.dumps(data));timing.write_text('{"changed":1}')
            with self.assertRaisesRegex(RuntimeError,'timing bytes'):publish_finance.validate_before_upload(video,timing,receipt)


if __name__=='__main__':unittest.main()
```

## FILE: `scripts/smoke_style3_hybrid.py`

Blob SHA: 0794d3dca04d01210a83ac84a6829f37b872b16f

```python
"""Native smoke for Style 3 hybrid, without Fish or YouTube."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from pipeline.io import write_json
from pipeline.style3_hybrid import render_hybrid_style3


def main():
    with tempfile.TemporaryDirectory(prefix="style3-hybrid-smoke-") as tmp:
        job = Path(tmp)
        public = ROOT / "public" / "jobs" / ("style3-smoke-" + job.name)
        public.mkdir(parents=True, exist_ok=True)
        try:
            for i in (1, 2):
                pic = Image.new("RGB", (1920, 1080), (33*i, 49, 80))
                ImageDraw.Draw(pic).rectangle((300, 200, 900, 750),
                                              fill=(150, 90*i, 45))
                pic.save(public / f"slide{i}.png")
            with wave.open(str(public / "voice.wav"), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(b"\x00\x00" * (16000*4))
            rel = public.relative_to(ROOT / "public").as_posix()
            props = {
                "visualTheme": "style3", "audio": f"{rel}/voice.wav",
                "durationInFrames": 120,
                "scenes": [
                    {"background": f"{rel}/slide{i}.png", "startFrame": (i-1)*60,
                     "durationInFrames": 60, "blocks": [], "mediaType": "image",
                     "layoutFamily": "slideshow", "layoutVariant": "full_screen",
                     "motionFamily": "slow_zoom"} for i in (1, 2)
                ],
                "captions": [
                    {"text": "The Monkey King discovers a secret.",
                     "startFrame": 0, "endFrame": 60},
                    {"text": "Then the journey across the mountain begins.",
                     "startFrame": 60, "endFrame": 120},
                ],
            }
            spec = job / "props.json"
            write_json(spec, props)
            output = job / "hybrid.mp4"
            cli = ROOT / "node_modules/.bin/remotion"
            if os.name == "nt":
                cli = ROOT / "node_modules/.bin/remotion.cmd"
            render_hybrid_style3({"root": ROOT, "job": job}, cli, spec, output,
                                 [], 2)
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-count_frames", "-show_entries",
                "stream=width,height,nb_read_frames,r_frame_rate",
                "-of", "json", str(output)], text=True))
            video = probe["streams"][0]
            assert int(video["width"]) == 1920, video
            assert int(video["height"]) == 1080, video
            assert int(video["nb_read_frames"]) == 120, video
            assert video["r_frame_rate"] == "30/1", video
            print("STYLE3_HYBRID_SMOKE_OK", video, output.stat().st_size)
        finally:
            shutil.rmtree(public, ignore_errors=True)


if __name__ == "__main__":
    main()
```

## FILE: `scripts/test_offline.py`

Blob SHA: 226307738c8afa8e351c40be1b371a6419d34c44

```python
#!/usr/bin/env python3
"""Run the entire Finance contract suite with external network connections disabled."""
from contextlib import ExitStack
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch


def forbidden_network(*args, **kwargs):
    raise AssertionError('Offline test attempted an unmocked network connection')


def local_only(original, *, socket_method=False):
    """Permit literal loopback for in-process mock servers, never external hosts."""
    def guarded(*args, **kwargs):
        index = 1 if socket_method else 0
        address = args[index] if len(args) > index else kwargs.get('address')
        if isinstance(address, tuple) and address[0] in ('127.0.0.1', '::1'):
            return original(*args, **kwargs)
        return forbidden_network(*args, **kwargs)
    return guarded


def main():
    root = Path(__file__).resolve().parents[1]
    for entry in (str(root / 'scripts'), str(root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    with ExitStack() as stack:
        for target in ('connect', 'connect_ex'):
            stack.enter_context(patch.object(socket.socket, target, local_only(getattr(socket.socket, target), socket_method=True)))
        stack.enter_context(patch.object(socket, 'create_connection', local_only(socket.create_connection)))
        suite = unittest.defaultTestLoader.discover(str(root / 'tests'))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
```

## FILE: `.github/workflows/windows-studio.yml`

Blob SHA: 8eeeeabd415968661b4a08c3248928364f050c93

```yaml
name: Finance Video Studio Windows local-test build
on:
  push:
    branches: [main, 'feature/multichannel-science-themes-20261010', 'feature/math-board-style4-20261023']
    paths-ignore:
      - 'docs/**'
      - 'skills/**'
      - 'README.md'
  workflow_dispatch:
env:
  PYTHONUTF8: '1'
permissions:
  contents: write
# Keep the latest experimental build; avoid many expensive preview artifacts.
# The production main build is never cancelled by preview updates.
concurrency:
  group: windows-studio-${{ github.ref }}
  cancel-in-progress: ${{ github.ref_name != 'main' }}
jobs:
  windows:
    runs-on: windows-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - uses: actions/setup-node@v4
        with:
          node-version: '22'
      - name: Install Python dependencies
        run: python -m pip install -r requirements-desktop.txt
      - name: Check Python syntax
        run: python -m compileall -q studio scripts tests
      - name: Install pinned Remotion and fonts
        run: npm ci --no-audit --no-fund
      - name: Type-check Remotion
        run: npx tsc --noEmit
      - name: Install FFmpeg and FFprobe from direct Windows archive
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $ProgressPreference = 'SilentlyContinue'
          $archive = Join-Path $env:RUNNER_TEMP 'ffmpeg-release-essentials.zip'
          $destination = Join-Path $env:RUNNER_TEMP 'ffmpeg-portable'
          # Pinned GitHub-hosted Windows build; gyan.dev returned HTTP 503 in CI.
          $sources = @(
            'https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-04-30-13-44/ffmpeg-n8.1-11-g75d37c499d-win64-gpl-8.1.zip',
            'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
          )
          $downloaded = $false
          foreach ($source in $sources) {
            try {
              Invoke-WebRequest -Uri $source -OutFile $archive -TimeoutSec 300
              $downloaded = $true
              break
            } catch {
              Write-Warning "FFmpeg mirror failed: $source ($($_.Exception.Message))"
            }
          }
          if (-not $downloaded) { throw 'Both Windows FFmpeg mirrors failed' }
          Expand-Archive -Path $archive -DestinationPath $destination -Force
          $binary = Get-ChildItem -Path $destination -Recurse -Filter ffmpeg.exe | Select-Object -First 1
          if (-not $binary) { throw 'ffmpeg.exe missing from archive' }
          $ffprobe = Join-Path $binary.Directory.FullName 'ffprobe.exe'
          if (-not (Test-Path $ffprobe)) { throw 'ffprobe.exe missing from archive' }
          $binary.Directory.FullName | Out-File -FilePath $env:GITHUB_PATH -Encoding utf8 -Append
          "FISH_FFPROBE=$ffprobe" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
      - name: Run full offline contract, pipeline, and Fish ZIP test suite
        if: ${{ !contains(github.event.head_commit.message, '[build-only]') }}
        run: python scripts/test_offline.py
      - name: Bundle Chromium
        run: node node_modules/@remotion/cli/remotion-cli.js browser ensure
      - name: Smoke selected-frame Remotion CLI contract
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          python scripts/smoke_math_board_v2.py
          if ($LASTEXITCODE -ne 0) { throw 'Math smoke input creation failed' }
          node node_modules/@remotion/cli/remotion-cli.js render src/index.ts FinanceVideo math-hybrid-smoke-frames --props=math-v2-smoke-props.json --frames=0,300,345,450,468 --sequence --image-format=png --image-sequence-pattern=frame_[frame].[ext]
          if ($LASTEXITCODE -ne 0) { throw 'Remotion math frame render failed; inspect preceding MATH_* error rather than a later empty-files assertion' }
          python -c "from pathlib import Path; p=Path('math-hybrid-smoke-frames'); files=list(p.glob('frame_*.png')); assert len(files)==5, files; assert all(f.stat().st_size>1000 for f in files)"
          if ($LASTEXITCODE -ne 0) { throw 'Math frame smoke produced incomplete PNG output' }
      - name: Smoke Style3 hybrid with real Remotion transparency and FFmpeg
        run: python scripts/smoke_style3_hybrid.py
      - name: Build FinanceVideoStudio Windows x64 package
        run: python packaging/build_windows.py
      - name: Build FishAudioZIPStudio Windows x64 package
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $fishZip = Join-Path $env:GITHUB_WORKSPACE 'FishAudioZIPStudio-Windows-x64-MAIN.zip'
          ./packaging/build_fish_audio_only.ps1 -FFprobe $env:FISH_FFPROBE -OutputZip $fishZip -SkipInstall -SkipTests
      - name: Verify and archive main Windows portable packages
        if: ${{ github.ref_name == 'main' }}
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $out = 'dist/FinanceVideoStudio'
          if (-not (Test-Path "$out/FinanceVideoStudio.exe")) { throw 'FinanceVideoStudio.exe missing' }
          if (-not (Test-Path "$out/payload/studio-build.json")) { throw 'Runtime manifest missing' }
          if (-not (Test-Path 'dist/FishAudioZIPStudio/FishAudioZIPStudio.exe')) { throw 'FishAudioZIPStudio.exe missing' }
          if (-not (Test-Path 'dist/FishAudioZIPStudio/ffprobe.exe')) { throw 'FishAudioZIPStudio ffprobe.exe missing' }
          @'
          import json
          from pathlib import Path
          from studio.bundle import inspect_bundle
          root = Path('dist/FinanceVideoStudio/payload')
          manifest = json.loads((root / 'studio-build.json').read_text(encoding='utf-8'))
          assert manifest['branch'] == 'main', 'Package must be from main'
          assert inspect_bundle(root) == manifest['commit'], 'Packaged source integrity verification failed'
          print('Windows main build manifest verified')
          '@ | python -
          if ($LASTEXITCODE -ne 0) { throw 'Runtime integrity check failed' }
          $sevenZip = Join-Path $env:ProgramFiles '7-Zip/7z.exe'
          if (-not (Test-Path $sevenZip)) { throw '7-Zip missing from runner' }
          $studioArchive = Join-Path $env:GITHUB_WORKSPACE 'FinanceVideoStudio-Windows-x64-MAIN.zip'
          $fishArchive = Join-Path $env:GITHUB_WORKSPACE 'FishAudioZIPStudio-Windows-x64-MAIN.zip'
          Push-Location dist
          try {
            & $sevenZip a -tzip -mx=3 $studioArchive 'FinanceVideoStudio'
            if ($LASTEXITCODE -ne 0) { throw 'FinanceVideoStudio ZIP creation failed' }
          } finally { Pop-Location }
          foreach ($archive in @($studioArchive, $fishArchive)) {
            if (-not (Test-Path $archive)) { throw "ZIP was not created: $archive" }
            if ((Get-Item $archive).Length -ge 2147483648) { throw "ZIP too large for GitHub Release asset: $archive" }
            & $sevenZip t $archive
            if ($LASTEXITCODE -ne 0) { throw "ZIP integrity test failed: $archive" }
            Get-FileHash $archive -Algorithm SHA256 | Format-List
          }
      - name: Publish both main Windows ZIPs to GitHub Releases
        if: ${{ github.ref_name == 'main' }}
        shell: pwsh
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          $ErrorActionPreference = 'Stop'
          $studioArchive = Join-Path $env:GITHUB_WORKSPACE 'FinanceVideoStudio-Windows-x64-MAIN.zip'
          $fishArchive = Join-Path $env:GITHUB_WORKSPACE 'FishAudioZIPStudio-Windows-x64-MAIN.zip'
          $tag = "v2-main-windows-${{ github.run_number }}"
          $subject = (git log -1 --pretty=%s).Trim()
          $notes = @"
          Portable Windows x64 builds from main at commit $env:GITHUB_SHA ($subject).

          Included packages:
          - FinanceVideoStudio-Windows-x64-MAIN.zip — Main video production & YouTube publishing studio (supports both fresh ZIPs and pre-voiced FishAudioZIPStudio ZIPs).
          - FishAudioZIPStudio-Windows-x64-MAIN.zip — Standalone Fish Audio batch voicing tool (shares Fish credentials with FinanceVideoStudio).

          Extract each ZIP completely and run the EXE inside the extracted folder.
          Full offline tests, Remotion smokes, and Windows package checks ran in CI; live Fish Audio and YouTube upload were NOT tested.
          "@
          gh release create $tag $studioArchive $fishArchive --target $env:GITHUB_SHA --title "Finance Video Studio + Fish Audio ZIP Studio - Windows Main Build" --notes $notes --latest
          if ($LASTEXITCODE -ne 0) { throw 'GitHub Release publishing failed' }
          gh release view $tag --json url,assets --jq '.url'
          if ($LASTEXITCODE -ne 0) { throw 'GitHub Release verification failed' }
      - uses: actions/upload-artifact@v4
        if: ${{ github.ref_name != 'main' }}
        with:
          name: FinanceVideoStudio-Windows-x64-PREVIEW
          path: dist/FinanceVideoStudio
          retention-days: 14
          include-hidden-files: true
          if-no-files-found: error
      - uses: actions/upload-artifact@v4
        if: ${{ github.ref_name != 'main' }}
        with:
          name: FishAudioZIPStudio-Windows-x64-PREVIEW
          path: dist/FishAudioZIPStudio
          retention-days: 14
          include-hidden-files: true
          if-no-files-found: error
```

## FILE: `package.json`

Blob SHA: 976a9fb57cb86f3483de1481b1073c7f4b39119c

```json
{
  "name": "finance-remotion-pipeline",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "test:offline": "python scripts/test_offline.py"
  },
  "dependencies": {
    "@fontsource/noto-sans-sc": "5.3.0",
    "@remotion/cli": "4.0.534",
    "react": "19.3.0",
    "react-dom": "19.3.0",
    "remotion": "4.0.534",
    "katex": "0.19.0"
  },
  "devDependencies": {
    "@types/react": "19.3.0",
    "@types/react-dom": "19.3.0",
    "typescript": "5.9.3"
  }
}
```

## FILE: `docs/WORK_AUTO_V6.md`

Blob SHA: 6d428afdf417a57d92578eab3d7b6fd318ab854c

````markdown
# WORK AUTO V6 · 非数学长视频的视觉生产与 Style 3 交付

本文件管理输入、冻结和导入契约。[V6 制作入口](../skills/style3-input-zip-v6/SKILL.md)管理执行顺序，[高清搜图](../skills/hd-image-search-style3/SKILL.md)管理合格非 AI 网络搜图配额和交接。批次以 main 同一提交为准。常规生产按需读取对应章节；首次接入、换 EXE 版本或与规范不一致时，对照[使用说明](使用说明.md)、[分镜解析](../scripts/pipeline/slideshow.py)、[分段与读音](../scripts/pipeline/slideshow_fish.py)、[音频导入](../scripts/pipeline/stages.py)和[官方校验器](../studio/validate_zip.py)。实际导入行为以源码为准。

## 0. 范围与定稿

用户只提供完整口播即可开工，搜图项目先走真实图交接。每页恰好一份媒体；GPT 负责验收、必要补搜、生成缺图、独立封面、发布资料及内包验证。EXE 按每页一段建立 Manifest，复用已有配音或对普通稿配音，依据实测时长处理音频、字幕与渲染。V6 素材制作不调用付费 Fish、Remotion、YouTube 或 Short。数学 Style 4、历史 V5 四卡和冻结任务仍走各自入口。

收到完整分镜做图片或打包时默认定稿。保留所有正文、标题、页序和 Fish 标签，文件保留原字节。普通粘贴稿按原文保存 UTF-8；明确属于制作备注的内容可写进发布资料，归属不确定的文字不静默删改。只有明确请求编辑的中文草稿适用 §1 的旧有编辑字数规范；定稿不做字数返工、不另加开场或结语。

## 0A. 已配音 ZIP

- 按内包识别。由用户说明或音频、Manifest、回执、时长文件等发现已配音时，在输入端记录必须复用 TTS。先检查原 ZIP 安全性与 CRC，记录冻结成员的相对路径及 SHA-256。原稿（含 BOM 和换行）、音频、发音配置、原 Manifest、时长、回执和依赖逐字节保留。只更新视觉和未被校验绑定的发布字段，保留音频语言设置。源包完整保留，生产用副本。
- 当前 EXE 递归寻找唯一的 `original_narration.txt` 或 `narration.txt`。FishAudioZIPStudio 也接收其他 TXT、MD 及嵌套原稿。若只是文件名不被识别，可在原稿同级增加逐字节相同的 `original_narration.txt`，保留原文件；已有唯一可识别文件就直接用。当前主 EXE 解析时兼容加粗 Slide 标题和独立 Markdown 横线，仍要求有连续分镜。解析失败保留原件并报告，不能编辑已配音文本来过关。
- 保留原稿同级的 `tts/`，其中恰含 `manifest.json`、`manifest-validation.json`、`rendered_segments.json` 和每段原 MP3 与匹配的 `.receipt.json`。例如 `001-seg-001.mp3` 及 `001-seg-001.receipt.json`。渲染清单内的音频相对路径为 `tts/<原 MP3 文件名>`。不往此目录加文件，不转码、重新配音、猜测时长或补造回执。
- Stage 3 根据原稿、语言及分段验证 Manifest；Stage 4 调用 `import_precomputed_tts` 核对 Manifest、回执哈希、模型和规范化文本、分段映射、音频 SHA-256、成员集合及 ffprobe 正时长（声明与实测误差不超过 0.02 秒）。以当前导入器对旧版读音的兼容规则为准，不为旧包重新签名。导入成功后 Stage 5 处理已有音频。存在但不合格的 TTS 阻断；整个目录缺失时，普通执行可走付费分支，所以 §3 显式校验最初的复用要求。
- 输出前从最终内包读回所有冻结成员，按原路径比对源包字节／SHA-256。冻结依赖是根目录白名单的特例。若目标版本无法验证或依赖缺失，保留源包及已完成素材，注明阻断或「素材保留包，TTS 复用未验证」；不可作为已验证成品或交给普通配音回退。

## 1. 普通 Style 3 ZIP 契约（冻结 TTS 见 0A）

普通未配音 ZIP **根目录直接**包含这些文件（不要外包一层文件夹）：

```text
视频标题.zip
├── original_narration.txt       [必须，UTF-8]
├── metadata.json               [必须]
├── slide1.png                  [Slide 1：已有媒体或独立补图]
├── slide2.jpg                  [Slide 2：可为已验收实拍]
├── slide3.mp4                  [Slide 3：仅示例；用户提供视频时可使用]
├── ...
├── thumbnail.jpg               [V6 成品包含独立封面；EXE 支持缺省回退]
└── fish_pronunciation.json     [可选，仅确有自定义发音时]
```

- Slide 媒体允许 `png` / `jpg` / `jpeg` / `webp` / `mp4`；命名优先使用 `slide1.png`、`slide2.mp4` 等。源码也识别 `slide_01.png`、`scene-002.mp4`，但应避免同一页同时出现两份媒体。
- 图片建议 16:9、尽量达到 1920×1080 或更高可用清晰度；最终 EXE 以 1920×1080 `cover` 方式裁切。**不沿用旧 Clean ±5% 尺寸硬门禁**。缩略图建议严格 16:9，源码允许有限宽高比误差，文件最大 50 MB。
- MP4 作为本页画面素材：EXE 会静音播放，不循环；短于该页 Fish 实际配音时才冻结末帧，长于配音则截断。不要尝试在 ZIP 中指定时长。
- 不支持**独立 HOOK**。开场内容应作为 `Slide 1` 的口播及媒体，不写独立 `【HOOK】` 标题，也不添加独立 `hook.mp4`。不要擅自改动已经冻结的开场文本来适配。
- ZIP 的成员名须 Windows 安全、不能绝对路径/`..`/反斜杠、不能重复；EXE 的 ZIP 解压限额为 500 文件、未压缩合计 2 GiB。

`original_narration.txt`：

```text
# 本期完整中文或英文主标题

### Slide 1｜本页标题
[analytical, confident, measured]本页完整原始口播，不删改数字与 Fish tags。

### Slide 2｜第二页标题
[clear, explanatory, measured pace]第二页完整原始口播。
```

新写或明确要求编辑的中文稿使用 `s3-pro-free` 英文方括号语气指令。交稿前逐页核对至少一条，通常 1–3 条，段首或段中按语意放置；复合指令整条保留。收到定稿按 §0A 核对原字节与位置，不按新稿检查补标或换标。

第一非空行是视频主标题（最多 100 字符）。Slide 标题必须从 1 连续编号，正文必须非空。**进入改稿环节的中文草稿，每个 Slide 的朗读正文须独立符合 80–120 汉字（含上下限）**：只统计正文里的汉字，排除主标题、Slide 标题、编号、Fish Audio 标签、标点、阿拉伯数字、英文字母和空白；不能用某页超长补另页过短。本 V6 限制取代旧 200–400 字标准。Slide 标题不会进入配音；所有应当被朗读的内容必须在对应 Slide 正文内。总标题与 Slide 1 之间不得夹有无归属的口播正文；整理前先分辨日期/制作标记与真正口播内容。

`metadata.json`：

**由 V6 制作方主动编写，不依赖用户提供。** 根据原稿撰写准确且适合发布的视频标题、简介及可核实的必要信息；不得编造来源或暗示未证实的新闻事实。


```json
{
  "long": {
    "title": "正式 YouTube 标题",
    "description": "内容相关的完整视频简介、真实来源说明与合适标签"
  },
  "language": "zh"
}
```

`long.title` 必须是 1–100 字符；`long.description` 必须是字符串且不超过 5000 字符。`language` 可省略，让 EXE 根据**口播正文**自动识别 `zh` / `en`；中英混杂或自动识别可能含糊时，应显式设置。Metadata 必须提前制作。搜图项目的简介末尾必须有相关 Hashtags；可列已核实的新闻来源，逐图来源留在输入 ZIP 外。

可选 `fish_pronunciation.json` 格式：

```json
{"slides":{"1":[{"original":"NVIDIA","spoken":"英伟达","kind":"pronunciation"}]}}
```

仅用于确需修改 Fish 发音的词；保留原文与字幕中的原写法。`spoken_link`、`english_number` 等常见规则 EXE 已自动处理，不要重复或添加会改变数字含义的替换。所有自定义替换必须通过官方免费验证。

## 2. 视觉规范按任务读取

| 当前决定 | 权威入口 |
| --- | --- |
| 搜图、60% 计算、来源与上游移交 | [高清搜图](../skills/hd-image-search-style3/SKILL.md) |
| 题材、系列和跨题材页面，包括财经编辑标准 | [频道选材与封面切入点](../skills/style3-input-zip-v6/references/channels.md) |
| 全篇节奏、逐页表达、参考图、语言与图像验收 | [画面选择与验收](../skills/style3-input-zip-v6/references/art-direction.md) |
| 独立封面的概念、财经肖像与手机测试 | [封面设计](../skills/style3-input-zip-v6/references/thumbnail.md) |

## 3. 打包、验证与交付

每篇在独立工作目录完成。普通内包按 §1 根目录契约；已配音包按 §0A 保留嵌套路径。普通包不手工生成 Fish Manifest，不带 V5 的四卡、Clean、HOOK、规划回执或临时图。最终发布资料、封面、连续逐页媒体要齐全；简短相关 hashtags 放在搜图项目简介末尾。来源、署名交接、证据和视觉预览留包外。校验最终 ZIP 成员、安全路径和 CRC。

每个内包执行官方免费校验：

```bash
python studio/validate_zip.py VIDEO.zip --root . --visual-theme style3
```

退出码须为 0 且 JSON 为 `ok: true`。目前官方校验也在原稿同级存在 `tts/` 时实际调用导入器，输出 `precomputed_tts`。普通输入允许为 false；已配音输入必须为 true。按输入模式另运行以下[制作端校验](../scripts/check_style3_delivery.py)；只选本篇对应的一条：

| 输入模式 | 附加命令 |
| --- | --- |
| 搜图，普通稿 | `python scripts/check_style3_delivery.py VIDEO.zip --approved-photos APPROVED_DIR` |
| 搜图，已配音 | `python scripts/check_style3_delivery.py VIDEO.zip --approved-photos APPROVED_DIR --require-precomputed-tts` |
| 独立 V6，已配音 | `python scripts/check_style3_delivery.py VIDEO.zip --require-precomputed-tts` |
| 独立 V6，普通稿 | 只运行官方校验，并人工确认独立封面和逐页视觉 QA |

制作端成功也须退出 0 且 `ok: true`。`--approved-photos` 为兼容保留的参数名；该目录只含最终采用的编号合格非 AI 网络图（按搜图 Skill 可包括摄影、历史档案、科学图、专业非 AI 复原图），工具核对配额、尺寸和打包字节；带复用标记时还须得到 `precomputed_tts_imported: true`。结构校验不能验证画面含义、授权或冻结成员与输入包的逐字节一致性，这些分别在搜图、视觉 QA 与 §0A 核对。

一篇交付一个已验证内包，多篇把通过验证的内包原样放入分发用外层 ZIP。Studio 逐个导入内包。未完成或未获校验的篇另列页码和原因；不把阻断包混入可导入合集。只做单张试图时仅交该图。
````
