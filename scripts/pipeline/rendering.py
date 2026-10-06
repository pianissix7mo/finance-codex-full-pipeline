"""Deterministic Long-only Remotion props generation."""
from __future__ import annotations

import argparse
import math
import re
import shutil
from pathlib import Path

from .io import Blocked, digest, read_json, write_json
from .visual_cards import bind_cards, load_visual_cards

FPS=30
TAG_RE=re.compile(r"\[[A-Za-z_-]+\]")
FIRST_INFO_MAX_FRAME=6
CARD_SHELL_LEAD_FRAMES=10
CARD_TEXT_REVEAL_TARGET_FRAMES=45


def _copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True,exist_ok=True)
    if src.resolve()!=dst.resolve():
        shutil.copy2(src,dst)


def _backgrounds(prezip: Path, public_job: Path, scene_ids: list[str]):
    result=[]
    for index,scene_id in enumerate(scene_ids,1):
        found=[prezip/f"clean_scene_{index:03d}.{ext}" for ext in ('png','jpg','jpeg','webp')]
        found=[p for p in found if p.is_file()]
        if len(found)!=1:
            raise Blocked('BACKGROUND_INPUT',f'{scene_id}: expected exactly one clean background')
        target=public_job/found[0].name
        _copy(found[0],target)
        result.append({'id':scene_id,'background':f'jobs/current/{target.name}'})
    return result


def prepare_remotion_job(manifest_path: Path,timing_path: Path,cards_path: Path,prezip_dir: Path,
                         final_voice_path: Path,public_job_dir: Path,output_path: Path):
    manifest=read_json(manifest_path)
    timing=read_json(timing_path)
    scene_ids=[]
    for seg in manifest.get('segments',[]):
        sid=seg.get('scene_id')
        if sid not in scene_ids:
            scene_ids.append(sid)
    cards=load_visual_cards(cards_path,scene_ids)
    layouts=bind_cards(cards,manifest,timing)
    bound_path=output_path.with_name('bound-cards.json')
    write_json(bound_path,{
        'visual_cards_sha256':digest(cards_path),
        'manifest_sha256':digest(manifest_path),
        'timing_sha256':digest(timing_path),
        'layouts':layouts,
    },compact=True)
    plates=_backgrounds(prezip_dir,public_job_dir,scene_ids)
    _copy(final_voice_path,public_job_dir/'final-voice.m4a')
    segments=timing.get('segments',[])
    by_scene={}
    for seg in segments:
        by_scene.setdefault(seg['scene_id'],[]).append(seg)
    duration=math.ceil(float(timing['final_duration'])*FPS)
    captions=[{
        'text':TAG_RE.sub('',str(seg['display_text'])).strip(),
        'startFrame':round(float(seg['final_start'])*FPS),
        'endFrame':round(float(seg['final_end'])*FPS),
    } for seg in segments]
    scenes=[]
    for index,(plate,layout) in enumerate(zip(plates,layouts)):
        local=by_scene.get(plate['id'],[])
        if len(local)!=4:
            raise Blocked('FISH_BEAT_COUNT',f"{plate['id']}: exactly four timed beats required")
        start=0 if index==0 else round(float(local[0]['final_start'])*FPS)
        if index+1<len(plates):
            end=round(float(by_scene[plates[index+1]['id']][0]['final_start'])*FPS)
        else:
            end=duration
        scene_frames=end-start
        blocks=[]
        last_text_end=-1
        for block_index,block in enumerate(layout['blocks']):
            segment=local[block_index]
            desired=max(0,round(float(segment['final_start'])*FPS)-start)
            spoken_end=min(scene_frames-1,round(float(segment['final_end'])*FPS)-start-1)
            if spoken_end<=desired:
                raise Blocked('BLOCK_TIMING','Fish segment must have positive Scene-local duration')
            enter=max(0,desired-CARD_SHELL_LEAD_FRAMES)
            if block_index==0:
                enter=min(enter,FIRST_INFO_MAX_FRAME)
            text_start=desired
            text_end=min(spoken_end,text_start+CARD_TEXT_REVEAL_TARGET_FRAMES)
            if text_end<=text_start:
                raise Blocked('BLOCK_TIMING','Card reveal window must be positive')
            if block_index>0 and text_start<last_text_end:
                raise Blocked('CARD_TEXT_OVERLAP','Card reveals may not overlap')
            last_text_end=text_end
            out={k:block[k] for k in ('x','y','width','height','fontSize')}
            out.update(text=block['text'],enterFrame=enter,textStartFrame=text_start,textEndFrame=text_end,
                       segmentId=segment['id'],emphasisTerms=block['emphasis_terms'],countUp=bool(block['count_up']))
            blocks.append(out)
        scenes.append({
            'background':plate['background'],
            'startFrame':start,
            'durationInFrames':end-start,
            'blocks':blocks,
            'layoutFamily':'card_stack',
            'layoutVariant':'long_stack',
            'motionFamily':'fish_reveal',
        })
    job={'audio':'jobs/current/final-voice.m4a','durationInFrames':duration,'scenes':scenes,'captions':captions}
    write_json(output_path,job,compact=True)
    return job


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',required=True)
    p.add_argument('--timing',required=True)
    p.add_argument('--cards',required=True)
    p.add_argument('--prezip',required=True)
    p.add_argument('--voice',required=True)
    p.add_argument('--public-job',required=True)
    p.add_argument('--out',required=True)
    a=p.parse_args()
    prepare_remotion_job(Path(a.manifest),Path(a.timing),Path(a.cards),Path(a.prezip),Path(a.voice),Path(a.public_job),Path(a.out))
    print(a.out)
    return 0

if __name__=='__main__':
    raise SystemExit(main())
