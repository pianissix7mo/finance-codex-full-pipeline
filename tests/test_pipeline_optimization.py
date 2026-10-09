import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from current_fixtures import fixture_discover, add_card_input

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from pipeline import io as pipeline_io, stages, rendering
import fish_tts
import publish_finance
import run_pipeline


from pipeline import display

class PipelineOptimizationTests(unittest.TestCase):
    def _image(self, path, size):
        Image.new('RGB', size, 'white').save(path)


    def test_filename_roles_identify_clean_assets_without_visual_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'narration.txt').write_text('测试正文', encoding='utf-8')
            for scene in [1, 2]:
                self._image(base / f'scene{scene}_clean.png', (1600, 900))
            self._image(base / 'youtube_thumbnail.png', (1600, 900))
            result = fixture_discover(ROOT, input_dir=base)
            self.assertEqual(result['order_source'], 'role-filenames')
            self.assertEqual([Path(s['path']).name for s in result['scenes']], ['scene1_clean.png','scene2_clean.png'])
            self.assertEqual([Path(s['clean_background']).name for s in result['scenes']], ['scene1_clean.png','scene2_clean.png'])
            self.assertEqual(Path(result['thumbnail']['path']).name, 'youtube_thumbnail.png')

    def test_filename_roles_prefer_clean_and_fall_back_to_full(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'narration.txt').write_text('测试正文', encoding='utf-8')
            self._image(base / 'scene1_full.png', (1600, 900))
            self._image(base / 'scene1_clean.png', (1600, 900))
            self._image(base / 'scene2_full.png', (1600, 900))
            self._image(base / 'youtube_thumbnail.png', (1600, 900))
            result = fixture_discover(ROOT, input_dir=base)
            self.assertEqual(
                [Path(s['path']).name for s in result['scenes']],
                ['scene1_clean.png'],
            )

    def test_explicit_input_dir_ignores_stale_default_descriptor_and_conflicts_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root/'work/old'; old.mkdir(parents=True)
            new = root/'new'; new.mkdir()
            (old/'narration.txt').write_text('旧任务', encoding='utf-8')
            (new/'narration.txt').write_text('新任务', encoding='utf-8')
            for base in (old, new):
                self._image(base/'scene1_clean.png', (1600, 900))
                self._image(base/'youtube_thumbnail.png', (1600, 900))
            pipeline_io.write_json(root/'work/input.json', {
                'narration':'old/narration.txt',
                'images':['old/scene1_clean.png'],
                'thumbnail':'old/youtube_thumbnail.png',
            })
            result = fixture_discover(root, input_dir=new)
            self.assertEqual(Path(result['narration']), (new/'narration.txt').resolve())
            self.assertEqual(result['order_source'], 'role-filenames')
            with self.assertRaises(pipeline_io.Blocked) as caught:
                fixture_discover(root, descriptor=root/'work/input.json', input_dir=new)
            self.assertEqual(caught.exception.data['code'], 'INPUT_SOURCE_CONFLICT')

    def test_partial_provided_metadata_is_preserved_field_by_field(self):
        ctx = {'input': {
            'narration':'/tmp/narration.txt',
            'scenes':[{'id':'scene-001'}],
            'provided_metadata': {
                'long': {'title':'用户 Long 标题'},
            },
        }}
        supplied_long = stages._provided_metadata(ctx, 'long')
        long_schema = stages._metadata_request_schema(supplied_long)
        self.assertNotIn('title', long_schema)
        self.assertIn('description', long_schema)
        long_meta = stages._finalize_metadata(
            supplied_long,
            {'description':'生成简介', 'hashtags':['测试']},
        )
        self.assertEqual(long_meta['title'], '用户 Long 标题')
        self.assertIn('生成简介', long_meta['description'])


    def test_only_narration_requires_model_handoff(self):
        self.assertEqual(stages.MODEL_STAGES, {2})
        self.assertNotIn(7, stages.MODEL_STAGES)
        self.assertNotIn(10, stages.MODEL_STAGES)
        self.assertNotIn(13, stages.MODEL_STAGES)
        self.assertNotIn(14, stages.MODEL_STAGES)

    def test_initial_plan_request_is_compact_and_stage7_has_no_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); job = root/'job'; job.mkdir()
            narration = root/'narration.txt'; narration.write_text('正文', encoding='utf-8')
            ctx = {'root':root,'job':job,'public':root/'public','input':{
                'job_id':'abc123','narration':str(narration),'order_source':'role-filenames','overrides':{},
                'scenes':[{'id':'scene-001','path':'/in/scene1_clean.png','clean_background':'/in/scene1_clean.png'}],
                'thumbnail':{'path':'/in/thumbnail.png'},
            }}
            with self.assertRaises(pipeline_io.Handoff):
                stages.manifest(add_card_input(ctx))
            request = job/'handoffs/stage_2_plan.request.json'
            self.assertLess(request.stat().st_size, 8 * 1024)
            request_text = request.read_text(encoding='utf-8')
            self.assertNotIn('source_body_text', request_text)
            self.assertFalse((job/'handoffs/stage_7.request.json').exists())

    def test_stage7_derives_enter_frame_from_compact_timing(self):
        from current_fixtures import current_ctx
        with tempfile.TemporaryDirectory() as tmp:
            ctx=current_ctx(Path(tmp))
            data=pipeline_io.read_json(stages.prepare_remotion(ctx)[0])
            self.assertEqual([b['textStartFrame'] for b in data['scenes'][0]['blocks']], [45,60,75,90])
            self.assertEqual(data['captions'][0]['startFrame'],45)
            self.assertEqual(data['captions'][0]['text'],'30%')


    def test_thumbnail_failure_does_not_erase_confirmed_video(self):
        payload = {'ok':True,'video_uploaded':True,'video_id':'abcdefghijk','channel':'finance','privacy':'unlisted',
                   'thumbnail_requested':True,'thumbnail_uploaded':False,'thumbnail_failed':True}
        receipt = stages.upload_receipt(json.dumps(payload), 'unlisted')
        self.assertTrue(receipt['video_uploaded'])
        self.assertTrue(receipt['thumbnail_failed'])
        self.assertEqual(receipt['video_id'], 'abcdefghijk')

    def test_stage2a_freezes_current_manifest_and_metadata(self):
        source = (ROOT / 'scripts/pipeline/stages.py').read_text(encoding='utf-8')
        section = source.split('def manifest(ctx):', 1)[1].split('def bind_visual_cards', 1)[0]
        self.assertIn("handoff_id='stage_2_plan'", section)
        self.assertIn('manifest.json', section)
        self.assertIn("stage-2a-plan.json", section)

    def test_stage3_reuses_its_receipt_for_unchanged_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); job = root/'job'; job.mkdir()
            manifest = job/'manifest.json'
            manifest.write_text('{"example":true}', encoding='utf-8')
            pipeline_io.write_json(job/'manifest-validation.json', {
                'ok':True,
                'manifest_sha256':pipeline_io.digest(manifest),
            }, compact=True)
            ctx = {'root':root,'job':job}
            with patch.object(stages, 'script', side_effect=AssertionError('validation reran')):
                target = stages.execute_stage(3, ctx)[0]
            self.assertEqual(target, job/'manifest-validation.json')

    def test_stage4_and_stage5_finish_before_post_fish_visual_stage(self):
        source = (ROOT / 'scripts/pipeline/stages.py').read_text(encoding='utf-8')
        section = source.split('def execute_stage(number, ctx):', 1)[1]
        stage4 = section.index("if number == 4:")
        stage5 = section.index("if number == 5:")
        stage6 = section.index("if number == 6:")
        self.assertLess(stage4, stage5)
        self.assertLess(stage5, stage6)
        self.assertIn("script(root, 'fish_tts.py'", section[stage4:stage5])
        self.assertIn('return bind_visual_cards(ctx)', section[stage6:])

    def test_fish_uses_free_model_and_first_real_segment_as_single_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); manifest=base/'manifest.json'; out=base/'tts'
            manifest.write_text(json.dumps({'segments':[
                {'id':'seg-001','scene_id':'scene-001','display_text':'甲','tts_text':'[confident] 甲'},
                {'id':'seg-002','scene_id':'scene-001','display_text':'乙','tts_text':'[confident] 乙'},
            ]}, ensure_ascii=False), encoding='utf-8')
            calls=[]
            def fake_synthesize(text, api_key, reference_id, *, retry_402, display_text=None):
                calls.append((text,retry_402,fish_tts.request_headers(api_key)['model']))
                return b'fake-mp3'
            argv=['fish_tts.py',str(manifest),'--out',str(out)]
            with patch.object(fish_tts,'synthesize',side_effect=fake_synthesize), \
                 patch.object(fish_tts,'ffprobe_duration',return_value=1.0), patch.object(sys,'argv',argv), \
                 patch.dict(os.environ,{'FISH_AUDIO_API_KEY':'test-key','FISH_AUDIO_REFERENCE_ID':'test-voice'},clear=False):
                self.assertEqual(fish_tts.main(),0)
            self.assertEqual(calls[0][1], True)
            self.assertEqual(calls[1][1], True)
            self.assertTrue(all(model == 's2.1-pro-free' for _,_,model in calls))

    def test_fast_resume_skips_full_preflight_assessment(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/'narration.txt').write_text('测试正文', encoding='utf-8')
            self._image(base/'scene1_clean.png',(1600,900))
            self._image(base/'youtube_thumbnail.png',(1600,900))
            old_root = run_pipeline.ROOT
            try:
                run_pipeline.ROOT = base
                inputs = fixture_discover(base, input_dir=base)
                state = base/'state.json'
                pipeline_io.write_json(state, {'job_id':inputs['job_id'],                    'commit':'test','stages':{},'completed_stages':[]}, compact=True)
                args = type('Args',(),{'state':str(state),'input_manifest':None,'input_dir':str(base)})()
                with patch.object(run_pipeline,'inspect',side_effect=AssertionError('full inspect called')):
                    report = run_pipeline.resume_assess(args)
                self.assertTrue(report['ready'])
                self.assertEqual(report['stage_graph'],[])
            finally:
                run_pipeline.ROOT = old_root

    def test_fast_resume_uses_saved_inputs_without_rediscovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/'narration.txt').write_text('测试正文', encoding='utf-8')
            self._image(base/'scene1_clean.png',(1600,900))
            self._image(base/'youtube_thumbnail.png',(1600,900))
            old_root = run_pipeline.ROOT
            try:
                run_pipeline.ROOT = base
                inputs = fixture_discover(base, input_dir=base)
                state = base/'state.json'
                pipeline_io.write_json(state, {
                    'job_id':inputs['job_id'],
                    'input_fingerprint':inputs['input_fingerprint'],
                    'inputs':inputs,
                                        'commit':'test','stages':{},'completed_stages':[],
                }, compact=True)
                args = type('Args',(),{'state':str(state),'input_manifest':None,'input_dir':None})()
                with patch.object(run_pipeline,'inspect',side_effect=AssertionError('full inspect called')), \
                     patch.object(run_pipeline,'discover',side_effect=AssertionError('resume rediscovered inputs')):
                    report = run_pipeline.resume_assess(args)
                self.assertTrue(report['ready'])
                self.assertEqual(report['stage_graph'],[])
                self.assertEqual(report['inputs']['input_fingerprint'], inputs['input_fingerprint'])
            finally:
                run_pipeline.ROOT = old_root

    def test_fast_resume_rejects_changed_saved_input_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            narration = base/'narration.txt'
            narration.write_text('测试正文', encoding='utf-8')
            self._image(base/'scene1_clean.png',(1600,900))
            self._image(base/'youtube_thumbnail.png',(1600,900))
            old_root = run_pipeline.ROOT
            try:
                run_pipeline.ROOT = base
                inputs = fixture_discover(base, input_dir=base)
                state = base/'state.json'
                pipeline_io.write_json(state, {
                    'job_id':inputs['job_id'],
                    'input_fingerprint':inputs['input_fingerprint'],
                    'inputs':inputs,
                                        'commit':'test','stages':{},'completed_stages':[],
                }, compact=True)
                narration.write_text('被修改的正文', encoding='utf-8')
                args = type('Args',(),{'state':str(state),'input_manifest':None,'input_dir':None})()
                with self.assertRaises(pipeline_io.Blocked) as caught:
                    run_pipeline.resume_assess(args)
                self.assertEqual(caught.exception.data['code'], 'JOB_INPUT_CHANGED')
            finally:
                run_pipeline.ROOT = old_root



    def test_unconfirmed_upload_reconciles_saved_receipt_before_resend(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); job = root/'job'; job.mkdir()
            (job/'final.mp4').write_bytes(b'validated-media')
            pipeline_io.write_json(job/'long-metadata.json', {'title':'title','description':'desc'})
            ctx = {'job':job,'privacy':'unlisted','run_id':'run-current'}
            expected = run_pipeline._expected_upload_identity(11, ctx)
            attempt = job/'stage_11.external-attempt.json'
            raw = job/'long-upload.raw.json'
            calls = {'count':0}

            def fake_execute(number, inner_ctx):
                calls['count'] += 1
                pipeline_io.write_json(attempt, {
                    **expected,
                    'attempt_count':1,
                    'status':'unconfirmed_response',
                    'detail':'response omitted video_id',
                }, compact=True)
                pipeline_io.write_json(raw, {
                    'ok':True,'video_uploaded':True,'thumbnail_uploaded':True,'video_id':'abcdefghijk',
                    'channel':'finance','privacy':'unlisted',
                    **expected,
                }, compact=True)
                raise pipeline_io.Blocked('PUBLISHER_UNCONFIRMED', 'unconfirmed response')

            with patch.object(run_pipeline, 'execute_stage', side_effect=fake_execute):
                with self.assertRaises(pipeline_io.Blocked):
                    run_pipeline.execute_stage(11, ctx)
            self.assertEqual(run_pipeline._recover_saved_upload(11, ctx), job/'long-upload.json')
            self.assertEqual(calls['count'], 1)





    def test_confirmed_attempt_recovery_rejects_wrong_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); job = root/'job'; job.mkdir()
            (job/'final.mp4').write_bytes(b'current-video')
            pipeline_io.write_json(job/'long-metadata.json', {'title':'title','description':'desc'})
            ctx = {'job':job,'privacy':'unlisted','run_id':'run-current'}
            expected = run_pipeline._expected_upload_identity(11, ctx)
            pipeline_io.write_json(job/'stage_11.external-attempt.json', {
                **expected,
                'run_id':'run-old',
                'status':'confirmed',
                'attempt_count':1,
                'video_id':'abcdefghijk',
            }, compact=True)
            with self.assertRaises(pipeline_io.Blocked) as caught:
                run_pipeline._recover_saved_upload(11, ctx)
            self.assertEqual(caught.exception.data['code'], 'UPLOAD_ATTEMPT_IDENTITY_MISMATCH')
            self.assertFalse((job/'long-upload.json').exists())

    def test_manual_reconciliation_rejects_incomplete_receipt_without_metadata_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); job = root/'job'; job.mkdir()
            (job/'final.mp4').write_bytes(b'current-video')
            pipeline_io.write_json(job/'long-metadata.json', {'title':'title','description':'desc'})
            ctx = {'job':job,'privacy':'unlisted','run_id':'fixture-job'}
            expected = run_pipeline._expected_upload_identity(11, ctx)
            supplied = {
                'ok':True,
                'video_uploaded':True,'thumbnail_uploaded':True,
                'video_id':'abcdefghijk',
                'channel':'finance',
                'privacy':'unlisted',
                'run_id':'fixture-job',
                'stage':11,
                'media_sha256':expected['media_sha256'],
            }
            with self.assertRaises(pipeline_io.Blocked) as caught:
                run_pipeline._normalize_manual_reconcile_receipt(11, ctx, supplied)
            self.assertEqual(caught.exception.data['code'], 'RECONCILE_IDENTITY')

            supplied['metadata_sha256'] = expected['metadata_sha256']
            normalized = run_pipeline._normalize_manual_reconcile_receipt(11, ctx, supplied)
            self.assertEqual(normalized['metadata_sha256'], expected['metadata_sha256'])



    def test_stage2_does_not_require_fish_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            run_pipeline.guard_stage(2, {'root':ROOT})


    def test_preflight_defers_later_stage_dependencies(self):
        source = (ROOT / 'scripts/run_pipeline.py').read_text(encoding='utf-8')
        assess = source.split('def assess(args, verbose=False):', 1)[1].split('def _state_path', 1)[0]
        self.assertNotIn("REMOTION_NOT_INSTALLED", assess)
        self.assertIn("DEFERRED_STAGE_DEPENDENCIES", assess)

    def test_runtime_credentials_are_recoverable_hydration_and_direct_youtube_is_guarded(self):
        with patch.object(run_pipeline, '_ensure_python_module'), patch.object(run_pipeline, '_require_command'), \
             patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(pipeline_io.Blocked) as caught:
                run_pipeline.guard_stage(4, {})
            self.assertEqual(caught.exception.data['code'], 'RUNTIME_AUTO_HYDRATION_PENDING')
            self.assertTrue(caught.exception.data['recoverable'])
            self.assertFalse(caught.exception.data['user_input_required'])
            self.assertFalse(caught.exception.data['user_interaction_required'])
            self.assertFalse(caught.exception.data['consent_checkpoint'])
            self.assertEqual(
                caught.exception.data['action'],
                'AUTO_HYDRATE',
            )
            # Credential resolution belongs to the uploader, including its repository token.
            run_pipeline.guard_stage(11, {})

            with patch.dict(os.environ, {
                                'YOUTUBE_CLIENT_ID': 'client',
                'YOUTUBE_CLIENT_SECRET': 'secret',
                'YOUTUBE_REFRESH_TOKEN_FINANCE': 'refresh',
            }, clear=False):
                run_pipeline.guard_stage(11, {})

            source = (ROOT / 'scripts/run_pipeline.py').read_text(encoding='utf-8')
            self.assertIn("'PROJECT_SCOPE_AUTO_CONTINUE'", source)
            self.assertNotIn("'PROJECT_STANDING_AUTHORIZATION_APPLIES'", source)

    def test_visible_numeric_normalizer_handles_technical_models_and_keeps_idioms(self):
        source = '真武V九百，Qwen 四点五，五十万张卡，十万亿参数，二零二五年，二零二七财年，AI一口气发布，一是模型二是芯片'
        self.assertEqual(
            display._normalize_display_text(source),
            '真武V900，Qwen 4.5，50万张卡，10万亿参数，2025年，2027财年，AI一口气发布，一是模型二是芯片',
        )

    def test_renderer_uses_bundled_network_free_cjk_font(self):
        source = (ROOT / 'src/video.tsx').read_text(encoding='utf-8')
        package = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))
        self.assertNotIn('@remotion/google-fonts', package['dependencies'])
        self.assertEqual(package['dependencies']['@fontsource/noto-sans-sc'], '5.3.0')
        self.assertNotIn('@remotion/google-fonts', source)
        self.assertNotIn('loadFont(', source)
        for weight in ('400', '600', '700', '800'):
            self.assertIn(f"@fontsource/noto-sans-sc/{weight}.css", source)
        self.assertIn('const CJK_FONT_FAMILY = \'"Noto Sans SC", sans-serif\';', source)

    def test_stage8_browser_prep_reuses_local_chromium_without_ensure(self):
        cli = Path('/repo/node_modules/.bin/remotion')
        with patch.object(rendering.shutil, 'which', side_effect=lambda name: '/usr/bin/chromium' if name == 'chromium' else None), \
             patch.object(rendering, 'run', return_value='') as runner:
            args = rendering._prepare_remotion_browser({'root':Path('/repo'),'job':Path('/repo/job')}, cli)
        self.assertEqual(args, ['--browser-executable', '/usr/bin/chromium'])
        runner.assert_not_called()

    def test_stage8_browser_prep_ensures_once_only_without_local_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli = root/'node_modules/.bin/remotion'
            with patch.object(rendering.shutil, 'which', return_value=None), \
                 patch.object(rendering, 'run', return_value='') as runner:
                args = rendering._prepare_remotion_browser({'root':root,'job':root/'job'}, cli)
            self.assertEqual(args, [])
            runner.assert_called_once_with([cli, 'browser', 'ensure'], root, timeout=300)

    def test_stage8_font_prep_only_recovers_missing_pinned_font_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in rendering._CJK_FONT_FILES:
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('ok', encoding='utf-8')
            with patch.object(rendering, 'run', return_value='') as runner:
                rendering._prepare_render_font(root)
            runner.assert_not_called()

            (root / rendering._CJK_FONT_FILES[0]).unlink()

            def recover(cmd, cwd, timeout=120, env=None):
                self.assertIn('@fontsource/noto-sans-sc@5.3.0', [str(x) for x in cmd])
                for rel in rendering._CJK_FONT_FILES:
                    path = root / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('ok', encoding='utf-8')
                return ''

            with patch.object(rendering.shutil, 'which', side_effect=lambda name: '/usr/bin/npm' if name == 'npm' else None), \
                 patch.object(rendering, 'run', side_effect=recover) as runner:
                rendering._prepare_render_font(root)
            runner.assert_called_once()

    def test_stage8_network_sandbox_failure_uses_existing_compat_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compat = root/'scripts/remotion_network_compat.cjs'
            compat.parent.mkdir()
            compat.write_text('// fixture')
            cli = root/'node_modules/.bin/remotion'
            failure = pipeline_io.Blocked('COMMAND_FAILED', 'sandbox',
                stderr='uv_interface_addresses returned Unknown system error 1')
            with patch.object(rendering.shutil, 'which', return_value=None), \
                 patch.object(rendering, 'run', side_effect=[failure, 'ok']) as runner:
                self.assertEqual(rendering._prepare_remotion_browser({'root':root}, cli), [])
            self.assertEqual(runner.call_count, 2)
            self.assertIn('--require=', runner.call_args.kwargs['env']['NODE_OPTIONS'])


    def test_publish_finance_thumbnail_content_type_preserves_png(self):
        self.assertEqual(publish_finance._thumbnail_content_type(Path('thumb.png')), 'image/png')
        self.assertEqual(publish_finance._thumbnail_content_type(Path('thumb.jpg')), 'image/jpeg')
        self.assertEqual(publish_finance._thumbnail_content_type(Path('thumb.jpeg')), 'image/jpeg')

    def test_publish_finance_invalid_privacy_fails_before_audio_validation(self):
        argv = ['publish_finance.py', 'missing.mp4', '--timing', 'job/final-timing.json', '--title', 'test', '--privacy', 'invalid']
        with patch.object(sys, 'argv', argv), \
             patch.object(publish_finance, 'validate_before_upload') as validator:
            with self.assertRaisesRegex(ValueError, 'privacy must be'):
                publish_finance.main()
        validator.assert_not_called()



if __name__ == '__main__':
    unittest.main()

