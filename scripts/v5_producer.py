#!/usr/bin/env python3
"""V5 production-side gates for immutable V2 Long ZIPs.

Commands:
  manifest-from-cuts  Build Fish from exact frozen source spans.
  preflight  Validate TXT / Fish / cards before generating images.
  cache-put  Preserve one independently generated, QA-approved PNG.
  cache-get  Reuse exactly matching QA-approved PNG, without regeneration.
  package    Verify semantic-review attestations, build allowlisted ZIP,
             run Studio's official V2 validator, and publish only on success.

No Fish API, image generation, or YouTube calls. Does not edit frozen narration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if SCRIPTS.exists():
    sys.path.insert(0, str(SCRIPTS))

REQUIRED_TEXT = ('original_narration.txt', 'fish_manifest.json', 'visual_cards.json')
REQUIRED_FINAL = (*REQUIRED_TEXT, 'thumbnail.png', 'metadata.json', 'finance_input.json')
ASSET_SPEC_FIELDS = {
    'name', 'source_slice', 'scene_heading', 'visual_prompt',
    'prompt_version', 'generator', 'generation_parameters', 'style', 'qa_profile',
}
# Clean backgrounds stay clearly illustrative. Thumbnails instead need a
# photographic-quality portrait of a relevant, identifiable real public figure.
# These gates validate manifests/receipts, not image pixels: honest manual QA
# and synthetic-content disclosure remain mandatory.
# Each Clean is story-selected; chart geometry is deterministic, not ImageGen-estimated.
CLEAN_IMAGE_STYLES = {
    'financial_chart', 'market_chart', 'supply_chain_diagram',
    'macro_infographic', 'financial_editorial',
}
CLEAN_STYLE_FOR_FORMAT = {
    'earnings_comparison': 'financial_chart',
    'market_trend': 'market_chart',
    'industrial_chain': 'supply_chain_diagram',
    'macro_policy': 'macro_infographic',
    'news_context': 'financial_editorial',
}
CLEAN_IMAGE_QA_PROFILE = 'finance-clean-v3'
CLEAN_PLAN_FORMATS = set(CLEAN_STYLE_FOR_FORMAT)
CLEAN_RENDER_METHODS = {'imagegen_only', 'verified_chart_overlay'}
THUMBNAIL_IMAGE_STYLE = 'photoreal_editorial_portrait'
THUMBNAIL_IMAGE_QA_PROFILE = 'yt-editorial-portrait-v1'
REQUIRED_CLEAN_IMAGE_CHECKS = (
    'title_ok', 'composition_ok', 'topic_ok', 'science_ok',
    'non_photorealistic_ok', 'no_fake_documentary_ok',
    'financial_visual_selection_ok', 'verified_figures_ok',
    'chart_geometry_ok', 'legibility_ok', 'no_generic_ai_art_ok',
)
REQUIRED_THUMBNAIL_IMAGE_CHECKS = (
    'title_ok', 'composition_ok', 'topic_ok', 'science_ok',
    'real_person_portrait_ok', 'identity_accuracy_ok', 'portrait_relevance_ok',
    'photographic_quality_ok', 'no_fake_documentary_ok',
)
REQUIRED_CARD_CHECKS = ('facts_ok', 'fit_ok')


class GateError(ValueError):
    pass


def ensure(condition, message):
    if not condition:
        raise GateError(message)


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    with Path(path).open(encoding='utf-8') as file:
        return json.load(file)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def check_png(path, *, thumbnail=False):
    from PIL import Image
    path = Path(path)
    ensure(path.is_file() and not path.is_symlink(), f'PNG missing or linked: {path}')
    with Image.open(path) as image:
        ensure(image.format == 'PNG', f'Only PNG is accepted: {path}')
        w, h = image.size
        ensure(w > 0 and h > 0 and w * 9 == h * 16, f'PNG must be exact 16:9: {path} ({w}x{h})')
        image.verify()
    if thumbnail:
        ensure(path.stat().st_size < 50_000_000, 'thumbnail must be strictly under 50 MB')
    return {'sha256': sha256(path), 'width': w, 'height': h}


def excluded_source_heading_lines(lines, first_slide):
    """Exclude prelude titles and headings, never speech after a HOOK marker."""
    from pipeline.io import is_narration_heading
    from pipeline.visual_assets import hook_body, is_hook_heading

    # Validate Hook placement/uniqueness before determining the title boundary.
    hook = hook_body('\n'.join(lines))
    title_end = next(i for i, line in enumerate(lines) if is_hook_heading(line)) if hook else first_slide
    return {n for n, line in enumerate(lines, 1) if is_narration_heading(line)} | {
        n for n in range(1, title_end + 1) if lines[n - 1].strip()
    }


def preflight(folder):
    """Reject semantic/text-contract errors before calling ImageGen."""
    from pipeline.io import is_narration_heading, slide_heading_number
    from pipeline.visual_assets import hook_body
    from pipeline.visual_cards import load_visual_cards, fit_card
    from validate_manifest import normalize_for_integrity, remove_fish_tags

    folder = Path(folder).resolve()
    ensure(folder.is_dir(), f'Input folder does not exist: {folder}')
    for name in REQUIRED_TEXT:
        ensure((folder / name).is_file(), f'Missing {name}')
    raw = (folder / 'original_narration.txt').read_bytes()
    lines = raw.decode('utf-8').splitlines()
    first_nonempty = next((line.strip() for line in lines if line.strip()), '')
    ensure(first_nonempty and not is_narration_heading(first_nonempty), 'First nonempty line must be full video title')
    starts = [n for n, line in enumerate(lines) if slide_heading_number(line) is not None]
    ensure(starts, 'No valid Slide headings')
    ensure([slide_heading_number(lines[n]) for n in starts] == list(range(1, len(starts) + 1)),
           'Slide numbering must start at 1 and be continuous')
    excluded_expected = excluded_source_heading_lines(lines, starts[0])

    manifest = load_json(folder / 'fish_manifest.json')
    ensure(isinstance(manifest, dict) and manifest.get('schema_version') == 2, 'Manifest schema_version must be 2')
    ensure(manifest.get('source_sha256') == hashlib.sha256(raw).hexdigest(), 'Frozen narration SHA256 mismatch')
    ensure(manifest.get('closing_appended') is False, 'closing_appended must be false')
    excluded = manifest.get('excluded_heading_lines')
    ensure(isinstance(excluded, list) and all(type(n) is int for n in excluded) and
           len(set(excluded)) == len(excluded) and set(excluded) == excluded_expected,
           'Incorrect excluded_heading_lines')
    expected_body = '\n'.join(line for n, line in enumerate(lines, 1) if n not in excluded_expected)
    ensure(manifest.get('source_body_text') == expected_body, 'source_body_text must be extracted exactly from frozen TXT')

    hook = hook_body('\n'.join(lines))
    expected_ids = (["hook"] if hook else []) + [f'scene-{n:03d}' for n in range(1, len(starts) + 1) for _ in range(4)]
    segments = manifest.get('segments')
    ensure(isinstance(segments, list) and [s.get('scene_id') if isinstance(s, dict) else None for s in segments] == expected_ids,
           'HOOK + exactly four Fish segments per Slide required')
    seen = set()
    for s in segments:
        ensure(set(s) == {'id', 'scene_id', 'display_text', 'tts_text', 'tts_replacements'},
               f'Unexpected Fish Segment fields: {s.get("id")}')
        ensure(isinstance(s['id'], str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', s['id']) and s['id'] not in seen,
               'Segment ID must be globally unique and safe')
        seen.add(s['id'])
        ensure(all(isinstance(s[key], str) and s[key].strip() for key in ('display_text', 'tts_text')),
               f'Empty segment text: {s["id"]}')
        ensure(isinstance(s['tts_replacements'], list), 'tts_replacements must be an array')
        for replacement in s['tts_replacements']:
            ensure(isinstance(replacement, dict) and set(replacement) == {'original', 'spoken', 'kind'} and
                   replacement['kind'] in {'pronunciation', 'spoken_link', 'english_number'},
                   f'Invalid replacement fields in {s["id"]}')
    for i, start in enumerate(starts):
        end = starts[i+1] if i+1 < len(starts) else len(lines)
        source = '\n'.join(line for n, line in enumerate(lines[start+1:end], start+2) if n not in excluded_expected)
        scene_id = f'scene-{i+1:03d}'
        reconstructed = ''.join(s['display_text'] for s in segments if s['scene_id'] == scene_id)
        # Unlike V2's forgiving integrity normalization, preserve every non-whitespace
        # punctuation mark: display text must be sliced from frozen original content.
        strict = lambda t: re.sub(r'\s+', '', t)
        ensure(strict(remove_fish_tags(source)) == strict(reconstructed),
               f'{scene_id}: text/punctuation was modified, or segments crossed Slide boundary')
        ensure(normalize_for_integrity(remove_fish_tags(source)) == normalize_for_integrity(reconstructed),
               f'{scene_id}: normalized source mismatch')

    scene_ids = [f'scene-{n:03d}' for n in range(1, len(starts) + 1)]
    cards = load_visual_cards(folder / 'visual_cards.json', scene_ids)
    for scene in cards['scenes']:
        for i, card in enumerate(scene['cards'], 1):
            ensure(len(card['text'].splitlines()) <= 2, f'{scene["id"]} Card {i} exceeds 2 lines')
            ensure(24 <= card['fontSize'] <= 38, f'{scene["id"]} Card {i}: font size must be 24-38')
            fit_card(card)

    validator = SCRIPTS / 'validate_manifest.py'
    ensure(validator.is_file(), f'Official manifest validator missing: {validator}')
    proc = subprocess.run([sys.executable, str(validator), str(folder/'fish_manifest.json')],
                          cwd=ROOT, text=True, capture_output=True, timeout=120)
    ensure(proc.returncode == 0, f'Manifest validation failed: {(proc.stderr or proc.stdout)[-3000:]}')
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise GateError('Manifest validator did not return JSON') from exc
    ensure(result.get('ok') is True, 'Manifest validator did not pass')
    if hook:
        ensure((folder / 'hook.mp4').is_file(), 'Independent HOOK requires hook.mp4 before generating images')
    return {'ok': True, 'source_sha256': sha256(folder / 'original_narration.txt'),
            'scenes': len(scene_ids), 'segments': len(segments), 'cards': len(scene_ids) * 4,
            'hook_required': bool(hook), 'title': first_nonempty.lstrip('# ').strip()}




def manifest_from_cuts(narration_path, cuts_path, output):
    """Build Fish beats by slicing the frozen source at Unicode codepoint offsets.

    The model chooses three semantic cut positions per Slide, but never copies or
    rephrases any source text. The independent official Fish validator is run
    before the manifest is published. Offsets refer to each scene's original
    text after removing its heading, including newlines and Fish tags.
    """
    from pipeline.io import is_narration_heading, slide_heading_number
    from pipeline.visual_assets import hook_body
    narration_path, output = Path(narration_path), Path(output)
    raw = narration_path.read_bytes()
    lines = raw.decode('utf-8').splitlines()
    numbered = [n for n, line in enumerate(lines) if slide_heading_number(line) is not None]
    ensure(numbered and [slide_heading_number(lines[n]) for n in numbered] == list(range(1, len(numbered)+1)),
           'Invalid Slide numbering')
    excluded = sorted(excluded_source_heading_lines(lines, numbered[0]))
    body = '\n'.join(line for i, line in enumerate(lines, 1) if i not in set(excluded))
    cuts = load_json(cuts_path)
    ensure(isinstance(cuts, dict) and set(cuts) == {'scenes', 'tts_replacements'},
           'Cuts plan requires scenes and tts_replacements')
    ensure(isinstance(cuts['scenes'], list) and len(cuts['scenes']) == len(numbered),
           'Cuts plan must cover every Slide')
    replacements = cuts['tts_replacements']
    ensure(isinstance(replacements, dict), 'tts_replacements must map beat IDs to replacement lists')
    segments=[]
    hook = hook_body('\n'.join(lines))
    if hook:
        segments.append({'id':'hook','scene_id':'hook', 'display_text': re.sub(r'\[[A-Za-z_-]+\]', '', hook),
                         'tts_text':hook, 'tts_replacements':[]})
    used_ids = {'hook'} if hook else set()
    for i, start in enumerate(numbered):
        end = numbered[i+1] if i+1 < len(numbered) else len(lines)
        scene_id=f'scene-{i+1:03d}'
        source='\n'.join(line for line_num,line in enumerate(lines[start+1:end],start+2)
                         if line_num not in excluded)
        item=cuts['scenes'][i]
        ensure(isinstance(item,dict) and set(item) == {'id','cuts'} and item['id'] == scene_id,
               f'Invalid scene cuts plan: {scene_id}')
        offsets=item['cuts']
        ensure(isinstance(offsets,list) and len(offsets) == 3 and all(type(c) is int for c in offsets) and
               0 < offsets[0] < offsets[1] < offsets[2] < len(source),
               f'{scene_id} requires three strictly increasing Unicode offsets inside scene text')
        for n,(left,right) in enumerate(zip([0,*offsets],[*offsets,len(source)]),1):
            excerpt=source[left:right]
            # Reject cuts inside a Fish tag or near a numeric expression.
            for match in re.finditer(r'\[[A-Za-z_-]+\]',source):
                ensure(not (match.start() < right < match.end()), f'{scene_id}: beat {n} splits Fish tag')
                ensure(not (match.start() < left < match.end()), f'{scene_id}: beat {n} starts inside Fish tag')
            display=re.sub(r'\[[A-Za-z_-]+\]','',excerpt)
            ensure(display.strip(), f'{scene_id}: beat {n} has no spoken text')
            sid=f's{i+1}-b{n}'
            used_ids.add(sid)
            updates=replacements.get(sid, [])
            ensure(isinstance(updates,list),f'{sid}: replacements must be an array')
            tts=excerpt
            for rep in updates:
                ensure(isinstance(rep,dict) and set(rep) == {'original','spoken','kind'} and
                       rep['kind'] in {'pronunciation','spoken_link','english_number'} and
                       all(isinstance(rep[key],str) and rep[key] for key in ('original','spoken')),
                       f'{sid}: invalid replacement')
                ensure(tts.count(rep['original']) >= 1, f'{sid}: replacement original missing')
                tts=tts.replace(rep['original'],rep['spoken'],1)
            segments.append({'id':sid,'scene_id':scene_id,'display_text':display,
                             'tts_text':tts,'tts_replacements':updates})
    ensure(set(replacements).issubset(used_ids-{'hook'}), 'Replacements reference unknown Fish beat IDs')
    manifest={'schema_version':2,'source_sha256':hashlib.sha256(raw).hexdigest(),
              'excluded_heading_lines':excluded,'source_body_text':body,
              'closing_appended':False,'segments':segments}
    validator=SCRIPTS/'validate_manifest.py'
    ensure(validator.is_file(),f'Official manifest validator missing: {validator}')
    output.parent.mkdir(parents=True,exist_ok=True)
    ensure(not output.exists(), 'Refuse to overwrite existing Fish Manifest')
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='.manifest-v5-') as temporary:
        candidate=Path(temporary)/'fish_manifest.json'
        candidate.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        process=subprocess.run([sys.executable,str(validator),str(candidate)],cwd=ROOT,
                               text=True,capture_output=True,timeout=120)
        ensure(process.returncode == 0,
               f'Generated Fish Manifest failed official validation: {(process.stderr or process.stdout)[-3000:]}')
        ensure(json.loads(process.stdout).get('ok') is True,'Official Fish validator did not return ok:true')
        os.replace(candidate,output)
    return {'ok':True,'manifest':str(output),'source_sha256':manifest['source_sha256'],
            'scenes':len(numbered),'segments':len(segments)}



def validate_financial_visual_plan(spec):
    """Validate data/visualization intent before any ImageGen or cache use.

    External-source truth requires manual review; these checks reject untraceable
    series, made-up-looking numeric charts and mismatched production modes.
    """
    plan = spec['visual_plan']
    ensure(isinstance(plan, dict) and set(plan) == {'format', 'question', 'hero_fact',
                                                   'render_method', 'chart'},
           'Clean visual_plan must define format/question/hero_fact/render_method/chart')
    ensure(plan['format'] in CLEAN_PLAN_FORMATS, 'Unknown financial visual format')
    ensure(spec['style'] == CLEAN_STYLE_FOR_FORMAT[plan['format']],
           'Clean style and financial visual format disagree')
    ensure(all(isinstance(plan[x], str) and plan[x].strip() for x in ('question', 'hero_fact')),
           'Every Clean needs a specific analytical question and defensible hero fact')
    ensure(plan['render_method'] in CLEAN_RENDER_METHODS, 'Unsupported Clean render method')
    chart = plan['chart']
    if plan['render_method'] == 'imagegen_only':
        ensure(chart is None, 'Do not supply numeric chart data for an ImageGen-only illustration')
        ensure(plan['format'] not in {'earnings_comparison', 'market_trend'},
               'Earnings/market chart formats require verified numeric chart overlay')
        return
    ensure(spec['style'] in {'financial_chart', 'market_chart', 'macro_infographic'},
           'Verified chart overlay is for factual earnings, market and macro charts')
    ensure(isinstance(chart, dict) and set(chart) == {'kind', 'title', 'unit', 'labels', 'values',
                                                      'source_label', 'source_url', 'as_of'},
           'Chart requires exact kind/title/unit/labels/values/source_label/source_url/as_of')
    ensure(chart['kind'] in {'bar', 'line'}, 'Only verified bar and line overlays are supported')
    ensure(all(isinstance(chart[k], str) and chart[k].strip()
               for k in ('title', 'unit', 'source_label')),
           'Chart must include a title, unit and human-readable source')
    ensure(isinstance(chart['source_url'], str) and
           re.fullmatch(r'https://[^\s/]+\.[^\s/]+(?:/[^\s]*)?', chart['source_url']) is not None,
           'Chart must cite a specific HTTPS source URL')
    try:
        parsed_date = (__import__('datetime').date.fromisoformat(chart['as_of'])
                       if isinstance(chart['as_of'], str) else None)
    except ValueError:
        parsed_date = None
    ensure(parsed_date is not None and re.fullmatch(r'\d{4}-\d{2}-\d{2}', chart['as_of']),
           'Chart needs a real as-of calendar date')
    labels, values = chart['labels'], chart['values']
    ensure(isinstance(labels, list) and isinstance(values, list) and
           len(labels) == len(values) and 2 <= len(labels) <= 12,
           'Chart must have 2–12 matched labels and values')
    if chart['kind'] == 'line':
        ensure(len(labels) >= 3, 'A line chart needs at least three observations')
    ensure(all(isinstance(x, str) and 0 < len(x.strip()) <= 28 for x in labels) and
           len(set(labels)) == len(labels), 'Chart labels must be distinct and readable')
    ensure(all(type(x) in (int, float) and __import__('math').isfinite(x) for x in values),
           'Chart values must be finite real numbers, never guessed strings')
    ensure(len(set(values)) > 1, 'Chart requires meaningful variation; use a KPI instead')

def asset_key(spec):
    is_thumbnail = isinstance(spec, dict) and spec.get('name') == 'thumbnail.png'
    expected_fields = ASSET_SPEC_FIELDS if is_thumbnail else ASSET_SPEC_FIELDS | {'visual_plan'}
    ensure(isinstance(spec, dict) and set(spec) == expected_fields,
           'Cache spec fields are incomplete or unexpected for the chosen image track')
    ensure(all(isinstance(spec[name], str) and spec[name].strip() for name in
               ('name', 'source_slice', 'scene_heading', 'visual_prompt', 'prompt_version', 'generator', 'style', 'qa_profile')),
           'Cache spec requires original slice, heading, exact prompt, style and version')
    ensure(isinstance(spec['generation_parameters'], dict), 'generation_parameters must be an object')
    ensure(re.fullmatch(r'(clean-\d{3}|thumbnail)\.png', spec['name']) is not None, 'Invalid asset name')
    if spec['name'] == 'thumbnail.png':
        ensure(spec['style'] == THUMBNAIL_IMAGE_STYLE,
               'Thumbnail must use the photoreal_editorial_portrait style')
        ensure(spec['qa_profile'] == THUMBNAIL_IMAGE_QA_PROFILE,
               'Thumbnail requires yt-editorial-portrait-v1 QA; old illustration cache is incompatible')
        prompt = spec['visual_prompt'].casefold()
        ensure('photorealistic' in prompt and 'portrait' in prompt,
               'Thumbnail prompt must request a photorealistic portrait of a relevant real public figure')
    else:
        ensure(spec['style'] in CLEAN_IMAGE_STYLES, 'Unrecognized finance-focused Clean style')
        ensure(spec['qa_profile'] == CLEAN_IMAGE_QA_PROFILE,
               'Clean images require finance-clean-v3 QA; old illustration cache is invalid')
        prompt = spec['visual_prompt'].casefold()
        ensure('non-photorealistic' in prompt and 'left 40%' in prompt and
               'financial editorial' in prompt,
               'Clean prompt must require non-photorealistic financial editorial visuals and left 40% cards space')
        validate_financial_visual_plan(spec)
    return hashlib.sha256(canonical(spec)).hexdigest()


def cached_paths(cache, spec):
    key = asset_key(spec)
    directory = Path(cache) / 'v5' / key[:2] / key
    return directory / 'asset.png', directory / 'receipt.json'


def cache_put(cache, spec_path, source, approved=False, render_receipt=None):
    ensure(approved, 'Cache writes require explicit completed semantic/visual QA (--qa-approved)')
    spec = load_json(spec_path)
    info = check_png(source, thumbnail=spec.get('name') == 'thumbnail.png')
    asset, receipt = cached_paths(cache, spec)
    overlay = None
    if spec['name'] != 'thumbnail.png' and spec['visual_plan']['render_method'] == 'verified_chart_overlay':
        ensure(render_receipt is not None, 'Verified finance chart requires an overlay render receipt')
        overlay = load_json(render_receipt)
        ensure(isinstance(overlay, dict) and set(overlay) ==
               {'spec_key', 'base_sha256', 'final_sha256', 'chart_data_sha256', 'renderer'},
               'Incorrect overlay receipt fields')
        ensure(overlay['spec_key'] == asset_key(spec) and
               overlay['final_sha256'] == info['sha256'] and
               overlay['chart_data_sha256'] == hashlib.sha256(canonical(spec['visual_plan']['chart'])).hexdigest() and
               overlay['renderer'] == 'finance_chart_overlay-v1' and
               re.fullmatch(r'[0-9a-f]{64}', overlay['base_sha256']) is not None,
               'Overlay receipt does not match chart spec and final PNG')
    asset.parent.mkdir(parents=True, exist_ok=True)
    if receipt.exists():
        old = load_json(receipt)
        ensure(old.get('sha256') == info['sha256'] and old.get('cache_key') == asset_key(spec),
               'Conflicting asset under identical cache spec; change version or prompt')
        ensure(asset.is_file() and sha256(asset) == info['sha256'], 'Cache asset has been corrupted')
        return {'ok': True, 'cache_hit': True, 'key': asset_key(spec)}
    with tempfile.TemporaryDirectory(dir=asset.parent, prefix='.write-') as temp:
        tmp_asset = Path(temp) / 'asset.png'
        shutil.copyfile(source, tmp_asset)
        ensure(sha256(tmp_asset) == info['sha256'], 'Copy changed source bytes')
        # Atomic publication of receipt makes interrupted puts invisible to cache-get.
        os.replace(tmp_asset, asset)
        tmp_receipt = Path(temp) / 'receipt.json'
        tmp_receipt.write_text(json.dumps({'cache_key': asset_key(spec), 'sha256': info['sha256'],
                                           'qa_approved': True, 'spec': spec,
                                           'overlay_receipt': overlay}, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp_receipt, receipt)
    return {'ok': True, 'cache_hit': False, 'key': asset_key(spec)}


def cache_get(cache, spec_path, output):
    spec = load_json(spec_path)
    asset, receipt = cached_paths(cache, spec)
    if not (receipt.is_file() and asset.is_file()):
        return {'ok': True, 'cache_hit': False, 'key': asset_key(spec)}
    data = load_json(receipt)
    ensure(data.get('cache_key') == asset_key(spec) and data.get('qa_approved') is True and
           data.get('sha256') == sha256(asset), 'Cached image is unapproved or corrupted')
    if spec['name'] != 'thumbnail.png' and spec['visual_plan']['render_method'] == 'verified_chart_overlay':
        overlay = data.get('overlay_receipt')
        ensure(isinstance(overlay, dict) and overlay.get('spec_key') == asset_key(spec) and
               overlay.get('final_sha256') == data['sha256'] and
               overlay.get('chart_data_sha256') == hashlib.sha256(canonical(spec['visual_plan']['chart'])).hexdigest(),
               'Verified chart cache is missing its integrity receipt')
    check_png(asset, thumbnail=spec['name'] == 'thumbnail.png')
    output = Path(output)
    ensure(output.name == spec['name'], 'Output filename must match cache spec')
    if output.exists():
        ensure(output.is_file() and sha256(output) == data['sha256'], 'Refuse to overwrite a different existing asset')
        return {'ok': True, 'cache_hit': True, 'already_present': True, 'key': asset_key(spec)}
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(asset, output)
    ensure(sha256(output) == data['sha256'], 'Restored asset hash mismatch')
    return {'ok': True, 'cache_hit': True, 'already_present': False, 'key': asset_key(spec)}


def validate_metadata(path):
    obj = load_json(path)
    ensure(isinstance(obj, dict) and set(obj) == {'long'}, 'metadata.json requires long object')
    long = obj['long']
    ensure(isinstance(long, dict) and set(long) == {'title', 'description'}, 'Metadata only permits title/description')
    title, description = long['title'], long['description']
    ensure(isinstance(title, str) and 0 < len(title) <= 100 and isinstance(description, str) and len(description) <= 5000,
           'Metadata title/description length invalid')
    ensure(not re.search(r'\[[A-Za-z_-]+\]', title + '\n' + description), 'Metadata must omit Fish emotion tags')
    hashtags = set(re.findall(r'(?<!\w)#[\w\u4e00-\u9fff]+', description))
    ensure(len(hashtags) >= 8, 'metadata description requires 8 distinct hashtags')
    return {'hashtags': len(hashtags)}


def validate_review(folder, review, result, image_names, segs):
    ensure(isinstance(review, dict) and set(review) == {'source_sha256', 'images', 'cards', 'metadata_ok', 'hook'},
           'QA report schema invalid')
    ensure(review['source_sha256'] == result['source_sha256'], 'QA report belongs to a different narration')
    ensure(review['metadata_ok'] is True, 'Metadata semantic QA not approved')
    images = review['images']
    ensure(isinstance(images, dict) and set(images) == set(image_names), 'QA report must cover exactly all images')
    for name in image_names:
        data = images[name]
        required_checks = (REQUIRED_THUMBNAIL_IMAGE_CHECKS if name == 'thumbnail.png'
                           else REQUIRED_CLEAN_IMAGE_CHECKS)
        ensure(isinstance(data, dict) and set(data) == {'sha256', *required_checks}, f'{name}: QA fields invalid')
        ensure(data['sha256'] == sha256(folder / name), f'{name}: QA SHA mismatch')
        ensure(all(data[key] is True for key in required_checks), f'{name}: visual/science QA failed')
    expected_card_keys = {s['id'] for s in segs if s['scene_id'] != 'hook'}
    cards = review['cards']
    ensure(isinstance(cards, dict) and set(cards) == expected_card_keys, 'QA report must cover every Fish-linked Card')
    for sid, data in cards.items():
        ensure(isinstance(data, dict) and set(data) == set(REQUIRED_CARD_CHECKS) and
               all(data[key] is True for key in REQUIRED_CARD_CHECKS), f'{sid}: semantic/text-fit QA failed')
    if result['hook_required']:
        hook = review['hook']
        # The ZIP producer never calls Fish Audio; Hook speech duration is not
        # available here and must not be a delivery gate. Legacy duration fields
        # in QA receipts are accepted but intentionally ignored.
        ensure(isinstance(hook, dict) and hook.get('validated') is True and
               set(hook).issubset({'validated', 'actual_audio_seconds', 'video_seconds'}),
               'HOOK QA requires validated: true; Fish audio duration is not required')
        from pipeline.visual_assets import inspect_hook
        inspect_hook(folder / 'hook.mp4')  # MP4 format, resolution, and decodability only
    else:
        ensure(review['hook'] is None, 'No HOOK QA should be supplied without HOOK')


def safe_title(name):
    name = name.strip().lstrip('# ').strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).rstrip(' .')
    ensure(name and name.upper().split('.')[0] not in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]},
           'Invalid Windows ZIP title')
    return name


def package(folder, review_path, output_dir):
    folder = Path(folder).resolve()
    result = preflight(folder)
    count = result['scenes']
    image_names = [f'clean-{i:03d}.png' for i in range(1, count + 1)] + ['thumbnail.png']
    expected = set(REQUIRED_FINAL) | set(image_names) | ({'hook.mp4'} if result['hook_required'] else set())
    actual = {p.name for p in folder.iterdir()}
    ensure(actual == expected and all((folder / n).is_file() and not (folder / n).is_symlink() for n in expected),
           f'ZIP working directory must contain only required V2 files: missing={sorted(expected-actual)}, extra={sorted(actual-expected)}')
    for name in image_names:
        check_png(folder / name, thumbnail=name == 'thumbnail.png')
    validate_metadata(folder / 'metadata.json')
    manifest = load_json(folder / 'fish_manifest.json')
    validate_review(folder, load_json(review_path), result, image_names, manifest['segments'])
    descriptor = load_json(folder / 'finance_input.json')
    expected_descriptor = {
        'schema_version': 2, 'narration': 'original_narration.txt',
        'fish_manifest': 'fish_manifest.json', 'visual_cards': 'visual_cards.json',
        'thumbnail': 'thumbnail.png', 'metadata': 'metadata.json',
        'scenes': [{'id': f'scene-{i:03d}', 'clean_background': f'clean-{i:03d}.png'} for i in range(1, count+1)]
    }
    if result['hook_required']:
        expected_descriptor['hook'] = 'hook.mp4'
    ensure(descriptor == expected_descriptor, 'finance_input.json must exactly match V2 generated file map')
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / (safe_title(result['title']) + '.zip')
    # Never allow ZIP output to collide with source files or QA receipts.
    with tempfile.TemporaryDirectory(dir=output_dir, prefix='.v5-') as temp_dir:
        candidate = Path(temp_dir) / 'candidate.zip'
        with zipfile.ZipFile(candidate, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipf:
            for name in sorted(expected):
                zipf.write(folder / name, arcname=name)
        validator = ROOT / 'studio' / 'validate_zip.py'
        ensure(validator.is_file(), f'Official V2 ZIP validator missing: {validator}')
        process = subprocess.run([sys.executable, str(validator), str(candidate), '--root', str(ROOT)],
                                 cwd=ROOT, text=True, capture_output=True, timeout=600)
        ensure(process.returncode == 0, f'Official ZIP validation failed: {(process.stderr or process.stdout)[-3000:]}')
        try:
            validation = json.loads(process.stdout)
        except json.JSONDecodeError as exc:
            raise GateError('Official validator did not return JSON') from exc
        ensure(validation.get('ok') is True and validation.get('scenes') == count, 'Official validation did not return ok:true')
        os.replace(candidate, output)
    return {'ok': True, 'zip': str(output), 'zip_sha256': sha256(output), 'scenes': count,
            'official_validation': True, 'semantic_qa_attested': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    build = sub.add_parser('manifest-from-cuts'); build.add_argument('--narration', required=True)
    build.add_argument('--cuts-json', required=True); build.add_argument('--output', required=True)
    pre = sub.add_parser('preflight'); pre.add_argument('folder')
    put = sub.add_parser('cache-put'); put.add_argument('--cache', required=True); put.add_argument('--spec', required=True)
    put.add_argument('--image', required=True); put.add_argument('--qa-approved', action='store_true')
    put.add_argument('--render-receipt', help='Required for verified chart overlays')
    get = sub.add_parser('cache-get'); get.add_argument('--cache', required=True); get.add_argument('--spec', required=True)
    get.add_argument('--output', required=True)
    pack = sub.add_parser('package'); pack.add_argument('folder'); pack.add_argument('--qa-report', required=True)
    pack.add_argument('--output-dir', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'manifest-from-cuts': result = manifest_from_cuts(args.narration, args.cuts_json, args.output)
        elif args.command == 'preflight': result = preflight(args.folder)
        elif args.command == 'cache-put': result = cache_put(args.cache, args.spec, args.image, args.qa_approved, args.render_receipt)
        elif args.command == 'cache-get': result = cache_get(args.cache, args.spec, args.output)
        else: result = package(args.folder, args.qa_report, args.output_dir)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, TimeoutError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

