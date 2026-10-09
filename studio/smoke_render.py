"""Unpaid native render smoke: synthetic plates/audio, four cards and CJK subtitles."""
import json
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pipeline.io import write_json,digest,read_json,script
from pipeline.visual_cards import bind_cards
from pipeline.rendering import prepare_remotion,render
from PIL import Image
from studio.engine import environment,data_directory


def main():
    root=Path(__file__).resolve().parents[1]
    directory=data_directory()
    os.environ.update(environment(root,directory,{'gpu':'CPU Only','channel':{'channel_id':'OFFLINE-TEST'}}))
    run_id='offline-render-smoke';job=root/'work/jobs'/run_id;public=root/'public/jobs'/run_id
    job.mkdir(parents=True,exist_ok=True);public.mkdir(parents=True,exist_ok=True)
    texts=['离线测试第一段','第二段中文卡片','第三段字幕检查','第四段音画验证']
    segments=[{'id':f's{i+1}','scene_id':'scene-001','display_text':text,'tts_text':text,'tts_replacements':[],
               'final_start':1.5+i*.5,'final_end':1.9+i*.5} for i,text in enumerate(texts)]
    timing={'final_duration':5.0,'segments':segments}
    cards={'schema_version':1,'scenes':[{'id':'scene-001','cards':[{'text':text,'fontSize':38,'emphasis_terms':[],'count_up':False} for text in texts]}]}
    Image.new('RGB',(1920,1080),(22,35,52)).save(public/'scene-001.png')
    write_json(job/'visual_cards.json',cards);write_json(job/'manifest.json',{'segments':segments});write_json(job/'final-timing.json',timing)
    write_json(job/'backgrounds.json',[{'id':'scene-001','background':'jobs/'+run_id+'/scene-001.png'}])
    write_json(job/'bound-cards.json',{'layouts':bind_cards(cards,{'segments':segments},timing),
        'visual_cards_sha256':digest(job/'visual_cards.json'),'manifest_sha256':digest(job/'manifest.json'),'timing_sha256':digest(job/'final-timing.json')})
    audio=public/'final-voice.m4a'
    subprocess.run(['ffmpeg','-y','-f','lavfi','-i','sine=frequency=440:duration=1.9','-af','adelay=1500|1500,apad=whole_dur=5','-t','5','-c:a','aac',str(audio)],check=True,capture_output=True)
    ctx={'root':root,'job':job,'public':public,'input':{'visual_cards':{'path':str(job/'visual_cards.json'),'sha256':digest(job/'visual_cards.json')}}}
    prepare_remotion(ctx)
    benchmarks=[]
    import platform
    logical_processors=os.cpu_count() or 1
    counts=[n for n in (4,6,8) if n<=logical_processors]
    if not counts:counts=sorted(set([1,min(2,logical_processors)]))
    for count in counts:
        ctx['render_concurrency']=count
        render(ctx)
        qa=json.loads(script(root,'validate_final.py',job/'final.mp4','--timing',job/'final-timing.json',timeout=180))
        if qa.get('ok') is not True:raise ValueError(qa)
        diagnostics=read_json(job/'render-diagnostics.json')
        benchmarks.append({'concurrency':count,'media_qa':qa,'diagnostics':diagnostics,'output_sha256':digest(job/'final.mp4')})
    report={'synthetic_fixture':True,'paid_fish_calls':0,'youtube_uploads':0,'native_remotion_cpu_render':True,'benchmarks':benchmarks,'host':platform.platform(),'logical_processors':logical_processors,'unavailable_concurrency':[n for n in (4,6,8) if n>logical_processors],'note':'Same synthetic fixture, bounded by actual available processors. No RTX 3070 or Windows 10 performance claim.'}
    write_json(root/'render-smoke.json',report)
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':
    try:main()
    except Exception as exc:
        detail=getattr(exc,'data',{'error':type(exc).__name__,'message':str(exc)})
        print(json.dumps(detail,ensure_ascii=False),flush=True)
        raise
