"""Multi-genre Clean routing, visual sequence, and 16:9 normalization checks."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import v5_producer as v5


class MultiGenreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.plans=self.root/'plans'
        self.plans.mkdir()

    def spec(self,n,subject,format,style,palette,composition,motifs=None):
        return {'name':f'clean-{n:03d}.png','source_slice':'内容',
                'scene_heading':f'Slide {n}｜主题{n}',
                'display_title':f'主题{n}',
                'visual_prompt':f'16:9 evidence-first editorial; top visible title: 主题{n}; single-line title inside x=80-1840px and top 0-160px; cards y=224px with 64px clear gap; left 40% empty for Cards; no fabricated documentary scenes',
                'prompt_version':'multigenre-v4','generator':'Image Generation',
                'generation_parameters':{'aspect_ratio':'16:9'},
                'style':style,'qa_profile':'multigenre-clean-v5',
                'visual_plan':{'subject':subject,'format':format,'question':'为什么重要？',
                               'hero_fact':'严格依据原稿的事实','render_method':'imagegen_only',
                               'chart':None,'visual_language':'conceptual_editorial',
                               'palette':palette,'composition':composition,
                               'motifs':motifs or [],'sources':[]}}

    def put(self,spec):
        path=self.plans/spec['name'].replace('.png','.json')
        path.write_text(json.dumps(spec,ensure_ascii=False),encoding='utf-8')
        return path

    def test_politics_history_social_are_not_forced_into_finance(self):
        specs=[
            self.spec(1,'politics','institutional_analysis','institutional_editorial',
                      'paper_ink','institutional_focus',['parliament']),
            self.spec(2,'history','historical_timeline','historical_editorial',
                      'warm_archival','timeline',['old_documents']),
            self.spec(3,'social','social_context','social_editorial',
                      'neutral_white','evidence_panel',['voters']),
        ]
        for spec in specs:
            v5.asset_key(spec)
            self.put(spec)
        narration=self.root/'original_narration.txt'
        narration.write_text('整片标题\nSlide 1｜主题1\n内容\nSlide 2｜主题2\n内容\nSlide 3｜主题3\n内容\n',encoding='utf-8')
        self.assertEqual(v5.visual_plan_check(self.plans,narration)['scenes'],3)

        # Changing narration while keeping its Slide title must invalidate all stale plans.
        narration.write_text('整片标题\nSlide 1｜主题1\n正文已经变化\nSlide 2｜主题2\n内容\nSlide 3｜主题3\n内容\n',encoding='utf-8')
        with self.assertRaisesRegex(v5.GateError,'source_slice'):
            v5.visual_plan_check(self.plans,narration)

    def test_repeated_palette_or_layout_is_blocked(self):
        first=self.spec(1,'politics','institutional_analysis','institutional_editorial',
                        'navy_gold','right_hero',['gold_light_trail'])
        second=self.spec(2,'history','historical_context','historical_editorial',
                         'navy_gold','right_hero',['gold_light_trail'])
        self.put(first);p=self.put(second)
        with self.assertRaisesRegex(v5.GateError,'palette'):
            v5.visual_plan_check(self.plans)
        second['visual_plan']['palette']='warm_archival'
        self.put(second)
        with self.assertRaisesRegex(v5.GateError,'composition'):
            v5.visual_plan_check(self.plans)
        second['visual_plan']['composition']='document_spread'
        self.put(second)
        with self.assertRaisesRegex(v5.GateError,'generic motifs'):
            v5.visual_plan_check(self.plans)
        second['visual_plan']['motifs']=['printed_paper']
        self.put(second)
        self.assertTrue(v5.visual_plan_check(self.plans)['ok'])

    def test_source_rights_and_old_qa_block(self):
        spec=self.spec(1,'history','historical_context','historical_editorial',
                       'warm_archival','document_spread')
        spec['visual_plan']['visual_language']='verified_archive'
        with self.assertRaises(v5.GateError): v5.asset_key(spec)
        spec['visual_plan']['sources']=[{'url':'https://example.org/archive/1','kind':'photo',
                                         'rights':'public_domain','description':'Verified archive photo'}]
        # Ensure change is made on correct nested plan.
        spec['visual_plan']['visual_language']='verified_archive'
        v5.asset_key(spec)
        spec['qa_profile']='finance-clean-v3'
        with self.assertRaises(v5.GateError): v5.asset_key(spec)

    def test_normalization_only_small_ratio_error_no_crop(self):
        inp=self.root/'almost.png';out=self.root/'normalized.png'
        Image.new('RGB',(1672,941),'#225588').save(inp)
        result=v5.normalize_clean_image(inp,out)
        self.assertEqual(result['output_resolution'],[1920,1080])
        self.assertEqual(Image.open(out).size,(1920,1080))
        self.assertEqual(Image.open(out).getpixel((100,100)),(34,85,136))
        wrong=self.root/'wrong.png'
        Image.new('RGB',(1200,900),'white').save(wrong)
        with self.assertRaises(v5.GateError):
            v5.normalize_clean_image(wrong,self.root/'reject.png')

if __name__=='__main__':
    unittest.main()
