#!/usr/bin/env python3
"""Deterministic bar/line overlay on an independently ImageGen-created Clean PNG.

Render precision chart marks and verified labels within the RIGHT side only.
The base remains a separately generated 16:9 image; this tool does not call
ImageGen, change narration, or produce a separate ZIP asset.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from v5_producer import asset_key, canonical, check_png, ensure, load_json, sha256

INK = '#EAF1FB'
MUTED = '#A9B8D1'
ACCENT = '#36B4CE'
NEGATIVE = '#F08480'
GRID = '#40516B'


def choose_font(size):
    candidates = (
        'C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                pass
    return ImageFont.load_default()


def text_fit(draw, text, max_width, initial=31, minimum=18):
    for size in range(initial, minimum - 1, -1):
        font = choose_font(size)
        if draw.textbbox((0, 0), text, font=font)[2] <= max_width:
            return font
    raise ValueError('Chart label is too long for clean financial panel: ' + text[:55])


def render(spec_path, base_path, output_path, receipt_path):
    spec = load_json(spec_path)
    key = asset_key(spec)
    ensure(spec['name'] != 'thumbnail.png', 'Chart overlay cannot modify thumbnails')
    plan = spec['visual_plan']
    ensure(plan['render_method'] == 'verified_chart_overlay', 'Only verified chart plans can be rendered')
    ensure(plan['chart']['kind'] in {'line', 'bar'}, 'Unsupported chart kind')
    ensure(Path(output_path).name == spec['name'], 'Output must use declared Clean filename')
    ensure(not Path(output_path).exists(), 'Refuse to overwrite existing image')
    ensure(not Path(receipt_path).exists(), 'Refuse to overwrite existing proof receipt')
    check_png(base_path, final_clean=True)
    ensure(sha256(base_path) != sha256(spec_path), 'Invalid source image')
    image = Image.open(base_path).convert('RGBA')
    width, height = image.size
    # The overlay geometry is proportional to its base image; no exact
    # 1920x1080 requirement for a near-16:9 approved Clean background.
    chart = plan['chart']
    draw = ImageDraw.Draw(image, 'RGBA')
    left, top = round(width * .435), round(height * .20)
    right, bottom = round(width * .965), round(height * .90)
    draw.rounded_rectangle((left, top, right, bottom), radius=23, fill=(11, 19, 33, 241),
                           outline=(103, 129, 165, 180), width=2)
    draw.text((left+32, top+25), chart['title'],
              font=text_fit(draw, chart['title'], right-left-70, 38), fill=INK)
    plot_left, plot_top = left+112, top+116
    plot_right, plot_bottom = right-40, bottom-118
    ensure(plot_right-plot_left > 280 and plot_bottom-plot_top > 240, 'Insufficient chart area')
    values = chart['values']
    lo, hi = min(values), max(values)
    if chart['kind'] == 'bar':
        lo, hi = min(0, lo), max(0, hi)
    spread = hi-lo
    ensure(spread > 0, 'Chart must have varying data')
    if chart['kind'] == 'line':
        padding = spread*.16
        lo -= padding
        hi += padding
    else:
        pad = spread*.12
        lo -= pad if lo < 0 else 0
        hi += pad if hi > 0 else 0
    def yscale(v):
        return plot_bottom - (v-lo)/(hi-lo)*(plot_bottom-plot_top)
    axis = choose_font(20)
    for i in range(5):
        val = lo + (hi-lo)*i/4
        yy = round(yscale(val))
        draw.line((plot_left, yy, plot_right, yy), fill=GRID, width=1)
        draw.text((left+15, yy-13), f'{val:,.1f}', font=axis, fill=MUTED)
    labels = chart['labels']
    n = len(labels)
    if chart['kind'] == 'line':
        px = [plot_left + (plot_right-plot_left)*i/(n-1) for i in range(n)]
        py = [yscale(v) for v in values]
        draw.line(list(zip(px, py)), fill=ACCENT, width=5, joint='curve')
        for i, (x, y) in enumerate(zip(px, py)):
            draw.ellipse((x-5, y-5, x+5, y+5), fill=ACCENT)
            if i in (0, n-1):
                val_text = f'{values[i]:,.2f}'
                draw.text((min(x+10, plot_right-90), max(plot_top, y-41)),
                          val_text, font=axis, fill=INK)
    else:
        band = (plot_right-plot_left)/n
        base_y = yscale(0)
        draw.line((plot_left, base_y, plot_right, base_y), fill=MUTED, width=2)
        for i, v in enumerate(values):
            x = plot_left + (i+.5)*band
            bw = min(96, band*.55)
            y = yscale(v)
            draw.rounded_rectangle((round(x-bw/2), round(min(y,base_y)), round(x+bw/2),
                                    round(max(y,base_y))), radius=4,
                                   fill=ACCENT if v>=0 else NEGATIVE)
            value_label=f'{v:,.2f}'
            tw=draw.textbbox((0,0), value_label, font=axis)[2]
            draw.text((round(x-tw/2), max(plot_top-2, min(y,base_y)-29) if v>=0 else
                       min(plot_bottom+8, max(y,base_y)+4)), value_label, font=axis, fill=INK)
    for i, label in enumerate(labels):
        x = (plot_left+(plot_right-plot_left)*i/(n-1) if chart['kind']=='line'
             else plot_left+(i+.5)*(plot_right-plot_left)/n)
        font=text_fit(draw,label,(plot_right-plot_left)/n*1.12,24,16)
        tw=draw.textbbox((0,0), label, font=font)[2]
        draw.text((round(x-tw/2), plot_bottom+16), label, font=font, fill=MUTED)
    source=f"{chart['unit']}  |  {chart['source_label']}  |  截至 {chart['as_of']}"
    draw.text((left+30,bottom-50), source,
              font=text_fit(draw,source,right-left-65,24,16),fill=MUTED)
    output_path=Path(output_path)
    receipt_path=Path(receipt_path)
    output_path.parent.mkdir(parents=True,exist_ok=True)
    receipt_path.parent.mkdir(parents=True,exist_ok=True)
    image.convert('RGB').save(output_path,format='PNG',optimize=True)
    check_png(output_path, final_clean=True)
    proof={'spec_key':key, 'base_sha256':sha256(base_path),
           'final_sha256':sha256(output_path),
           'chart_data_sha256':hashlib.sha256(canonical(chart)).hexdigest(),
           'renderer':'finance_chart_overlay-v1'}
    receipt_path.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return {'ok':True,'image':str(output_path),'receipt':str(receipt_path),'chart_points':n}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--spec',required=True)
    ap.add_argument('--base',required=True)
    ap.add_argument('--output',required=True)
    ap.add_argument('--receipt',required=True)
    args=ap.parse_args()
    try:
        print(json.dumps(render(args.spec,args.base,args.output,args.receipt),ensure_ascii=False))
    except (ValueError,OSError) as exc:
        ap.exit(2,str(exc)+'\n')
if __name__ == '__main__':
    main()
