#!/usr/bin/env python3
"""Read-only runtime inspection. Remote verification never modifies the working tree."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

# Required production code. Resume binds completed artifacts to their saved SHA;
# documentation changes do not invalidate paid work.
CORE_FILES = [
    'package.json', 'requirements.txt',
    'scripts/run_pipeline.py', 'scripts/preflight.py', 'scripts/pipeline/concurrent_runner.py',
    'scripts/pipeline/concurrency.py', 'scripts/fish_tts.py',
    'scripts/cleanup_completed_job.py',
    'scripts/tts_normalization.py', 'scripts/process_voice.py', 'scripts/validate_manifest.py', 'scripts/validate_final.py',
    'scripts/publish_finance.py',
    'src/index.ts', 'src/root.tsx', 'src/job.ts', 'src/video.tsx',
    'scripts/pipeline/io.py', 'scripts/pipeline/stages.py', 'scripts/pipeline/metadata.py',
    'scripts/pipeline/display.py', 'scripts/pipeline/visual_cards.py',
    'scripts/pipeline/rendering.py', 'scripts/pipeline/runtime.py', 'scripts/pipeline/publish_schedule.py', 'scripts/remotion_network_compat.cjs',
    'scripts/extract_input_zip.py',
]

REFERENCE_FILES = [
    'skills/finance-remotion-video/SKILL.md',
    'skills/finance-remotion-video/references/narration-tts.md',
    'skills/finance-remotion-video/references/visual-design.md',
]


LONG_ENV = [
    'FISH_AUDIO_API_KEY', 'FISH_AUDIO_REFERENCE_ID',
    'YOUTUBE_FINANCE_TOKEN_JSON', 'YOUTUBE_FINANCE_TOKEN_PATH',
    'YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN_FINANCE',
]
PRODUCTION_BRANCH = 'feature/windows-local-oneclick-no-llm'


def git_value(root, *args):
    try:
        return subprocess.check_output(['git', '-C', str(root), *args],
            text=True, stderr=subprocess.DEVNULL, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        return 'unknown'


def remote_branch_status(root, branch=PRODUCTION_BRANCH):
    """Verify the live remote branch without changing refs or the working tree."""
    local_branch = git_value(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    local_head = git_value(root, 'rev-parse', 'HEAD')
    remote_head = 'unknown'
    error = None
    try:
        output = subprocess.check_output(
            ['git', '-C', str(root), 'ls-remote', '--heads', 'origin', f'refs/heads/{branch}'],
            text=True, stderr=subprocess.STDOUT, timeout=12,
        ).strip()
        if output:
            remote_head = output.split()[0]
        else:
            error = 'remote branch not found'
    except (OSError, subprocess.SubprocessError) as exc:
        error = type(exc).__name__
    verified = remote_head != 'unknown' and error is None
    current = verified and local_branch == branch and local_head == remote_head
    return {
        'expected_branch': branch,
        'local_branch': local_branch,
        'local_head': local_head,
        'remote_head': remote_head,
        'remote_verified': verified,
        'repository_current': current,
        'remote_error': error,
    }


def inspect(root=None):
    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    env_names = LONG_ENV + ['PIPELINE_INPUT_DIR']
    configured = {name: bool(os.environ.get(name, '').strip()) for name in env_names}
    commands = {name: bool(shutil.which(name)) for name in
                ['python', 'node', 'npm', 'npx', 'ffmpeg', 'ffprobe', 'git']}
    modules = {name: importlib.util.find_spec(name) is not None
               for name in ['requests', 'numpy', 'PIL']}
    core_files = {name: (root / name).is_file() for name in CORE_FILES}
    reference_files = {name: (root / name).is_file() for name in REFERENCE_FILES}
    if os.getenv('FINANCE_DESKTOP') == '1':
        from studio.bundle import inspect_bundle
        verified = inspect_bundle(root)
        return {'repo_root':str(root),'git_root':str(root),'commit':verified,
                'local_commit':verified,'branch':PRODUCTION_BRANCH,'production_branch':PRODUCTION_BRANCH,
                'remote_head':verified,'remote_verified':True,'repository_current':True,'remote_error':None,
                'environment_configured':configured,'commands':{**commands,'git':True,'python':True},
                'python_modules':modules,'core_files':core_files,'reference_files':reference_files,
                'remotion_cli':(root/'node_modules/@remotion/cli/remotion-cli.js').is_file()}
    repository = remote_branch_status(root) if commands['git'] else {
        'expected_branch': PRODUCTION_BRANCH,
        'local_branch': 'unknown', 'local_head': 'unknown', 'remote_head': 'unknown',
        'remote_verified': False, 'repository_current': False, 'remote_error': 'git unavailable',
    }
    # A fresh job requires the live production HEAD; resume verifies saved artifacts. Expose a
    # verified commit only when this checkout exactly matches the live production
    # branch, so stale Work sandboxes cannot create a new job/checkpoint.
    verified_commit = repository['local_head'] if repository['repository_current'] else 'unknown'
    return {'repo_root': str(root), 'git_root': git_value(root, 'rev-parse', '--show-toplevel'),
            'commit': verified_commit, 'local_commit': repository['local_head'],
            'branch': repository['local_branch'], 'production_branch': PRODUCTION_BRANCH,
            'remote_head': repository['remote_head'],
            'remote_verified': repository['remote_verified'],
            'repository_current': repository['repository_current'],
            'remote_error': repository['remote_error'],
            'environment_configured': configured, 'commands': commands,
            'python_modules': modules, 'core_files': core_files,
            'reference_files': reference_files,
            'remotion_cli': (root / 'node_modules/.bin/remotion').is_file()}


def main():
    print('PIPELINE_STARTED', flush=True)
    result = inspect()
    runtime_hydration_required = [
        name for name in ('FISH_AUDIO_API_KEY', 'FISH_AUDIO_REFERENCE_ID')
        if not result['environment_configured'][name]
    ]
    repository_missing = []
    if result['commands'].get('git'):
        if not result['remote_verified']:
            repository_missing.append('repo:remote_head_unverified')
        elif result['branch'] != PRODUCTION_BRANCH:
            repository_missing.append(f'repo:expected_branch:{PRODUCTION_BRANCH}')
        elif result['local_commit'] != result['remote_head']:
            repository_missing.append('repo:stale_head')
    hard_commands = ('python', 'git')
    missing = (repository_missing
               + [f'command:{n}' for n in hard_commands if not result['commands'].get(n)]
               + [f'file:{n}' for n, ok in result['core_files'].items() if not ok])
    deferred = {
        'commands': [n for n, ok in result['commands'].items() if n not in hard_commands and not ok],
        'python_modules': [n for n, ok in result['python_modules'].items() if not ok],
        'reference_files': [n for n, ok in result['reference_files'].items() if not ok],
    }
    result.update(
        ok=not missing,
        missing=missing,
        deferred=deferred,
        runtime_hydration_required=runtime_hydration_required,
    )
    print(json.dumps(result, ensure_ascii=False), flush=True)
    if repository_missing:
        print('PIPELINE_REPOSITORY_SYNC_REQUIRED ' + json.dumps({
            'action': 'SYNC_REMOTE_BRANCH',
            'branch': PRODUCTION_BRANCH,
            'local_head': result['local_commit'],
            'remote_head': result['remote_head'],
            'recoverable': True,
            'user_input_required': False,
            'user_interaction_required': False,
        }, ensure_ascii=False), flush=True)
    print('PIPELINE_PREFLIGHT_FAILED' if missing else 'PIPELINE_PREFLIGHT_OK', flush=True)
    return 2 if missing else 0


if __name__ == '__main__':
    raise SystemExit(main())

