#!/usr/bin/env python3
"""Final verification ONLY for a durably uploaded V2 video; never inserts/uploads."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

from pipeline.concurrency import exclusive_file_lock, job_lock
from pipeline.io import Blocked, object_digest, read_json, write_json
from pipeline.runtime import hydrate_credentials
from pipeline.processing_gate import require_processing_complete
from pipeline.stages import upload_receipt
from run_pipeline import cleanup_completed

ROOT = Path(__file__).resolve().parents[1]
VALID_RUN_ID = re.compile(r'[A-Za-z0-9_-]{1,80}\\Z')


def finalize_run(run_id):
    if not VALID_RUN_ID.fullmatch(run_id):
        raise Blocked('INVALID_RUN_ID', 'Invalid processing run identifier')
    job = ROOT/'work/jobs'/run_id
    state_path = job/'pipeline_state.json'
    public = ROOT/'public/jobs'/run_id
    with job_lock(job):
        state = read_json(state_path)
        if state.get('run_id') != run_id or state.get('version') != 2:
            raise Blocked('PROCESSING_IDENTITY_MISMATCH', 'Run ID or state version mismatch')
        if state.get('completed'):
            if not state.get('cleanup_complete'):
                cleanup_completed(job, public, state_path, state)
            return state['result']
        stage11 = state.get('stages', {}).get('11', {})
        if stage11.get('status') != 'completed':
            raise Blocked('UPLOAD_UNCONFIRMED', 'Stage 11 upload is not confirmed')
        qa = read_json(job/'audio-validation.json')
        if qa.get('ok') is not True or not re.fullmatch(r'[a-f0-9]{64}', str(qa.get('sha256', ''))):
            raise Blocked('MEDIA_VALIDATION_REQUIRED', 'Final media QA is missing')
        meta = read_json(job/'long-metadata.json')
        payload = {
            'title': meta['title'], 'description': meta.get('description',''),
            'privacy': 'private' if state.get('publish_at') else 'unlisted',
            'category_id': '22', 'channel': 'finance',
        }
        if os.environ.get('FINANCE_DESKTOP') == '1':
            payload['target_channel_id'] = os.environ['EXPECTED_FINANCE_CHANNEL_ID']
        if state.get('publish_at'):
            payload['publish_at'] = state['publish_at']
        identity = {
            'run_id': run_id, 'stage': 11,
            'media_sha256': qa['sha256'],
            'metadata': payload, 'metadata_sha256': object_digest(payload),
        }
        receipt = upload_receipt((job/'long-upload.json').read_text(encoding='utf-8'),payload['privacy'],identity)
        # Strictly read-only network verification, including channel and publish visibility.
        require_processing_complete(ROOT, run_id, receipt['video_id'], wait_seconds=0)
        state['processing_pending']=False
        state['completed']=True
        state['result']={'status':'completed','run_id':run_id,'video_url':receipt['url'],
                         'processing':'completed','publish_at':state.get('publish_at')}
        write_json(state_path,state)
        # Completed and remote-verified before deleting any temporary media.
        cleanup_completed(job,public,state_path,state)
        return state['result']


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--runtime-credentials-stdin',action='store_true')
    args=parser.parse_args()
    try:
        if args.runtime_credentials_stdin:
            hydrate_credentials(sys.stdin)
        lock_dir=Path(os.environ['FINANCE_RESOURCE_LOCK_DIR'])
        with exclusive_file_lock(lock_dir/'v2-processing.lock',wait=True):
            result=finalize_run(args.run_id)
        print('PROCESSING_RESULT '+json.dumps({'status':'completed','video_url':result['video_url']}),flush=True)
        return 0
    except Blocked as exc:
        code=exc.data['code']
        retryable=code in ('PROCESSING_PENDING','PROCESSING_STATUS_UNAVAILABLE',
                           'PROCESSING_AUTH_UNAVAILABLE')
        status='pending' if retryable else 'blocked'
        print('PROCESSING_RESULT '+json.dumps({'status':status,'reason':code}),flush=True)
        return 0 if retryable else 2
    except Exception as exc:
        # Do not print OAuth/token data, session URLs or raw HTTP error messages.
        print('PROCESSING_RESULT '+json.dumps({'status':'pending','reason':type(exc).__name__}),flush=True)
        return 2


if __name__=='__main__':
    sys.exit(main())
