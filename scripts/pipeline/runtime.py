"""Runtime-only credential intake and operational recovery guidance. No network I/O."""
import json
import os

from .io import Blocked

RUNTIME_CREDENTIAL_NAMES = (
    'FISH_AUDIO_API_KEY',
    'FISH_AUDIO_REFERENCE_ID',
    'YOUTUBE_FINANCE_TOKEN_JSON',
    'YOUTUBE_FINANCE_TOKEN_PATH',
    'YOUTUBE_CLIENT_ID',
    'YOUTUBE_CLIENT_SECRET',
    'YOUTUBE_REFRESH_TOKEN_FINANCE',
)

_MAX_CREDENTIAL_PAYLOAD_CHARS = 64 * 1024


def _read_credential_payload(stream):
    """Read exactly one complete JSON value without waiting for stdin EOF."""
    decoder = json.JSONDecoder()
    buffer = ''
    try:
        for _ in range(_MAX_CREDENTIAL_PAYLOAD_CHARS):
            chunk = stream.read(1)
            if chunk == '':
                break
            buffer += chunk
            candidate = buffer.lstrip()
            if not candidate:
                continue
            try:
                values, end = decoder.raw_decode(candidate)
            except json.JSONDecodeError:
                continue
            if candidate[end:].strip():
                raise Blocked(
                    'RUNTIME_CREDENTIAL_INPUT_INVALID',
                    'Expected exactly one runtime credential JSON object',
                    authorization_required=False,
                )
            return values
    except (OSError, ValueError):
        raise Blocked(
            'RUNTIME_CREDENTIAL_INPUT_INVALID',
            'Expected a runtime credential JSON object',
            authorization_required=False,
        ) from None
    raise Blocked(
        'RUNTIME_CREDENTIAL_INPUT_INVALID',
        'Expected one complete runtime credential JSON object',
        authorization_required=False,
    )


def hydrate_credentials(stream):
    """Work passes only supported credentials from authorized Project context over stdin.

    Never read conversation text from disk, persist secrets, or confuse possession
    of a credential with permission. The single JSON object is consumed as soon as
    it is complete; the parent process does not need to close stdin. Values explicitly
    supplied for this invocation replace stale inherited environment values, while
    unspecified credential names keep their existing environment value.
    """
    values = _read_credential_payload(stream)
    if (not isinstance(values, dict) or set(values) - set(RUNTIME_CREDENTIAL_NAMES) or
            any(not isinstance(v, str) or not v.strip() for v in values.values())):
        raise Blocked('RUNTIME_CREDENTIAL_INPUT_INVALID', 'Supply only supported named nonempty runtime credential values',
                      authorization_required=False)
    hydrated = []
    for name, value in values.items():
        normalized = value.strip()
        if os.getenv(name, '') != normalized:
            os.environ[name] = normalized
            hydrated.append(name)
    return hydrated


def recovery_guidance(error, stage=None):
    """Keep normal operational recovery out of the user-consent flow."""
    result = dict(error)
    challenge = result.get('challenge_id') or result.get('platform_challenge')
    if result.get('authorization_required') is True and challenge:
        # Evidence is supplied by the controller from the observed platform UI.
        result.update(action='PLATFORM_ACTION_REQUIRED', user_interaction_required=True,
                      consent_checkpoint=True, request_user_authorization=True)
        return result
    result.update(authorization_required=False, request_user_authorization=False,
                  user_interaction_required=False, consent_checkpoint=False)
    code = result.get('code', '')
    if code in {'PROCESSING_PENDING', 'PROCESSING_STATUS_UNAVAILABLE', 'PROCESSING_AUTH_UNAVAILABLE'}:
        result['action'] = 'AUTO_CONTINUE'
        result.setdefault('retry_scope', 'cleanup_only')
        result.setdefault('retry_after_seconds', 60)
    elif result.get('code') == 'RUNTIME_AUTO_HYDRATION_PENDING':
        result['action'] = 'AUTO_HYDRATE'
    elif code in {'MODEL_HANDOFF_REQUIRED', 'MODEL_HANDOFF_STALE'}:
        result['action'] = 'EXECUTE_HANDOFF'
    elif stage == 11:
        result['action'] = 'REPORT_OPERATIONAL_ERROR'
        result.setdefault('retry_scope', 'upload_only')
    else:
        result['action'] = 'REPORT_OPERATIONAL_ERROR'
    return result


