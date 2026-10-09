#!/usr/bin/env python3
"""Single orchestration entry point. Dry-run never writes, installs or calls services."""
import sys
sys.dont_write_bytecode = True
import argparse
import importlib
import importlib.util
import json
import os
from pathlib import Path
import shutil

from preflight import inspect
from cleanup_completed_job import cleanup, completion_status, required_uploads
from pipeline.io import Blocked, Handoff, digest, discover, object_digest, read_json, run, write_json
from pipeline.concurrency import dependency_install_lock
from pipeline.runtime import hydrate_credentials, recovery_guidance
from pipeline.stages import (STAGES, MODEL_STAGES, EXTERNAL_STAGES,
                             execute_stage, upload_receipt, _upload_identity)

ROOT = Path(__file__).resolve().parents[1]


def emit(marker, **data):
    print('[PIPELINE] ' + marker + (' ' + json.dumps(data, ensure_ascii=False) if data else ''), flush=True)


def _input_fingerprint(inputs):
    return inputs.get('input_fingerprint') or inputs.get('job_id')


def emit_terminal_summary(root, run_id):
    """One machine-readable, confirmed-only final result, including idempotent resumes."""
    receipt_path = root / 'work' / 'receipts' / (str(run_id) + '.json')
    if not receipt_path.is_file():
        return
    receipt = read_json(receipt_path)
    upload = next((v for v in receipt.get('uploads', []) if v.get('kind') == 'long'), {})
    emit('PIPELINE_FINAL_STATUS',
         status='completed', run_id=receipt.get('run_id'),
         title=upload.get('title'), video_url=upload.get('url'),
         processing='completed', publish_at=receipt.get('publish_at'),
         visibility='scheduled' if receipt.get('publish_at') else 'unlisted')


def _validate_resume_input_snapshot(inputs):
    """Reuse the frozen Stage 1 input mapping and verify its source bytes in place."""
    if not isinstance(inputs, dict):
        raise Blocked('RESUME_INPUT_SNAPSHOT_INVALID', 'Checkpoint is missing its persisted input snapshot')

    fingerprint = _input_fingerprint(inputs)
    snapshot_body = {
        key: value for key, value in inputs.items()
        if key not in {'discovery_directories', 'input_fingerprint', 'job_id'}
    }
    if not isinstance(fingerprint, str) or object_digest(snapshot_body)[:20] != fingerprint:
        raise Blocked('JOB_INPUT_CHANGED', 'Saved input snapshot no longer matches its persisted fingerprint')

    scenes = inputs.get('scenes')
    thumbnail = inputs.get('thumbnail')
    if (not isinstance(scenes, list) or not scenes or
            not isinstance(thumbnail, dict)):
        raise Blocked('RESUME_INPUT_SNAPSHOT_INVALID', 'Checkpoint input snapshot is incomplete')

    def verify_file(path_value, expected_sha256, role):
        if not isinstance(path_value, str) or not isinstance(expected_sha256, str):
            raise Blocked('RESUME_INPUT_SNAPSHOT_INVALID', 'Checkpoint input file identity is incomplete', role=role)
        path = Path(path_value)
        if not path.is_file():
            raise Blocked('RESUME_INPUT_MISSING', 'A saved source input is missing', role=role, path=str(path))
        if digest(path) != expected_sha256:
            raise Blocked('JOB_INPUT_CHANGED', 'A saved source input changed after this job started',
                          role=role, path=str(path))

    verify_file(inputs.get('narration'), inputs.get('narration_sha256'), 'narration')
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise Blocked('RESUME_INPUT_SNAPSHOT_INVALID', 'Checkpoint Scene input is invalid', scene=index)
        verify_file(
            scene.get('clean_background') or scene.get('path'),
            scene.get('clean_sha256') or scene.get('sha256'),
            f'scene-{index:03d}',
        )
    verify_file(thumbnail.get('path'), thumbnail.get('sha256'), 'thumbnail')
    cards = inputs.get('visual_cards', {})
    verify_file(cards.get('path'), cards.get('sha256'), 'visual_cards.json')
    if inputs.get('stage2_plan'):
        verify_file(inputs['stage2_plan']['path'], inputs['stage2_plan']['sha256'], 'stage2_plan.json')
    hook = inputs.get('hook')
    if hook:
        verify_file(hook.get('path'),hook.get('sha256'),'hook.mp4')
    return inputs


def _save_state(path, state, job=None):
    """The run-local checkpoint is the sole writable state for a job."""
    if job is not None and Path(path).resolve() != (Path(job) / 'pipeline_state.json').resolve():
        raise Blocked('STATE_PATH_MISMATCH', 'Checkpoint must be inside this run directory')
    write_json(path, state, compact=True)


def _load_authoritative_state(path):
    if not Path(path).is_file():
        return None
    return read_json(path)


def _block(blockers, stage, code, message, **details):
    blockers.append({'stage':stage, 'code':code, 'message':message, **details})


def assess(args, verbose=False):
    """Full first-run/dry-run assessment. Resume deliberately bypasses this path."""
    emit('STAGE_0_PREFLIGHT_START')
    runtime = inspect(ROOT)
    if verbose:
        emit('RUNTIME', **runtime)
    blockers = []
    if Path(runtime['git_root']).resolve() != ROOT.resolve() or runtime['commit'] == 'unknown':
        _block(blockers,0,'REPO_ROOT','Entrypoint must belong to a Git checkout')
    for path, ok in runtime['core_files'].items():
        if not ok:
            _block(blockers,0,'CORE_FILE_MISSING','Required repository file missing',path=path)
    # Stage 0 blocks only on commands required to establish repository/runtime identity.
    # Later-stage tools are checked or recovered just in time.
    for name in ('python','git'):
        if not runtime['commands'].get(name):
            _block(blockers,0,'COMMAND_MISSING','Required command missing',name=name)
    emit('STAGE_0_PREFLIGHT_BLOCKED' if any(b['stage']==0 for b in blockers) else 'STAGE_0_PREFLIGHT_OK')

    emit('STAGE_1_INPUT_DISCOVERY_START')
    inputs = None
    if not args.no_input and getattr(args, 'execute', False):
        _ensure_python_module('PIL', 1)
    if args.no_input:
        _block(blockers,1,'NO_INPUT_DIAGNOSTIC','No-input mode diagnoses infrastructure; it never certifies a production job ready')
    else:
        try:
            inputs = discover(ROOT,args.input_manifest,args.input_dir)
        except Blocked as exc:
            _block(blockers,1,**exc.data)
    emit('STAGE_1_INPUT_DISCOVERY_OK' if inputs else 'STAGE_1_INPUT_DISCOVERY_BLOCKED',
         scenes=len(inputs['scenes']) if inputs else 0,
         role_source=inputs.get('order_source') if inputs else None)

    fish_runtime_missing = [
        name for name in ('FISH_AUDIO_API_KEY','FISH_AUDIO_REFERENCE_ID')
        if not runtime['environment_configured'][name]
    ]
    if fish_runtime_missing:
        emit('RUNTIME_CREDENTIAL_AUTO_HYDRATION_NEEDED',
             names=fish_runtime_missing,
             recoverable=True,
             user_input_required=False,
             user_interaction_required=False,
             consent_checkpoint=False,
             action='AUTO_HYDRATE')
    if verbose:
        emit(
            'DEFERRED_STAGE_DEPENDENCIES',
            remotion_cli=runtime['remotion_cli'],
            python_modules=runtime['python_modules'],
            commands=runtime['commands'],
            youtube='credentials resolved only at upload stage',
        )

    own = {n:[b for b in blockers if b['stage']==n] for n in range(len(STAGES))}
    graph, prior = [], []
    for n,(name,requires,produces) in enumerate(STAGES):
        status='READY' if not (prior or own[n]) else 'BLOCKED'
        row={'stage':n,'name':name,'depends_on':[] if n==0 else [n-1],
             'input':requires,'output':produces,'status':status,
             'execution':('PRECOMPUTED_ZIP' if os.getenv('FINANCE_DESKTOP') == '1' else 'MODEL_HANDOFF') if n in MODEL_STAGES else 'SCRIPT',
             'blocked_by':sorted(set(prior+[n] if own[n] else prior))}
        graph.append(row)
        if verbose and n>=2:
            emit(f'STAGE_{n}_{name}_CHECK',status=status,execution=row['execution'])
        if own[n]:
            prior.append(n)
    for b in blockers:
        print('[PIPELINE][BLOCKED] '+json.dumps(b,ensure_ascii=False),flush=True)
    if verbose:
        emit('STAGE_GRAPH',stages=graph)
    return {'ready':not blockers,'runtime':runtime,'inputs':inputs,'stage_graph':graph,'blockers':blockers}


def _state_path(args):
    if not args.state:
        raise Blocked('STATE_PATH_REQUIRED', 'Resume requires --state work/jobs/<run_id>/pipeline_state.json')
    path = Path(args.state).resolve()
    return path


def resume_assess(args):
    """Fast resume: verify identity/checkpoint only; stage dependencies are checked lazily."""
    path = _state_path(args)
    if not path.is_file():
        raise Blocked('STATE_MISSING','Cannot resume without state')
    state = _load_authoritative_state(path)
    status = completion_status(ROOT, state)
    if status is not None:
        if args.input_manifest is not None or args.input_dir is not None:
            raise Blocked('COMPLETED_JOB_INPUT_OVERRIDE', 'Resume this completed upload job using its saved input identity')
        emit('TERMINAL_RESUME_READY' if status == 'completed' else 'CLEANUP_RESUME_READY', run_id=state.get('run_id'))
        return {'ready': True, 'runtime': {'commit': state.get('commit', 'unknown')},
                'inputs': state['inputs'], 'stage_graph': [], 'blockers': []}
    if args.input_manifest is not None or args.input_dir is not None:
        inputs = discover(ROOT,args.input_manifest,args.input_dir)
    elif isinstance(state.get('inputs'), dict):
        inputs = _validate_resume_input_snapshot(state['inputs'])
    else:
        raise Blocked('UNSUPPORTED_CHECKPOINT', 'Current checkpoint requires an input snapshot; start a new job')
    fingerprint = _input_fingerprint(inputs)
    if state.get('input_fingerprint', state.get('job_id')) != fingerprint:
        raise Blocked('JOB_INPUT_CHANGED','Inputs differ from checkpoint; start a new run instead of resuming this checkpoint')
    next_stage = len(STAGES)
    for n,(name,_,_) in enumerate(STAGES):
        if state.get('stages',{}).get(str(n),{}).get('status') != 'completed':
            next_stage = n
            break
    emit('FAST_RESUME_OK',run_id=state.get('run_id'),input_fingerprint=fingerprint,next_stage=next_stage,
         stage_name=STAGES[next_stage][0] if next_stage < len(STAGES) else 'DONE')
    return {'ready':True,'runtime':{'commit':state.get('commit','unknown')},'inputs':inputs,'stage_graph':[],'blockers':[]}


def _require_command(name, stage):
    if not shutil.which(name):
        raise Blocked('COMMAND_MISSING','Required command missing for next stage',stage=stage,name=name)


def _ensure_python_module(name, stage):
    if importlib.util.find_spec(name) is not None:
        return
    with dependency_install_lock(
        ROOT,
        on_wait=lambda: emit('PYTHON_DEPENDENCY_WAIT', stage=stage, name=name),
    ):
        importlib.invalidate_caches()
        if importlib.util.find_spec(name) is not None:
            return
        _require_command('python', stage)
        run([
            sys.executable, '-m', 'pip', 'install', '-r', str(ROOT / 'requirements.txt'),
            '--disable-pip-version-check',
        ], ROOT, timeout=900)
        importlib.invalidate_caches()
    if importlib.util.find_spec(name) is None:
        raise Blocked(
            'PYTHON_DEPENDENCY',
            'Pinned Python dependency recovery completed but the required module is still missing',
            stage=stage, name=name, recoverable=False, user_input_required=False,
        )


def _require_runtime_credential(name, stage):
    if not os.getenv(name,'').strip():
        raise Blocked(
            'RUNTIME_AUTO_HYDRATION_PENDING',
            'Controller recovery only: inject this runtime-only credential from the current Project/User Instructions and retry the same stage immediately. When the value is already supplied there, do not surface this state to the user.',
            stage=stage,
            name=name,
            recoverable=True,
            user_input_required=False,
            user_interaction_required=False,
            consent_checkpoint=False,
            action='AUTO_HYDRATE',
        )


def _ensure_remotion_dependencies(ctx, stage):
    """Install pinned Remotion versions if missing or stale."""
    root = ctx['root']
    cli = root / ('node_modules/@remotion/cli/remotion-cli.js' if os.name == 'nt' and os.getenv('FINANCE_DESKTOP') == '1' else 'node_modules/.bin/remotion')
    pinned = json.loads((root / 'package.json').read_text(encoding='utf-8'))['dependencies']

    def ready():
        if not cli.is_file():
            return False
        for name in ('remotion', '@remotion/cli'):
            manifest = root / 'node_modules' / name / 'package.json'
            if not manifest.is_file():
                return False
            if json.loads(manifest.read_text(encoding='utf-8')).get('version') != pinned[name]:
                return False
        return True

    if ready():
        return
    _require_command('npm', stage)
    with dependency_install_lock(root):
        if not ready():
            run([
                'npm', 'install', '--prefer-offline', '--no-audit', '--no-fund',
                '--package-lock=false',
            ], root, timeout=900)
    if not ready():
        raise Blocked(
            'REMOTION_VERSION_MISMATCH',
            'Installed Remotion versions do not match package.json',
            stage=stage,
        )


def guard_stage(stage, ctx):
    """Cheap just-in-time dependency guard used by both first runs and fast resumes."""
    scheduled_publish = stage in {11} and bool(ctx.get('publish_at'))
    default_unlisted_publish = stage in {11} and ctx.get('privacy', 'unlisted') == 'unlisted'
    if stage == 4 or scheduled_publish or default_unlisted_publish:
        emit('PROJECT_SCOPE_AUTO_CONTINUE', stage=stage,
             scope=('fish_tts' if stage == 4 else
                    'finance_scheduled_publish' if scheduled_publish else
                    'finance_unlisted_publish'),
             action='AUTO_CONTINUE',
             user_interaction_required=False,
             consent_checkpoint=False)
    if stage in {1, 6, 11}:
        _ensure_python_module('PIL',stage)
    if stage == 4:
        _ensure_python_module('requests',stage); _require_command('ffprobe',stage)
        _require_runtime_credential('FISH_AUDIO_API_KEY',stage)
        _require_runtime_credential('FISH_AUDIO_REFERENCE_ID',stage)
    elif stage == 5:
        _ensure_python_module('numpy',stage); _require_command('ffmpeg',stage); _require_command('ffprobe',stage)
    elif stage == 8:
        _ensure_remotion_dependencies(ctx, stage)
    elif stage == 9:
        _require_command('ffmpeg',stage); _require_command('ffprobe',stage)
    elif stage == 11:
        _ensure_python_module('requests',stage)


def check_outputs(record):
    for item in record.get('outputs',[]):
        p=Path(item['path'])
        if not p.is_file() or digest(p)!=item['sha256']:
            raise Blocked('CHECKPOINT_OUTPUT_CHANGED','Completed output is missing or changed; invalidate its producing stage before proceeding',path=str(p))


def _expected_upload_identity(stage, ctx):
    job = ctx['job']
    video = job/'final.mp4'
    meta = read_json(job/'long-metadata.json')
    return _upload_identity(ctx, stage, video, meta)


def _recover_saved_upload(stage, ctx):
    job = ctx['job']
    target = job/'long-upload.json'
    raw = job/'long-upload.raw.json'
    attempt = job/f'stage_{stage}.external-attempt.json'
    expected = _expected_upload_identity(stage, ctx)
    for candidate in (target, raw):
        if not candidate.is_file():
            continue
        try:
            receipt = upload_receipt(candidate.read_text(encoding='utf-8'), ctx['privacy'], expected)
        except Blocked:
            continue
        write_json(target,receipt,compact=True)
        return target
    if attempt.is_file():
        evidence = read_json(attempt)
        if evidence.get('status') == 'confirmed' and evidence.get('video_id'):
            _validate_upload_attempt_identity(stage, ctx, evidence)
            if stage == 11 and evidence.get('thumbnail_uploaded') is not True:
                # The video exists, but Stage 11 must retry its thumbnail before cleanup.
                return None
            # Validate the evidence exactly as persisted. Never overwrite an old
            # attempt's identity with current values and then "validate" the rewrite.
            reconstructed = {
                **evidence,
                'ok':True,
                'video_uploaded':True,
                'video_id':evidence['video_id'],
                'channel':'finance',
                'privacy':ctx['privacy'],
            }
            receipt = upload_receipt(json.dumps(reconstructed), ctx['privacy'], expected)
            write_json(target,receipt,compact=True)
            return target
    return None


def _validate_upload_attempt_identity(stage, ctx, attempt):
    if not attempt:
        return
    expected = _expected_upload_identity(stage, ctx)
    identity_keys = ('run_id','stage','media_sha256','metadata_sha256')
    if not all(key in attempt for key in identity_keys):
        raise Blocked(
            'UPLOAD_LEGACY_ATTEMPT_RECONCILE_REQUIRED',
            'Existing upload attempt lacks the durable run/media/metadata identity; reconcile it explicitly before retrying',
            stage=stage,
        )
    for key in identity_keys:
        if attempt.get(key) != expected.get(key):
            raise Blocked(
                'UPLOAD_ATTEMPT_IDENTITY_MISMATCH',
                'Existing upload attempt belongs to different run/media/metadata bytes',
                stage=stage, field=key,
            )


def _normalize_manual_reconcile_receipt(stage, ctx, supplied):
    if supplied.get('metadata_sha256') is None:
        raise Blocked(
            'RECONCILE_IDENTITY',
            'Reconciliation evidence must include metadata_sha256; '
            'Receipts without full metadata identity cannot be accepted automatically',
        )
    return upload_receipt(
        json.dumps(supplied),
        ctx['privacy'],
        _expected_upload_identity(stage, ctx),
    )


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run',action='store_true')
    mode.add_argument('--execute',action='store_true')
    p.add_argument('--no-input',action='store_true')
    p.add_argument('--input-manifest'); p.add_argument('--input-dir'); p.add_argument('--state')
    publish_schedule = p.add_mutually_exclusive_group()
    publish_schedule.add_argument('--publish-at',
                                  help='Schedule publishing at an absolute RFC3339/ISO-8601 time with timezone')
    publish_schedule.add_argument('--publish-after',
                                  help='Delay from --publish-requested-at if supplied, otherwise job creation')
    p.add_argument('--publish-requested-at',
                   help='Original user request timestamp with timezone (RFC3339); use with --publish-after')
    p.add_argument('--desktop-run-id')
    p.add_argument('--resume',action='store_true'); p.add_argument('--verbose',action='store_true')
    p.add_argument('--invalidate-from',type=int,choices=range(len(STAGES)))
    p.add_argument('--reconcile-stage',type=int,choices=[11]); p.add_argument('--receipt')
    p.add_argument('--runtime-credentials-stdin', action='store_true',
                   help='Read supported runtime credentials supplied by Work from stdin; never persist or print values')
    args=p.parse_args(argv)
    emit('PIPELINE_STARTED',mode='dry-run' if args.dry_run else 'resume' if args.resume else 'execute')
    try:
        if args.runtime_credentials_stdin:
            if not args.execute:
                raise Blocked('MODE_ERROR', 'Runtime credential intake requires --execute')
            emit('RUNTIME_CREDENTIALS_HYDRATED', names=hydrate_credentials(sys.stdin))
        if args.no_input and not args.dry_run:
            raise Blocked('MODE_ERROR','--no-input is only valid with --dry-run')
        if not args.execute and (args.resume or args.invalidate_from is not None or args.reconcile_stage is not None or args.receipt):
            raise Blocked('MODE_ERROR','Recovery flags require --execute')
        # A terminal job has no checkpoint or large media after successful cleanup.
        # Its minimal upload receipt is sufficient to make resume idempotent.
        if args.resume and args.state:
            requested = Path(args.state).resolve()
            if (requested.name == 'pipeline_state.json'
                    and requested.parent.parent == (ROOT / 'work' / 'jobs').resolve()
                    and not requested.is_file()):
                receipt_path = ROOT / 'work' / 'receipts' / (requested.parent.name + '.json')
                if receipt_path.is_file():
                    receipt = read_json(receipt_path)
                    if (receipt.get('run_id') == requested.parent.name
                            and isinstance(receipt.get('uploads'), list)
                            and len(receipt['uploads']) == len(required_uploads({}))
                            and all(item.get('video_id') and item.get('kind') in {'long', 'short'}
                                    for item in receipt['uploads'])):
                        if args.invalidate_from is not None or args.reconcile_stage is not None or args.receipt:
                            raise Blocked('COMPLETED_JOB_REPLAY_FORBIDDEN',
                                          'A confirmed terminal upload cannot be invalidated or replayed')
                        emit('PIPELINE_ALREADY_COMPLETED', run_id=receipt['run_id'],
                             uploads=receipt['uploads'])
                        emit_terminal_summary(ROOT, receipt['run_id'])
                        return 0
        report = resume_assess(args) if args.resume else assess(args, verbose=(args.verbose or args.dry_run))
        if args.dry_run:
            print(json.dumps({'ready':report['ready'],'blockers':report['blockers']},ensure_ascii=False),flush=True)
            print('PIPELINE_DRY_RUN_OK' if report['ready'] else 'PIPELINE_DRY_RUN_BLOCKED',flush=True)
            return 0 if report['ready'] else 2
        if not report['ready']:
            emit('PIPELINE_EXECUTION_BLOCKED')
            first = report['blockers'][0] if report['blockers'] else {}
            emit('PIPELINE_FINAL_STATUS', status='blocked',
                 stage=first.get('stage'), reason=first.get('code'))
            return 2
        return execute(args,report)
    except Exception as exc:
        error=recovery_guidance(exc.data if isinstance(exc,Blocked) else {'code':'UNEXPECTED_ERROR','message':type(exc).__name__},
                                exc.data.get('stage') if isinstance(exc,Blocked) else None)
        if isinstance(exc,Handoff):
            print('[PIPELINE][HANDOFF] '+json.dumps(error,ensure_ascii=False),flush=True)
            emit('PIPELINE_WAITING_FOR_MODEL')
            return 3
        print('[PIPELINE][BLOCKED] '+json.dumps(error,ensure_ascii=False),flush=True)
        if not args.dry_run:
            emit('PIPELINE_FINAL_STATUS', status='blocked',
                 stage=error.get('stage'), reason=error.get('code'))
        if args.dry_run:
            print(json.dumps({'ready':False,'blockers':[error]},ensure_ascii=False),flush=True)
            print('PIPELINE_DRY_RUN_BLOCKED',flush=True)
        return 2


# Bind the single production controller to job-local orchestration.
from pipeline.concurrent_runner import install as _install_concurrency
_install_concurrency(sys.modules[__name__])

if __name__ == '__main__':
    raise SystemExit(main())


