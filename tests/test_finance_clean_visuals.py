"""Finance-specific Clean visual-selection and exact-overlay regression tests."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from PIL import Image
import v5_producer as v5
import finance_chart_overlay as overlay


class FinanceCleanVisualTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def spec(self, method='verified_chart_overlay', plot='bar'):
        chart={'kind':plot,'title':'营收同比比较','unit':'亿美元','labels':['2025 Q3','2026 Q3'],
               'values':[10.0,15.0],'source_label':'公司 IR 数据','source_url':'https://example.com/ir/report',
               'as_of':'2026-10-30'}
        if plot=='line':
            chart['labels']=['2024','2025','2026']
            chart['values']=[10.0,13.0,15.0]
        return {
            'name':'clean-001.png','source_slice':'上市公司季度财报',
            'scene_heading':'Slide 1｜营收比较', 'display_title':'营收比较',
            'visual_prompt':'16:9 finance chart; left 40% for cards; top visible title: 营收比较; single-line title inside x=80-1840px in top 0-160px; cards y=224px with 64px clear gap; no fabricated documentary events',
            'prompt_version':'clean-v5.5-single-line','generator':'Image Generation',
            'generation_parameters':{'aspect_ratio':'16:9'},
            'style':'financial_chart','qa_profile':'multigenre-clean-v5',
            'visual_plan':{'format':'earnings_comparison','subject':'finance','question':'增速变化？',
                           'hero_fact':'营收同比增加','render_method':method,'chart':chart,
                           'visual_language':'data_visualization','palette':'slate_teal',
                           'composition':'data_focus','motifs':['earnings_bars'],'sources':[]}
        }

    def test_real_data_required_for_chart(self):
        spec=self.spec()
        v5.asset_key(spec)
        for bad in (
            {'labels':['a','b'],'values':[10]},
            {'labels':['a','b'],'values':[10,float('nan')]},
            {'labels':['a','a'],'values':[10,12]},
            {'source_url':'http://invalid.example/ir'},
            {'as_of':'2026-02-30'},
        ):
            test=json.loads(json.dumps(spec))
            test['visual_plan']['chart'].update(bad)
            with self.subTest(bad=bad),self.assertRaises(v5.GateError):
                v5.asset_key(test)
        test=self.spec(method='imagegen_only')
        test['visual_plan']['chart']=None
        with self.assertRaises(v5.GateError):
            v5.asset_key(test)

    def test_render_receipt_and_cache_gate(self):
        spec=self.spec()
        spec_path=self.root/'spec.json'
        spec_path.write_text(json.dumps(spec,ensure_ascii=False),encoding='utf-8')
        base=self.root/'base.png'
        Image.new('RGB',(1920,1080),'#1A2738').save(base)
        out=self.root/'clean-001.png'
        receipt=self.root/'chart-receipt.json'
        summary=overlay.render(spec_path,base,out,receipt)
        self.assertTrue(summary['ok'])
        self.assertEqual(Image.open(out).size,(1920,1080))
        # Composition cannot replace the source ImageGen on the left.
        self.assertEqual(Image.open(base).getpixel((400,550)),Image.open(out).getpixel((400,550)))
        with self.assertRaisesRegex(v5.GateError,'overlay render receipt'):
            v5.cache_put(self.root/'cache',spec_path,out,approved=True)
        v5.cache_put(self.root/'cache',spec_path,out,approved=True,render_receipt=receipt)
        self.assertTrue(v5.cache_get(self.root/'cache',spec_path,self.root/'out'/'clean-001.png')['cache_hit'])

    def test_chart_accepts_approved_near_target_resolution(self):
        spec_path=self.root/'spec.json'
        spec_path.write_text(json.dumps(self.spec(),ensure_ascii=False),encoding='utf-8')
        base=self.root/'near-base.png'
        Image.new('RGB',(1840,1035),'#1A2738').save(base)
        out=self.root/'clean-001.png'
        receipt=self.root/'near-receipt.json'
        result=overlay.render(spec_path,base,out,receipt)
        self.assertTrue(result['ok'])
        self.assertEqual(Image.open(out).size,(1840,1035))
        v5.cache_put(self.root/'cache',spec_path,out,approved=True,render_receipt=receipt)

    def test_line_chart_and_no_overwrite(self):
        spec_path=self.root/'spec.json'
        spec_path.write_text(json.dumps(self.spec(plot='line'),ensure_ascii=False),encoding='utf-8')
        base=self.root/'base.png'
        Image.new('RGB',(1920,1080),'#122034').save(base)
        out=self.root/'clean-001.png'
        receipt=self.root/'proof.json'
        overlay.render(spec_path,base,out,receipt)
        with self.assertRaises(v5.GateError):
            overlay.render(spec_path,base,out,receipt)


if __name__=='__main__':
    unittest.main()
