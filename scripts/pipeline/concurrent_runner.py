"""Concurrency-aware execution wrapper for the Finance pipeline.

The runner owns stage and recovery semantics. This module
replaces only orchestration ownership: per-job state/lock, one cross-job Fish
slot, fixed two-way shared render CPU credits, and narrowly serialized shared dependency repair.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import shlex
import time
import uuid

from .concurrency import (RENDER_CPU_CREDITS, dependency_install_lock, fish_slot,
                          job_lock, render_slot, upload_slot)
from .io import Blocked, Handoff, digest, read_json, write_json
from .publish_schedule import normalize_publish_at, resolve_publish_at



def _resolve_job_publish_at(runner, args, state):
    """Resolve an optional schedule once and keep it immutable across upload recovery."""
    requested_at = getattr(args, 'publish_at', None)
    requested_after = getattr(args, 'publish_after', None)
    request_anchor = getattr(args, 'publish_requested_at', None)
    saved = state.get('publish_at') if isinstance(state, dict) else None

    if saved:
        if request_anchor:
            raise Blocked('PUBLISH_SCHEDULE_IMMUTABLE',
                          'User request timestamp is frozen; resume without --publish-requested-at')
        if requested_after:
            raise Blocked(
                'PUBLISH_SCHEDULE_IMMUTABLE',
                'Relative publishing delay was already resolved; resume without --publish-after',
            )
        if requested_at:
            try:
                normalized = normalize_publish_at(requested_at, require_future=False)
            except ValueError as exc:
                raise Blocked('PUBLISH_SCHEDULE_INVALID', str(exc)) from exc
            if normalized != saved:
                raise Blocked(
                    'PUBLISH_SCHEDULE_IMMUTABLE',
                    'Saved publishAt cannot change after the job has been created',
                    saved_publish_at=saved,
                )
        return saved

    if request_anchor and not requested_after:
        raise Blocked('PUBLISH_REQUEST_ANCHOR_INVALID',
                      '--publish-requested-at requires --publish-after on a new job')
    if not requested_at and not requested_after:
        return None

    if isinstance(state, dict):
        upload_stages = {
            index for index, (name, _, _) in enumerate(runner.STAGES)
            if name.startswith('UPLOAD_')
        }
        for index in upload_stages:
            record = state.get('stages', {}).get(str(index), {})
            if record.get('external_attempted') or record.get('status') == 'completed':
                raise Blocked(
                    'PUBLISH_SCHEDULE_LATE_CHANGE',
                    'Publishing schedule cannot be added after an upload stage has started',
                    stage=index,
                )

    if requested_after and not request_anchor:
        runner.emit('PUBLISH_SCHEDULE_ANCHOR_FALLBACK',
                    anchor='job_creation', warning='Original user request timestamp unavailable')
    try:
        return resolve_publish_at(publish_at=requested_at, publish_after=requested_after,
                                  requested_at=request_anchor)
    except ValueError as exc:
        raise Blocked('PUBLISH_SCHEDULE_INVALID', str(exc)) from exc

def _resume_command(root: Path, state_path: Path) -> str:
    try:
        shown = state_path.resolve().relative_to(Path(root).resolve())
    except ValueError:
        shown = state_path.resolve()
    return 'python scripts/run_pipeline.py --execute --resume --state ' + shlex.quote(shown.as_posix())


@contextmanager
def _stage_resource(runner, stage: int, ctx: dict):
    root = ctx['root']
    run_id = ctx['run_id']
    if stage == 4:
        with fish_slot(
            root,
            on_wait=lambda: runner.emit('FISH_SLOT_WAIT', stage=stage, run_id=run_id),
        ) as lease:
            runner.emit('FISH_SLOT_ACQUIRED', stage=stage, run_id=run_id,
                        waited=lease['waited'])
            try:
                yield
            finally:
                runner.emit('FISH_SLOT_RELEASED', stage=stage, run_id=run_id)
        return
    if stage == 8:
        with render_slot(
            root,
            on_wait=lambda: runner.emit('RENDER_CPU_WAIT', stage=stage, run_id=run_id,
                                        credits_total=RENDER_CPU_CREDITS),
        ) as lease:
            previous_concurrency = ctx.get('render_concurrency')
            ctx['render_concurrency'] = lease['concurrency']
            runner.emit('RENDER_CPU_ACQUIRED', stage=stage, run_id=run_id,
                        credits=lease['credits'], credit_slots=lease['slots'],
                        concurrency=lease['concurrency'], waited=lease['waited'])
            try:
                yield
            finally:
                if previous_concurrency is None:
                    ctx.pop('render_concurrency', None)
                else:
                    ctx['render_concurrency'] = previous_concurrency
                runner.emit('RENDER_CPU_RELEASED', stage=stage, run_id=run_id,
                            credits=lease['credits'], credit_slots=lease['slots'],
                            concurrency=lease['concurrency'])
        return
    if stage == 11:
        with upload_slot(
            root,
            on_wait=lambda: runner.emit('UPLOAD_SLOT_WAIT', stage=stage, run_id=run_id),
        ) as lease:
            runner.emit('UPLOAD_SLOT_ACQUIRED', stage=stage, run_id=run_id,
                        waited=lease['waited'])
            try:
                yield
            finally:
                runner.emit('UPLOAD_SLOT_RELEASED', stage=stage, run_id=run_id)
        return
    yield


def execute(runner, args, report):
    """Run one job without a repository-wide pipeline lock."""
    inputs = report['inputs']
    if not inputs:
        raise Blocked('INPUTS_REQUIRED', 'Execution requires actual narration and images')

    root = runner.ROOT
    (root / 'work').mkdir(parents=True, exist_ok=True)
    fingerprint = runner._input_fingerprint(inputs)

    state = None
    state_path = None
    if args.resume:
        state_path = runner._state_path(args)
        if not state_path.is_file():
            raise Blocked('STATE_MISSING', 'Cannot resume without state')
        state = runner._load_authoritative_state(state_path)
        if not state:
            raise Blocked('STATE_MISSING', 'Cannot resume without state')
        run_id = state.get('run_id') or state.get('job_id')
        if not run_id:
            raise Blocked('STATE_IDENTITY_MISMATCH', 'Resume checkpoint has no run identity')
    else:
        if args.state:
            raise Blocked('STATE_PATH_RESERVED', 'New jobs create their own job-local checkpoint; omit --state')
        run_id = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '-' + uuid.uuid4().hex[:8]
        chosen = getattr(args, 'desktop_run_id', None)
        if chosen:
            import os, re
            if os.getenv('FINANCE_DESKTOP') != '1' or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',chosen):
                raise Blocked('RUN_ID_INVALID','Invalid desktop run identity')
            run_id = chosen
            if (root/'work/jobs'/run_id/'pipeline_state.json').exists():
                raise Blocked('DESKTOP_RESUME_REQUIRED','任务已存在，必须恢复原任务')

    job = root / 'work' / 'jobs' / str(run_id)
    public = root / 'public' / 'jobs' / str(run_id)
    job.mkdir(parents=True, exist_ok=True)
    public.mkdir(parents=True, exist_ok=True)
    state_path = state_path or job / 'pipeline_state.json'
    state_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        lock_cm = job_lock(job)
        lock_cm.__enter__()
    except BlockingIOError as exc:
        raise Blocked('JOB_ALREADY_RUNNING', 'Another controller is already executing this run_id',
                      run_id=run_id) from exc

    try:
        # Resume reload happens under the per-job lock so no stale controller can
        # advance the same checkpoint concurrently.
        if args.resume:
            state = runner._load_authoritative_state(state_path)
            if not state:
                raise Blocked('STATE_MISSING', 'Cannot resume without state')
            locked_run = state.get('run_id') or state.get('job_id')
            if locked_run != run_id:
                raise Blocked('STATE_IDENTITY_MISMATCH', 'Resume checkpoint changed run identity')
            status = runner.completion_status(root, state)
            if status is not None:
                if args.invalidate_from is not None or args.reconcile_stage is not None or args.receipt:
                    raise Blocked('COMPLETED_JOB_REPLAY_FORBIDDEN',
                                  'Confirmed upload jobs can only finish cleanup or return completion')
                if status == 'cleanup_pending':
                    runner.cleanup(
                        root,
                        run_id,
                        state_path=state_path,
                    )
                runner.emit(
                    'PIPELINE_ALREADY_COMPLETED' if status == 'completed' else 'PIPELINE_CLEANUP_COMPLETED',
                    run_id=run_id,
                )
                runner.emit_terminal_summary(root, run_id)
                return 0

        if args.resume and not state:
            raise Blocked('STATE_MISSING', 'Cannot resume without state')
        if state and state.get('input_fingerprint', state.get('job_id')) != fingerprint:
            raise Blocked('JOB_INPUT_CHANGED',
                          'Inputs differ from checkpoint; start a new run instead of resuming this checkpoint')

        publish_at = _resolve_job_publish_at(runner, args, state)

        state = state or {
            'version': 4,
            'run_id': run_id,
            'input_fingerprint': fingerprint,
            'job_id': inputs['job_id'],
            'inputs': inputs,
            'current_stage': 0,
            'stages': {},
            'failure_reason': None,
            'commit': report['runtime']['commit'],
            'publish_at': publish_at,
            'publish_requested_at': getattr(args, 'publish_requested_at', None),
        }
        state.setdefault('run_id', run_id)
        state.setdefault('input_fingerprint', fingerprint)
        # Persist schedules newly supplied on resume, even when the saved key is None.
        if state.get('publish_at') != publish_at:
            state['publish_at'] = publish_at

        if args.invalidate_from is not None:
            n = args.invalidate_from
            if any(int(k) >= n and v.get('external_attempted') for k, v in state['stages'].items()):
                raise Blocked('EXTERNAL_REPLAY_FORBIDDEN',
                              'Cannot invalidate an attempted external stage; reconcile its actual result')
            state['stages'] = {k: v for k, v in state['stages'].items() if int(k) < n}

        ctx = {
            'root': root,
            'job': job,
            'public': public,
            'input': inputs,
            'run_id': run_id,
            'input_fingerprint': fingerprint,
            'privacy': 'private' if publish_at else 'unlisted',
            'publish_at': publish_at,
        }
        runner._save_state(state_path, state, job)
        runner.emit('JOB_LOCK_ACQUIRED', run_id=run_id, state=str(state_path))

        if args.reconcile_stage is not None:
            n = args.reconcile_stage
            prior = state['stages'].get(str(n), {})
            if not prior.get('external_attempted') or prior.get('status') == 'completed' or not args.receipt:
                raise Blocked('RECONCILE_INVALID',
                              'Reconciliation requires a previously attempted upload and a verified receipt')
            supplied = read_json(Path(args.receipt).resolve())
            if not isinstance(supplied, dict):
                raise Blocked('RECONCILE_IDENTITY', 'Reconciliation receipt must be a JSON object')
            supplied_run = supplied.get('run_id')
            if supplied_run not in {run_id, inputs['job_id']} or supplied.get('stage') != n:
                raise Blocked('RECONCILE_IDENTITY', 'Receipt must name the current run_id and stage')
            video = job / 'final.mp4'
            supplied_media = supplied.get('media_sha256', supplied.get('video_sha256'))
            if supplied_media != digest(video):
                raise Blocked('RECONCILE_IDENTITY',
                              'Receipt does not identify the exact uploaded video bytes')
            out = job / 'long-upload.json'
            normalized = runner._normalize_manual_reconcile_receipt(n, ctx, supplied)
            write_json(out, normalized, compact=True)
            state['stages'][str(n)] = {
                **prior,
                'status': 'completed',
                'outputs': [{'path': str(out), 'sha256': digest(out)}],
            }
            runner._save_state(state_path, state, job)

        for n, (name, _, _) in enumerate(runner.STAGES):
            previous = state['stages'].get(str(n), {})
            if n in {11} and previous.get('status') != 'completed':
                recovered = runner._recover_saved_upload(n, ctx)
                if recovered is not None:
                    finished = time.time()
                    record = {
                        **previous,
                        'status': 'completed',
                        'external_attempted': True,
                        'reconciled_from_saved_receipt': True,
                        'finished_at': finished,
                        'outputs': [{'path': str(recovered), 'sha256': digest(recovered)}],
                    }
                    state['stages'][str(n)] = record
                    state['failure_reason'] = None
                    runner._save_state(state_path, state, job)
                    runner.emit('UPLOAD_RECEIPT_RECONCILED', stage=n, run_id=run_id)
                    continue

            if previous.get('status') == 'completed':
                runner.check_outputs(previous)
                runner.emit(f'STAGE_{n}_{name}_CACHED_OK')
                continue

            attempt = job / f'stage_{n}.external-attempt.json'
            external = n in runner.EXTERNAL_STAGES
            prior_attempt = read_json(attempt) if attempt.is_file() else {}
            prior_attempt_count = int(prior_attempt.get('attempt_count', 1 if attempt.is_file() else 0))
            if external and attempt.is_file() and n != 4:
                if n in {11}:
                    runner._validate_upload_attempt_identity(n, ctx, prior_attempt)
                    if (prior_attempt.get('status') not in {'transport_not_sent', 'request_rejected'}
                            and not (n == 11 and prior_attempt.get('transport') == 'direct_youtube'
                                     and prior_attempt.get('upload_url'))
                            and not (n == 11 and prior_attempt.get('status') == 'confirmed'
                                     and prior_attempt.get('video_id')
                                     and prior_attempt.get('thumbnail_uploaded') is not True)):
                        raise Blocked('UPLOAD_OUTCOME_UNCERTAIN',
                                      'The previous upload may have reached YouTube; reconcile its receipt before any new upload', stage=n)
                else:
                    raise Blocked('EXTERNAL_RESULT_UNCERTAIN',
                                  'External operation was already attempted; reconcile actual result before retry',
                                  stage=n)

            runner.guard_stage(n, ctx)
            runner.emit(f'STAGE_{n}_{name}_START')
            started = time.time()
            state['current_stage'] = n
            record = {
                'status': 'running',
                'outputs': [],
                'external_attempted': external and n not in {11},
                'started_at': started,
            }
            state['stages'][str(n)] = record
            state['failure_reason'] = None
            runner._save_state(state_path, state, job)
            attempt_count = prior_attempt_count + 1
            if external and n not in {11}:
                write_json(
                    attempt,
                    {
                        'job_id': inputs['job_id'],
                        'run_id': run_id,
                        'stage': n,
                        'started_at': started,
                        'status': 'running',
                        'attempt_count': attempt_count,
                    },
                    compact=True,
                )

            try:
                with _stage_resource(runner, n, ctx):
                    outputs = runner.execute_stage(n, ctx)
                for p in outputs:
                    if not Path(p).is_file():
                        raise Blocked('STAGE_OUTPUT_MISSING',
                                      'Stage returned without required output', path=str(p))
                finished = time.time()
                record.update(
                    status='completed',
                    finished_at=finished,
                    elapsed_seconds=round(finished - started, 3),
                    outputs=[{'path': str(p), 'sha256': digest(p)} for p in outputs],
                )
                if external and n not in {11}:
                    write_json(
                        attempt,
                        {
                            'job_id': inputs['job_id'],
                            'run_id': run_id,
                            'stage': n,
                            'started_at': started,
                            'finished_at': finished,
                            'elapsed_seconds': record['elapsed_seconds'],
                            'status': 'completed',
                            'attempt_count': attempt_count,
                        },
                        compact=True,
                    )
                elif n in {11} and attempt.is_file():
                    latest_attempt = read_json(attempt)
                    record['external_attempted'] = int(latest_attempt.get('attempt_count', 0)) > 0
                    record['attempt_count'] = int(latest_attempt.get('attempt_count', 0))
                runner._save_state(state_path, state, job)
                runner.emit(f'STAGE_{n}_{name}_OK', elapsed_seconds=record['elapsed_seconds'])
            except Exception as exc:
                finished = time.time()
                error = runner.recovery_guidance(
                    exc.data if isinstance(exc, Blocked)
                    else {'code': 'STAGE_FAILED', 'message': f'Stage raised {type(exc).__name__}'},
                    n,
                )
                record.update(
                    status='handoff' if isinstance(exc, Handoff) else 'failed',
                    finished_at=finished,
                    elapsed_seconds=round(finished - started, 3),
                    error=error,
                )
                state['failure_reason'] = {'stage': n, **error}
                if external and n not in {11}:
                    write_json(
                        attempt,
                        {
                            'job_id': inputs['job_id'],
                            'run_id': run_id,
                            'stage': n,
                            'started_at': started,
                            'finished_at': finished,
                            'elapsed_seconds': record['elapsed_seconds'],
                            'status': record['status'],
                            'attempt_count': attempt_count,
                            'error': error,
                        },
                        compact=True,
                    )
                elif n in {11} and attempt.is_file():
                    latest_attempt = read_json(attempt)
                    record['external_attempted'] = int(latest_attempt.get('attempt_count', 0)) > 0
                    record['attempt_count'] = int(latest_attempt.get('attempt_count', 0))
                    record['upload_attempt_status'] = latest_attempt.get('status')
                runner._save_state(state_path, state, job)
                if isinstance(exc, Handoff):
                    print('[PIPELINE][HANDOFF] ' + json.dumps(error, ensure_ascii=False), flush=True)
                    runner.emit('PIPELINE_WAITING_FOR_MODEL',
                                resume=_resume_command(root, state_path), run_id=run_id)
                    return 3
                raise Blocked(**{**error, 'stage': n}) from exc

        state['current_stage'] = len(runner.STAGES)
        runner._save_state(state_path, state, job)
        if runner.required_uploads(state):
            runner.cleanup(
                root,
                str(run_id),
                state_path=state_path,
            )
            runner.emit('PIPELINE_CLEANUP_COMPLETED', run_id=run_id)
        runner.emit('PIPELINE_EXECUTION_OK', run_id=run_id, input_fingerprint=fingerprint)
        runner.emit_terminal_summary(root, run_id)
        return 0
    finally:
        lock_cm.__exit__(None, None, None)


def install(runner):
    """Bind the production runner and narrowly guard shared dependency repair."""
    # The runner already owns version checks and its dependency-install lock.
    # Wrapping it in a second flock deadlocks cold installs and hides stale versions.
    from . import rendering

    original_font_recovery = rendering._prepare_render_font

    def locked_font_recovery(root):
        missing = [rel for rel in rendering._CJK_FONT_FILES if not (Path(root) / rel).is_file()]
        if not missing:
            return
        with dependency_install_lock(root):
            missing = [rel for rel in rendering._CJK_FONT_FILES if not (Path(root) / rel).is_file()]
            if not missing:
                return
            return original_font_recovery(root)

    rendering._prepare_render_font = locked_font_recovery

    original_browser_recovery = rendering._prepare_remotion_browser

    def locked_browser_recovery(ctx, cli):
        if rendering._local_browser():
            return original_browser_recovery(ctx, cli)
        with dependency_install_lock(ctx['root']):
            return original_browser_recovery(ctx, cli)

    rendering._prepare_remotion_browser = locked_browser_recovery
    runner.execute = lambda args, report: execute(runner, args, report)
    return runner

