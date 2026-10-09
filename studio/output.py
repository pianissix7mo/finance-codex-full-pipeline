import os
from pathlib import Path
import re
import shutil
from pipeline.io import digest, read_json, write_json, Blocked


def safe_title(title):
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip().rstrip('. ')
    if title.upper().split('.')[0] in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:
        title = '_'+title
    return title[:100] or 'Finance Video'


def retain_mp4(ctx):
    video = ctx['job']/'final.mp4'
    qa = read_json(ctx['job']/'audio-validation.json')
    if qa.get('sha256') != digest(video):
        raise Blocked('MP4_IDENTITY', '本地 MP4 必须对应最终 QA')
    source = Path(ctx['input']['narration']).read_text(encoding='utf-8')
    title = next((re.sub(r'^#+\s*','',line.strip()) for line in source.splitlines() if line.strip()), 'Finance Video')
    destination = Path(os.environ['FINANCE_OUTPUT_DIR'])/safe_title(title)/ctx['run_id']
    destination.mkdir(parents=True,exist_ok=True)
    output = destination/(safe_title(title)+'.mp4')
    if not output.exists() or digest(output) != qa['sha256']:
        temp = output.with_suffix('.mp4.tmp'); shutil.copyfile(video,temp)
        if digest(temp) != qa['sha256']: raise Blocked('MP4_COPY', '本地 MP4 复制验证失败')
        os.replace(temp,output)
    write_json(ctx['root']/'work'/'retained'/(ctx['run_id']+'.json'), {'run_id':ctx['run_id'],'path':str(output),'sha256':qa['sha256']})
    print('LOCAL_MP4_SAVED '+str(output),flush=True)
    return output
