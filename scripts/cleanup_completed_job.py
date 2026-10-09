#!/usr/bin/env python3
"""Complete confirmed Finance jobs and remove disposable production outputs."""
import argparse
import sys
import json
from pathlib import Path
import shutil
import time

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from pipeline.io import Blocked, digest, object_digest, read_json, write_json
from pipeline.stages import STAGES, _upload_identity, upload_receipt
from pipeline.processing_gate import require_processing_complete

UPLOADS = ((11, 'long'),)


def required_uploads(state):
    return list(UPLOADS)


def completion_status(root, state, *, adopt_receipts=False):
    """Only exact confirmed upload identities allow disposable-output checks to end."""
    required = required_uploads(state)
    claimed = state.get('terminal') is True or state.get('cleanup', {}).get('status') == 'completed'
    run_id = state.get('run_id') or state.get('job_id')
    job = root / 'work' / 'jobs' / str(run_id)
    if any(not any(path.is_file() for path in (job / (kind + '-upload.json'),
               job / (kind + '-upload.raw.json'), job / f'stage_{stage}.external-attempt.json'))
           for stage, kind in required):
        if claimed or state.get('status') == 'cleanup_pending':
            raise Blocked('COMPLETION_RECEIPT_MISSING', 'Completion requires every confirmed upload receipt')
        return None
    inputs = state['inputs']
    fingerprint = state.get('input_fingerprint', state.get('job_id'))
    snapshot_body = {key: value for key, value in inputs.items()
                     if key not in {'discovery_directories', 'input_fingerprint', 'job_id'}}
    if object_digest(snapshot_body)[:20] != fingerprint or (inputs.get('input_fingerprint') or inputs.get('job_id')) != fingerprint:
        raise Blocked('JOB_INPUT_CHANGED', 'Completion input snapshot no longer matches its saved identity')
    ctx = {'input': state['inputs'], 'run_id': run_id,
           'privacy': 'private' if state.get('publish_at') else 'unlisted',
           'publish_at': state.get('publish_at')}
    confirmed = []
    for stage, kind in required:
        target = job / (kind + '-upload.json')
        metadata = read_json(job / (kind + '-metadata.json'))
        video = job / ('final.mp4' if kind == 'long' else 'short.mp4')
        expected = _upload_identity(ctx, stage, video, metadata)
        record = state.get('stages', {}).get(str(stage), {})
        if record.get('status') == 'completed':
            saved = next((output for output in record.get('outputs', [])
                          if Path(output['path']).resolve() == target.resolve()), None)
            if not target.is_file() or saved is None or digest(target) != saved.get('sha256'):
                raise Blocked('CHECKPOINT_OUTPUT_CHANGED', 'Confirmed upload receipt changed after completion',
                              path=str(target))
        receipt = None
        for candidate in (target, job / (kind + '-upload.raw.json'), job / f'stage_{stage}.external-attempt.json'):
            if not candidate.is_file():
                continue
            try:
                evidence = read_json(candidate)
                if candidate.name.endswith('.external-attempt.json'):
                    if evidence.get('status') != 'confirmed':
                        continue
                    evidence = {**evidence, 'ok': True, 'video_uploaded': True,
                                'channel': 'finance', 'privacy': ctx['privacy']}
                receipt = upload_receipt(json.dumps(evidence), ctx['privacy'], expected)
                break
            except Blocked:
                if record.get('status') == 'completed' and candidate == target:
                    raise
        if receipt is None:
            if claimed or state.get('status') == 'cleanup_pending':
                raise Blocked('UPLOAD_UNCONFIRMED', 'Completion requires all exact upload identities to be confirmed')
            return None
        confirmed.append((stage, target, receipt))
    # Read-only assessment observes receipts; adoption happens only under the execution lock.
    if adopt_receipts:
        for stage, target, receipt in confirmed:
            record = state.get('stages', {}).get(str(stage), {})
            if record.get('status') != 'completed':
                write_json(target, receipt, compact=True)
                state.setdefault('stages', {})[str(stage)] = {
                    **record, 'status': 'completed', 'external_attempted': True,
                    'reconciled_from_saved_receipt': True,
                    'outputs': [{'path': str(target), 'sha256': digest(target)}]}
    if claimed:
        if state.get('terminal') is not True or state.get('status') != 'completed' or state.get('cleanup', {}).get('status') != 'completed':
            raise Blocked('COMPLETION_INVALID', 'Terminal completion requires successful cleanup')
        return 'completed'
    return 'cleanup_pending'


def _save_completion_state(job, state):
    write_json(job / 'pipeline_state.json', state, compact=True)


def cleanup(root: Path, run_id: str, *, state_path=None) -> None:
    """Keep only a small confirmed-upload receipt; remove the entire completed job."""
    root = Path(root)
    job = root / 'work' / 'jobs' / run_id
    snapshot = job / 'pipeline_state.json'
    if state_path is not None and Path(state_path).resolve() != snapshot.resolve():
        raise Blocked('STATE_PATH_MISMATCH', 'Cleanup requires the exact job-local state')
    state = read_json(snapshot)
    if (state.get('run_id') or state.get('job_id')) != run_id:
        raise Blocked('STATE_IDENTITY_MISMATCH', 'Cleanup checkpoint belongs to a different run')
    state['run_id'] = run_id
    required = required_uploads(state)
    status = completion_status(root, state)
    if status is None:
        raise Blocked('UPLOAD_CONFIRMATION_REQUIRED', 'All uploads must be confirmed before cleanup')

    if status != 'completed':
        completion_status(root, state, adopt_receipts=True)
        # The final video is disposable only after YouTube positively confirms
        # processing. Waiting here never repeats videos.insert, Fish or render.
        for stage, kind in required:
            verified_upload = read_json(job / (kind + '-upload.json'))
            require_processing_complete(root, run_id, verified_upload['video_id'])
        state.update(status='cleanup_pending', terminal=False, current_stage=len(STAGES),
                     failure_reason=None)
        state['cleanup'] = {'status': 'running', 'started_at': time.time(),
                            'required_upload_stages': [stage for stage, _ in required]}
        _save_completion_state(job, state)

    uploads = []
    for stage, kind in required:
        proof = read_json(job / (kind + '-upload.json'))
        if proof.get('video_uploaded') is not True or not proof.get('video_id'):
            raise Blocked('UPLOAD_UNCONFIRMED', 'Cannot clean without confirmed video IDs')
        metadata_path = job / (kind + '-metadata.json')
        title = read_json(metadata_path).get('title') if metadata_path.is_file() else None
        uploads.append({
            'kind': kind, 'stage': stage, 'video_id': proof['video_id'],
            'title': title,
            'url': proof.get('url'), 'privacy': proof['privacy'],
            'media_sha256': proof['media_sha256'],
            'metadata_sha256': proof['metadata_sha256'],
            'publish_at': proof.get('publish_at'),
            'thumbnail_uploaded': proof.get('thumbnail_uploaded'),
            'thumbnail_failed': proof.get('thumbnail_failed'),
        })

    receipt_path = root / 'work' / 'receipts' / (run_id + '.json')
    terminal = {
        'version': 1, 'run_id': run_id,
        'input_fingerprint': state.get('input_fingerprint', state.get('job_id')),
        'publish_at': state.get('publish_at'),
        'uploads': uploads,
    }
    if receipt_path.is_file():
        existing = read_json(receipt_path)
        legacy = {**terminal, 'uploads': [
            {key: value for key, value in entry.items() if key != 'title'}
            for entry in uploads
        ]}
        if existing != terminal and existing != legacy:
            raise Blocked('TERMINAL_RECEIPT_MISMATCH',
                          'Existing terminal receipt does not match verified uploaded video IDs')
    else:
        # Durable and tiny. Preserve IDs before deleting any large outputs.
        write_json(receipt_path, terminal, compact=True)

    try:
        public = root / 'public' / 'jobs' / run_id
        if public.exists():
            shutil.rmtree(public)
        # This also clears the checkpoint, final.mp4, Short MP4, Fish audio and
        # every transient attempt/handoff/render artifact for this run_id.
        shutil.rmtree(job)
    except Exception as exc:
        if snapshot.is_file():
            state['cleanup'].update(status='failed', error_type=type(exc).__name__)
            state['failure_reason'] = {
                'code': 'CLEANUP_FAILED',
                'message': 'Uploads confirmed; resume this job to retry cleanup only',
            }
            _save_completion_state(job, state)
        raise Blocked('CLEANUP_FAILED',
                      'Upload receipt preserved but disposable output cleanup failed') from exc



from pipeline.concurrency import job_lock


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_id')
    parser.add_argument('--root', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--state', help='Exact job-local checkpoint')
    args = parser.parse_args()
    root = Path(args.root).resolve()
    job = root / 'work/jobs' / args.run_id
    terminal_receipt = root / 'work' / 'receipts' / (args.run_id + '.json')
    if not job.is_dir() and terminal_receipt.is_file():
        existing = read_json(terminal_receipt)
        if existing.get('run_id') != args.run_id:
            raise Blocked('TERMINAL_RECEIPT_MISMATCH', 'Receipt belongs to a different run')
        print('CLEANUP_ALREADY_COMPLETED')
        return 0
    if not job.is_dir():
        raise Blocked('STATE_MISSING', 'Cannot clean without a saved job')
    try:
        with job_lock(job):
            cleanup(root, args.run_id, state_path=args.state)
    except BlockingIOError as exc:
        raise Blocked('JOB_ALREADY_RUNNING', 'Another controller is executing this run_id') from exc
    print('CLEANUP_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
