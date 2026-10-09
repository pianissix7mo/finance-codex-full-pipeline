"""Finance upstream-card fixtures: upstream cards and controller-owned ordered Fish layouts."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from pipeline.io import write_json, digest, read_json, discover
from pipeline.visual_cards import bind_cards


def card_data(ids):
    return {'schema_version':1, 'scenes':[{'id':sid, 'cards':[
        {'text':chr(65+i), 'fontSize':38, 'emphasis_terms':[], 'count_up':False}
        for i in range(4)]} for sid in ids]}


def add_card_input(ctx):
    if 'visual_cards' not in ctx['input']:
        path = ctx['job'] / 'visual_cards.json'
        write_json(path, card_data([s['id'] for s in ctx['input'].get('scenes', [{'id':'scene-001'}])]))
        ctx['input']['visual_cards'] = {'path':str(path), 'sha256':digest(path)}
    return ctx


def fixture_discover(root, descriptor=None, input_dir=None):
    """Build complete current-contract discovery/resume fixtures with authoritative cards."""
    base = Path(descriptor).parent if descriptor is not None else Path(input_dir or root/'inputs')
    if descriptor is not None and Path(descriptor).is_file():
        count = len(read_json(descriptor).get('images', []))
    else:
        count = len(list(base.glob('*clean*'))) or 1
    path = base / 'visual_cards.json'
    if not path.is_file():
        write_json(path, card_data([f'scene-{i+1:03d}' for i in range(count)]))
    return discover(root, descriptor, input_dir)


def current_ctx(root, two_scenes=False):
    job = root / 'job'; public = root / 'public'
    job.mkdir(exist_ok=True); public.mkdir(exist_ok=True)
    ids = ['scene-001', 'scene-002'] if two_scenes else ['scene-001']
    segments, plates = [], []
    texts = ['百分之三十', '二零二七年', '三倍', '第四段']
    for scene_index, scene_id in enumerate(ids):
        base = 1.5 if scene_index == 0 else 3.6
        for index in range(4):
            segments.append({'id':f's{scene_index*4+index+1}', 'scene_id':scene_id,
                             'display_text':texts[index], 'final_start':base+index*0.5,
                             'final_end':base+index*0.5+0.4})
        plates.append({'id':scene_id,'background':scene_id+'.png'})
    timing = {'final_duration':6.0 if two_scenes else 5.0, 'segments':segments}
    manifest = {'segments':segments}
    cards = card_data(ids)
    write_json(job/'visual_cards.json', cards)
    write_json(job/'final-timing.json', timing)
    write_json(job/'manifest.json', manifest)
    write_json(job/'backgrounds.json', plates)
    write_json(job/'bound-cards.json', {'layouts':bind_cards(cards,manifest,timing),
        'visual_cards_sha256':digest(job/'visual_cards.json'),
        'manifest_sha256':digest(job/'manifest.json'), 'timing_sha256':digest(job/'final-timing.json')})
    return {'root':root,'job':job,'public':public,'input':{
        'visual_cards':{'path':str(job/'visual_cards.json'),'sha256':digest(job/'visual_cards.json')}}}
