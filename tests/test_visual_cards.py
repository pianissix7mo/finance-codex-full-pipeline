"""Upstream card input, deterministic production and pre-paid failure boundaries."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from pipeline import stages, rendering
from pipeline.io import Blocked, Handoff, digest, discover, read_json, write_json
from pipeline.visual_cards import (bind_cards, fit_card, load_visual_cards,
                                   validate_visual_cards)
from current_fixtures import card_data, current_ctx
import run_pipeline


class VisualInputTests(unittest.TestCase):
    def test_schema_rejects_invalid_version_counts_order_and_fields(self):
        valid = card_data(['scene-001','scene-002'])
        for path, value in [
            (['schema_version'], x) for x in (0,2,3,True,1.0,'1',None)
        ] + [(['scenes'], []), (['scenes',0,'id'], 'scene-002'),
             (['scenes',0,'cards'], valid['scenes'][0]['cards'][:3]),
             (['scenes',0,'cards'], valid['scenes'][0]['cards']*2),
             (['scenes',0,'cards',0], 'invalid'),
             (['scenes',0,'cards',0,'text'], ''),
             (['scenes',0,'cards',0,'text'], 123),
             (['scenes',0,'cards',0,'emphasis_terms'], ['missing']),
             (['scenes',0,'cards',0,'emphasis_terms'], None),
             (['scenes',0,'cards',0,'emphasis_terms'], ['']),
             (['scenes',0,'cards',0,'count_up'], 1),
             (['scenes',0,'cards',0,'fontSize'], 23),
             (['scenes',0,'cards',0,'fontSize'], True),
             (['scenes',0,'cards',0,'fontSize'], '38'),
             (['scenes',0,'cards',0,'fontSize'], float('nan')),
             (['scenes',0,'cards',0,'fontSize'], float('inf'))]:
            data=copy.deepcopy(valid); target=data
            for key in path[:-1]: target=target[key]
            target[path[-1]]=value
            with self.subTest(path=path,value=value), self.assertRaises(Blocked):
                validate_visual_cards(data,['scene-001','scene-002'])
        for field in ('x','y','width','height','color','animation_family','segment_ids','timing','beat_refs'):
            data=copy.deepcopy(valid); data['scenes'][0]['cards'][0][field]=0
            with self.subTest(extra=field), self.assertRaises(Blocked):
                validate_visual_cards(data,['scene-001','scene-002'])

    def test_scene_rejects_extra_rendering_metadata(self):
        for extra in ('title', 'arbitrary_overlay'):
            data = card_data(['scene-001'])
            data['scenes'][0][extra] = 'not part of card input'
            with self.subTest(extra=extra), self.assertRaises(Blocked) as caught:
                validate_visual_cards(data, ['scene-001'])
            self.assertEqual(caught.exception.data['code'], 'VISUAL_CARDS_CONTRACT')

    def package(self, base, two=False):
        (base/'narration.txt').write_text('Slide 1｜标题\n第一句。第二句。第三句。第四句。'+
            ('\nSlide 2｜另一个标题\n另一个 Scene。' if two else ''), encoding='utf-8')
        for name in ['scene1_clean.png','thumbnail.png']+(['scene2_clean.png'] if two else []):
            Image.new('RGB',(160,90)).save(base/name)
        write_json(base/'visual_cards.json',card_data(['scene-001','scene-002'] if two else ['scene-001']))

    def test_zip_discovery_finds_cards_metadata_and_ignores_existing_short(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); package=base/'package';package.mkdir();self.package(package,two=True)
            (package/'Long_Title.txt').write_text('原样标题',encoding='utf-8')
            (package/'Long_Description.txt').write_text('原样简介 #finance',encoding='utf-8')
            Image.new('RGB',(90,160)).save(package/'short1.png')
            (package/'Short_Title.txt').write_text('ignored Short metadata')
            (package/'Short_Description.txt').write_text('#shorts ignored')
            archive=base/'input.zip'
            with zipfile.ZipFile(archive,'w') as z:
                for p in package.iterdir():z.write(p,'assets/'+p.name)
            extracted=base/'extracted'
            proc=subprocess.run([sys.executable,ROOT/'scripts/extract_input_zip.py',archive,'--root',base],capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
            result=discover(ROOT,input_dir=Path(proc.stdout.strip()))
            self.assertEqual(result['visual_cards']['sha256'],digest(package/'visual_cards.json'))
            self.assertEqual(result['provided_metadata']['long'],{'title':'原样标题','description':'原样简介 #finance'})
            self.assertEqual(len(result['scenes']),2)
            self.assertNotIn('short_images',result)

    def test_optional_short_metadata_does_not_contaminate_supplied_long_description(self):
        from pipeline.io import parse_metadata_text
        result=parse_metadata_text('Long Title: T\nLong Description:\nExact Long\nShort Video Title: Ignore\nShort Video Description: Ignore #shorts')
        self.assertEqual(result,{'long':{'title':'T','description':'Exact Long'}})

    def test_missing_duplicate_malformed_and_reordered_cards_fail_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);self.package(base,two=True)
            path=base/'visual_cards.json'; path.unlink()
            with self.assertRaises(Blocked) as caught:discover(ROOT,input_dir=base)
            self.assertEqual(caught.exception.data['code'],'VISUAL_CARDS_REQUIRED')
            path.write_text('{')
            with self.assertRaises(Blocked):discover(ROOT,input_dir=base)
            data=card_data(['scene-002','scene-001']);write_json(path,data)
            with self.assertRaises(Blocked):discover(ROOT,input_dir=base)
            write_json(path,card_data(['scene-001','scene-002']))
            nested=base/'nested';nested.mkdir();write_json(nested/'visual_cards.json',data)
            with self.assertRaises(Blocked):discover(ROOT,input_dir=base)

    def test_narration_heading_count_must_match_visual_scenes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);self.package(base)
            (base/'narration.txt').write_text('Slide 1｜A\nA\nSlide 2｜B\nB')
            with self.assertRaises(Blocked) as caught:discover(ROOT,input_dir=base)
            self.assertEqual(caught.exception.data['code'],'NARRATION_SCENE_COUNT')

    def test_cards_are_in_fingerprint_and_resume_rejects_changed_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);self.package(base)
            first=discover(ROOT,input_dir=base)
            self.assertEqual(run_pipeline._validate_resume_input_snapshot(first),first)
            data=read_json(base/'visual_cards.json');data['scenes'][0]['cards'][0]['text']='changed'
            write_json(base/'visual_cards.json',data)
            self.assertNotEqual(first['input_fingerprint'],discover(ROOT,input_dir=base)['input_fingerprint'])
            with self.assertRaises(Blocked) as caught:run_pipeline._validate_resume_input_snapshot(first)
            self.assertEqual(caught.exception.data['code'],'JOB_INPUT_CHANGED')


class DeterministicCardTests(unittest.TestCase):
    def test_binding_preserves_copy_breaks_emphasis_countup_and_order(self):
        cards=card_data(['scene-001','scene-002'])
        cards['scenes'][0]['cards'][0].update(text='百分之三十\n原文',emphasis_terms=['百分之三十'],count_up=True)
        before=copy.deepcopy(cards)
        with tempfile.TemporaryDirectory() as tmp:
            ctx=current_ctx(Path(tmp),two_scenes=True)
            layouts=bind_cards(cards,read_json(ctx['job']/'manifest.json'),read_json(ctx['job']/'final-timing.json'))
            self.assertEqual(cards,before)
            self.assertEqual([b['segment_ids'] for s in layouts for b in s['blocks']],[[f's{i}'] for i in range(1,9)])
            self.assertEqual([(b['x'],b['y'],b['width'],b['height']) for b in layouts[0]['blocks']],[(20,y,684,148) for y in (224,392,560,728)])
            self.assertEqual(layouts[0]['blocks'][0]['text'],'百分之三十\n原文')
            self.assertEqual(layouts[0]['blocks'][0]['emphasis_terms'],['百分之三十'])
            self.assertTrue(layouts[0]['blocks'][0]['count_up'])

    def test_preferred_font_reduces_by_two_and_always_tries_24(self):
        card={'text':'A','fontSize':38,'emphasis_terms':[]}
        self.assertEqual(fit_card(card)[0],38)
        card.update(text='测'*18,fontSize=38)
        self.assertEqual(fit_card(card)[0],32)
        self.assertEqual(card['fontSize'],38)
        card.update(text='测'*25,fontSize=25)
        self.assertEqual(fit_card(card)[0],24)
        card.update(text='测'*200,fontSize=38)
        with self.assertRaises(Blocked) as caught:fit_card(card)[0]
        self.assertEqual(caught.exception.data['code'],'CARD_TEXT_OVERFLOW')
        card.update(text='A',fontSize=1e300)
        self.assertGreaterEqual(fit_card(card)[0],24)

    def test_bad_missing_reordered_or_changed_fish_timing_fails_mechanical_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=current_ctx(Path(tmp));manifest=read_json(ctx['job']/'manifest.json');timing=read_json(ctx['job']/'final-timing.json');cards=load_visual_cards(ctx['input']['visual_cards']['path'],['scene-001'])
            for field,value in [('final_start',float('nan')),('final_end',float('inf')),('final_start',-1),('final_end',1),('final_end',8)]:
                bad=copy.deepcopy(timing);bad['segments'][0][field]=value
                with self.subTest(field=field,value=value),self.assertRaises(Blocked):bind_cards(cards,manifest,bad)
            for field,value in [('final_duration',0),('final_duration',float('nan')),('segments',timing['segments'][:3]),('segments',list(reversed(timing['segments'])))]:
                bad=copy.deepcopy(timing);bad[field]=value
                with self.subTest(field=field),self.assertRaises(Blocked):bind_cards(cards,manifest,bad)
            bad=copy.deepcopy(timing);bad['segments'][1]['final_start']=1.6
            with self.assertRaises(Blocked):bind_cards(cards,manifest,bad)
            bad=copy.deepcopy(timing);bad['segments'][0]['display_text']='changed'
            with self.assertRaises(Blocked):bind_cards(cards,manifest,bad)

    def test_props_preserve_raw_card_text_and_fish_reveal_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=current_ctx(Path(tmp));plan=read_json(ctx['job']/'bound-cards.json')
            plan['layouts'][0]['blocks'][0].update(text='百分之三十\n最终原文',emphasis_terms=['百分之三十'],count_up=True)
            write_json(ctx['job']/'bound-cards.json',plan)
            props=read_json(rendering.prepare_remotion(ctx)[0]);blocks=props['scenes'][0]['blocks']
            self.assertEqual(blocks[0]['text'],'百分之三十\n最终原文')
            self.assertEqual(blocks[0]['emphasisTerms'],['百分之三十'])
            self.assertEqual([b['textStartFrame'] for b in blocks],[45,60,75,90])
            self.assertTrue(all(a['textEndFrame']<=b['textStartFrame'] for a,b in zip(blocks,blocks[1:])))
            self.assertEqual(props['scenes'][0]['motionFamily'],'fish_reveal')

    def test_binding_stage_is_local_and_render_never_requests_model_or_stills(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=current_ctx(Path(tmp));ctx['input'].update(job_id='fixture',scenes=[{'id':'scene-001','clean_background':str(ctx['public']/'scene-001.png')}])
            Image.new('RGB',(160,90)).save(ctx['public']/'scene-001.png')
            ctx['input']['scenes'][0]['clean_sha256']=digest(ctx['public']/'scene-001.png')
            write_json(ctx['job']/'stage-2a-plan.json',{'long_metadata':{'title':'T','description':'D'}})
            with patch.object(stages,'handoff',side_effect=AssertionError('unexpected handoff')):
                stages.bind_visual_cards(ctx)
                rendering.prepare_remotion(ctx)
            with patch.object(rendering,'_prepare_render_font'),patch.object(rendering,'_prepare_remotion_browser',return_value=[]),patch.object(rendering,'_run_remotion') as runner:
                outputs=rendering.render(ctx)
            self.assertEqual(len(outputs),1)
            self.assertEqual(runner.call_count,1)
            self.assertEqual(runner.call_args.args[0][1],'render')
            self.assertFalse((ctx['job']/'handoffs').exists())
            self.assertEqual(stages.MODEL_STAGES,{2})

    def test_numeric_input_failure_happens_before_paid_fish(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);job=base/'job';job.mkdir();(base/'narration.txt').write_text('第一句。第二句。第三句。第四句。')
            cards=card_data(['scene-001']);cards['scenes'][0]['cards'][0]['text']='91%';write_json(base/'visual_cards.json',cards)
            ctx={'root':ROOT,'job':job,'input':{'job_id':'fixture','narration':str(base/'narration.txt'),
                'visual_cards':{'path':str(base/'visual_cards.json')},'scenes':[{'id':'scene-001'}],
                'provided_metadata':{'long':{'title':'T','description':'D'}}}}
            planning={'excluded_heading_lines':[],'closing_in_source':False,'segments':[
                {'id':f's{i}','scene_id':'scene-001','display_text':text,'tts_text':text,'tts_replacements':[]}
                for i,text in enumerate(['第一句。','第二句。','第三句。','第四句。'])]}
            review={'reviews':[{'scene_id':'scene-001','card':i,'supported':i!=1,
                                 'reason':'invented value' if i==1 else ''} for i in range(1,5)]}
            def respond(*args, **kwargs):
                return planning if kwargs.get('handoff_id')=='stage_2_plan' else review
            with patch.object(stages,'handoff',side_effect=respond),self.assertRaises(Blocked) as caught:
                stages.manifest(ctx)
            self.assertEqual(caught.exception.data['code'],'CARD_NUMERIC_TRUTH')
            self.assertFalse((job/'stage-2a-plan.json').exists())

    def test_stage2a_requests_only_narration_beats_and_missing_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);job=base/'job';job.mkdir();path=base/'visual_cards.json';write_json(path,card_data(['scene-001']))
            ctx={'job':job,'input':{'job_id':'fixture','narration':'source.txt','scenes':[{'id':'scene-001'}],
                'visual_cards':{'path':str(path)},'provided_metadata':{'long':{'title':'T','description':'D'}}}}
            with self.assertRaises(Handoff):stages.manifest(ctx)
            request=read_json(job/'handoffs/stage_2_plan.request.json')
            self.assertEqual(set(request['response_schema']),{'excluded_heading_lines','closing_in_source','segments','card_numeric_reviews'})
            self.assertEqual(request['inputs']['ordered_card_text'],[['A','B','C','D']])
            self.assertEqual(request['inputs']['provided_metadata']['long'],{'title':'T','description':'D'})


if __name__=='__main__':unittest.main()

