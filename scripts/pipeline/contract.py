"""V2 ZIP contract: supplied final text and segmentation, verified before Fish."""
from pathlib import Path
import re
from .io import Blocked, digest, read_json, write_json, object_digest, check_image, script, is_narration_heading, slide_heading_number, THUMBNAIL_UPLOAD_LIMIT_BYTES
from .visual_cards import load_visual_cards
from validate_manifest import TAG_RE


def load_input(folder, root, validation_dir, visual_theme=None):
    if visual_theme == 'style4':
        from .math_board import load_math_input
        return load_math_input(folder, root, validation_dir)
    # Style 3 owns its separate one-media-per-slide contract.
    if visual_theme == 'style3':
        from .slideshow import load_slideshow_input
        return load_slideshow_input(folder, root, validation_dir)
    folder = Path(folder).resolve()
    descriptor = read_json(folder/'finance_input.json')
    if not isinstance(descriptor, dict) or descriptor.get('schema_version') != 2:
        raise Blocked('ZIP_SCHEMA', 'finance_input.json 必须声明 schema_version: 2。')
    def file(name):
        if (not isinstance(name, str) or not name or '\\' in name or ':' in name
                or Path(name).is_absolute() or '..' in Path(name).parts):
            raise Blocked('ZIP_PATH', '素材必须使用 ZIP 内的相对路径。')
        p = (folder/name).resolve()
        if not p.is_relative_to(folder) or not p.is_file():
            raise Blocked('ZIP_MISSING', 'ZIP 缺少文件：'+name)
        return p
    narration = file(descriptor.get('narration'))
    manifest = file(descriptor.get('fish_manifest'))
    cards = file(descriptor.get('visual_cards'))
    thumb = file(descriptor.get('thumbnail')); check_image(thumb)
    if thumb.stat().st_size > THUMBNAIL_UPLOAD_LIMIT_BYTES:
        raise Blocked('THUMBNAIL_SIZE', 'thumbnail 不得超过 50 MB（50,000,000 字节）。')
    meta_file = file(descriptor.get('metadata'))
    meta = read_json(meta_file)
    value = meta.get('long') if isinstance(meta, dict) else None
    if not isinstance(value, dict) or set(value) != {'title','description'}:
        raise Blocked('METADATA', 'metadata.json 需要完整 long.title 和 long.description。')
    if not isinstance(value['title'], str) or not 1 <= len(value['title']) <= 100 or not isinstance(value['description'], str) or len(value['description']) > 5000:
        raise Blocked('METADATA', '标题或 Description 格式不合法。')
    scene_data = descriptor.get('scenes')
    if not isinstance(scene_data, list) or not scene_data:
        raise Blocked('SCENES', 'scenes 不能为空。')
    scenes=[]
    for i,item in enumerate(scene_data,1):
        if not isinstance(item,dict) or item.get('id') != f'scene-{i:03d}':
            raise Blocked('SCENES', 'Scene ID 必须从 scene-001 连续编号。')
        p=file(item.get('clean_background'));check_image(p, clean=True)
        sha=digest(p)
        scenes.append({'id':item['id'],'path':str(p),'sha256':sha,'clean_background':str(p),'clean_sha256':sha})
    from .visual_cards import fit_card
    supplied_cards=load_visual_cards(cards,[s['id'] for s in scenes])
    for scene in supplied_cards['scenes']:
        for card in scene['cards']:
            if len(card['text'].splitlines())>2:raise Blocked('CARD_LINES','每张卡片必须仅有 1–2 行。')
            fit_card(card)
    data=read_json(manifest)
    if not isinstance(data,dict) or data.get('schema_version') != 2 or data.get('source_sha256') != digest(narration):
        raise Blocked('SOURCE_HASH', 'Fish Manifest 的 source_sha256 必须对应原稿字节。')
    lines=narration.read_text(encoding='utf-8-sig').splitlines()
    title=next((line.strip() for line in lines if line.strip()),'')
    if not title or is_narration_heading(title) or TAG_RE.fullmatch(title):
        raise Blocked('NARRATION_TITLE','原稿首个非空行必须是独立完整主标题。')
    if data.get('closing_appended') is not False:
        raise Blocked('CLOSING_APPENDED','Fish Manifest 必须明确声明 closing_appended: false。')
    excluded=data.get('excluded_heading_lines')
    if not isinstance(excluded,list) or any(type(n) is not int or not 1 <= n <= len(lines) for n in excluded) or len(set(excluded)) != len(excluded):
        raise Blocked('HEADINGS', 'excluded_heading_lines 必须是唯一原稿行号。')
    heading_lines=[n for n,line in enumerate(lines,1) if is_narration_heading(line)]
    starts=[n for n,line in enumerate(lines) if slide_heading_number(line) is not None]
    first=next((n+1 for n in starts if slide_heading_number(lines[n]) == 1),None)
    if first is None:
        raise Blocked('HEADINGS', '原稿需要明确的 Slide 1 标题。')
    allowed=set(heading_lines)|{n for n in range(1,first) if lines[n-1].strip()}
    # A prelude with spoken Hook must be explicitly paired, never treated as title.
    from .visual_assets import hook_body, inspect_hook
    hook_text=hook_body('\n'.join(lines))
    if hook_text:
        hook_heading=next(n for n,line in enumerate(lines,1) if 'HOOK' in line.upper() and is_narration_heading(line))
        allowed={n for n in allowed if n <= hook_heading or n in heading_lines}
    if set(excluded) != allowed:
        raise Blocked('HEADINGS', '只允许排除开头标题及全部 Slide/Scene/HOOK 标题，不得排除口播正文。')
    body='\n'.join(line for n,line in enumerate(lines,1) if n not in excluded)
    if data.get('source_body_text') != body:
        raise Blocked('SOURCE_BODY', 'source_body_text 与原稿去除标题后的正文不一致。')
    segs=data.get('segments')
    expected=[s['id'] for s in scenes for _ in range(4)]
    if hook_text: expected=['hook']+expected
    if not isinstance(segs,list) or [s.get('scene_id') if isinstance(s,dict) else None for s in segs] != expected:
        raise Blocked('FOUR_BEATS', '每个 Slide 必须恰有四段且顺序对应四张卡片。')
    for seg in segs:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(seg.get('id',''))) or any(not isinstance(seg.get(k),str) for k in ('display_text','tts_text')) or not isinstance(seg.get('tts_replacements'),list):
            raise Blocked('SEGMENT_SCHEMA', '每段需要唯一安全 ID、显示文本、完整 TTS 文本和替换列表。')
        if any(is_narration_heading(line) for line in (seg['display_text']+'\n'+seg['tts_text']).splitlines()):
            raise Blocked('HEADING_LEAK', 'Slide 标题不能进入配音或字幕。')
    from validate_manifest import normalize_for_integrity, remove_fish_tags
    if len(starts)!=len(scenes):raise Blocked('SCENE_SOURCE','原稿 Slide 数量与 Scene 数量不一致。')
    for i,start in enumerate(starts):
        number=slide_heading_number(lines[start])
        if number != i+1:
            raise Blocked('SCENE_SOURCE','原稿 Slide 编号必须从 1 连续递增。')
        end=starts[i+1] if i+1<len(starts) else len(lines)
        source='\n'.join(line for n,line in enumerate(lines[start+1:end],start+2) if n not in excluded)
        actual=''.join(s['display_text'] for s in segs if s['scene_id']==scenes[i]['id'])
        if normalize_for_integrity(remove_fish_tags(source))!=normalize_for_integrity(actual):
            raise Blocked('SCENE_SOURCE','Fish 分段不得跨页移动原稿内容。',scene_id=scenes[i]['id'])
    validation_dir=Path(validation_dir);validation_dir.mkdir(parents=True,exist_ok=True)
    import shutil,json
    target=validation_dir/'manifest.json';shutil.copyfile(manifest,target)
    try: result=json.loads(script(Path(root),'validate_manifest.py',target))
    except Blocked as exc:
        raise Blocked('MANIFEST_INVALID','原稿、情绪标签或读音替换验证失败。',detail=exc.data.get('stderr','')) from exc
    if result.get('ok') is not True: raise Blocked('MANIFEST_INVALID','Manifest 未通过验证。')
    result['manifest_sha256']=digest(target);write_json(validation_dir/'manifest-validation.json',result)
    identities={str(p):digest(p) for p in [narration,manifest,cards,thumb,meta_file,folder/'finance_input.json',*[Path(s['path']) for s in scenes]]}
    out={'narration':str(narration),'narration_sha256':digest(narration),'fish_manifest':{'path':str(manifest),'sha256':digest(manifest)},'scenes':scenes,'visual_cards':{'path':str(cards),'sha256':digest(cards)},'thumbnail':{'path':str(thumb),'sha256':digest(thumb)},'provided_metadata':meta,'identities':identities}
    if hook_text:
        h=file(descriptor.get('hook'));out['hook']=inspect_hook(h);identities[str(h)]=digest(h)
    out['input_fingerprint']=object_digest(out);out['job_id']=out['input_fingerprint'][:20]
    return out


def verify_snapshot(inputs):
    if object_digest({k:v for k,v in inputs.items() if k not in ('input_fingerprint','job_id')}) != inputs['input_fingerprint']:
        raise Blocked('INPUT_CHANGED','任务输入身份不一致。')
    for name,sha in inputs['identities'].items():
        if not Path(name).is_file() or digest(name) != sha:
            raise Blocked('INPUT_CHANGED','已冻结的输入缺失或改变：'+name)

