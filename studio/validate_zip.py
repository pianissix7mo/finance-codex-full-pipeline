"""Offline V2 validation. No service credentials or paid requests."""
import argparse,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from extract_input_zip import extract
from pipeline.contract import load_input
from pipeline.io import Blocked

def validate(source,root,visual_theme='style3'):
    folder=extract(Path(source),Path(root))
    precomputed=False
    with tempfile.TemporaryDirectory(prefix='finance-v2-validate-') as temp:
        inputs=load_input(folder,root,temp,visual_theme=visual_theme)
        if visual_theme == 'style3' and (Path(inputs['narration']).parent / 'tts').exists():
            from contextlib import redirect_stdout
            from pipeline.stages import import_precomputed_tts
            with redirect_stdout(sys.stderr):
                imported=import_precomputed_tts({'job':Path(temp),'input':inputs})
            precomputed=bool(imported)
    title=next(line.strip().lstrip('# ').strip() for line in Path(inputs['narration']).read_text(encoding='utf-8-sig').splitlines() if line.strip())
    return {'input_dir':str(folder),'title':title,'scenes':len(inputs['scenes']),'precomputed_tts':precomputed,'ok':True}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('zip');p.add_argument('--root',required=True);p.add_argument('--visual-theme',default='style3',choices=('style3','style4'));a=p.parse_args()
    try: print(json.dumps(validate(a.zip,a.root,a.visual_theme),ensure_ascii=False))
    except Exception as exc:
        print(json.dumps(exc.data if isinstance(exc,Blocked) else {'error':str(exc)},ensure_ascii=False));sys.exit(2)

