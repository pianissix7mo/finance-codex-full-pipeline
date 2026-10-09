"""Unpaid offline ZIP + production manifest validation, before account services."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from extract_input_zip import extract
from pipeline.io import discover, Blocked, read_json
from pipeline.precomputed import load_plan
from pipeline.stages import manifest, _ensure_manifest_validation


def validate(source, root):
    folder=extract(Path(source),Path(root))
    inputs=discover(Path(root),input_dir=folder)
    load_plan(inputs)
    with tempfile.TemporaryDirectory(prefix='finance-validate-') as temp:
        ctx={'root':Path(root),'job':Path(temp),'input':inputs}
        outputs=manifest(ctx)
        _ensure_manifest_validation(ctx,outputs[0])
    return {'input_dir':str(folder),'scenes':len(inputs['scenes']),'ok':True}

if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('zip');parser.add_argument('--root',required=True);args=parser.parse_args()
    try: print(json.dumps(validate(args.zip,args.root),ensure_ascii=False))
    except Exception as exc:
        print(json.dumps(exc.data if isinstance(exc,Blocked) else {'error':str(exc)},ensure_ascii=False));sys.exit(2)
